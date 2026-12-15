# Harvest SPM datasets from Zenodo

In this tutorial you harvest one Zenodo dataset into NOMAD: first as a test that changes nothing, then for real. On the way you look at the Galaxy run that does the work, and at what the Action stores in NOMAD.

## Who is this tutorial for?

- NOMAD users and administrators who want to try the `zenodo_harvest` Action.
- People on the Galaxy team who want to see how the Action uses the Galaxy workflow.

## What should you know before this tutorial?

- How to open an entry and a project in the NOMAD GUI.
- How to open a history in Galaxy.
- The idea of the harvest: [Explanation > Zenodo harvest](../explanation/zenodo_harvest.md) gives the picture in a few minutes.

## What you will know at the end of this tutorial

- How to start a harvest, test it with a dry run, and run it for real.
- How to find and read the Galaxy history and workflow invocation of a run.
- Where the projects, the report and the state of a harvest are in NOMAD.

## Prerequisites

- A NOMAD installation with this plugin and the `zenodo_harvest` entry point (see [How-to guides > Install this plugin](../how_to/install_this_plugin.md)). For local development, run from the `nomad-distro-dev` repo root:

    ```bash
    docker compose up -d
    uv run poe cpuworker
    ```

    The first command starts Temporal; the second starts the worker that runs Actions.

