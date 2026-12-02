# How to Use This Plugin

## Add This Plugin to Your NOMAD installation

Read the [NOMAD plugin documentation](https://nomad-lab.eu/prod/v1/staging/docs/plugins/plugins.html#add-a-plugin-to-your-nomad){:target="_blank" rel="noopener"} for all details on how to deploy the plugin on your NOMAD instance, and [Install This Plugin](install_this_plugin.md) for this plugin's own setup (importing the Galaxy workflow, configuring `galaxy_workflow_id`).

## Find peaks in a spectrum

The fastest way to try this is the bundled NOMAD example upload: on the *Uploads* page, click **Add example uploads** and choose **XPS Peak Finding via Galaxy** — it comes with a ready-to-use spectrum, and its own README walks through the same steps below. The example upload only appears if it's enabled in your deployment's `nomad.yaml`, see [Install This Plugin](install_this_plugin.md).

To do it with your own data instead:

1. Upload an XPS spectrum as an `NXxps` `.nxs` file, ideally one with several distinct peaks so there's something to find, and let it process into an entry — `examples/galaxy_demo/example_data/vms_regular_ref.nxs` in this repo is a good reference if you don't have one of your own. Copy its `entry_id` from the entry's overview page.
2. In the NOMAD GUI, open **Actions** from the main menu (or use the **Run Action** button on the same project) and start a new run of **find_peaks_action**.
3. Fill in the auto-generated form: `spectrum_entry_id` (from step 1), a Galaxy API key, and optionally `prominence`/`distance`/`height` to tune `scipy.signal.find_peaks` — left empty, the underlying tool returns every local maximum, which for a real spectrum is usually far more peaks than useful; `prominence=10000, distance=20` is a reasonable starting point for a survey scan in counts per second. Leave the API key empty to use the worker's own `GALAXY_API_KEY` environment variable instead, if your deployment has one configured (see [Explanation > Handling secrets](../explanation/explanation.md) for why this field, not a schema quantity, is where a per-user key belongs).
4. Run it, and watch its status in the Actions view move from `RUNNING` to `COMPLETED`.

Once `COMPLETED`, a new entry appears in the same upload: the original spectrum's data, plus an `NXfit` group holding one `NXpeak` per detected peak (`data/position` in the spectrum's own energy units, `data/intensity` in its own intensity units).

## Harvest SPM datasets from Zenodo

The **ZenodoHarvestAction** finds openly licensed SPM (scanning probe microscopy, e.g. STM, STS and AFM) datasets on Zenodo, converts their raw files to NeXus on Galaxy and stores each Zenodo dataset as a private NOMAD project, with one folder per record version. If the form field `publish` is set to True, it also publishes these projects. It remembers what it has processed, so the next run only handles new files.

