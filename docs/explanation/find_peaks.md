# Find peaks

`find_peaks` sends an XPS spectrum from NOMAD to a Galaxy workflow for peak finding and adds the result back to NOMAD. For the terms used here (entry, upload, history, invocation, Action), see [Explanation > NOMAD, Galaxy and Actions](basics.md).

## The round trip, concretely

```
XPS entry in NOMAD
       │  triggered from NOMAD's Actions page, spectrum_entry_id as input
       ▼
NOMAD Action (this plugin)
       │  ① read the spectrum's NeXus file out of NOMAD upload storage
       │  ② upload it to Galaxy, invoke "XPS peak finding"
       │  ③ poll until the run finishes
       │  ④ download the annotated result
       │  ⑤ add it as a new entry in the same NOMAD upload
       ▼
New NOMAD entry: original spectrum + detected peaks, linked back to the source
```

Steps ②–④ are performed in `galaxy_client.py`, and can also be executed standalone (i.e., without a NOMAD deployment) with `scripts/test_galaxy_roundtrip.py` (see the [tutorial](../tutorial/find_peaks.md)) — that script is the fastest way to check the Galaxy side works without needing a NOMAD deployment at all.

## The contract between this plugin and the Galaxy tool/workflow

This plugin's code depends on some specifics of `pynxtools_peak_finding` and `XPS peak finding` that aren't otherwise obvious from the NOMAD side, and would break silently if changed without a corresponding update here:

- **Output parameter names**: `poll_invocation` (in `galaxy_client.py`) reads completed   job outputs by name and looks specifically for `output_nxs` (the annotated NeXus file) when deciding what to download. If the tool's `<data name="...">` output names ever change, this plugin needs updating too.
- **The workflow's step layout**: `activities/find_peaks/activities.py` hardcodes step index `"0"` as the data-input step and `"1"` as the tool step, matching `Galaxy-Workflow-XPS_peak_finding.ga`'s current two-step layout. A workflow restructure (e.g. inserting a step before the tool) would need this updated.
- **Only the tool step's `output_nxs` is marked as an explicit workflow output** (labeled `annotated_spectrum` in the workflow's `.ga` file's `workflow_outputs`), so `invocation['outputs']` carries that one label. `poll_invocation` doesn't rely on it, though: it reads each single-job step's outputs directly as the base, and merges `invocation['outputs']` on top -- so it keeps working unchanged regardless of which (if any) outputs a given workflow version declares.
- **When a run has ended**: `poll_invocation` waits until the invocation is `scheduled` or `completed` and no job in its job summary (`GET /api/invocations/{invocation_id}/jobs_summary`, see the [Galaxy API docs](https://usegalaxy.org/api/docs){:target="_blank" rel="noopener"}) can still change. A `paused` job counts as ended, because it waits for a user. If some jobs failed or are paused, the state is `partial`, and only outputs whose datasets are `ok` are returned.

## Handling secrets

`find_peaks` is triggered exclusively through NOMAD's `/actions` form, not through a custom schema entry with its own trigger button -- an earlier version of this plugin did have such an entry (`FindPeaksTrigger`), and it was removed specifically over how it had
to handle the Galaxy API key.

Each Galaxy-related action needs per-user Galaxy API key. As NOMAD's ELN system has no encrypted-secret quantity type, we cannot store the API key there. Therefore, it is not a good idea to create an Action trigger within a regular NOMAD entry to run the Galaxy-related actions.

The generic `/actions` form doesn't have this problem: it's auto-generated from the workflow's own Pydantic input model (`FindPeaksWorkflowInput`), and `galaxy_api_key` is typed as `SecretStr` there. NOMAD's Actions framework wraps Temporal's payloads in an encryption codec for any non-development deployment, so a key submitted this way is encrypted at rest, not just masked in logs. This is also exactly the "Individual user secrets" pattern the [NOMAD Actions documentation](https://nomad-lab.eu/prod/v1/staging/docs/howto/plugins/types/actions.html#individual-user-secrets){:target="_blank" rel="noopener"} itself recommends for per-user credentials.

`galaxy_api_key` is optional in that same input model: leaving it empty falls back to the worker's own `GALAXY_API_KEY` environment variable, matching NOMAD's other documented pattern (see [NOMAD docs > ... > "Institute-wide secrets"](https://nomad-lab.eu/prod/v1/staging/docs/howto/plugins/types/actions.html#institute-wide-secrets){:target="_blank" rel="noopener"})for a key shared across a deployment rather than tied to one person.

## Why a workflow, not the bare tool

This plugin invokes the *workflow*, not the tool directly, even though today the workflow has exactly one step. That's deliberate: if peak finding ever grows a second step (background subtraction, a trained classifier, a second technique), that's a change to the workflow definition on the Galaxy side only — this plugin's code doesn't need to change to call a second tool or start orchestrating a sequence itself. Bioblend can invoke either a bare tool or a workflow with about the same amount of code, so this costs nothing today and keeps the door open.

## Related pages

- [Tutorials > Find peaks in an XPS spectrum](../tutorial/find_peaks.md)
- [How-to guides > Find peaks in a spectrum](../how_to/find_peaks.md)
- [Reference > Find peaks settings](../reference/find_peaks.md)
