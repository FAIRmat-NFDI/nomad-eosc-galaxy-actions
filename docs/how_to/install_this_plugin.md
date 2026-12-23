# Install this plugin

Installing a NOMAD plugin has two parts: getting the Python package into the environment, and turning its entry points on in `nomad.yaml`. The general mechanics are covered by the [NOMAD plugin documentation](https://nomad-lab.eu/prod/v1/staging/docs/plugins/plugins.html#add-a-plugin-to-your-nomad){:target="_blank" rel="noopener"}; below is where each part concretely lives for FAIRmat's two workspaces.

## In `nomad-distro-dev` (local development)

1. Add this repo as a git submodule under `packages/`:

   ```bash
   git submodule add git@github.com:FAIRmat-NFDI/nomad-eosc-galaxy-actions.git packages/nomad-eosc-galaxy-actions
   ```

2. Register it as a workspace package in the root `pyproject.toml`: add `"nomad-eosc-galaxy-actions"` to the plugin `dependencies` list, and `nomad-eosc-galaxy-actions = { workspace = true }` under `[tool.uv.sources]`. Then run `uv sync`.

3. Add the entry points to the root `nomad.yaml`:

   ```yaml
   plugins:
     entry_points:
       include:
         - "nomad_eosc_galaxy_actions.actions.find_peaks:find_peaks_action"
         - "nomad_eosc_galaxy_actions.example_uploads:find_peaks_example_upload"
         - "nomad_eosc_galaxy_actions.actions.zenodo_harvest:zenodo_harvest_action"
       options:
         nomad_eosc_galaxy_actions.actions.find_peaks:find_peaks_action:
           galaxy_workflow_id: "..."   # see below
           # galaxy_url: "https://usegalaxy.eu"  # default, override if needed
         nomad_eosc_galaxy_actions.actions.zenodo_harvest:zenodo_harvest_action:
           harvest_config_path: "..."  # optional, see below
   ```

   Leave out the entries of the Action you don't need. The `zenodo_harvest` settings are not set here but in a harvest config file, see [How-to guides > Configure the Zenodo harvest](configure_zenodo_harvest.md).

   The example upload isn't strictly required. Leave it out if you don't want the
   **XPS Peak Finding via Galaxy** entry showing up under *Uploads &rarr; Add example
   uploads*; but it's the fastest way for anyone else to try this plugin, see
   [How-to guides > Find peaks in a spectrum](find_peaks.md).

   There's no separate schema package to enable: triggering happens through NOMAD's generic **Actions** page, not through a bespoke entry, see [How-to guides > Find peaks in a spectrum](find_peaks.md) and
   [Explanation > Find peaks](../explanation/find_peaks.md#handling-secrets) for why.

## In a (production / Oasis deployment)

- Once this plugin is published to PyPI: add it, with a pinned version, to `pyproject.toml`'s `[project.optional-dependencies].plugins` list, alongside the other plugin packages there.
- Until then: install it as a git dependency in that same list instead, e.g `"nomad-eosc-galaxy-actions @ git+https://github.com/FAIRmat-NFDI/nomad-eosc-galaxy-actions.git@<tag>"`.
- Ensure that the entry points you need are activated in your NOMAD configuration (e.g., your `nomad.yaml`).

## Import the `find_peaks` workflow

The Action calls an already-imported Galaxy workflow by ID; it never imports or looks one up itself. Import it once, into whichever Galaxy account the Action will run as:

```bash
echo "GALAXY_API_KEY=..." > .env
uv run --env-file .env scripts/import_workflow.py
```

Put the printed `workflow_id` into `nomad.yaml`'s `galaxy_workflow_id` option above.

## Import the `zenodo_harvest` workflow

The `zenodo_harvest` Action also calls an already-imported Galaxy workflow by ID: *Zenodo harvest for SPM data*. Its tools are installed on usegalaxy.eu.

1. Get the workflow file from this repository: `src/nomad_eosc_galaxy_actions/actions/zenodo_harvest/data/Galaxy-Workflow-Zenodo_harvest_SPM.ga`.
2. In Galaxy, open **Workflows** > **Import** and import the file (or its raw GitHub URL), into the Galaxy account the Action will run as.
3. Open the imported workflow in the workflow editor and save it once. The file uses short tool IDs; saving links each step to the tool installed on the server, under its full Tool Shed ID. The server must have the tool versions the file names. Check a tool with `curl "https://usegalaxy.eu/api/tools/<tool id>"`. See [Explanation > Zenodo harvest Galaxy workflow > How the workflow finds its tools](../explanation/zenodo_harvest_workflow.md#how-the-workflow-finds-its-tools).
4. Find the workflow's ID with the Galaxy API:

    ```bash
    curl -H "x-api-key: <your-galaxy-api-key>" "https://usegalaxy.eu/api/workflows?search=Zenodo"
    ```

5. Put the ID into `galaxy_workflow_id` of your harvest config (see [How-to guides > Configure the Zenodo harvest](configure_zenodo_harvest.md)). Users can also give it in the form.

Use the workflow version that matches the plugin version: the Action sends the inputs `work list`, `use llm` and `llm model` by these labels.

The worker needs a Galaxy API key (`GALAXY_API_KEY`) unless every user gives their own in the form. See [How-to guides > Configure the Zenodo harvest > Set the worker's secrets](configure_zenodo_harvest.md#set-the-workers-secrets).

## Temporal

This plugin needs the CPU action queue running. For local development, run `docker compose up -d` (brings up Temporal) and `uv run poe cpuworker` (the worker process), from the `nomad-distro-dev` repo root.

A user's own Galaxy key or Zenodo token from the Action form travels in Temporal's workflow and activity inputs. NOMAD encrypts these inputs, except in development mode. If you run development mode, for example on a shared test server, set a key in `nomad.yaml` so the inputs are encrypted there too:

```yaml
temporal:
  payload_codec_key: "<your-secret-key>"
```

## Related pages

- [How-to guides > Find peaks in a spectrum](find_peaks.md)
- [How-to guides > Configure the Zenodo harvest](configure_zenodo_harvest.md)
- [Reference > Find peaks settings](../reference/find_peaks.md)
- [Reference > Zenodo harvest settings](../reference/zenodo_harvest.md)
