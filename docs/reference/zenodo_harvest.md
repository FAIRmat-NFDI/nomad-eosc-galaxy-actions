# Zenodo harvest settings

All settings of the `zenodo_harvest` Action: the form fields, the harvest config, the environment variables, the Galaxy workflow labels and the fixed limits in the code. The files the Action reads and writes are in [Reference > Zenodo harvest files](zenodo_harvest_files.md).

## Form fields

NOMAD builds the Action's form from the input model `ZenodoHarvestWorkflowInput` (`actions/zenodo_harvest/models.py`). The fields are filled with the harvest config of your NOMAD installation (see [Harvest config](#harvest-config)).

- The run uses the values in the form.
- If you delete the value of a field, the Action uses the config's value.
- A list in the form replaces the config's list. To extend a list, add the new items to the shown ones.
- Extensions are cleaned up: `SXM` and `.sxm ` both become `.sxm`.

| Field | Default | Meaning |
|---|---|---|
| `dry_run` | off | Search, plan and convert, but create no NOMAD projects and keep the record of processed files unchanged. Turn it on for a first test. |
| `publish` | off | Publish the projects that the run creates or updates (see [Publish and assign a DOI](https://docs.nomad-lab.eu/howto/manage/gui/upload.html#publish-and-assign-a-doi){:target="_blank" rel="noopener"} in the NOMAD docs). Ignored in a dry run. Publishing cannot be undone. A project NOMAD refuses to publish (for example, after failed processing) stays private and is listed in the report. A published project takes no new files, so a later version of the same Zenodo record gets a new project with the same name. The state project `zenodo_harvest_state` is never published. |
| `galaxy_url` | config | Galaxy server. If it is not the config's server, `galaxy_api_key` is required: the worker's key is only sent to the config's Galaxy. |
| `galaxy_workflow_id` | config | ID of the harvest workflow in your Galaxy account. Example: `a82009b719022643`. If it is empty here and in the config, Galaxy is skipped (`galaxy_not_configured` in the report) and the run still ends `COMPLETED`. |
| `zenodo_url` | config | Zenodo server, for example `https://sandbox.zenodo.org`. If it is not the config's server, the worker's `ZENODO_TOKEN` is not sent. |
| `zenodo_request_delay` | config | Seconds between Zenodo requests. If it is empty or shorter than the config's value, the config's value is used. |
| `zenodo_query` | config | Zenodo search query ([search syntax](https://help.zenodo.org/guides/search/){:target="_blank" rel="noopener"}). The form shows examples. |
| `zenodo_record_ids` | empty | Only these Zenodo records, in place of the query. A concept record ID means its latest version. Unknown IDs are reported as `not_found`. Example: `15147607`. |
| `raw_extensions` | config | Raw file extensions converted to NeXus, with or without the dot, in any case. |
| `context_extensions` | config | Extensions of files that describe the experiment, sent along with each raw file. |
| `ignore_patterns` | config | Glob patterns (file name patterns where `*` stands for any text) of files that are skipped, for example `__MACOSX/*`. |
| `licenses` | config | Zenodo license IDs to accept, for example `cc-by-4.0`. Only the config's licenses are allowed. If this is empty, all of them are accepted. |
| `max_records` | 1 | Process at most this many Zenodo records with new work. Records with nothing new do not count. If this is empty, there is no limit. |
| `records_per_work_list` | 1 | Zenodo records sent to Galaxy together in one work list (one batch). Each batch is one Galaxy run. If this is empty, all records go into one batch. Example: `max_records` 6 and `records_per_work_list` 2 → 3 Galaxy runs of 2 records. |
| `repeat_every_days` | 7 | Start a new run this many days after the previous one started. If this is empty, the Action runs once. It is also the longest wait for one Galaxy run; a single run waits 3 days. |
| `max_runs` | 1 | With `repeat_every_days`: the number of runs, the first one included. With 1, the Action runs once. If this is empty, the runs go on until the Action is stopped. Example: 4 → this run and 3 repeats. |
| `allow_duplicate_files` | off | Also convert raw files that are already in another of your NOMAD projects (see [Explanation > Zenodo harvest > Duplicate files](../explanation/zenodo_harvest.md#duplicate-files)). |
| `use_llm` | on | An LLM ([LLM Hub](https://galaxyproject.org/news/2025-10-10-llm-hub/){:target="_blank" rel="noopener"} on Galaxy) detects the technique and fills the ELN fields the rules leave empty, for example sample and instrument. Only values quoted from the dataset are kept. |
| `llm_model` | config | LLM Hub **multimodal** model, for example `mistral-medium-3.5-e-infra.cz` or `gemma-4-31b-llmlb-freiburg` on usegalaxy.eu. If your Galaxy server does not have it, LLM Hub uses one of its multimodal models. |
| `galaxy_api_key` | empty | Your Galaxy API key (Galaxy: **User** > **Preferences** > **Manage API Key**). If this is empty, the worker's `GALAXY_API_KEY` is used. |
| `zenodo_token` | empty | Optional Zenodo token for larger search pages (100 instead of 25 records). If this is empty, the worker's `ZENODO_TOKEN` is used, if set. |

The two keys are secrets: the form hides them, and they are never written to the run folder, the report, the logs or Galaxy.

## Harvest config

The harvest config holds the defaults of the form and the settings only an administrator may change. It ships with the Action in [`actions/zenodo_harvest/config/harvest_config.json`](https://github.com/FAIRmat-NFDI/nomad-eosc-galaxy-actions/blob/develop/src/nomad_eosc_galaxy_actions/actions/zenodo_harvest/config/harvest_config.json){:target="_blank" rel="noopener"}. How to change it: [How-to guides > Configure the Zenodo harvest](../how_to/configure_zenodo_harvest.md).

| Key | Shipped value | In the form | Meaning |
|---|---|---|---|
| `schema_version` | `4` | no | Version of the file's layout. Older files are upgraded on load. |
| `zenodo_url` | `https://zenodo.org` | yes | Base URL of the Zenodo server. |
| `zenodo_query` | STM and Nanonis datasets | yes | Search query ([Elasticsearch query string syntax](https://www.elastic.co/guide/en/elasticsearch/reference/current/query-dsl-query-string-query.html#query-string-syntax){:target="_blank" rel="noopener"}). |
| `zenodo_request_delay` | `2.0` | yes, only longer | Seconds between Zenodo requests. Zenodo allows 30 requests per minute ([Zenodo rate limits](https://developers.zenodo.org/#rate-limiting){:target="_blank" rel="noopener"}). |
| `raw_extensions` | `.sxm`, `.dat`, `.sm4`, `.spm`, `.spm.txt`, `.flt` | yes | Files converted to NeXus (role `raw`): the formats of `pynxtools-spm`. |
| `context_extensions` | `.txt`, `.md`, `.pdf`, `.rtf`, `.csv`, `.json`, `.yaml`, `.yml`, `.docx` | yes | Files that describe the experiment (role `context`). |
| `ignore_patterns` | `__MACOSX/*`, `*.DS_Store`, `*.mp4` | yes | Files that are neither raw nor context. |
| `licenses` | `cc-zero`, `cc-by-4.0` | yes, only fewer | Zenodo license IDs that allow re-publication in NOMAD. Other records are rejected. |
| `max_archive_bytes` | `2000000000` (2 GB) | no | Larger archives, and larger loose files that are not raw files, are not downloaded (`too_large`). |
| `max_uncompressed_bytes` | `10000000000` (10 GB) | no | Largest extracted size of one archive. A larger archive is not extracted (`uncompressed_limit`), against "zip bombs". |
| `galaxy_url` | `https://usegalaxy.eu` | yes | Galaxy server. The worker's `GALAXY_API_KEY` is only sent here. |
| `galaxy_workflow_id` | empty | yes | ID of the harvest workflow in the Galaxy account. Empty means the form must give it. |
| `eln_user` | `true` | no | Write the user who runs the harvest (name, email, affiliation) into the ELNs. It is sent to Galaxy in the work list. |
| `llm_model` | `mistral-medium-3.5-e-infra.cz` | yes | LLM Hub model used when the form's model is empty. |
| `nomad_url` | empty | no | NOMAD API URL (ending in `/api/v1`) where projects are created, with the worker's `NOMAD_PAT`. Empty means the NOMAD that runs the Action. |
| `state_dir` | empty | no | Folder of the per-user states and the checksum index, for example a mounted volume. Empty means NOMAD's action artifacts folder (`<fs.actions>/artifacts/zenodo_harvest`). |

## Entry point option

Set in `nomad.yaml` under the entry point `nomad_eosc_galaxy_actions.actions.zenodo_harvest:zenodo_harvest_action`:

| Option | Default | Meaning |
|---|---|---|
| `harvest_config_path` | empty | Path of your installation's harvest config file. Its keys replace the shipped ones. |
| `task_queue` | `cpu-task-queue` | Temporal task queue of the Action (the CPU worker). |

## NOMAD settings used

| Setting in `nomad.yaml` | Used for |
|---|---|
| `services.upload_limit` (default 10) | The harvest keeps at most `upload_limit - 1` unpublished `zenodo_*` projects per user. |
| `mail` section ([NOMAD config: mail](https://docs.nomad-lab.eu/reference/config.html#mail){:target="_blank" rel="noopener"}) | Sending the report email. Without `mail.enabled`, no email is sent; with it, `mail.host` and `mail.from_address` are needed too. |
| `temporal.payload_codec_key` | Encrypting the form's secrets in development mode. At least 32 characters. |

## Environment variables

Read from the NOMAD **worker** process, when the form does not give the value:

| Variable | Needed for |
|---|---|
| `GALAXY_API_KEY` | Running the Galaxy workflow, when the form has no `galaxy_api_key`. Only sent to the config's `galaxy_url`. |
| `ZENODO_TOKEN` | Optional: larger Zenodo search pages, when the form has no `zenodo_token`. Only sent to the config's `zenodo_url`. |
| `NOMAD_PAT` | Creating projects through the REST API. Only needed when `nomad_url` is set; without it the run fails, so projects never end up in another NOMAD. |

## Galaxy workflow inputs and outputs

The Action sends and reads these by label. Keep the labels when you edit the workflow.

| Label | Type | Content |
|---|---|---|
| `work list` | input | `work_list.json` of the batch |
| `use llm` | input | `true` or `false` (default `true`) |
| `llm model` | input | LLM Hub multimodal model |
| `prefetched files` | optional input | Files already in Galaxy; element identifier = Zenodo file name. Not sent by the Action. |
| `eln rules`, `eln instructions` | optional inputs | Replace `pynxtools-spm`'s `eln_rules.yaml` and `eln_instructions.md`. Not sent by the Action. |
| `manifest` | output, read by the Action | Every archive and file, with its role and what happened to it |
| `results` | output, read by the Action | Conversion status per raw file |
| `projects` | output, read by the Action | One NOMAD project zip per Zenodo record version |
| `logs`, `summary` | output | A log per record version, and an HTML summary |
| `eln files`, `eln reports`, `eln llm reports` | output | The ELNs the converter read; where each value came from; the LLM values kept or dropped |
| `nexus files`, `conversion statuses`, `converter logs` | output | The converter's outputs per raw file |
| `eln rules used`, `eln instructions used`, `headers` | output | The ELN files of the run, and each raw file's header |
| `detection answers`, `llm answers` | output | The LLM's answers per raw file |

The Galaxy history of a batch is named `zenodo-harvest-<run ID>-batch-NNN`.

## Fixed limits

These are constants in the code, not settings:

| Limit | Value | Where |
|---|---|---|
| Tries per step | 3 | `RetryPolicy(maximum_attempts=3)` in `workflows.py` |
| Wait for one Galaxy run | 3 days; with repeats, `repeat_every_days` | `SINGLE_RUN_GALAXY_WAIT` in `models.py` |
| Wait between Galaxy polls | 30 s, doubling up to 10 min | `GALAXY_FIRST_POLL_INTERVAL`, `GALAXY_MAX_POLL_INTERVAL` |
| Polls on paused jobs before the run is cancelled | 10 | `GALAXY_STUCK_POLLS` |
| Runs in a row without a result before a file is `failed` | 3 | `MAX_NO_RESULT_ATTEMPTS` in `manifest.py` |
| A user's run lock expires after | the Galaxy wait plus 1 day | `RUN_MARK_MARGIN` in `activities.py` |
| Zenodo search page size | 25 records; 100 with a token | `PAGE_SIZE_ANONYMOUS`, `PAGE_SIZE_AUTHENTICATED` |

## Related pages

- [How-to guides > Configure the Zenodo harvest](../how_to/configure_zenodo_harvest.md)
- [How-to guides > Run a Zenodo harvest](../how_to/run_zenodo_harvest.md)
- [Reference > Zenodo harvest files](zenodo_harvest_files.md)
- [Explanation > Zenodo harvest](../explanation/zenodo_harvest.md)
