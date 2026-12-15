# Configure the Zenodo harvest

This guide is for NOMAD administrators. It shows how to set the harvest's defaults and limits for your installation, in `nomad.yaml` or in a Kubernetes deployment. All keys are listed in [Reference > Zenodo harvest settings](../reference/zenodo_harvest.md).

## Prerequisites

- This plugin installed with the `zenodo_harvest` entry point (see [How-to guides > Install this plugin](install_this_plugin.md)).
- Access to your installation's `nomad.yaml` or Helm values file, and to the worker's environment.

## How the settings are combined

Three layers set the values of a run. A later layer wins over an earlier one:

```mermaid
flowchart LR
  shipped["1 Shipped config<br/>config/harvest_config.json<br/>(all keys)"] --> local["2 Your installation file<br/>harvest_config_path<br/>(only the keys you change)"]
  local --> form["3 The Action form<br/>(per run)"]
  form --> run(["Values of the run<br/>run_config.json"])
```

1. **The shipped config** comes with the plugin and has every key.
2. **Your installation file** has only the keys you want to change. Each of them replaces the shipped value; a list replaces the whole list.
3. **The form** shows the combined values as defaults. A user can change them for one run, with two limits: `licenses` can only be narrowed to the config's licenses, and `zenodo_request_delay` can only be made longer. An empty field uses the config's value.

Some keys are **not in the form**, so only the administrator sets them: `max_archive_bytes`, `max_uncompressed_bytes`, `nomad_url`, `state_dir` and `eln_user`.

## Change the defaults with your own file

1. Write a JSON file with only the keys to change. Example: accept only CC0 data, and set your copy of the workflow.

    ```json
    {
      "licenses": ["cc-zero"],
      "galaxy_workflow_id": "<your-galaxy-workflow-id>"
    }
    ```

    `schema_version` is optional here. An unknown key or a bad value stops the Action from loading, and the error names the file.

2. Name the file in `nomad.yaml`:

    ```yaml
    plugins:
      entry_points:
        options:
          nomad_eosc_galaxy_actions.actions.zenodo_harvest:zenodo_harvest_action:
            harvest_config_path: /app/config/harvest_config.json
    ```

3. Make sure the NOMAD app **and** the worker can read the file.
4. Restart the NOMAD app and the worker. The form's defaults are read at start-up.

## Configure a Kubernetes deployment

On Kubernetes, the NOMAD settings go under `nomad.config` in the Helm values file (the YAML settings file of the Helm chart that installs NOMAD on Kubernetes) (see [Deploy an Oasis with Kubernetes](https://docs.nomad-lab.eu/howto/oasis/deploy.html#kubernetes){:target="_blank" rel="noopener"}). Example for a deployment of the `nomad-distro` Helm chart:

```yaml
nomad:
  config:
    api:
      uploadLimit: 1000        # becomes services.upload_limit
    mail:
      enabled: true            # needed for the report email
    plugins:
      entry_points:
        options:
          "nomad_eosc_galaxy_actions.actions.zenodo_harvest:zenodo_harvest_action":
            harvest_config_path: /app/config/harvest_config.json
```

Mount the installation file at that path in both the app and the worker pods, for example from a ConfigMap (a Kubernetes object that holds configuration files). Key names under `nomad.config` can differ between charts; check your chart's `values.yaml`.

## Set the worker's secrets

Users can give their own Galaxy API key and Zenodo token in the form. To let runs work without them, set these environment variables on the **worker** process:

| Variable | Needed for |
|---|---|
| `GALAXY_API_KEY` | Running the Galaxy workflow. Only sent to the config's `galaxy_url`. |
| `ZENODO_TOKEN` | Optional: larger Zenodo search pages. Only sent to the config's `zenodo_url`. |
| `NOMAD_PAT` | Only when `nomad_url` is set (see below). |

In development mode, NOMAD does not encrypt the Action's inputs. On a shared server in development mode, set a key so the form's secrets are encrypted:

```yaml
temporal:
  payload_codec_key: "<your-secret-key>"
```

The key must have at least 32 characters.

## Set the project limit

NOMAD allows each user `services.upload_limit` unpublished projects (default 10). The harvest keeps one place free for the user's state project, so it creates at most `upload_limit - 1` unpublished harvest projects per user. With the default, that is 9.

To let users harvest more records before they publish, raise the limit in `nomad.yaml`:

```yaml
services:
  upload_limit: 100
```

Records over the limit are left out (`project_limit` in the report) and handled by a later run, after projects are published or deleted.

## Send the report email

The report is sent with NOMAD's own mail server: the [`mail` section of `nomad.yaml`](https://docs.nomad-lab.eu/reference/config.html#mail){:target="_blank" rel="noopener"}. Set `mail.enabled`, `mail.host` and `mail.from_address`. Without `mail.enabled`, no email is sent; the report is still in the user's state project. The email goes to the address of the user's NOMAD account.

## Keep the state on a mounted volume

By default, the per-user states and the checksum index are kept in NOMAD's action artifacts folder (`<fs.actions>/artifacts/zenodo_harvest`). To keep them elsewhere, for example on a backed-up volume, set `state_dir` in your installation file:

```json
{"state_dir": "/data/zenodo_harvest"}
```

The state that counts is the copy in each user's NOMAD project `zenodo_harvest_state`. The local file is a working copy that is read again from that project before each run.

## Create the projects in another NOMAD

By default, projects are created in the NOMAD that runs the Action. To create them in another NOMAD, set `nomad_url` to its API URL and give the worker a personal access token of the account that will own the projects:

```json
{"nomad_url": "<your-nomad-url>/api/v1"}
```

Set `NOMAD_PAT` on the worker ([NOMAD: personal access tokens](https://docs.nomad-lab.eu/howto/manage/program/auth.html#personal-access-tokens){:target="_blank" rel="noopener"}). Without it, the run fails, so projects never end up in the wrong NOMAD. All projects then belong to the token's account, not to the user who starts the run.

## Stop writing the user into the ELNs

By default, each ELN names the user who runs the harvest (name, email, affiliation). These values are sent to Galaxy and stay in the Galaxy history. To turn this off:

```json
{"eln_user": false}
```

## Related pages

- [Reference > Zenodo harvest settings](../reference/zenodo_harvest.md)
- [How-to guides > Install this plugin](install_this_plugin.md)
- [How-to guides > Run a Zenodo harvest](run_zenodo_harvest.md)
- [Explanation > Zenodo harvest](../explanation/zenodo_harvest.md)
