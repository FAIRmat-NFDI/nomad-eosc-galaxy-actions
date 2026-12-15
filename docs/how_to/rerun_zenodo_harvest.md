# Rerun a failed Zenodo harvest

A harvest can fail, for example when Galaxy is down or a Galaxy run takes too long. This guide shows how to find the cause, start the harvest again, and what the second run does with the work the first run already did.

## Prerequisites

- A failed run of the **ZenodoHarvestAction** (status `FAILED`).
- Access to the Action's page under **Actions**, and to the Galaxy account the run used.

## Short answer

Start the Action again with the same inputs. The Action does not repeat finished work:

- Files that are already converted, and are in NOMAD, are not downloaded or converted again.
- A project that already exists gets the new files; no second project is made.
- Only the records and files that are not done come again.

The rest of this page explains why, case by case.

## Find the cause

1. **Report.** A failed run still writes its report (`report.md`) with the failed step and the error. Find it in the email (subject ending in `: run failed`), in your project `zenodo_harvest_state` under `reports/`, or in the run folder.
2. **Action logs.** Open the Action under **Actions** and read its logs.
3. **Galaxy history.** The error names the Galaxy invocation and history when the failure is on the Galaxy side. Open the history and look for red (failed) or paused jobs.

| Failed step in the report | Common cause | What to do before the rerun |
|---|---|---|
| `zenodo_search` | Zenodo down or rate-limited | Wait, or set a longer `zenodo_request_delay` |
| `galaxy` | Wrong workflow ID or API key; Galaxy down; the Galaxy run timed out or stopped on paused jobs | Check `galaxy_workflow_id` and the key; for large records, use fewer records per batch |
| `work_list` | NOMAD search not reachable, or the state project cannot be read | Check that NOMAD is up, then rerun |
| `nomad` | Galaxy's outputs cannot be read (for example from a workflow version that does not match the plugin), NOMAD processing timed out, or `NOMAD_PAT` is missing | Import the workflow version that matches the plugin; check the worker's settings |
| `merge` | Galaxy's `results.json` belongs to another run than its manifest | Check the Galaxy history; import the workflow version that matches the plugin |
| `report` | The run folder or the state project cannot be written | Check the worker's disk and NOMAD, then rerun |
| `publish` | NOMAD was not reachable, or a project was still processing after the wait | See [Projects that were not published](#projects-that-were-not-published) |

## Start the harvest again

1. Fix the cause.
2. In **Actions**, start a new run of **ZenodoHarvestAction** with the same inputs as the failed run.
3. Optional: turn on `dry_run` first to check what the new run would do, without changing anything.

A failed run also ends a weekly series. Start the series again with the same `repeat_every_days` and `max_runs`.

## What the second run does

Before it plans, each run asks NOMAD which raw files of the found records already have entries. It marks them as done in your state. So NOMAD itself decides what is done, also when the first run stopped before it saved its state.

### The run failed before Galaxy started

For example in the Zenodo search. Nothing was changed. The second run does the same work again.

### A Galaxy run failed, timed out or was cancelled

The batch has no Galaxy report, so its state was not changed and no project was created. The second run sends the same files to Galaxy again. Other batches of the first run that finished are kept.

The failed Galaxy history stays in your Galaxy account. You can delete it.

### Some batches finished, others failed

Each batch saves its own outcome. The second run leaves out the records of the finished batches and handles only the records of the failed batches. In the first run's report, those records are listed with `left_out: batch_failed`.

### Projects were created, but the run failed before it saved the state

The second run finds the converted files through NOMAD's search: each NeXus entry has an `external_id` and the Zenodo DOIs. It marks them as `success`, and does not convert them again.

If a file of that batch is not found in NOMAD (for example because its entry failed to process), it is converted again. Its new files go into the **same** project: the Action adds them to the unpublished project with the name `zenodo_<concept record ID>` and replaces the files that are already there. No second project is made.

### Projects that were not published

The Action only publishes the projects of the batches it handles in that run. On a rerun, the files of a finished batch are already done, so its projects are not handled again and not published. Publish them by hand in the NOMAD GUI (see [Publish and assign a DOI](https://docs.nomad-lab.eu/howto/manage/gui/upload.html#publish-and-assign-a-doi){:target="_blank" rel="noopener"}). A project that NOMAD refused, for example after failed processing, needs to be fixed or deleted first.

### The project limit was reached

The records over the limit were left out (`project_limit` in the report). Their state was not changed. Publish or delete some `zenodo_*` projects; the second run then handles these records.

### Single files failed in Galaxy

| What happened to the file | What the second run does |
|---|---|
| The conversion failed (status `failed`) | Leaves it out. It is converted again once the converter version changes. |
| No result, because a job crashed (`no_result`) | Converts it again (status `retry`). After 3 runs in a row without a result, it becomes `failed`. |
| The LLM job failed (`llm_failed`, shown in the ELN LLM report in Galaxy) | Treats it like any other file: if the conversion with the rule ELN succeeded, it is left out. |

## Automatic retries inside a run

You do not need to rerun for short problems. Within a run, Temporal tries each step up to 3 times. Repeating a step is safe: creating a project again only adds the same files to the same project.

## "Another harvest is still running"

A new run stops at once if your previous run is still active. The error names the running harvest:

- If it is still running, wait for it or **Stop** it under **Actions**. A stopped or failed run releases its mark.
- If the Action was terminated from outside (for example in Temporal), the mark stays until it expires: the Galaxy wait plus 1 day. An administrator can remove it sooner by deleting `users/<user ID>/active_run.json` in the state folder.

## Related pages

- [Explanation > Zenodo harvest > Failures and reruns](../explanation/zenodo_harvest.md#failures-and-reruns)
- [Explanation > Zenodo harvest Galaxy workflow > When a job fails](../explanation/zenodo_harvest_workflow.md#when-a-job-fails)
- [How-to guides > Run a Zenodo harvest](run_zenodo_harvest.md)
- [Reference > Zenodo harvest files](../reference/zenodo_harvest_files.md)