- An account on [usegalaxy.eu](https://usegalaxy.eu){:target="_blank" rel="noopener"}, and its API key (Galaxy: **User** > **Preferences** > **Manage API Key**).
- The harvest workflow imported in that account, and its ID (see [How-to guides > Install this plugin > Import the `zenodo_harvest` workflow](../how_to/install_this_plugin.md#import-the-zenodo_harvest-workflow)).
- A Zenodo record to harvest. This tutorial uses record [`11043571`](https://doi.org/10.5281/zenodo.11043571){:target="_blank" rel="noopener"} (DOI `10.5281/zenodo.11043571`). To use another one, pick a small, openly licensed SPM dataset (license `cc-by-4.0` or `cc-zero`) and copy the number at the end of its URL, `https://zenodo.org/records/<zenodo-record-id>`.

## Step 1: start a dry run

A *dry run* does all the work on Galaxy but creates no NOMAD project and changes nothing in your state. It is the safe first test.

1. In the NOMAD main menu, open **Actions**.
2. Start a new run of **ZenodoHarvestAction**. No project needs to be selected.
3. Fill in the form. Most fields already have your installation's defaults. Change only these:

    | Field | Value |
    |---|---|
    | `dry_run` | on |
    | `zenodo_record_ids` | `11043571` |
    | `max_records` | `1` |
    | `galaxy_workflow_id` | your workflow's ID, if the field is empty |
    | `galaxy_api_key` | your Galaxy API key |

4. Start the run. Its status shows `RUNNING`.

Galaxy may need from several minutes to several hours, depending on the size of the dataset. The Action checks the Galaxy run every 30 seconds at first, then less often.

## Step 2: check the Galaxy run

While the run is going, look at what Galaxy does.

### Find the history

1. Open [usegalaxy.eu](https://usegalaxy.eu){:target="_blank" rel="noopener"} and log in.
2. Open the list of your histories. The Action made a new one, named `zenodo-harvest-<run ID>-batch-001`. The run ID is the ID of your Action.
3. Switch to that history.

The first item is `work_list.json`: the list of files the Action asked Galaxy to download. Click the eye icon to read it. You can see your record, its files with their MD5, and `known_sha256` (empty on a first run).

### Follow the workflow invocation

1. In Galaxy, open the list of workflow invocations (in the user menu, or the **Workflow Invocations** item of the activity bar).
2. Open the newest invocation of **Zenodo harvest for SPM data**.
3. Its **Steps** show the state of each step: grey (waiting), yellow (running), green (done), red (failed).

The main steps run in this order: `download`, `header`, `detect`, `eln`, `llm`, `merge`, `convert`, `report`. `eln_files` runs once, next to `header`. What each one does is explained in [Explanation > Zenodo harvest Galaxy workflow](../explanation/zenodo_harvest_workflow.md).

### Read the outputs

When the invocation is done, open its **Outputs**. These are worth a look:

| Output | What to check |
|---|---|
| `manifest` | Every file of the record, with its role (`raw`, `context`, `ignored`) and what happened to it |
| `eln reports` | For each raw file: where the technique came from (detection answer, header or extension) and which fields were not found |
| `detection answers`, `llm answers` | What the LLM proposed, with quotes from the dataset's files |
| `eln llm reports` | Which LLM values were kept, and which were dropped and why |
| `eln files` | The final ELN (`eln_data.yaml`) the converter read |
| `conversion statuses` | `success` or `failed` per raw file, with the error |
| `summary` | An HTML overview of the batch |

A red job is not always a problem: the workflow puts a fixed file in place of a failed job, so the run goes on (see [Explanation > Zenodo harvest Galaxy workflow > When a job fails](../explanation/zenodo_harvest_workflow.md#when-a-job-fails)).

## Step 3: read the dry-run result

Back in NOMAD, wait until the Action shows `COMPLETED`. Then:

- Open the Action. Its result lists the Galaxy history and the number of files, and shows the NOMAD step as skipped with the reason `dry_run`. Its logs name the Galaxy invocation.
- If NOMAD's mail is set up, you get the report by email, titled `Zenodo harvest report <date>`.

Your **Projects** list has no new `zenodo_*` project yet. That is the point of a dry run.

## Step 4: run it for real

1. Start a new run of **ZenodoHarvestAction** with the same values, but with `dry_run` **off**. Leave `publish` off: your projects stay private.
2. Wait for `COMPLETED`. Galaxy does the same work again in a new history.

## Step 5: look at the result in NOMAD

### The dataset's project

Open **Projects**. There is a new project named `zenodo_<concept record ID>`. The concept record ID groups all versions of the Zenodo record, so a later version goes into the same project.

Open its files:

```text
zenodo_<concept record ID>/
  nomad.json
  10.5281_zenodo.11043571/    the version folder, named after its DOI
    zenodo_harvest.json
    <raw file stem>/          raw file, NeXus file and eln_data.yaml
    Complementaries/          the dataset's other files
```

Open a NeXus entry. Its references link to the Zenodo DOIs. Its `external_id` has the form `zenodo:<concept record ID>:sha256:<raw file SHA-256>`; type `external_id = <value>` in an app's search bar to find it again.

### Your state project

There is also a project named `zenodo_harvest_state`. It belongs to you and is never published. It holds:

- `state.json`: which raw files your harvests have handled, and their status;
- `reports/<start time in UTC>/report.md` and `report.json`: the report of the run.

Open `report.md`. It lists the Zenodo search, the batch with its Galaxy history ID, the new project with its upload ID, and every skipped or failed file with its reason.

## Step 6: see that a second run does nothing

Start the same run once more, with `dry_run` off. If all files got a final status in Step 4, the Action finds that the record's files are already in NOMAD, so it has nothing to send to Galaxy. The report says that the Galaxy step was skipped (`no_work`), and no new Galaxy history is made.

This is what makes a weekly harvest cheap: each run only handles what is new.

## Next steps

- Harvest more records, or every week: [How-to guides > Run a Zenodo harvest](../how_to/run_zenodo_harvest.md).
- Set your installation's defaults: [How-to guides > Configure the Zenodo harvest](../how_to/configure_zenodo_harvest.md).
- When a run fails: [How-to guides > Rerun a failed Zenodo harvest](../how_to/rerun_zenodo_harvest.md).

## Related pages

- [Explanation > Zenodo harvest](../explanation/zenodo_harvest.md)
- [Explanation > Zenodo harvest Galaxy workflow](../explanation/zenodo_harvest_workflow.md)
- [Reference > Zenodo harvest settings](../reference/zenodo_harvest.md)
- [Tutorials > Find peaks in an XPS spectrum](find_peaks.md)
