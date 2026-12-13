# SPDX-FileCopyrightText: The nomad-eosc-galaxy-actions Authors
#
# This file is part of nomad-eosc-galaxy-actions.
#
# SPDX-License-Identifier: Apache-2.0
"""Build the work list: what Galaxy has to download and process in this run.

Applies the decision table of the project plan to each candidate record:

- an archive is downloaded unless the state marks it `resolved`;
- an archive larger than `max_archive_bytes` is skipped (`too_large`);
- a loose raw file is downloaded unless its Zenodo MD5 is already known;
- a record with nothing to download is left out;
- all other loose files (context files, images, other formats) come along
  with a record that is listed, for the project's Complementaries folder;
  above `max_archive_bytes` they are skipped (`too_large`).

Framework-agnostic: no NOMAD or Temporal imports.
"""

from __future__ import annotations

from collections.abc import Iterable
from fnmatch import fnmatch
from typing import Any

from pydantic import BaseModel

from nomad_eosc_galaxy_actions.actions.zenodo_harvest.state_store import StateStore
from nomad_eosc_galaxy_actions.actions.zenodo_harvest.zenodo_client import (
    ARCHIVE_EXTENSIONS,
    ZenodoFile,
    ZenodoRecord,
    has_extension,
)

# Version of the work_list.json layout (keys and their meaning). Galaxy's
# download tool reads it, so a change needs a matching change there.
WORK_LIST_SCHEMA_VERSION = 1


class WorkListSettings(BaseModel):
    """The harvest settings the work list needs; Galaxy gets them too."""

    raw_extensions: list[str]
    context_extensions: list[str]
    ignore_patterns: list[str]
    max_archive_bytes: int
    max_uncompressed_bytes: int


class SkippedFile(BaseModel):
    """A file that is not downloaded, with the reason for the report."""

    record_id: str
    key: str
    reason: str


def _is_ignored(key: str, patterns: Iterable[str]) -> bool:
    return any(fnmatch(key, pattern) for pattern in patterns)


def _file_entry(file: ZenodoFile) -> dict[str, Any]:
    return {"key": file.key, "size": file.size, "md5": file.md5}


def plan_record(
    record: ZenodoRecord, store: StateStore, settings: WorkListSettings
) -> tuple[list[ZenodoFile], list[SkippedFile]]:
    """Files to download for one record, and files skipped with a reason.

    Returns no files to download if the record has nothing new; its other
    loose files are only added when something else is downloaded.
    """
    cid = record.concept_record_id
    work: list[ZenodoFile] = []
    extras: list[ZenodoFile] = []
    skipped: list[SkippedFile] = []
    too_large: list[ZenodoFile] = []  # reported only if the record has work

    def skip(file: ZenodoFile, reason: str) -> None:
        skipped.append(
            SkippedFile(record_id=record.record_id, key=file.key, reason=reason)
        )

    for file in record.files:
        if _is_ignored(file.key, settings.ignore_patterns):
            continue
        if has_extension(file.key, ARCHIVE_EXTENSIONS):
            # Without an MD5 the archive cannot be recognized, so it is downloaded.
            if file.md5 and store.is_archive_resolved(cid, file.md5):
                skip(file, "archive_resolved")
            elif file.size > settings.max_archive_bytes:
                skip(file, "too_large")
            else:
                work.append(file)
        elif has_extension(file.key, settings.raw_extensions):
            if file.md5 and store.is_loose_md5_known(cid, file.md5):
                skip(file, "already_known")
            else:
                work.append(file)
        elif file.size > settings.max_archive_bytes:
            too_large.append(file)
        else:
            extras.append(file)

    if not work:
        return [], skipped
    skipped.extend(
        SkippedFile(record_id=record.record_id, key=f.key, reason="too_large")
        for f in too_large
    )
    return work + extras, skipped


def _known(store: StateStore, concept_record_id: str, in_projects: Iterable[str]):
    """Raw files Galaxy must not convert again for this record."""
    return sorted(set(in_projects).union(store.known_sha256(concept_record_id)))


def build_work_list(  # noqa: PLR0913
    candidates: Iterable[ZenodoRecord],
    store: StateStore,
    settings: WorkListSettings,
    *,
    run_id: str,
    max_records: int | None = None,
    in_projects: Iterable[str] = (),
    user: dict[str, str] | None = None,
) -> tuple[dict[str, Any], list[SkippedFile]]:
    """Build the content of `work_list.json` and the list of skipped files.

    `max_records` limits the records **with work**, so already handled
    records never use up the limit; the rest are picked up by later runs.

    Each listed record carries its metadata (context for the conversion),
    the files to download and `known_sha256`: raw files of the same concept
    record that already have a final status, plus `in_projects` (raw files
    already in one of the user's projects), so Galaxy does not convert them
    again when they show up in a new archive.

    `user` (name, email, affiliation, address) is the person who runs the
    harvest; Galaxy writes it as the ELN's only user.
    """
    records: list[dict[str, Any]] = []
    skipped: list[SkippedFile] = []
    for record in candidates:
        if max_records is not None and len(records) >= max_records:
            break
        download, record_skipped = plan_record(record, store, settings)
        skipped.extend(record_skipped)
        if not download:
            continue
        records.append(
            {
                "record_id": record.record_id,
                "version_doi": record.doi,
                "concept_record_id": record.concept_record_id,
                "concept_doi": record.concept_doi,
                "license": record.license,
                "title": record.title,
                "creators": record.creators,
                "description_html": record.description_html,
                # Optional; the Galaxy LLM step reads them as context.
                "keywords": record.keywords,
                "related_identifiers": [
                    item.model_dump() for item in record.related_identifiers
                ],
                "download": [_file_entry(file) for file in download],
                "known_sha256": _known(store, record.concept_record_id, in_projects),
            }
        )
    work_list = {
        "schema_version": WORK_LIST_SCHEMA_VERSION,
        "run_id": run_id,
        "limits": {
            "max_archive_bytes": settings.max_archive_bytes,
            "max_uncompressed_bytes": settings.max_uncompressed_bytes,
        },
        "raw_extensions": settings.raw_extensions,
        "context_extensions": settings.context_extensions,
        "ignore_patterns": settings.ignore_patterns,
        "records": records,
    }
    if user:
        work_list["user"] = user
    return work_list, skipped


def batch_work_list(
    content: dict[str, Any],
    record_ids: Iterable[str],
    *,
    run_id: str,
    store: StateStore,
    in_projects: Iterable[str] = (),
) -> dict[str, Any]:
    """The work list of one batch: the run's work list with only these records.

    It gets the batch's own `run_id` and `known_sha256` read again, so raw
    files handled by an earlier batch of the same run are not converted again.
    """
    in_projects = set(in_projects)
    wanted = set(record_ids)
    records = [
        record
        | {"known_sha256": _known(store, record["concept_record_id"], in_projects)}
        for record in content["records"]
        if record["record_id"] in wanted
    ]
    return content | {"run_id": run_id, "records": records}