The form fields are filled with the harvest config of your NOMAD installation (see [Worker settings](#worker-settings)), so a new or restarted run needs few inputs. The run uses the values in the form. If you delete the value of a field, the Action uses the config's value. A list in the form replaces the config's list. To extend a list, add the new items to the shown ones.

Start it from **Actions** in the main menu of the NOMAD user interface. No project needs to be selected.

### Form fields

| Field | Meaning |
|---|---|
| `dry_run` | Search, plan and convert, but create no NOMAD projects and keep the record of processed files unchanged. Off by default; turn it on for a first test. |
| `publish` | Publish the projects that the run creates or updates (see [Publish and assign a DOI](https://docs.nomad-lab.eu/howto/manage/gui/upload.html#publish-and-assign-a-doi){:target="_blank" rel="noopener"} in the NOMAD docs). Off by default, and ignored in a dry run. Publishing cannot be undone. A project NOMAD refuses to publish (for example, after failed processing) stays private and is listed in the report. It is not possible to add new files to a published project, so a later version of the same Zenodo record gets a new project with the same name. Your project `zenodo_harvest_state` is never published. |
| `galaxy_url` | Galaxy server. If this is empty, the Action uses the harvest config's `galaxy_url`. If it is not the config's server, `galaxy_api_key` is required: the worker's key is only sent to the config's Galaxy. |
| `galaxy_workflow_id` | ID of the harvest workflow in Galaxy. If this is empty, the Action uses the harvest config's `galaxy_workflow_id`. The Action sends the workflow inputs by their labels: `work list`, `use llm` and `llm model`. |
| `zenodo_url` | Zenodo server, e.g. `https://sandbox.zenodo.org`. If this is empty, the Action uses the harvest config's `zenodo_url`. If it is not the config's server, the worker's `ZENODO_TOKEN` is not sent. |
| `zenodo_request_delay` | Seconds between Zenodo requests. If this is empty or shorter than the harvest config's value, the Action uses the config's value. |
| `zenodo_query` | Zenodo search query ([search syntax](https://help.zenodo.org/guides/search/){:target="_blank" rel="noopener"}). If this is empty, the Action uses the harvest config's `zenodo_query`. |
| `zenodo_record_ids` | Only these Zenodo records, in place of the query. A concept record ID means its latest version. Unknown IDs are reported as `not_found`. |
| `raw_extensions` | Raw file extensions converted to NeXus, with or without the dot, in any case. Replaces the config's list. |
| `context_extensions` | Extensions of files that describe the experiment, sent along with each raw file. Replaces the config's list. |
| `ignore_patterns` | Glob patterns of files that are skipped, e.g. `__MACOSX/*`. Replaces the config's list. |
| `licenses` | Zenodo license IDs to accept, e.g. `cc-by-4.0`. Only the config's licenses are allowed. If this is empty, all of them are accepted. |
| `max_records` | Process at most this many Zenodo records with new work. The default is 1. If this is empty, there is no limit. |
| `records_per_work_list` | Zenodo records sent to Galaxy together in one work list. Each work list is one Galaxy run. The default is 1. If this is empty, all records go into one work list. Example: `max_records` 6 and `records_per_work_list` 2 → 6 records in 3 Galaxy runs of 2 records. |
| `repeat_every_days` | Start a new run this many days after the previous one started. The default is 7 (weekly). If this is empty, the Action runs once. It is also the longest wait for one Galaxy run; a single run waits one day. |
| `max_runs` | With `repeat_every_days`: stop after this many runs. The default is 1, so the Action runs once. If this is empty, the runs go on until the Action is stopped. |
| `allow_duplicate_files` | If this is True, also convert raw files that are already in another of your NOMAD projects (see [Duplicate files](#duplicate-files)). Off by default. Renamed from `allow_duplicate_projects`; inputs saved with the old name still work. |
| `use_llm` | An LLM ([LLM Hub](https://galaxyproject.org/news/2025-10-10-llm-hub/){:target="_blank" rel="noopener"} on Galaxy) fills the ELN fields the rules leave empty, e.g. sample and instrument. On by default. See [LLM-written ELN](#llm-written-eln). |
| `llm_model` | LLM Hub **multimodal** model. The default is `mistral-medium-3.5-e-infra.cz` (usegalaxy.eu). If this is empty, the Action uses the harvest config's `llm_model`. |
| `galaxy_api_key` | Your Galaxy API key. If this is empty, the Action uses the worker's `GALAXY_API_KEY`, if the administrators set one. |
| `zenodo_token` | Optional Zenodo token for larger search pages. If this is empty, the Action uses the worker's `ZENODO_TOKEN`, if set. |

The two keys are secrets: the form hides them, and they are never written to the run folder, the report, the logs or Galaxy. See [NOMAD: Individual user secrets](https://docs.nomad-lab.eu/howto/plugins/types/actions.html#individual-user-secrets){:target="_blank" rel="noopener"}.

### One run per user

Each user has their own record of processed files, so users do not block each other. A user can run one harvest at a time. If you start a second harvest while one is still running, the second one stops right away with an error. The error message names the running harvest, so you can find it under **Actions**.

### Duplicate files

A raw file is recognized by its SHA-256 checksum. If it is already in one of your NOMAD projects, it is not converted again, and the report lists it as `duplicate` with the project's upload ID. Other users' private projects do not count.

A raw file that already has an entry in NOMAD is not downloaded or converted again. This includes entries in other users' published projects (see [State project](#state-project)).

Each version folder holds a `zenodo_harvest.json` file with its Zenodo record and the checksums of its raw and NeXus files.

### Project layout

One project per Zenodo dataset, named `zenodo_<concept record ID>`. A new version of the dataset is added to the same project:

```
zenodo_22402764/
  nomad.json                  links (DOIs) to all harvested versions; Zenodo IDs per entry
  10.5281_zenodo.22402765/    one folder per version, named after its DOI
    zenodo_harvest.json
    <raw file stem>/          raw file, NeXus file and eln_data.yaml
    Complementaries/          the dataset's other files (README, notes, images, ...)
```

`Complementaries` holds every file of the dataset that is not a raw file and not matched by the harvest config's `ignore_patterns`, at its path in the dataset. Loose files larger than `max_archive_bytes` are not downloaded (reported as `too_large`).

### Zenodo IDs on each entry

Each NeXus entry gets two searchable fields, set in `nomad.json`:

| Field | Value |
|---|---|
| `external_id` | `zenodo:<concept record ID>:sha256:<raw file SHA-256>` |
| `references` | concept DOI, version DOI and the raw file's Zenodo URL (`#md5=<MD5>` for a loose file) |

Find an entry in the GUI by typing `external_id = <value>` in an app's search bar.

### State project

Your record of processed files (`state.json`) is kept in your private project `zenodo_harvest_state`. Each run reads it before planning and saves it after each batch, so the record survives a new worker or a lost artifacts folder.

Before planning, each run also searches NOMAD for entries of the found Zenodo datasets (your own and published ones) and updates `state.json`:

- A raw file with an entry in NOMAD is not downloaded or converted again.
- A raw file whose entry was deleted in NOMAD is converted again by the next run.
- Failed files and archives are known only from `state.json`. Without the state project, the next run tries them again.
- A raw file that Galaxy returns no result for (e.g., because its job crashed) is converted again by the next run. After 3 such runs in a row it counts as failed.

Each real run (not a dry run) also copies its report there: `reports/<start time in UTC>/report.json` and `report.md`. Open them in the project's file browser.

### Batches

A run sends its records to Galaxy in batches of `records_per_work_list` records, one after the other. Each batch is one Galaxy run with its own work list and folder in the run folder (`batch-001`, `batch-002`, ...).

- With 1 record per batch, a failing dataset does not hold up the others.
- A failed batch does not stop the next ones; the run is marked failed at the end (see [Failed runs](#failed-runs)).
- NOMAD limits the number of unpublished projects per user through `services.upload_limit` (typically set in `nomad.yaml`). The default limit is 10 (also used on the central NOMAD installation), but this can be configured differently for individual NOMAD Oasis installations. The Action adapts to the configured limit, keeping at most `upload_limit - 1` unpublished harvest projects per user. With the default configuration, this means 9 harvest projects. Once the limit is reached, remaining batches are skipped and handled in a later run.

### Repeated runs

- All runs of a series belong to one Action, which shows as `RUNNING` until the series ends.
- Each run has its own folder (`run-001`, `run-002`, ...) in the Action's artifacts.
- **Stop** ends the series, also while it waits for the next run.

### Failed runs

A failed run fails the Action and **ends the series**. A run fails when a step fails, or when a batch failed after all batches ran. Its report is still written and emailed, with the failed step and the error; the email subject ends in "run failed". Fix the cause and start the Action again. Already processed files are not handled twice.

### LLM-written ELN

With `use_llm` on, the workflow asks the Galaxy LLM Hub to fill the empty ELN fields from the dataset's files (readme, paper text, raw file header). A value is kept only if the LLM quotes it from those files; the record's metadata (DOI, creators) always comes from Zenodo. Each converted file's folder in Galaxy has an ELN LLM report with every kept or dropped value and its reason.

- **Model:** a value of LLM Hub's model list with type "Multimodal models" (on usegalaxy.eu, e.g. `mistral-medium-3.5-e-infra.cz`, `gemma-4-31b-llmlb-freiburg`). The Action sends it as it is; if your Galaxy server does not have it, LLM Hub uses one of its multimodal models.
- **Galaxy without LLM Hub models** (e.g. a local test Galaxy): turn `use_llm` off, else each file's LLM step fails and its conversion waits.
- The report's batch table shows the model sent, or `off (form)`.
- Import the workflow again after updating the plugin: older copies have no LLM inputs.

### ELN user

Each ELN, and so each NeXus file, has one user: you, the NOMAD user who runs the harvest, with your name, email and affiliation from your NOMAD account and the role "harvested and converted the data". People named in the dataset's files are not written as users; the Zenodo creators are the ELN's authors (`citeID`).

These values are sent to Galaxy in the work list and stay in the run's Galaxy history. An administrator can turn this off with `eln_user: false` in the harvest config.

### Report

Each run writes `report.json` and `report.md` into its run folder (and a copy into the [state project](#state-project)): the Zenodo search, the work list, each batch, Galaxy, the NOMAD projects (with their upload IDs) and every skipped or failed file with its reason, duplicates included. It is emailed to the address of your NOMAD account.

### Worker settings

The harvest config ships with the Action in [`actions/zenodo_harvest/config/harvest_config.json`](https://github.com/FAIRmat-NFDI/nomad-eosc-galaxy-actions/blob/develop/src/nomad_eosc_galaxy_actions/actions/zenodo_harvest/config/harvest_config.json){:target="_blank" rel="noopener"}. An installation can change some settings with its own file, named in the entry point's `harvest_config_path` in `nomad.yaml`:

```yaml
plugins:
  entry_points:
    options:
      nomad_eosc_galaxy_actions.actions.zenodo_harvest:zenodo_harvest_action:
        harvest_config_path: /app/config/harvest_config.json
```

On Kubernetes, put the same keys under `nomad.config` in the Helm values file (see [Deploy an Oasis with Kubernetes](https://docs.nomad-lab.eu/howto/oasis/deploy.html#kubernetes){:target="_blank" rel="noopener"}). The file must be readable by the NOMAD app and the worker.

Only the keys in that file replace the shipped values; `schema_version` is optional there. Example: this file changes only the accepted licenses.

```json
{"licenses": ["cc-zero"]}
```

The form shows the combined settings. NOMAD reads them at start-up, so restart NOMAD after you change the file. A bad file (unknown key or invalid value) stops the Action from loading, and the error names the file.

`schema_version`, `max_archive_bytes`, `max_uncompressed_bytes`, `nomad_url`, `state_dir` and `eln_user` are only set here; the other settings are defaults for the form. `state_dir` sets where the records of processed files are kept. If it is empty, they are kept in NOMAD's action artifacts folder. `llm_model` is the LLM Hub model used when the form's model is empty. `eln_user` (on by default) writes the user who runs the harvest into the ELNs, see [ELN user](#eln-user). Both came with version 4 of the file; older files get them on load.

The report email uses NOMAD's own mail server: the [`mail` section of `nomad.yaml`](https://docs.nomad-lab.eu/reference/config.html#mail){:target="_blank" rel="noopener"}. Without `mail.enabled`, no email is sent.

Secrets that are not entered in the form are read from the worker's environment:

| Variable | Needed for |
|---|---|
| `GALAXY_API_KEY` | running the Galaxy workflow, when the form has no `galaxy_api_key` |
| `ZENODO_TOKEN` | optional: larger Zenodo result pages, when the form has no `zenodo_token` |
| `NOMAD_PAT` | creating projects through the REST API (only when `nomad_url` is set in the harvest config) |

## Troubleshooting

- **Nothing happens after running the action**: check that a CPU action worker is running (in nomad-distro-dev, `uv run poe cpuworker`) and Temporal is up (`docker compose up -d`).
- **The run reaches `FAILED`**: check the action's logs. If the failure is inside the Galaxy call specifically, `scripts/test_galaxy_roundtrip.py` reproduces just that part standalone, without needing NOMAD or Temporal — useful for telling Galaxy-side issues (including occasional Galaxy compute-cluster flakes) apart from NOMAD-side ones.
- **The result entry didn't appear**: `create_result_entry` requires the original upload to still be unpublished.
