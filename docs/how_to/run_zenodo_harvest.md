# Run a Zenodo harvest

This guide shows common ways to run the **ZenodoHarvestAction**: a safe test, chosen records, a materials science search, a weekly series, publishing, and finding the results. For a first walk-through, see [Tutorials > Harvest SPM datasets from Zenodo](../tutorial/zenodo_harvest.md). Every form field is listed in [Reference > Zenodo harvest settings > Form fields](../reference/zenodo_harvest.md#form-fields).

## Prerequisites

- A NOMAD installation with this plugin and the `zenodo_harvest` entry point (see [How-to guides > Install this plugin](install_this_plugin.md)).
- The harvest workflow imported in your Galaxy account, and its ID in the harvest config or the form.
- A Galaxy API key: yours in the form, or the worker's `GALAXY_API_KEY`.

## Start a run

1. In the NOMAD main menu, open **Actions** and start a new run of **ZenodoHarvestAction**. No project needs to be selected: the Action creates its own projects.
2. Check the form. It is filled with your installation's harvest config, so you often only change a few fields.
3. Start it. The Action shows `RUNNING`, and `COMPLETED` or `FAILED` at the end.

You can run one harvest at a time. A second harvest stops at once with an error that names the running one.

## Test without changing anything

Turn on `dry_run`. The run searches Zenodo, plans, and runs Galaxy, but it creates no NOMAD project and does not change your state. Check the Galaxy history and the report, then run again with `dry_run` off.

## Harvest chosen records

Put the Zenodo record IDs in `zenodo_record_ids`, for example `15147607`. The query is then not used. A concept record ID means its latest version.

To keep the run small, leave `max_records` at 1. Records with nothing new do not count towards this limit.

## Search for materials science records

Zenodo has no reliable field for the research domain. This example query finds records by the type of the files they hold, and leaves out other domains with `AND NOT`. Put it in `zenodo_query` and leave `zenodo_record_ids` empty.

```text
(filetype:(sxm OR sm4 OR spm) OR (filetype:flt AND (AFM OR "atomic force"))) AND NOT (protein* OR DNA OR cell OR cells OR cellular OR bacteri* OR biology OR biological OR biomed* OR biofouling OR virus OR SARS OR peptide* OR liposome* OR medic* OR clinic* OR language* OR NLP OR earthquake OR ocean OR climate)
```

- `filetype:` finds records with Nanonis `.sxm`, Omicron `.sm4` and Bruker `.spm` files. Bruker `.flt` files count only for AFM records, because other fields use the same extension.
- The `AND NOT` words leave out biology, medicine, language models and earth science. On 2026-12-13, the query found 39 new records, all with SPM files.
- Zenodo answers with HTTP 500 when a query has too many terms. Keep the `AND NOT` list short.

## Harvest more records per run

| Goal | Fields |
|---|---|
| 6 records, each in its own Galaxy run | `max_records` 6, `records_per_work_list` 1 |
| 6 records in 3 Galaxy runs | `max_records` 6, `records_per_work_list` 2 |
| Everything new, in one Galaxy run | `max_records` empty, `records_per_work_list` empty |

One record per Galaxy run is the safest: a failing dataset does not hold up the others. Large records can take many hours on Galaxy.

## Harvest every week

Set `repeat_every_days` to 7 and `max_runs` to the number of runs, for example 4 for this run and 3 repeats. Leave `max_runs` empty to go on until you stop it.

- The Action stays `RUNNING` while it waits for the next run.
- Each run has its own folder (`run-001`, `run-002`, ...) and its own report.
- **Stop** ends the series, also while it waits.
- A failed run ends the series. See [How-to guides > Rerun a failed Zenodo harvest](rerun_zenodo_harvest.md).

## Publish the projects

Turn on `publish`. After a batch's projects are created, the Action publishes them. Publishing cannot be undone, so check a run without it first. A project that NOMAD refuses to publish, for example after failed processing, stays private and is listed in the report.

To publish projects of earlier runs, use the NOMAD GUI: the Action only publishes the projects of the current run.

## Turn off the LLM

Turn off `use_llm`. The ELN then has only the values the rules find; the technique comes from the raw file header or the extension. Do this on a Galaxy server without LLM Hub models, for example a local test Galaxy. Otherwise each file's LLM step fails and the file gets the rule ELN anyway (`llm_failed`).

## Change the LLM model

Two models of LLM Hub on usegalaxy.eu are tested with this workflow:

| Model (`llm_model`) | Model type in the workflow |
|---|---|
| `mistral-medium-3.5-e-infra.cz` | **Multimodal models** |
| `gpt-oss-120b-e-infra.cz` | **Text models** |

LLM Hub lists each model under one model type only. The two `llm_hub` steps of the workflow, `detect` and `llm`, must use the type of the model that the Action sends. Otherwise Galaxy refuses the model with "invalid option" and the LLM steps fail. The workflow that ships with this plugin uses **Multimodal models**.

To change the model:

1. In Galaxy, open the workflow of `galaxy_workflow_id` in the workflow editor.
2. Click the step `detect`. Under **Choose the model**, select the model type from the table.
3. Do the same for the step `llm`.
4. Optional: click the input `llm model` and set its default to the new model.
5. Save the workflow. Its ID stays the same, so the Action config needs no change.
6. Set `llm_model` in the form, or in the harvest config, to the new model.

## Use another Galaxy or Zenodo server

- **Galaxy:** set `galaxy_url` and `galaxy_workflow_id`, and give your own `galaxy_api_key`. The worker's key is only sent to the config's Galaxy.
- **Zenodo sandbox:** set `zenodo_url` to `https://sandbox.zenodo.org`. The worker's `ZENODO_TOKEN` is not sent there; give `zenodo_token` if you need one.

## Convert a file that another dataset already has

Some Zenodo datasets share raw files. By default, a raw file that is already in one of your projects is not converted again (`duplicate` in the report, with that project's upload ID). Turn on `allow_duplicate_files` to convert it anyway, so each dataset's project has its own copy. Files of the same dataset that are done are still left out.

## Find the results

### Projects

Open **Projects** in NOMAD. Each Zenodo dataset is a project named `zenodo_<concept record ID>`, with one folder per record version.

### Entries of one raw file

Each NeXus entry has an `external_id`. In the search bar of an app, type:

```text
external_id = zenodo:<concept record ID>:sha256:<raw file SHA-256>
```

### The report

- **State project:** your project `zenodo_harvest_state` has `reports/<start time in UTC>/report.md` and `report.json` for each real run. Open them in the project's file browser.
- **Action artifacts:** `report.json` and `report.md` in the run folder.

The report lists the Zenodo search, each batch with its Galaxy history, the NOMAD projects with their upload IDs, and every skipped or failed file with its reason.

### The Galaxy run

Each batch is one Galaxy history, named `zenodo-harvest-<run ID>-batch-NNN`. The report's batch table shows its history ID. See [Tutorials > Harvest SPM datasets from Zenodo > Step 2: check the Galaxy run](../tutorial/zenodo_harvest.md#step-2-check-the-galaxy-run).

## Related pages

- [Tutorials > Harvest SPM datasets from Zenodo](../tutorial/zenodo_harvest.md)
- [How-to guides > Rerun a failed Zenodo harvest](rerun_zenodo_harvest.md)
- [Reference > Zenodo harvest settings](../reference/zenodo_harvest.md)
- [Explanation > Zenodo harvest](../explanation/zenodo_harvest.md)
