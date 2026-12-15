# Zenodo harvest

The `zenodo_harvest` Action turns openly licensed SPM datasets on [Zenodo](https://zenodo.org){:target="_blank" rel="noopener"} into searchable NeXus entries in NOMAD. This page explains how its parts work together. For the Galaxy steps, see [Explanation > Zenodo harvest Galaxy workflow](zenodo_harvest_workflow.md). For the terms NOMAD, Galaxy and Action, see [Explanation > NOMAD, Galaxy and Actions](basics.md).

## Architecture

![Closing the FAIR loop: Zenodo, the NOMAD Action, Galaxy and NOMAD](images/closing_the_fair_loop.jpg)

Four services take part. Each one has one job:

| Service | Job in the harvest |
|---|---|
| **Zenodo** | Holds the open datasets. The Action searches its records; Galaxy downloads the files. |
| **NOMAD Action** (built on [Temporal](https://temporal.io){:target="_blank" rel="noopener"}) | Decides what to harvest, starts and watches the Galaxy runs, creates the NOMAD projects and keeps the record of done files (the *state*). Temporal retries failed steps and can repeat the whole run, for example weekly. |
| **Galaxy** ([usegalaxy.eu](https://usegalaxy.eu){:target="_blank" rel="noopener"}) | Does the computing: download, ELN, optional LLM, NeXus conversion and the project zips. It writes nothing to NOMAD. |
| **NOMAD** | Stores the projects. Each entry links back to its Zenodo DOI, so it can be found and cited. |

The rule behind this split: **NOMAD decides, Galaxy computes, and only NOMAD writes the state.** Galaxy gets a list of files to handle and returns what happened to each file. The Action then decides what to store.

## One run, step by step

Each box below is one Temporal *activity* (a step that is retried by itself when it fails).

```mermaid
flowchart LR
  subgraph before["Before"]
    direction TB
    prepare["prepare_run<br/>lock, run_config.json"]
    search["search_zenodo<br/>candidates.json"]
    plan["build_work_list<br/>work_list.json, skipped_files.json"]
    prepare --> search --> plan
  end
  subgraph batch["For each batch of records"]
    direction LR
    subgraph galaxy["Galaxy"]
      direction TB
      pb["prepare_batch<br/>batch-NNN/work_list.json"]
      run["run_galaxy<br/>start the workflow"]
      poll["poll_galaxy<br/>until the run ends"]
      collect["collect_galaxy_outputs"]
      pb --> run --> poll --> collect
    end
    subgraph nomad["NOMAD"]
      direction TB
      fm["fetch_manifest<br/>manifest.json, results.json"]
      fp["fetch_projects<br/>project zips"]
      cp["create_projects<br/>zenodo_&lt;concept record ID&gt;"]
      ms["merge_state<br/>state.json, checksum index"]
      pub["publish_projects<br/>only with publish on"]
      fm --> fp --> cp --> ms --> pub
    end
    galaxy --> nomad
  end
  subgraph after["After"]
    direction TB
    report["write_report<br/>report.json, report.md"]
    finish["finish_run<br/>remove the lock"]
    report --> finish
  end
  before --> batch
  batch --> after
```

1. **Prepare.** The Action marks the run as the user's active run (`active_run.json`), so a second run of the same user stops at once. It writes the run's settings to `run_config.json`.
2. **Search.** It searches Zenodo with `zenodo_query`, or reads only the records in `zenodo_record_ids`. Records that are not open access, have a license outside `licenses`, or have no raw file or `.zip` archive are rejected with a reason.
3. **Plan.** It asks NOMAD which raw files of these records already have entries, updates the state, and writes the *work list*: the files Galaxy must download. Files that are done are left out (see [How the Action knows what is done](#how-the-action-knows-what-is-done)).
4. **Batches.** It sends the records to Galaxy in batches of `records_per_work_list` records, one batch after the other. For each batch it waits for the Galaxy run, downloads the outputs, creates the projects and saves the state.
5. **Report.** It writes `report.json` and `report.md`, and copies them into the state project.
6. **Finish.** It removes the lock, also after a failure or a **Stop**.

The files of each step are listed in [Reference > Zenodo harvest files](../reference/zenodo_harvest_files.md).

## How the Action knows what is done

### The state

Each user has their own state file, `state.json`. It is keyed by Zenodo's *concept record ID*, the ID that groups all versions of a record. It holds three maps:

| Map | Key | Used for |
|---|---|---|
| `files` | SHA-256 of a raw file | Never converting the same content twice. Each file has a status: `success`, `failed` or `retry`. |
| `loose_md5` | Zenodo MD5 of a loose raw file | Skipping a loose file **before** it is downloaded. |
| `archives` | Zenodo MD5 of a `.zip` archive | Skipping a whole archive before download, once every raw file in it has a final status (`resolved`). |

The keys and their meaning are in [Reference > Zenodo harvest files > `state.json`](../reference/zenodo_harvest_files.md#statejson).

### NOMAD is the source of truth for converted files

Before planning, each run searches NOMAD for entries of the found Zenodo records (the user's own entries and published ones). It then updates the state:

- A raw file with an entry in NOMAD is marked `success`. It is not downloaded or converted again.
- A raw file whose entry was deleted in NOMAD is forgotten. The next run converts it again.
- Failed files and resolved archives are known only from the state.

### The state project

The state file is kept in the user's private NOMAD project `zenodo_harvest_state`. Each run reads it before planning and saves it after each batch. So the state survives a new worker or a lost artifacts folder. Each real run (not a dry run) also copies its report there: `reports/<start time in UTC>/report.json` and `report.md`.

The state project is never published, and it does not count towards the harvest project limit (see [Batches and the project limit](#batches-and-the-project-limit)).

### What happens with each file

| Situation | What the Action does |
|---|---|
| New concept record | Downloads all listed files; converts every raw file |
| New version, archive MD5 known and `resolved` | Does not download the archive (`archive_resolved`) |
| New version, archive MD5 new | Downloads and extracts it; converts only raw files with an unknown SHA-256 |
| Loose raw file, MD5 known | Does not download it (`already_known`) |
| Archive larger than `max_archive_bytes` | Does not download it (`too_large`) |
| Other loose file (README, image, ...) larger than `max_archive_bytes` | Does not download it for `Complementaries` (`too_large`) |
| Archive with unsafe paths, or extracted size above `max_uncompressed_bytes` | Galaxy extracts nothing (`unsafe_path`, `uncompressed_limit`) |
| Raw file `failed`, and the converter version has changed | Sets it to `retry`; the archive is downloaded again once and the file converted again |
| Raw file without a Galaxy result (a job crashed) | Sets it to `retry`; after 3 runs in a row without a result it becomes `failed` |

## Duplicate files

A raw file is recognized by its SHA-256 checksum. The Action keeps a shared *checksum index* (`checksum_index.json`) of the raw files in all harvest projects. If a raw file is already in one of your projects, Galaxy does not convert it again, and the report lists it as `duplicate` with that project's upload ID. Other users' private projects do not count. Turn on `allow_duplicate_files` to convert such files anyway.

## Batches and the project limit

A batch is one Galaxy run with its own work list. The records of a run are split into batches of `records_per_work_list`:

- With 1 record per batch (the default), a failing dataset does not hold up the others.
- A failed batch does not stop the next ones. The run is marked failed at the end.
- Each batch saves its own outcome in the state. A later failure does not undo it.

NOMAD limits the number of unpublished projects per user with `services.upload_limit` (default 10). The Action keeps one place free for the state project, so it creates at most `upload_limit - 1` unpublished `zenodo_*` projects. With the default, that is 9. It counts the projects on the NOMAD server, not locally. Once the limit is reached, the remaining records are left out (`project_limit`) and handled by a later run. Publish or delete projects to free places.

## Projects in NOMAD

There is one project per Zenodo dataset, named `zenodo_<concept record ID>`. A new version of the dataset is added to the same project, in its own folder:

```text
zenodo_22402764/
  nomad.json                  links (DOIs) to all harvested versions; Zenodo IDs per entry
  10.5281_zenodo.22402765/    one folder per version, named after its DOI
    zenodo_harvest.json       the Zenodo record and the checksums of its files
    <raw file stem>/          raw file, NeXus file and eln_data.yaml
    Complementaries/          the dataset's other files (README, notes, images, ...)
```

A published project takes no new files. So when the projects were published, a later version of the same record gets a new project with the same name.

Each NeXus entry gets two searchable fields, written through `nomad.json`:

| Field | Value |
|---|---|
| `external_id` | `zenodo:<concept record ID>:sha256:<raw file SHA-256>` |
| `references` | Concept DOI, version DOI, and the raw file's Zenodo URL (`#md5=<MD5>` for a loose file) |

The Action uses these fields itself, to find the raw files that are already in NOMAD.

## The ELN user

Each ELN, and so each NeXus file, has one user: the NOMAD user who runs the harvest, with the name, email, affiliation and address from their NOMAD account and the role "harvested and converted the data". People named in the dataset's files are not written as users. The Zenodo creators are the ELN's authors (`citeID`). These values travel to Galaxy in the work list. An administrator can turn this off with `eln_user: false` in the harvest config.

## Secrets

The run may need up to three secrets. None of them is written to the run folder, the report, the logs or Galaxy parameters.

| Secret | From the form | Else from the worker's environment |
|---|---|---|
| Galaxy API key | `galaxy_api_key` | `GALAXY_API_KEY`, only sent to the config's `galaxy_url` |
| Zenodo token (optional, for larger search pages) | `zenodo_token` | `ZENODO_TOKEN`, only sent to the config's `zenodo_url` |
| NOMAD personal access token | — | `NOMAD_PAT`, only needed when `nomad_url` is set |

The form hides the secret fields. NOMAD encrypts the Action's inputs, except in development mode. See [NOMAD: Individual user secrets](https://docs.nomad-lab.eu/howto/plugins/types/actions.html#individual-user-secrets){:target="_blank" rel="noopener"}.

## Repeated runs

With `repeat_every_days` and `max_runs`, one Action runs several times. After a run, it waits until `repeat_every_days` after that run's start, then starts again as new. Temporal calls this *continue as new*: the Action keeps its ID but starts with an empty event history, so weekly runs never hit Temporal's history size limit.

- All runs of a series belong to one Action, which shows as `RUNNING` until the series ends.
- Each run has its own folder (`run-001`, `run-002`, ...) in the Action's artifacts.
- **Stop** ends the series, also while it waits for the next run.
- A failed run ends the series.

## Failures and reruns

The Action is built so that a failure loses as little work as possible:

- Temporal tries each step up to 3 times before the run fails.
- Each batch saves its state on its own, so finished batches stay done.
- Creating a project is safe to repeat. An unpublished project with the same name gets the files again; no second project is made.
- A failed run still writes its report, with the failed step and the error.

What exactly happens when you start a failed harvest again is described in [How-to guides > Rerun a failed Zenodo harvest](../how_to/rerun_zenodo_harvest.md).

## Related pages

- [Explanation > Zenodo harvest Galaxy workflow](zenodo_harvest_workflow.md)
- [Tutorials > Harvest SPM datasets from Zenodo](../tutorial/zenodo_harvest.md)
- [How-to guides > Run a Zenodo harvest](../how_to/run_zenodo_harvest.md)
- [Reference > Zenodo harvest settings](../reference/zenodo_harvest.md)
- [Reference > Zenodo harvest files](../reference/zenodo_harvest_files.md)
