# SPDX-FileCopyrightText: The nomad-eosc-galaxy-actions Authors
#
# This file is part of nomad-eosc-galaxy-actions.
#
# SPDX-License-Identifier: Apache-2.0
"""Merge Galaxy's manifest and conversion results into the state.

Galaxy computes, NOMAD writes: the manifest lists every downloaded or
extracted file, the results give the conversion status per raw file
(joined by SHA-256). Applies the decision table of the project plan:

- a processed raw file gets `success` or `failed` (no result: `failed`);
- a loose raw file's Zenodo MD5 is kept, so it is skipped before download;
- an archive is `resolved` once extracted, or when it failed for a reason
  a new download cannot fix;
- failed files from an older tool version are set to `retry`;
- records whose NOMAD project could not be created are left out, so the
  next run handles them again.

Framework-agnostic: no NOMAD or Temporal imports.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel

from nomad_eosc_galaxy_actions.actions.zenodo_harvest.state_store import StateStore

# Archive failures that downloading again cannot fix (`download_failed` and
# `md5_mismatch` can be temporary, so those archives are tried again).
PERMANENT_ARCHIVE_REASONS = frozenset(
    {"too_large", "unsafe_path", "uncompressed_limit", "unsupported_archive"}
)


class ManifestArchive(BaseModel):
    concept_record_id: str
    record_id: str
    version_doi: str | None = None
    key: str
    md5: str | None = None
    status: Literal["extracted", "skipped", "failed"]
    reason: str | None = None


class ManifestFile(BaseModel):
    concept_record_id: str
    version_doi: str | None = None
    record_id: str
    source: Literal["archive", "loose"]
    archive_key: str | None = None
    path: str
    size: int
    sha256: str
    md5: str | None = None
    role: Literal["raw", "context", "ignored"]
    action: Literal["process", "already_known", "skipped"]
    reason: str | None = None
    context_paths: list[str] = []


class Manifest(BaseModel):
    """`manifest.json` from Galaxy; only schema version 1 exists so far."""

    schema_version: Literal[1]
    run_id: str
    tool_version: str
    archives: list[ManifestArchive] = []
    files: list[ManifestFile] = []


class FileResult(BaseModel):
    sha256: str
    status: Literal["success", "failed"]
    error: str | None = None
    nexus_path: str | None = None  # the NeXus file's path in the project zip


class Results(BaseModel):
    """`results.json` from Galaxy: conversion status per raw file."""

    schema_version: Literal[1]
    run_id: str
    files: list[FileResult] = []


# A file without a result (e.g. its Galaxy job crashed or was cancelled) is set to
# `retry`, so the next run converts it again; after `MAX_NO_RESULT_ATTEMPTS` runs
# in a row it fails.
MAX_NO_RESULT_ATTEMPTS = 3


class MergeSummary(BaseModel):
    success: int = 0
    failed: int = 0
    archives_resolved: int = 0
    archives_unresolved: int = 0
    retried: int = 0
    records_left_out: int = 0


def file_status(
    file: ManifestFile, result: FileResult | None
) -> tuple[str, str | None]:
    """Status and error of a raw file that Galaxy processed or skipped."""
    if file.action == "skipped":  # e.g. an unreadable archive member
        return "failed", file.reason or "skipped"
    if result is None:
        return "failed", "no_result"
    return result.status, result.error


def _outcome(
    store: StateStore, file: ManifestFile, result: FileResult | None
) -> tuple[str, str | None, int]:
    """Status, error and attempts of a file; status `known` if it is already known."""
    if file.action == "already_known":
        return "known", None, 0
    status, error = file_status(file, result)
    if error != "no_result":
        return status, error, 0
    attempts = store.attempts(file.concept_record_id, file.sha256) + 1
    return ("retry" if attempts < MAX_NO_RESULT_ATTEMPTS else status), error, attempts


def merge_manifest(
    store: StateStore,
    manifest: Manifest,
    results: Results,
    upload_ids: dict[str, str] | None = None,
    left_out: Iterable[str] = (),
) -> MergeSummary:
    """Write one run's outcome into the state, in a single transaction.

    `upload_ids` maps record IDs to their NOMAD project's upload ID.
    Records in `left_out` (record IDs) are not merged at all.

    Raises:
        ValueError: the results belong to another run.
    """
    if results.run_id != manifest.run_id:
        raise ValueError(
            f"results run_id {results.run_id!r} does not match the "
            f"manifest's {manifest.run_id!r}"
        )
    by_sha256 = {result.sha256: result for result in results.files}
    archive_md5 = {(a.concept_record_id, a.key): a.md5 for a in manifest.archives}
    upload_ids = upload_ids or {}
    left_out = set(left_out)
    summary = MergeSummary(records_left_out=len(left_out))
    retry_archives: set[tuple[str, str | None]] = set()
    with store.transaction():
        for file in manifest.files:
            # Context files are inputs, not tracked.
            if file.role != "raw" or file.record_id in left_out:
                continue
            cid = file.concept_record_id
            status, error, attempts = _outcome(store, file, by_sha256.get(file.sha256))
            # A file to retry must be downloaded again: its loose MD5 stays unknown
            # and its archive unresolved.
            if file.source == "loose" and file.md5 and status != "retry":
                store.record_loose_md5(cid, file.md5, file.sha256)
            if status == "known":
                continue
            store.record_file(
                cid,
                file.sha256,
                status=status,
                path=file.path,
                version_doi=file.version_doi,
                tool_version=manifest.tool_version,
                upload_id=upload_ids.get(file.record_id),
                error=error,
                archive_md5=(
                    archive_md5.get((cid, file.archive_key))
                    if file.source == "archive"
                    else None
                ),
                attempts=attempts,
            )
            if status == "success":
                summary.success += 1
            elif status == "retry":
                summary.retried += 1
                retry_archives.add((cid, file.archive_key))
            else:
                summary.failed += 1
        for archive in manifest.archives:
            # Without an MD5 the archive cannot be recognized in a later run.
            if not archive.md5 or archive.record_id in left_out:
                continue
            resolved = (
                archive.status == "extracted"
                or archive.reason in PERMANENT_ARCHIVE_REASONS
            ) and (archive.concept_record_id, archive.key) not in retry_archives
            store.set_archive_resolved(archive.concept_record_id, archive.md5, resolved)
            if resolved:
                summary.archives_resolved += 1
            else:
                summary.archives_unresolved += 1
        summary.retried += store.retry_failed(manifest.tool_version)
    return summary
