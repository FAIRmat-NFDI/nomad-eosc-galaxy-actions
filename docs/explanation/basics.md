# NOMAD, Galaxy and Actions

This page assumes no prior knowledge of either NOMAD or Galaxy. It's written for readers who know either a bit of NOMAD but not Galaxy, vice-versa, or none of the two. It is, however, particularly helpful for the Galaxy team building and maintaining the tools and workflow this plugin calls.

## What NOMAD is, briefly

[NOMAD](https://nomad-lab.eu){:target="_blank" rel="noopener"} is FAIRmat's research data platform for materials science. It stores data (an **entry**) together with a structured, searchable description of it, not just an opaque file. Entries live inside an **upload** (NOMAD's GUI calls this a *project*), the unit a user manages together — it's roughly analogous to a Galaxy **history**, in that it's the container a user's related datasets live in.

## What Galaxy is, briefly

[Galaxy](https://usegalaxy.eu){:target="_blank" rel="noopener"} is a web-based platform for running scientific computing **workflows** without writing code. A **tool** wraps one command-line program behind a form; a **workflow** chains several tools together, with one tool's outputs feeding the next tool's inputs. Running a workflow against a given set of inputs is an **invocation** — Galaxy schedules and runs it on its own compute backend, and reports back which step is queued, running, or done. A user's uploaded files and workflow results live in a **history**, the role NOMAD's **upload** plays on the NOMAD side. This NOMAD plugin talks to Galaxy the same way a human would through the Galaxy GUI, just through its REST API (via [`bioblend`](https://bioblend.readthedocs.io/){:target="_blank" rel="noopener"}) instead of clicking: upload a file into a history, invoke a workflow, poll the invocation, and download the resulting dataset.

## What a NOMAD Action is

A NOMAD **Action** is a plugin mechanism for triggering a long-running external job from NOMAD (in the NOMAD UI or programmatically) and getting the result back once it's done. It's built on [Temporal](https://temporal.io){:target="_blank" rel="noopener"} for its retry/durability capabilities — conceptually similar to what Galaxy's own job scheduler already has for Galaxy jobs.

## The general round trip pattern

`find_peaks` (see [Explanation > Find peaks](find_peaks.md)) follows one common shape for this kind of Action — read data out of NOMAD, hand it to Galaxy, wait for the run, write the result back — but that's a pattern this plugin's Actions tend to follow, not a contract every Action must:

```
Something triggers the Action
     │  NOMAD's generic Actions form, a schema entry's button, a schedule, ...
     ▼
NOMAD Action
     │  ① read the relevant data out of NOMAD upload storage
     │  ② upload it to Galaxy, invoke a workflow
     │  ③ poll until the run finishes
     │  ④ download the result
     │  ⑤ write it back into NOMAD as a new or updated entry
     ▼
New/updated NOMAD entry, linked back to the source
```

How an Action gets *triggered* varies — `find_peaks` uses NOMAD's generic `/actions` form, but nothing about the Actions mechanism requires that: a future Action could just as well be triggered from a button on a schema entry, or run unattended on a schedule (e.g. a cron job) with no NOMAD-side click at all. Adding a new Action means whatever fits its own trigger and data flow — see [Explanation > Find peaks > Handling secrets](find_peaks.md#handling-secrets) for why `find_peaks` specifically avoids the schema-entry-button approach.

`zenodo_harvest` is such an Action with a different shape. It does not start from data in NOMAD. It reads open datasets from Zenodo, converts them on Galaxy, and writes new NOMAD projects. It can repeat itself on a schedule, for example weekly. See [Explanation > Zenodo harvest](zenodo_harvest.md).

## Related pages

- [Explanation > Find peaks](find_peaks.md)
- [Explanation > Zenodo harvest](zenodo_harvest.md)
- [Explanation > Zenodo harvest Galaxy workflow](zenodo_harvest_workflow.md)
