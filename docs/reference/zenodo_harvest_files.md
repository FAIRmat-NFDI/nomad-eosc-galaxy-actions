# Zenodo harvest files

The files the `zenodo_harvest` Action and its Galaxy workflow write and read, with an example and the meaning of each key. Every file carries a `schema_version` (see [File versions](#file-versions)). How the files are used is explained in [Explanation > Zenodo harvest](../explanation/zenodo_harvest.md).

## Where the files are

| Place | Files |
|---|---|
| **Run folder** (the Action's artifacts folder; with repeats, `run-NNN/` in it) | `run_config.json`, `candidates.json`, `skipped_files.json`, `work_list.json`, `report.json`, `report.md`; and one `batch-NNN/` folder per batch with its `work_list.json`, `manifest.json`, `results.json`, `duplicates.json` and `projects/<record ID>.zip` |
| **State folder** (`state_dir`, default `<fs.actions>/artifacts/zenodo_harvest`) | `users/<user ID>/state.json` (working copy), `users/<user ID>/active_run.json`, `checksum_index.json` |
| **NOMAD project `zenodo_harvest_state`** (one per user) | `state.json` (the copy that counts), `reports/<start time in UTC>/report.json` and `report.md` |
| **Each NOMAD project `zenodo_<concept record ID>`** | `nomad.json`, `<version folder>/zenodo_harvest.json` |
| **Galaxy history** `zenodo-harvest-<run ID>-batch-NNN` | Everything the workflow writes, including the context bundles |

## Who writes each file

Two programs write the files:

- **The Action**: its steps are Python functions that the NOMAD worker runs. [Temporal](https://docs.temporal.io/activities){:target="_blank" rel="noopener"} starts them in order and repeats a failed one; it keeps the run's progress, but writes none of these files.
- **The Galaxy workflow**: its tools write their outputs into the Galaxy history.

| File | Written by | Changed later by |
|---|---|---|
| `run_config.json` | Action, `prepare_run` | — |
| `active_run.json` | Action, `prepare_run` | removed by `finish_run` |
| `candidates.json` | Action, `search_zenodo` | — |
| `work_list.json`, `skipped_files.json` | Action, `build_work_list` (run) and `prepare_batch` (batch) | — |
| Context bundle, `manifest.json` | Galaxy, `zenodo_nomad_download` tool | — |
| `results.json`, project zips | Galaxy, `nexus_report_builder` tool | — |
| `duplicates.json` | Action, `fetch_manifest` | — |
| `nomad.json`, `zenodo_harvest.json` | Action, `create_projects` (added to each project zip) | — |
| `state.json` | Action, `build_work_list` (NOMAD sync) and `merge_state` | copied to and from the state project by the Action |
| `checksum_index.json` | Action, `merge_state` | — |
| `report.json`, `report.md` | Action, `write_report` | — |

The files in the order a run writes them:

```mermaid
flowchart LR
  rc[/run_config.json/] --> search[/candidates.json/] --> wl[/work_list.json<br/>skipped_files.json/]
  wl -->|to Galaxy| man[/manifest.json<br/>context bundles<br/>results.json<br/>project zips/]
  man -->|back to the Action| st[/state.json<br/>checksum_index.json<br/>duplicates.json/]
  man --> proj[/nomad.json<br/>zenodo_harvest.json/]
  st --> rep[/report.json, report.md/]
```

## `run_config.json`

What one run used, so it can be explained later, even after the config changes. Written by `prepare_run`.

| Key | Meaning |
|---|---|
| `action_instance_id` | The Action instance |
| `run_id` | This run: the Action instance ID, with `-run-NNN` for a repeated run |
| `started_at` | Start time (UTC, ISO 8601) |
| `dry_run`, `max_records`, `zenodo_record_ids` | The form's values |
| `harvest_config` | The full harvest config of this run, with the form's values in place |

## `candidates.json`

The Zenodo search result. Written by `search_zenodo`.

| Key | Meaning |
|---|---|
| `query` / `record_ids` | What was searched; the other one is `null` |
| `candidates` | Full records: `record_id`, `concept_record_id`, `doi`, `concept_doi`, `title`, `creators`, `description_html`, `keywords`, `related_identifiers`, `publication_date`, `license`, `access_right`, `files` (`key`, `size`, `md5`) |
| `rejected` | `record_id` and `reason`: `not_open_access`, `license_not_allowed`, `no_raw_or_archive`, `duplicate` (a second version of the same concept record), `not_found` |

## `work_list.json`

The input of the Galaxy workflow: what to download and convert. Written by `build_work_list` for the whole run, and by `prepare_batch` once per batch, with only that batch's records.

```json
{
  "schema_version": 1,
  "run_id": "<Action instance ID>-batch-001",
  "limits": {"max_archive_bytes": 2000000000, "max_uncompressed_bytes": 10000000000},
  "raw_extensions": [".sxm", ".dat", ".sm4", ".spm", ".spm.txt", ".flt"],
  "context_extensions": [".txt", ".md", ".pdf", ".rtf", ".csv", ".json", ".yaml", ".yml", ".docx"],
  "ignore_patterns": ["__MACOSX/*", "*.DS_Store", "*.mp4"],
  "user": {"name": "Jane Doe", "email": "jane.doe@example.org", "affiliation": "Example Institute"},
  "records": [
    {
      "record_id": "6487575",
      "version_doi": "10.5281/zenodo.6487575",
      "concept_record_id": "5907155",
      "concept_doi": "10.5281/zenodo.5907155",
      "license": "cc-by-4.0",
      "title": "STM images of ...",
      "creators": ["Doe, Jane"],
      "description_html": "<p>...</p>",
      "keywords": ["STM", "Nanonis"],
      "related_identifiers": [{"identifier": "10.1000/xyz", "relation": "isSupplementTo", "scheme": "doi"}],
      "download": [
        {"key": "STM files.zip", "size": 323920635, "md5": "c72c7234..."},
        {"key": "readme.rtf", "size": 4482, "md5": "8dd9fef8..."}
      ],
      "known_sha256": ["bde42f7a..."]
    }
  ]
}
```

| Key | Meaning |
|---|---|
| `run_id` | The batch's ID, `<run ID>-batch-NNN`. Every Galaxy output must carry it. |
| `limits` | `max_archive_bytes` and `max_uncompressed_bytes` from the harvest config |
| `raw_extensions`, `context_extensions`, `ignore_patterns` | The rules Galaxy uses to give each file a role |
| `user` | Optional: `name`, `email`, `affiliation`, `address` of the person who runs the harvest; the ELN's only user. Left out with `eln_user: false`. |
| `records[].record_id`, `version_doi` | The Zenodo version and its DOI |
| `records[].concept_record_id`, `concept_doi` | The record over all versions; the concept DOI may be `null` |
| `records[].license`, `title`, `creators`, `description_html`, `keywords`, `related_identifiers` | Record metadata, used as context for the ELN and the LLM |
| `records[].download[]` | Files to download: `key` (Zenodo file name), `size`, `md5` (Zenodo's checksum). Loose context files always come along. |
| `records[].known_sha256` | Raw files Galaxy must not convert again: final status in the state, or already in one of your projects. Read again for each batch. |

A record is listed only if it has something to do: a new or unresolved archive, or a loose raw file with an unknown MD5.

## `skipped_files.json`

Files that are not downloaded, for the report. Written with the work list.

| Key | Meaning |
|---|---|
| `skipped[]` | `record_id`, `key` (Zenodo file name) and `reason`: `archive_resolved`, `already_known` or `too_large` |

## `manifest.json`

What Galaxy did with every archive and file of a batch. Written by the `download` step (`zenodo_nomad_download`).

```json
{
  "schema_version": 1,
  "run_id": "<Action instance ID>-batch-001",
  "tool_version": "pynxtools_spm_converter <version>",
  "archives": [
    {"record_id": "6487575", "concept_record_id": "5907155", "version_doi": "10.5281/zenodo.6487575",
     "key": "STM files.zip", "md5": "c72c7234...", "status": "extracted", "reason": null}
  ],
  "files": [
    {"record_id": "6487575", "concept_record_id": "5907155", "version_doi": "10.5281/zenodo.6487575",
     "source": "archive", "archive_key": "STM files.zip",
     "path": "STM files/session 1/image_001.sxm", "size": 7340032, "sha256": "bde42f7a...",
     "role": "raw", "action": "process", "reason": null,
     "context_paths": ["STM files/readme.txt", "readme.rtf"]}
  ],
  "download_failures": []
}
```

| Key | Meaning |
|---|---|
| `run_id` | Must equal the work list's `run_id`; else the Action refuses the manifest |
| `tool_version` | The converter's ID and version. Failed files are retried when it changes. |
| `archives[]` | One row per archive: `status` is `extracted`, `skipped` or `failed`, with a `reason` |
| `files[]` | One row per file, from every archive and every loose file of the batch |
| `files[].source`, `archive_key` | `archive` (with the archive's `key`) or `loose` |
| `files[].path` | Path inside the archive, or the loose file's name |
| `files[].size`, `sha256`, `md5` | Size and checksums; `md5` only for loose files |
| `files[].role` | `raw`, `context` or `ignored` |
| `files[].action` | `process`, `already_known` (SHA-256 in `known_sha256`) or `skipped` |
| `files[].reason` | Why a file was skipped, failed or ignored: `too_large`, `unsafe_path`, `uncompressed_limit`, `unsupported_archive`, `md5_mismatch`, `download_failed`, `ignore_pattern` |
| `files[].context_paths` | Raw files only: its context files, by the folder rule |
| `download_failures[]` | Loose files that failed to download: `record_id`, `key`, `reason`. Downloaded again next run. |

A skipped or failed archive has no rows in `files`.

## Context bundle

One JSON per raw file, from the `download` step (`zenodo_nomad_download`) to the ELN tools. It stays in Galaxy.

```json
{
  "schema_version": 1,
  "run_id": "test-batch-001",
  "user": {"name": "Test Person", "email": "test.person@example.org", "affiliation": "Example Institute"},
  "record": {"record_id": "17533355", "version_doi": "10.5281/zenodo.17533355", "title": "Magnetic adatom chains on a superconductor", "...": "..."},
  "raw": {"path": "STM data/session 1/const_dos_No14_003.sxm", "sha256": "bde42f7a...", "size": 113993,
          "source": "archive", "archive_key": "stm_archive.zip"},
  "context": [
    {"path": "STM data/readme.txt", "sha256": "630873ca...",
     "text": "Sample: magnetic adatom chains on a superconductor\nScan mode: constant current\n"}
  ]
}
```

| Key | Meaning |
|---|---|
| `record` | The record's metadata from the work list |
| `user` | The work list's `user`, if given |
| `raw` | `path`, `sha256`, `size`, `source`, `archive_key` of the raw file |
| `context[]` | `path`, `sha256` and `text` of each context file. A PDF has `pdf_text`, or `pdf_text_error` when no text could be read. |

## `results.json`

The conversion status per raw file. Written by the `report` step (`nexus_report_builder`).

```json
{
  "schema_version": 1,
  "run_id": "<Action instance ID>-batch-001",
  "files": [
    {"sha256": "bde42f7a...", "status": "success", "error": null,
     "nexus_path": "10.5281_zenodo.6487575/image_001/image_001.nxs"},
    {"sha256": "c941e1bf...", "status": "failed", "error": "no_result", "nexus_path": null}
  ]
}
```

| Key | Meaning |
|---|---|
| `run_id` | Must equal the manifest's `run_id`; else the merge stops |
| `files[].sha256` | The raw file; joins to `manifest.files[].sha256` |
| `files[].status`, `error` | `success` or `failed`, with the error |
| `files[].nexus_path` | The NeXus file's path in the project zip (success only) |

A raw file with `action: process` but no row in `results.json` counts as having no result (`no_result`).

## `state.json`

What the user's runs have already handled. Written by `merge_state`; kept in the state project `zenodo_harvest_state`. All maps are keyed by the concept record ID first.

```json
{
  "schema_version": 3,
  "files": {
    "5907155": {
      "bde42f7a...": {
        "status": "success", "path": "STM files/session 1/image_001.sxm",
        "version_doi": "10.5281/zenodo.6487575", "tool_version": "pynxtools_spm_converter <version>",
        "upload_id": "Xy12AbCdEf", "error": null, "updated_at": "2026-12-01T10:00:00+00:00",
        "archive_md5": "c72c7234...", "attempts": 0, "in_nomad": true, "published": false
      }
    }
  },
  "loose_md5": {"5907155": {"8dd9fef8...": "a1b2c3d4..."}},
  "archives": {"5907155": {"c72c7234...": {"resolved": true, "updated_at": "2026-12-01T10:00:00+00:00"}}}
}
```

| Key | Meaning |
|---|---|
| `files[<cid>][<sha256>]` | One raw file of the concept record `<cid>` |
| `.status` | `success` and `failed` are final; `retry` means it is converted again |
| `.path` | Its path in the archive, or the loose file's name |
| `.version_doi` | The first version it was seen in |
| `.tool_version` | The converter version that handled it |
| `.upload_id` | The NOMAD project that holds it |
| `.error` | Why it failed |
| `.archive_md5` | The archive it came from; `null` for a loose file |
| `.attempts` | Runs in a row without a result; at 3 the file becomes `failed` |
| `.in_nomad`, `.published` | Set from NOMAD's search before each run |
| `loose_md5[<cid>][<md5>]` | Zenodo MD5 of a loose raw file → its SHA-256. Skips the file before download. |
| `archives[<cid>][<md5>]` | `resolved`: every raw file inside has a final status, so the archive is not downloaded again |

Writes are locked and atomic (written to a temporary file, then renamed), so a crash never leaves half a file.

## `checksum_index.json`

The raw files in the harvest projects of all users, for the duplicate check. Written by `merge_state`.

| Key | Meaning |
|---|---|
| `files[<sha256>][]` | Projects that hold this raw file: `user_id`, `upload_id`, `record_id`, `path` |

## `active_run.json`

Marks the user's running harvest, so a second run of the same user stops at once. Written by `prepare_run` and removed by `finish_run`.

| Key | Meaning |
|---|---|
| `run_id` | The running harvest |
| `started_at`, `expires_at` | When it started, and when the mark is taken over if it was never removed (the Galaxy wait plus 1 day) |

## `duplicates.json`

Per batch: the raw files Galaxy skipped because one of your projects already has them. Written by `fetch_manifest`.

| Key | Meaning |
|---|---|
| `duplicates[]` | `record_id`, `key` (path), `sha256`, `upload_id` of the project that has it, `reason: duplicate` |

## `report.json` and `report.md`

The run's report. Written by `write_report` and copied into the state project.

| Key | Meaning |
|---|---|
| `run_id`, `started_at`, `dry_run` | From `run_config.json` |
| `failure` | `step` and `error` if the run failed; else `null` |
| `zenodo` | `candidates` (count) and `rejected` (count per reason) |
| `records[]` | `record_id`, `title`, `doi`, `upload_id`, and `left_out` (the reason when there is no project, for example `project_limit` or `batch_failed`) |
| `skipped_files` | From `skipped_files.json` and `duplicates.json` |
| `failed_files[]` | `record_id`, `path`, `error` |
| `batches` | Per batch: its Galaxy history, NOMAD projects, merge and publish results, or its `failure` |
| `steps` | Summary per step: `galaxy`, `nomad`, `merge` (counts `success`, `failed`, `archives_resolved`, `archives_unresolved`, `retried`, `records_left_out`), `publish`; also `batches`, and `failure` for a failed run |

## `nomad.json`

In the root of each project. NOMAD reads it to set the project's references and the metadata of each entry ([NOMAD: upload metadata](https://docs.nomad-lab.eu/howto/manage/gui/upload.html){:target="_blank" rel="noopener"}). Written by `create_projects`.

```json
{
  "references": ["https://doi.org/10.5281/zenodo.6487575"],
  "entries": {
    "10.5281_zenodo.6487575/image_001/image_001.nxs": {
      "external_id": "zenodo:5907155:sha256:bde42f7a...",
      "references": ["https://doi.org/10.5281/zenodo.5907155", "https://doi.org/10.5281/zenodo.6487575",
                     "https://zenodo.org/records/6487575/files/STM%20files.zip"]
    }
  }
}
```

| Key | Meaning |
|---|---|
| `references` | Zenodo DOIs of all harvested versions of the project |
| `entries[<NeXus mainfile>]` | `external_id` = `zenodo:<concept record ID>:sha256:<raw SHA-256>`, and `references`: concept DOI, version DOI and file URL (a loose file's URL ends with `#md5=<md5>`) |

## `zenodo_harvest.json`

One per version folder of a project: the Zenodo record and the checksums of its files. Written by `create_projects`.

| Key | Meaning |
|---|---|
| `zenodo` | `record_id`, `concept_record_id`, `version_doi`, `concept_doi` |
| `files[]` | `raw_path`, `raw_sha256`, `nexus_path`, `nexus_sha256` of each converted file |

## File versions

Every file the `zenodo_harvest` Action reads or writes carries a `schema_version`: the version of the file's layout (its keys and their meaning), not of its values. The version is bumped when a key is renamed, removed or changes meaning. The constants in the code are the source of truth.

This version is separate from the package version. A file written by one release, such as `state.json`, is read again by later releases. So the file carries its own layout version, and a release that does not change the layout keeps it.

**Read again and upgraded when old.** These files outlive a plugin update, so older versions are upgraded in memory on load; the file itself is never rewritten.

| File | Version constant | Written or read by |
|---|---|---|
| `harvest_config.json` | `HARVEST_CONFIG_SCHEMA_VERSION` | `load_harvest_config` |
| `users/<user_id>/state.json` (working copy of the state project's `state.json`) | `STATE_SCHEMA_VERSION` | `StateStore`, `_pull_state`, `_push_state` |

**Checked strictly.** `checksum_index.json` (`CHECKSUM_INDEX_SCHEMA_VERSION`, read by `ChecksumIndex`) must have the current version; another version is rejected.

**Contract with Galaxy, checked strictly.** The plugin and the Galaxy tools must agree on these; another version is rejected, not upgraded. Galaxy gets the work list of one batch; the manifest, results and project zips of that batch are stored in its `batch-NNN/` folder.

| File | Version constant | Written or read by |
|---|---|---|
| `work_list.json` | `WORK_LIST_SCHEMA_VERSION` | `build_work_list` (whole run), `prepare_batch` (one per `batch-NNN/` folder) |
| `manifest.json`, `results.json` | `Literal[1]` in `Manifest`, `Results` | `fetch_manifest`, `merge_manifest` |

**Written into each NOMAD project.**

| File | Version constant | Written or read by |
|---|---|---|
| `<version folder>/zenodo_harvest.json` | `HARVEST_METADATA_SCHEMA_VERSION` | `add_harvest_metadata` |

**Records of one run.** Read only within the same run; the version tells people and scripts which layout an old run folder has.

| File | Version constant | Written or read by |
|---|---|---|
| `run_config.json` | `RUN_CONFIG_SCHEMA_VERSION` | `write_run_config` |
| `candidates.json` | `CANDIDATES_SCHEMA_VERSION` | `write_candidates` |
| `skipped_files.json` | `SKIPPED_FILES_SCHEMA_VERSION` | `write_work_list` |
| `batch-NNN/duplicates.json` | `DUPLICATES_SCHEMA_VERSION` | `fetch_manifest` |
| `report.json` | `REPORT_SCHEMA_VERSION` | `build_report` |

## Related pages

- [Reference > Zenodo harvest settings](zenodo_harvest.md)
- [Explanation > Zenodo harvest](../explanation/zenodo_harvest.md)
- [Explanation > Zenodo harvest Galaxy workflow](../explanation/zenodo_harvest_workflow.md)
