# SPDX-FileCopyrightText: The nomad-eosc-galaxy-actions Authors
#
# This file is part of nomad-eosc-galaxy-actions.
#
# SPDX-License-Identifier: Apache-2.0
import hashlib
import io
import json
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from nomad.config.models.config import Mail
from pydantic import ValidationError
from temporalio.client import WorkflowFailureError
from temporalio.contrib.pydantic import PydanticPayloadConverter
from temporalio.converter import DataConverter
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment, WorkflowEnvironment
from temporalio.worker import Worker

from nomad_eosc_galaxy_actions.actions.zenodo_harvest import (
    activities as activities_module,
)
from nomad_eosc_galaxy_actions.actions.zenodo_harvest import zenodo_client
from nomad_eosc_galaxy_actions.actions.zenodo_harvest.activities import (
    CANDIDATES_FILE,
    CANDIDATES_SCHEMA_VERSION,
    DUPLICATES_FILE,
    DUPLICATES_SCHEMA_VERSION,
    MANIFEST_FILE,
    PROJECTS_DIR,
    REPORT_FILE,
    REPORT_MARKDOWN_FILE,
    RESULTS_FILE,
    RUN_CONFIG_FILE,
    RUN_CONFIG_SCHEMA_VERSION,
    SKIPPED_FILES_FILE,
    SKIPPED_FILES_SCHEMA_VERSION,
    STATE_DIR,
    STATE_FILE,
    STATE_PROJECT,
    WORK_LIST_FILE,
    build_work_list,
    cancel_galaxy,
    collect_galaxy_outputs,
    create_projects,
    email_report,
    fetch_manifest,
    fetch_projects,
    finish_run,
    merge_state,
    poll_galaxy,
    prepare_batch,
    prepare_run,
    publish_projects,
    report_folder,
    run_galaxy,
    search_zenodo,
    user_card,
    work_list_text,
    write_candidates,
    write_report,
    write_run_config,
)
from nomad_eosc_galaxy_actions.actions.zenodo_harvest.harvest_config import (
    DEFAULT_HARVEST_CONFIG,
    ZENODO_HARVEST_ACTION,
    HarvestConfig,
    installation_config,
)
from nomad_eosc_galaxy_actions.actions.zenodo_harvest.models import (
    BuildWorkListInput,
    CollectGalaxyOutputsInput,
    ConfigOverrides,
    CreateProjectsInput,
    EmailReportInput,
    FetchManifestInput,
    FetchProjectsInput,
    FinishRunInput,
    MergeStateInput,
    PollGalaxyInput,
    PrepareBatchInput,
    PrepareRunInput,
    RunGalaxyInput,
    SearchZenodoInput,
    WriteReportInput,
    WriteReportResult,
    ZenodoHarvestWorkflowInput,
)
from nomad_eosc_galaxy_actions.actions.zenodo_harvest.nomad_projects import (
    project_limit,
)
from nomad_eosc_galaxy_actions.actions.zenodo_harvest.report import (
    REPORT_SCHEMA_VERSION,
)
from nomad_eosc_galaxy_actions.actions.zenodo_harvest.state_store import (
    ACTIVE_RUN_FILE,
    StateStore,
)
from nomad_eosc_galaxy_actions.actions.zenodo_harvest.work_list import (
    WORK_LIST_SCHEMA_VERSION,
)
from nomad_eosc_galaxy_actions.actions.zenodo_harvest.workflows import (
    GALAXY_STUCK_POLLS,
    ZenodoHarvestWorkflow,
)


def _state(actions_fs: Path, user_id: str = "u1") -> Path:
    """The user's state file in the default state folder."""
    return actions_fs / "artifacts" / STATE_DIR / "users" / user_id / STATE_FILE


def _prepare_input(**overrides) -> PrepareRunInput:
    values = {
        "action_instance_id": "run-1",
        "user_id": "u1",
        "run_id": "run-1",
        "started_at": "2026-10-15T12:00:00+00:00",
        "dry_run": True,
        "max_records": None,
    }
    return PrepareRunInput(**(values | overrides))


def test_write_run_config_creates_missing_dirs(tmp_path):
    run_dir = tmp_path / "a" / "b"
    path = write_run_config(
        run_dir, {"zenodo_url": "https://zenodo.org"}, _prepare_input()
    )

    assert path == run_dir / RUN_CONFIG_FILE
    content = json.loads(path.read_text())
    assert content["schema_version"] == RUN_CONFIG_SCHEMA_VERSION
    assert content["action_instance_id"] == "run-1"
    assert content["max_records"] is None
    assert content["harvest_config"] == {"zenodo_url": "https://zenodo.org"}


def test_write_run_config_empty_settings(tmp_path):
    path = write_run_config(tmp_path, {}, _prepare_input(max_records=1))

    content = json.loads(path.read_text())
    assert content["harvest_config"] == {}
    assert content["max_records"] == 1


def test_write_run_config_overwrites_previous_run(tmp_path):
    write_run_config(tmp_path, {}, _prepare_input(dry_run=True))
    path = write_run_config(tmp_path, {}, _prepare_input(dry_run=False))

    assert json.loads(path.read_text())["dry_run"] is False


@pytest.mark.parametrize(
    "field", ["max_records", "records_per_work_list", "repeat_every_days", "max_runs"]
)
@pytest.mark.parametrize("value", [0, -1])
def test_workflow_input_rejects_non_positive_numbers(field, value):
    with pytest.raises(ValidationError):
        ZenodoHarvestWorkflowInput(user_id="u1", **{field: value})


@pytest.mark.parametrize("name", ["allow_duplicate_files", "allow_duplicate_projects"])
def test_duplicate_files_flag_also_loads_its_old_name(name):
    """Inputs saved before the rename still work."""
    data = {"user_id": "u1", "run_dir": "r", "run_id": "r", name: True}

    assert ZenodoHarvestWorkflowInput(
        user_id="u1", **{name: True}
    ).allow_duplicate_files
    assert BuildWorkListInput(**data).allow_duplicate_files
    assert PrepareBatchInput(folder="b", record_ids=[], **data).allow_duplicate_files


def test_duplicate_files_flag_is_shown_with_its_new_name():
    properties = ZenodoHarvestWorkflowInput.model_json_schema()["properties"]

    assert "allow_duplicate_files" in properties
    assert "allow_duplicate_projects" not in properties


def test_workflow_input_is_no_dry_run_by_default():
    assert ZenodoHarvestWorkflowInput(user_id="u1").dry_run is False


def test_workflow_input_does_not_publish_by_default():
    assert ZenodoHarvestWorkflowInput(user_id="u1").publish is False


def test_secrets_are_hidden_in_the_form_and_the_model():
    schema = ZenodoHarvestWorkflowInput.model_json_schema()["properties"]
    for name in ("galaxy_api_key", "zenodo_token"):
        assert schema[name]["anyOf"][0] == {
            "format": "password",
            "type": "string",
            "writeOnly": True,
        }
    data = ZenodoHarvestWorkflowInput(user_id="u1", galaxy_api_key="k")
    assert "'k'" not in repr(data)
    # Temporal sends the input as JSON, so the activity gets the real value.
    assert json.loads(data.model_dump_json())["galaxy_api_key"] == "k"


def test_one_record_per_work_list_is_prefilled():
    schema = ZenodoHarvestWorkflowInput.model_json_schema()["properties"]
    assert schema["records_per_work_list"]["default"] == 1
    data = ZenodoHarvestWorkflowInput(user_id="u1", records_per_work_list=None)
    assert data.records_per_work_list is None  # empty: all records in one


@pytest.mark.parametrize(
    ("repeat_every_days", "max_runs", "days"),
    [
        (7, 2, 7),  # a weekly series waits up to a week
        (7, None, 7),  # runs until stopped
        (7, 1, 3),  # one run, like no repeat
        (None, 2, 3),  # no repeat
    ],
)
def test_galaxy_wait_follows_the_repeat_interval(repeat_every_days, max_runs, days):
    data = ZenodoHarvestWorkflowInput(
        user_id="u1", repeat_every_days=repeat_every_days, max_runs=max_runs
    )
    assert data.galaxy_wait() == timedelta(days=days)


def test_run_number_is_not_in_the_form():
    schema = ZenodoHarvestWorkflowInput.model_json_schema()

    assert "run_number" not in schema["properties"]
    assert {"repeat_every_days", "max_runs"} <= schema["properties"].keys()


def _prepare(**overrides):
    return ActivityEnvironment().run(prepare_run, _prepare_input(**overrides))


def test_prepare_run_refuses_a_second_run_of_the_user(actions_fs, harvest_config_file):
    _prepare(run_id="run-1")
    _prepare(run_id="run-1")  # a retry of the same run is fine
    _prepare(user_id="u2", run_id="run-2")  # other users run in parallel

    with pytest.raises(ApplicationError, match="run-1, started") as error:
        _prepare(run_id="run-3")
    assert error.value.non_retryable

    assert ActivityEnvironment().run(
        finish_run, FinishRunInput(user_id="u1", run_id="run-1")
    )
    _prepare(run_id="run-3")  # free again


def test_prepare_run_refuses_an_unsafe_user_id(actions_fs, harvest_config_file):
    with pytest.raises(ApplicationError, match="unexpected user ID") as error:
        _prepare(user_id="../u1")
    assert error.value.non_retryable
    assert not (actions_fs / "artifacts" / STATE_DIR).exists()


def test_state_dir_from_the_harvest_config(tmp_path, actions_fs, harvest_config_file):
    state_dir = tmp_path / "volume"
    content = json.loads(harvest_config_file.read_text())
    harvest_config_file.write_text(json.dumps(content | {"state_dir": str(state_dir)}))

    _prepare()

    assert (state_dir / "users" / "u1" / ACTIVE_RUN_FILE).is_file()
    assert not (actions_fs / "artifacts" / STATE_DIR).exists()


def test_prepare_run_marks_the_run_for_its_galaxy_wait(actions_fs, harvest_config_file):
    _prepare(galaxy_wait=timedelta(days=7))

    (path,) = actions_fs.rglob(ACTIVE_RUN_FILE)
    mark = json.loads(path.read_text())
    held = datetime.fromisoformat(mark["expires_at"]) - datetime.fromisoformat(
        mark["started_at"]
    )
    assert held == timedelta(days=8)  # the wait plus one day


def test_write_candidates(tmp_path):
    record = zenodo_client.ZenodoRecord(record_id="1", concept_record_id="0")
    rejection = zenodo_client.Rejection(record_id="2", reason="duplicate")

    path = write_candidates(tmp_path, "STM", [record], [rejection])

    content = json.loads(path.read_text())
    assert path == tmp_path / CANDIDATES_FILE
    assert content["schema_version"] == CANDIDATES_SCHEMA_VERSION
    assert content["query"] == "STM"
    assert content["candidates"][0]["concept_doi"] is None
    assert content["rejected"] == [{"record_id": "2", "reason": "duplicate"}]


def test_write_candidates_empty(tmp_path):
    content = json.loads(write_candidates(tmp_path, "", [], []).read_text())
    assert content["candidates"] == content["rejected"] == []


@pytest.fixture
def actions_fs(tmp_path, monkeypatch):
    """Point NOMAD's actions folder at a temporary directory."""
    from nomad.config import config  # noqa: PLC0415

    monkeypatch.setattr(config.fs, "actions", str(tmp_path))
    return tmp_path


@pytest.fixture
def harvest_config_file(tmp_path, fake_zenodo, fake_nomad, monkeypatch):
    """A harvest config file that sends Zenodo and NOMAD requests to local fake
    servers. NOMAD always: every run reads the user's state project."""
    from nomad.config import config  # noqa: PLC0415

    content = json.loads(DEFAULT_HARVEST_CONFIG.read_text())
    content |= {
        "zenodo_url": fake_zenodo.url,
        "zenodo_request_delay": 0,
        "nomad_url": fake_nomad.url,
        # The user lookup asks NOMAD's Keycloak; tested with `user_card` instead.
        "eln_user": False,
    }
    path = tmp_path / "harvest_config.json"
    path.write_text(json.dumps(content))

    config.load_plugins()  # a NOMAD worker does this at start-up
    entry_point = config.get_plugin_entry_point(ZENODO_HARVEST_ACTION)
    monkeypatch.setattr(entry_point, "harvest_config_path", str(path))
    monkeypatch.delenv("ZENODO_TOKEN", raising=False)
    monkeypatch.setenv("NOMAD_PAT", "test-pat")
    monkeypatch.setattr(config, "mail", Mail())  # no email unless a test enables it
    return path


@pytest.fixture
def galaxy_config(harvest_config_file, fake_galaxy, monkeypatch):
    """Extend the harvest config so Galaxy requests go to the local fake server."""
    content = json.loads(harvest_config_file.read_text())
    content |= {"galaxy_url": fake_galaxy.url, "galaxy_workflow_id": "wf-1"}
    harvest_config_file.write_text(json.dumps(content))
    monkeypatch.setenv("GALAXY_API_KEY", "test-key")
    return fake_galaxy


@pytest.fixture
def nomad_config(harvest_config_file, galaxy_config, fake_nomad):
    """The local fake NOMAD, with Galaxy configured as well."""
    return fake_nomad


# NOMAD's own payload converter (nomad/actions/client.py): inputs are sent
# as JSON like in production, secrets included.
NOMAD_CONVERTER = DataConverter(payload_converter_class=PydanticPayloadConverter)

ALL_ACTIVITIES = [
    prepare_run,
    search_zenodo,
    build_work_list,
    prepare_batch,
    run_galaxy,
    poll_galaxy,
    collect_galaxy_outputs,
    cancel_galaxy,
    fetch_manifest,
    fetch_projects,
    create_projects,
    merge_state,
    publish_projects,
    write_report,
    email_report,
    finish_run,
]


def _workflow_input(**inputs) -> ZenodoHarvestWorkflowInput:
    """The form as NOMAD shows it for the test installation, with `inputs` changed."""
    config = installation_config()
    shown = {
        name: getattr(config, name) or None for name in ConfigOverrides.model_fields
    }
    return ZenodoHarvestWorkflowInput(user_id="u1", **(shown | inputs))


async def _run_workflow(
    workflow_id: str, max_records: int | None = 2, dry_run: bool = True, **inputs
) -> dict:
    # Time-skipping test server: a local Temporal test server (downloaded on
    # first use) that fast-forwards timers such as the Galaxy polling sleep.
    task_queue = f"test-{uuid.uuid4()}"
    async with await WorkflowEnvironment.start_time_skipping(
        data_converter=NOMAD_CONVERTER
    ) as env:
        async with Worker(
            env.client,
            task_queue=task_queue,
            workflows=[ZenodoHarvestWorkflow],
            activities=ALL_ACTIVITIES,
            activity_executor=ThreadPoolExecutor(max_workers=2),  # sync activities
        ):
            return await env.client.execute_workflow(
                ZenodoHarvestWorkflow.run,
                _workflow_input(max_records=max_records, dry_run=dry_run, **inputs),
                id=workflow_id,
                task_queue=task_queue,
            )


def test_search_zenodo_activity(tmp_path, fake_zenodo, harvest_config_file):
    result = ActivityEnvironment().run(
        search_zenodo, SearchZenodoInput(run_dir=str(tmp_path))
    )

    assert (result.candidates, result.rejected) == (6, 0)
    assert len(fake_zenodo.requests) == len(fake_zenodo.pages)  # all pages read
    content = json.loads(Path(result.candidates_path).read_text())
    assert len(content["candidates"]) == result.candidates


def test_search_zenodo_activity_for_given_records(
    tmp_path, fake_zenodo, harvest_config_file, zenodo_hits
):
    hit = zenodo_hits[0]
    fake_zenodo.records = {str(hit["id"]): hit}

    result = ActivityEnvironment().run(
        search_zenodo,
        SearchZenodoInput(run_dir=str(tmp_path), record_ids=[str(hit["id"]), "404"]),
    )

    assert (result.candidates, result.rejected) == (1, 1)
    assert all("/api/records/" in r and "q=" not in r for r in fake_zenodo.requests)
    content = json.loads(Path(result.candidates_path).read_text())
    assert (content["query"], content["record_ids"]) == (None, [str(hit["id"]), "404"])
    assert content["rejected"] == [{"record_id": "404", "reason": "not_found"}]


def test_search_zenodo_activity_uses_the_form_query(
    tmp_path, fake_zenodo, harvest_config_file
):
    result = ActivityEnvironment().run(
        search_zenodo, SearchZenodoInput(run_dir=str(tmp_path), zenodo_query="AFM")
    )

    assert "q=AFM" in fake_zenodo.requests[0]
    content = json.loads(Path(result.candidates_path).read_text())
    assert (content["query"], content["record_ids"]) == ("AFM", None)


def test_worker_token_is_not_sent_to_the_form_zenodo(
    tmp_path, fake_zenodo, harvest_config_file, monkeypatch
):
    monkeypatch.setenv("ZENODO_TOKEN", "worker-token")
    # The config names another Zenodo; the form's one gets no worker token.
    content = json.loads(harvest_config_file.read_text())
    harvest_config_file.write_text(
        json.dumps(content | {"zenodo_url": "https://zenodo.org"})
    )

    ActivityEnvironment().run(
        search_zenodo,
        SearchZenodoInput(run_dir=str(tmp_path), zenodo_url=fake_zenodo.url),
    )

    assert fake_zenodo.auth_headers  # requests were sent, all without the token
    assert set(fake_zenodo.auth_headers) == {None}


def test_form_license_outside_the_config_stops_the_run(
    tmp_path, fake_zenodo, harvest_config_file
):
    with pytest.raises(ApplicationError, match="not accepted") as error:
        ActivityEnvironment().run(
            search_zenodo,
            SearchZenodoInput(run_dir=str(tmp_path), licenses=["cc-by-nc-4.0"]),
        )
    assert error.value.non_retryable
    assert fake_zenodo.requests == []


@pytest.mark.asyncio
async def test_workflow_runs_all_steps(actions_fs, harvest_config_file):
    max_records = 2
    workflow_id = f"zenodo-harvest-{uuid.uuid4()}"
    result = await _run_workflow(workflow_id, max_records)

    assert result["dry_run"] is True
    assert result["run_dir"].startswith(str(actions_fs / workflow_id))
    assert (result["candidates"], result["rejected"]) == (6, 0)  # full search

    run_dir = Path(result["run_dir"])
    run_config = json.loads((run_dir / RUN_CONFIG_FILE).read_text())
    assert run_config["action_instance_id"] == run_config["run_id"] == workflow_id
    assert run_config["max_records"] == max_records
    used = HarvestConfig.model_validate(run_config["harvest_config"])
    assert used.zenodo_url == json.loads(harvest_config_file.read_text())["zenodo_url"]
    assert (run_dir / CANDIDATES_FILE).is_file()
    # First two hits: 10843653 (zip + README) and 10443995 (small zip, two .npy
    # and two annotation files; its 9.3 GB zip is skipped as too large).
    assert result["work_list_records"] == 2  # noqa: PLR2004
    assert result["work_list_files"] == 7  # noqa: PLR2004
    assert result["skipped_files"] == 1
    assert json.loads((run_dir / WORK_LIST_FILE).read_text())["run_id"] == workflow_id
    # The shipped config has no Galaxy workflow ID.
    assert result["galaxy"] == {"status": "skipped", "reason": "galaxy_not_configured"}
    assert (
        result["nomad"]
        == result["merge"]
        == {
            "status": "skipped",
            "reason": "no_galaxy_run",
        }
    )
    report = json.loads(Path(result["report_path"]).read_text())
    assert report["run_id"] == workflow_id
    assert [r["record_id"] for r in report["records"]] == ["10843653", "10443995"]
    assert "too_large" in (run_dir / REPORT_MARKDOWN_FILE).read_text()
    assert result["email"] == {"status": "skipped", "reason": "smtp_not_configured"}
    assert not list(actions_fs.rglob(ACTIVE_RUN_FILE))  # the user can run again


def _writes(fake_nomad) -> list:
    """Requests that change NOMAD; the entry search is a POST, but only reads."""
    return [
        r
        for r in fake_nomad.requests
        if r[0] in ("POST", "PUT") and not r[1].endswith("/entries/query")
    ]


def _search(run_dir) -> None:
    ActivityEnvironment().run(search_zenodo, SearchZenodoInput(run_dir=str(run_dir)))


def test_build_work_list_activity(tmp_path, actions_fs, harvest_config_file):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    _search(run_dir)

    result = ActivityEnvironment().run(
        build_work_list,
        BuildWorkListInput(run_dir=str(run_dir), user_id="u1", run_id="run-1"),
    )

    assert (result.records, result.skipped) == (6, 1)
    work_list = json.loads(Path(result.work_list_path).read_text())
    assert work_list["run_id"] == "run-1"
    assert sum(len(r["download"]) for r in work_list["records"]) == result.files
    skipped = json.loads((run_dir / SKIPPED_FILES_FILE).read_text())
    assert skipped["skipped"][0]["reason"] == "too_large"
    assert not _state(actions_fs).exists()  # planning only reads the state


def test_build_work_list_activity_skips_resolved_records(
    tmp_path, actions_fs, harvest_config_file
):
    from nomad_eosc_galaxy_actions.actions.zenodo_harvest.state_store import StateStore  # noqa: PLC0415

    with (
        StateStore(_state(actions_fs)) as store,
        store.transaction(),
    ):
        # Record 17312296 has a single archive, Data_v2.zip.
        store.set_archive_resolved("15920712", "6a2df9509c1a034a4aefae8890da6df0", True)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    _search(run_dir)

    result = ActivityEnvironment().run(
        build_work_list,
        BuildWorkListInput(run_dir=str(run_dir), user_id="u1", run_id="run-2"),
    )

    work_list = json.loads(Path(result.work_list_path).read_text())
    assert "17312296" not in [r["record_id"] for r in work_list["records"]]
    assert (result.records, result.skipped) == (5, 2)


# Record 22806339 (concept 22806338) has one loose raw file, topo016.sxm.
TOPO_MD5 = "11fc4bf68701986d955058ffb23d241a"
TOPO_SHA256 = "c" * 64


@pytest.fixture
def topo_in_nomad(fake_nomad, fake_zenodo):
    """topo016.sxm's NeXus entry in NOMAD, published by another user."""
    fake_nomad.entries = [
        {
            "entry_id": "e-1",
            "upload_id": "theirs",
            "external_id": f"zenodo:22806338:sha256:{TOPO_SHA256}",
            "references": [
                "https://doi.org/10.5281/zenodo.22806338",
                f"{fake_zenodo.url}/records/22806339/files/topo016.sxm#md5={TOPO_MD5}",
            ],
            "published": True,
        }
    ]
    return fake_nomad


def _plan(tmp_path, **values):
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    _search(run_dir)
    data = BuildWorkListInput(
        run_dir=str(run_dir), user_id="u1", run_id="run-1", **values
    )
    return ActivityEnvironment().run(build_work_list, data)


@pytest.mark.parametrize("dry_run", [False, True])
def test_build_work_list_skips_files_already_in_nomad(
    tmp_path, actions_fs, harvest_config_file, topo_in_nomad, dry_run
):
    result = _plan(tmp_path, dry_run=dry_run)

    # One search for all candidates, by concept DOI (Zenodo URL without one).
    (query,) = topo_in_nomad.entry_queries
    references = query["query"]["references:any"]
    assert "https://doi.org/10.5281/zenodo.22806338" in references
    zenodo_url = json.loads(harvest_config_file.read_text())["zenodo_url"]
    assert f"{zenodo_url}/records/10843652" in references
    # The record's only raw file is in NOMAD, so the record has no work.
    work_list = json.loads(Path(result.work_list_path).read_text())
    assert "22806339" not in [r["record_id"] for r in work_list["records"]]
    assert (result.records, result.skipped) == (5, 2)
    with StateStore(_state(actions_fs)) as store:
        file = store.snapshot()["files"]["22806338"][TOPO_SHA256]
    assert (file["status"], file["upload_id"]) == ("success", "theirs")
    assert (file["in_nomad"], file["published"]) == (True, True)
    # The synced state is saved in the state project, except in a dry run.
    saved = [p for p in topo_in_nomad.projects.values() if "state.json" in p["files"]]
    assert len(saved) == (0 if dry_run else 1)


@pytest.mark.usefixtures("actions_fs", "harvest_config_file")
def test_build_work_list_saves_nothing_when_nomad_has_nothing_new(
    tmp_path, topo_in_nomad
):
    _plan(tmp_path)
    writes = len(_writes(topo_in_nomad))

    _plan(tmp_path)

    assert len(_writes(topo_in_nomad)) == writes


# Work list text: Galaxy rejects an upload whose first lines look like HTML
# (`check_html` in galaxy/util/checkers.py), so no `<` may reach the file.

# The tags Galaxy's check looks for, in a Zenodo description.
HTML_DESCRIPTIONS = [
    '<p>See <a href="https://doi.org/10.1/x">the paper</a>.</p>',
    '<iframe src="https://example.org/viewer"></iframe>',
    '<FrameSet cols="50%"></FrameSet>',
    '<meta charset="utf-8"><p>Pasted</p>',
    "<script>alert(1)</script>",
]


@pytest.mark.parametrize("description", HTML_DESCRIPTIONS)
def test_work_list_text_has_no_html(description):
    content = {"records": [{"title": "a < b", "description_html": description}]}

    text = work_list_text(content)

    assert "<" not in text
    assert json.loads(text) == content


@pytest.mark.parametrize(
    "content",
    [{}, {"records": []}, {"records": [{"description_html": ""}]}, {"title": "µm > 1"}],
)
def test_work_list_text_without_html_is_plain_json(content):
    assert work_list_text(content) == json.dumps(content, indent=2)


@pytest.mark.usefixtures("actions_fs", "harvest_config_file")
def test_work_lists_sent_to_galaxy_have_no_html(tmp_path):
    # The fake Zenodo descriptions are HTML (`<p>`), as on Zenodo.
    run_list = Path(_plan(tmp_path).work_list_path)
    assert "<" not in run_list.read_text()
    content = json.loads(run_list.read_text())
    record = content["records"][0]
    record["description_html"] = HTML_DESCRIPTIONS[0]
    run_list.write_text(json.dumps(content))

    batch = ActivityEnvironment().run(
        prepare_batch,
        PrepareBatchInput(
            run_dir=str(run_list.parent),
            folder="batch-001",
            user_id="u1",
            run_id="run-1-b1",
            record_ids=[record["record_id"]],
        ),
    )

    text = Path(batch.work_list_path).read_text()
    assert "<" not in text
    assert json.loads(text)["records"][0]["description_html"] == HTML_DESCRIPTIONS[0]


# Galaxy round trip (against the local fake Galaxy server)


def _work_list(run_dir: Path, run_id: str = "run-1") -> Path:
    path = run_dir / WORK_LIST_FILE
    path.write_text(json.dumps({"schema_version": 1, "run_id": run_id, "records": []}))
    return path


def test_run_galaxy_activity(tmp_path, galaxy_config):
    path = _work_list(tmp_path)

    result = ActivityEnvironment().run(
        run_galaxy, RunGalaxyInput(work_list_path=str(path), run_id="run-1")
    )

    assert (result.history_id, result.invocation_id) == ("hist-1", "inv-1")
    assert galaxy_config.uploaded == path.read_bytes()
    assert galaxy_config.history_payload["name"] == "zenodo-harvest-run-1"
    payload = galaxy_config.invocation_payload
    # Work list, LLM on (default) and the config's model, by label.
    assert payload["inputs_by"] == "name"
    assert payload["inputs"] == {
        "work list": {"src": "hda", "id": "in-1"},
        "use llm": True,
        "llm model": "mistral-medium-3.5-e-infra.cz",
    }
    assert result.llm == "mistral-medium-3.5-e-infra.cz"
    assert ("POST", "/api/workflows/wf-1/invocations") in galaxy_config.requests


def _run_galaxy_llm(**form) -> tuple:
    """Run run_galaxy with these form values; its result and LLM note."""
    path = _work_list(Path(form.pop("run_dir")))
    result = ActivityEnvironment().run(
        run_galaxy, RunGalaxyInput(work_list_path=str(path), run_id="run-1", **form)
    )
    return result, result.llm


def _parameter_inputs(galaxy) -> dict:
    return {
        k: v for k, v in galaxy.invocation_payload["inputs"].items() if k != "work list"
    }


def test_llm_model_from_the_form(tmp_path, galaxy_config):
    _, llm = _run_galaxy_llm(run_dir=tmp_path, llm_model="gemma-3-27b-llmlb-freiburg")

    assert _parameter_inputs(galaxy_config) == {
        "use llm": True,
        "llm model": "gemma-3-27b-llmlb-freiburg",
    }
    assert llm == "gemma-3-27b-llmlb-freiburg"


def test_llm_off_in_the_form(tmp_path, galaxy_config):
    _, llm = _run_galaxy_llm(run_dir=tmp_path, use_llm=False)

    assert _parameter_inputs(galaxy_config) == {"use llm": False}
    assert llm == "off (form)"


def test_empty_form_model_uses_the_config(tmp_path, galaxy_config, harvest_config_file):
    content = json.loads(harvest_config_file.read_text())
    harvest_config_file.write_text(json.dumps(content | {"llm_model": "config-model"}))

    _, llm = _run_galaxy_llm(run_dir=tmp_path, llm_model="")

    assert _parameter_inputs(galaxy_config) == {
        "use llm": True,
        "llm model": "config-model",
    }
    assert llm == "config-model"


def test_model_is_sent_without_a_check(tmp_path, galaxy_config):
    # The Action does not ask Galaxy for its models; LLM Hub falls back itself.
    _, llm = _run_galaxy_llm(run_dir=tmp_path, llm_model="no-such-model")

    assert _parameter_inputs(galaxy_config) == {
        "use llm": True,
        "llm model": "no-such-model",
    }
    assert llm == "no-such-model"
    assert not [r for r in galaxy_config.requests if r[1].endswith("/build")]


def test_galaxy_needs_api_key(tmp_path, galaxy_config, monkeypatch):
    monkeypatch.delenv("GALAXY_API_KEY")
    path = _work_list(tmp_path)

    with pytest.raises(ApplicationError, match="GALAXY_API_KEY") as error:
        ActivityEnvironment().run(
            run_galaxy, RunGalaxyInput(work_list_path=str(path), run_id="run-1")
        )
    assert error.value.non_retryable
    assert galaxy_config.requests == []


def test_worker_key_is_not_sent_to_the_form_galaxy(
    tmp_path, galaxy_config, harvest_config_file
):
    path = _work_list(tmp_path)
    # The config names another Galaxy; the form's one gets no worker key.
    content = json.loads(harvest_config_file.read_text())
    harvest_config_file.write_text(
        json.dumps(content | {"galaxy_url": "https://usegalaxy.eu"})
    )

    with pytest.raises(ApplicationError, match="only sent to the harvest config"):
        ActivityEnvironment().run(
            run_galaxy,
            RunGalaxyInput(
                work_list_path=str(path), run_id="run-1", galaxy_url=galaxy_config.url
            ),
        )
    assert galaxy_config.requests == []


def test_galaxy_key_from_the_form_wins(tmp_path, galaxy_config):
    path = _work_list(tmp_path)

    ActivityEnvironment().run(
        run_galaxy,
        RunGalaxyInput(
            work_list_path=str(path), run_id="run-1", galaxy_api_key="form-key"
        ),
    )

    assert galaxy_config.api_keys == {"form-key"}


@pytest.mark.parametrize(
    "case",
    [
        # Not ended yet: the known jobs are `ok`, but Galaxy is still making jobs.
        ("ready", "ok", False, "ready", None),
        ("new", "ok", False, "new", None),
        ("scheduled", "running", False, "running", None),
        ("scheduled", {"ok": 2, "queued": 25}, False, "running", None),
        ("scheduled", {}, False, "running", None),
        ("scheduled", "ok", True, "ok", "out-1"),
        ("scheduled", {"ok": 3, "skipped": 1}, True, "ok", "out-1"),
        ("completed", "ok", True, "ok", "out-1"),
        ("completed", {}, True, "ok", "out-1"),
        # Failed and paused jobs end the run too.
        ("scheduled", {"ok": 2, "error": 1, "paused": 4}, True, "partial", "out-1"),
        ("completed", "paused", True, "partial", "out-1"),
        ("failed", "ok", True, "error", None),
        ("cancelled", "running", True, "error", None),
        ("cancelling", "running", False, "cancelling", None),
        # Paused jobs while scheduling: stuck, unless a job is still active.
        ("ready", {"ok": 24, "error": 59, "paused": 59}, False, "stuck", None),
        ("ready", {"paused": 3, "running": 1}, False, "ready", None),
        ("ready", {"ok": 3, "error": 1}, False, "ready", None),
    ],
)
def test_poll_galaxy_activity(galaxy_config, case):
    invocation_state, job_states, done, state, manifest_id = case
    galaxy_config.invocation_states = [invocation_state]
    galaxy_config.job_states = [job_states]

    result = ActivityEnvironment().run(
        poll_galaxy, PollGalaxyInput(invocation_id="inv-1")
    )

    assert (result.done, result.state) == (done, state)
    if manifest_id:  # an ended run: its outputs can be collected
        outputs = _collect(partial=state == "partial")
        assert outputs["manifest"] == manifest_id


def _collect(partial: bool, names: list[str] | None = None) -> dict[str, str]:
    return (
        ActivityEnvironment()
        .run(
            collect_galaxy_outputs,
            CollectGalaxyOutputsInput(
                invocation_id="inv-1", partial=partial, names=names
            ),
        )
        .outputs
    )


def test_poll_galaxy_only_checks_the_status(galaxy_config):
    """A poll stays quick: no job or dataset requests, even when the run ended."""
    galaxy_config.job_states = [{"ok": 2, "error": 1}]

    result = ActivityEnvironment().run(
        poll_galaxy, PollGalaxyInput(invocation_id="inv-1")
    )

    assert (result.done, result.state) == (True, "partial")
    assert [path for _, path in galaxy_config.requests] == [
        "/api/invocations/inv-1",
        "/api/invocations/inv-1/jobs_summary",
    ]


def test_poll_galaxy_waits_until_all_jobs_exist(galaxy_config):
    galaxy_config.invocation_states = ["ready", "scheduled", "scheduled"]
    galaxy_config.job_states = [{"ok": 2}, {"ok": 2, "running": 26}, {"ok": 28}]

    polls = [
        ActivityEnvironment().run(poll_galaxy, PollGalaxyInput(invocation_id="inv-1"))
        for _ in range(3)
    ]

    assert [(p.done, p.state) for p in polls] == [
        (False, "ready"),
        (False, "running"),
        (True, "ok"),
    ]


def test_collect_galaxy_outputs_keeps_only_finished_ones(galaxy_config):
    """Galaxy makes the outputs of a paused step; they are left out."""
    galaxy_config.job_states = [{"ok": 2, "error": 1, "paused": 1}]
    galaxy_config.invocation_outputs |= {"results": {"id": "out-2", "src": "hda"}}
    galaxy_config.invocation_collections = {"projects": {"id": "coll-1"}}
    galaxy_config.dataset_states = {"out-2": "paused"}
    galaxy_config.collection_states = {"coll-1": "new"}

    assert _collect(partial=True) == {"manifest": "out-1", "out_file1": "out-1"}


@pytest.mark.parametrize("partial", [True, False])
def test_collect_galaxy_outputs_checks_only_the_named_ones(galaxy_config, partial):
    """A large run has one tool output per raw file; only the used ones are read."""
    galaxy_config.job_states = [{"ok": 5, "error": 1}]
    galaxy_config.invocation_outputs |= {"summary": {"id": "out-2", "src": "hda"}}
    galaxy_config.invocation_collections = {
        "projects": {"id": "coll-1"},
        "logs": {"id": "coll-2"},
    }

    outputs = _collect(partial=partial, names=["manifest", "results", "projects"])

    assert outputs == {"manifest": "out-1", "projects": "coll-1"}
    read = [path for _, path in galaxy_config.requests]
    assert "/api/datasets/out-2" not in read
    assert not any(path.startswith("/api/dataset_collections/coll-2") for path in read)


def test_collect_galaxy_outputs_without_names_returns_all(galaxy_config):
    galaxy_config.invocation_outputs |= {"summary": {"id": "out-2", "src": "hda"}}

    assert _collect(partial=False) == {
        "manifest": "out-1",
        "out_file1": "out-1",
        "summary": "out-2",
    }


def test_collect_galaxy_outputs_keeps_finished_collections(galaxy_config):
    galaxy_config.job_states = [{"ok": 5, "error": 1}]
    galaxy_config.invocation_collections = {"projects": {"id": "coll-1"}}

    assert _collect(partial=True)["projects"] == "coll-1"


def _fetch(run_dir: Path, results_dataset_id: str | None = None):
    return ActivityEnvironment().run(
        fetch_manifest,
        FetchManifestInput(
            run_dir=str(run_dir),
            user_id="u1",
            work_list_path=str(run_dir / WORK_LIST_FILE),
            manifest_dataset_id="out-1",
            results_dataset_id=results_dataset_id,
        ),
    )


def test_fetch_manifest_detects_placeholder(tmp_path, galaxy_config):
    galaxy_config.uploaded = _work_list(tmp_path).read_bytes()  # echoed back

    result = _fetch(tmp_path)

    assert result.placeholder is True
    assert Path(result.manifest_path) == tmp_path / MANIFEST_FILE
    assert result.results_path is None


def test_fetch_manifest_real_output(tmp_path, galaxy_config, caplog):
    _work_list(tmp_path)
    galaxy_config.output = json.dumps({"run_id": "run-1", "files": []}).encode()
    galaxy_config.results = b'{"run_id": "run-1"}'

    with caplog.at_level("INFO"):
        result = _fetch(tmp_path, results_dataset_id="out-2")

    assert result.placeholder is False
    assert "Galaxy manifest for run run-1: 0 files (none)" in caplog.text
    assert "results: yes" in caplog.text
    assert json.loads(Path(result.manifest_path).read_text())["files"] == []
    assert Path(result.results_path) == tmp_path / RESULTS_FILE
    assert Path(result.results_path).read_bytes() == galaxy_config.results


def test_fetch_manifest_logs_a_summary(tmp_path, galaxy_config, caplog):
    _work_list(tmp_path)
    files = [{"action": a} for a in ("process", "process", "skipped", "already_known")]
    manifest = {"run_id": "run-1", "tool_version": "0.1", "files": files}
    galaxy_config.output = json.dumps(manifest).encode()

    with caplog.at_level("INFO"):
        _fetch(tmp_path)

    assert (
        "Galaxy manifest for run run-1: 4 files (1 already_known, 2 process, "
        "1 skipped), tool_version 0.1; results: no"
    ) in caplog.text


def test_fetch_manifest_rejects_other_run(tmp_path, galaxy_config):
    _work_list(tmp_path)
    galaxy_config.output = json.dumps({"run_id": "another-run"}).encode()

    with pytest.raises(ApplicationError, match="another-run") as error:
        _fetch(tmp_path, results_dataset_id="out-2")
    assert error.value.non_retryable
    assert ("GET", "/api/datasets/out-2/display") not in galaxy_config.requests


# First record of the recorded Zenodo search (on every work list).
CID, RECORD = "10843652", "10843653"


def _galaxy_outputs(run_id: str) -> tuple[bytes, bytes]:
    """A manifest with one converted raw file, and its results."""
    manifest = {
        "schema_version": 1,
        "run_id": run_id,
        "tool_version": "0.1",
        "archives": [
            {
                "concept_record_id": CID,
                "record_id": RECORD,
                "key": "d.zip",
                "md5": "zip-md5",
                "status": "extracted",
            }
        ],
        "files": [
            {
                "concept_record_id": CID,
                "record_id": RECORD,
                "source": "archive",
                "archive_key": "d.zip",
                "path": "d/a.sxm",
                "size": 1,
                "sha256": "sha-a",
                "role": "raw",
                "action": "process",
            }
        ],
    }
    results = {
        "schema_version": 1,
        "run_id": run_id,
        "files": [{"sha256": "sha-a", "status": "success", "nexus_path": "a/a.nxs"}],
    }
    return json.dumps(manifest).encode(), json.dumps(results).encode()


def _project_zip() -> bytes:
    """A project zip as Galaxy builds it: one folder per raw file."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a/a.nxs", b"nexus")
        archive.writestr("a/a.sxm", b"raw")
        archive.writestr("a/eln_data.yaml", b"eln")
    return buffer.getvalue()


def test_fetch_projects_activity(tmp_path, galaxy_config):
    galaxy_config.collections = {"coll-1": {"101": b"zip-1", "102": b"zip-2"}}

    result = ActivityEnvironment().run(
        fetch_projects,
        FetchProjectsInput(run_dir=str(tmp_path), collection_id="coll-1"),
    )

    folder = tmp_path / PROJECTS_DIR
    assert result.zip_paths == {
        "101": str(folder / "101.zip"),
        "102": str(folder / "102.zip"),
    }
    assert (folder / "102.zip").read_bytes() == b"zip-2"


def test_fetch_projects_rejects_bad_identifier(tmp_path, galaxy_config):
    galaxy_config.collections = {"coll-1": {"../101": b"zip"}}

    with pytest.raises(ApplicationError, match="not a Zenodo record ID") as error:
        ActivityEnvironment().run(
            fetch_projects,
            FetchProjectsInput(run_dir=str(tmp_path), collection_id="coll-1"),
        )
    assert error.value.non_retryable


def _project_inputs(tmp_path, *record_ids: str) -> CreateProjectsInput:
    """A work list with these records (101 without DOI) and a zip for each."""
    records = [
        {
            "record_id": record_id,
            "concept_record_id": "100",
            "version_doi": None
            if record_id == "101"
            else f"10.5281/zenodo.{record_id}",
        }
        for record_id in record_ids
    ]
    work_list = tmp_path / WORK_LIST_FILE
    work_list.write_text(json.dumps({"run_id": "run-1", "records": records}))
    zip_paths = {}
    for record_id in record_ids:
        path = tmp_path / f"{record_id}.zip"
        path.write_bytes(_project_zip())
        zip_paths[record_id] = str(path)
    raw_files = [
        {
            "concept_record_id": "100",
            "record_id": record_id,
            "source": "loose",
            "path": "a.sxm",
            "size": 3,
            "sha256": f"sha-{record_id}",
            "role": "raw",
            "action": "process",
        }
        for record_id in record_ids
    ]
    manifest = {"schema_version": 1, "run_id": "run-1", "tool_version": "0.1"}
    (tmp_path / MANIFEST_FILE).write_text(json.dumps(manifest | {"files": raw_files}))
    results = [
        {"sha256": f"sha-{r}", "status": "success", "nexus_path": "a/a.nxs"}
        for r in record_ids
    ]
    (tmp_path / RESULTS_FILE).write_text(
        json.dumps({"schema_version": 1, "run_id": "run-1", "files": results})
    )
    return CreateProjectsInput(
        work_list_path=str(work_list),
        manifest_path=str(tmp_path / MANIFEST_FILE),
        results_path=str(tmp_path / RESULTS_FILE),
        user_id="u1",
        zip_paths=zip_paths,
    )


def test_create_projects_activity(tmp_path, nomad_config, fake_zenodo):
    result = ActivityEnvironment().run(
        create_projects, _project_inputs(tmp_path, "101", "102")
    )

    # Both versions of concept 100 go into one project, zenodo_100.
    assert result.upload_ids == {"101": "up-1", "102": "up-1"}
    assert (result.created, result.left_out) == (["101"], {})
    project = nomad_config.projects["up-1"]
    assert project["upload_name"] == "zenodo_100"
    metadata = json.loads(project["files"]["nomad.json"])
    # No DOI: the record page on the configured Zenodo (the fake server here).
    assert metadata["references"] == [
        f"{fake_zenodo.url}/records/101",
        "https://doi.org/10.5281/zenodo.102",
    ]
    # Both versions have a/a.nxs, so the later one's entry metadata is kept.
    entry = metadata["entries"]["a/a.nxs"]
    assert entry["external_id"] == "zenodo:100:sha256:sha-102"
    assert entry["references"][-1] == f"{fake_zenodo.url}/records/102/files/a.sxm"
    assert "zenodo_101/zenodo_harvest.json" in project["files"]
    assert "10.5281_zenodo.102/zenodo_harvest.json" in project["files"]
    assert set(nomad_config.auth_headers) == {"Bearer test-pat"}


def test_create_projects_adds_to_an_existing_project(tmp_path, nomad_config):
    nomad_config.projects = {  # holds version 100; the run adds version 102
        "old": {
            "upload_name": "zenodo_100",
            "published": False,
            "files": {"nomad.json": b'{"references": ["https://doi.org/x"]}'},
        }
    }

    result = ActivityEnvironment().run(
        create_projects, _project_inputs(tmp_path, "102")
    )

    assert (result.upload_ids, result.created) == ({"102": "old"}, [])
    metadata = json.loads(nomad_config.projects["old"]["files"]["nomad.json"])
    assert metadata["references"] == [
        "https://doi.org/x",
        "https://doi.org/10.5281/zenodo.102",
    ]


def test_create_projects_leaves_out_records_over_the_limit(tmp_path, nomad_config):
    from nomad.config import config  # noqa: PLC0415

    nomad_config.projects = {
        f"u{i}": {"upload_name": f"zenodo_{i}", "published": False}
        for i in range(project_limit(config.services.upload_limit))
    }

    result = ActivityEnvironment().run(
        create_projects, _project_inputs(tmp_path, "101", "102", "103")
    )

    assert result.created == []
    assert result.left_out == dict.fromkeys(("101", "102", "103"), "project_limit")
    assert _writes(nomad_config) == []


def test_create_projects_follows_a_lower_upload_limit(
    tmp_path, nomad_config, monkeypatch
):
    from nomad.config import config  # noqa: PLC0415

    monkeypatch.setattr(config.services, "upload_limit", 3)  # 2 harvest projects
    nomad_config.projects = {
        f"u{i}": {"upload_name": f"zenodo_{i}", "published": False} for i in range(2)
    }

    result = ActivityEnvironment().run(
        create_projects, _project_inputs(tmp_path, "101")
    )

    assert result.created == []
    assert result.left_out == {"101": "project_limit"}
    assert _writes(nomad_config) == []


def test_create_projects_needs_pat(tmp_path, nomad_config, monkeypatch):
    monkeypatch.delenv("NOMAD_PAT")

    with pytest.raises(ApplicationError, match="NOMAD_PAT") as error:
        ActivityEnvironment().run(create_projects, _project_inputs(tmp_path, "101"))
    assert error.value.non_retryable
    assert _writes(nomad_config) == []


def test_create_projects_rejects_unknown_record(tmp_path, nomad_config):
    data = _project_inputs(tmp_path, "101")
    data.zip_paths["999"] = data.zip_paths["101"]

    with pytest.raises(ApplicationError, match="not in the work list") as error:
        ActivityEnvironment().run(create_projects, data)
    assert error.value.non_retryable


def test_merge_state_activity(tmp_path, actions_fs, harvest_config_file, fake_nomad):
    from nomad_eosc_galaxy_actions.actions.zenodo_harvest.state_store import StateStore  # noqa: PLC0415

    manifest, results = _galaxy_outputs("run-1")
    (tmp_path / MANIFEST_FILE).write_bytes(manifest)
    (tmp_path / RESULTS_FILE).write_bytes(results)

    summary = ActivityEnvironment().run(
        merge_state,
        MergeStateInput(
            manifest_path=str(tmp_path / MANIFEST_FILE),
            results_path=str(tmp_path / RESULTS_FILE),
            user_id="u1",
        ),
    )

    assert (summary.success, summary.archives_resolved) == (1, 1)
    with StateStore(_state(actions_fs)) as store:
        assert store.known_sha256(CID) == ["sha-a"]
        assert store.is_archive_resolved(CID, "zip-md5")
    # The state is saved in the user's state project.
    (state_project,) = fake_nomad.projects.values()
    assert state_project["upload_name"] == STATE_PROJECT
    assert state_project["files"][STATE_FILE] == _state(actions_fs).read_bytes()


def test_state_project_wins_over_the_local_copy(
    tmp_path, actions_fs, harvest_config_file, fake_nomad
):
    """A second worker (or a lost local folder) still sees the saved state."""
    manifest, results = _galaxy_outputs("run-1")
    (tmp_path / MANIFEST_FILE).write_bytes(manifest)
    (tmp_path / RESULTS_FILE).write_bytes(results)
    data = MergeStateInput(
        manifest_path=str(tmp_path / MANIFEST_FILE),
        results_path=str(tmp_path / RESULTS_FILE),
        user_id="u1",
    )
    ActivityEnvironment().run(merge_state, data)
    saved = _state(actions_fs).read_bytes()
    _state(actions_fs).write_text("{}")  # a stale local copy

    activities_module._pull_state(activities_module._harvest_config(), "u1")

    assert _state(actions_fs).read_bytes() == saved


@pytest.mark.parametrize(
    "results",
    [
        b'{"schema_version": 2, "run_id": "run-1"}',  # unknown layout
        b'{"schema_version": 1, "run_id": "run-2"}',  # another run
    ],
)
def test_merge_state_rejects_bad_outputs(
    tmp_path, actions_fs, harvest_config_file, results
):
    (tmp_path / MANIFEST_FILE).write_bytes(_galaxy_outputs("run-1")[0])
    (tmp_path / RESULTS_FILE).write_bytes(results)

    with pytest.raises(ApplicationError, match="Cannot merge") as error:
        ActivityEnvironment().run(
            merge_state,
            MergeStateInput(
                manifest_path=str(tmp_path / MANIFEST_FILE),
                results_path=str(tmp_path / RESULTS_FILE),
                user_id="u1",
            ),
        )
    assert error.value.non_retryable


@pytest.mark.asyncio
async def test_form_values_replace_the_harvest_config(
    actions_fs, galaxy_config, harvest_config_file
):
    content = json.loads(harvest_config_file.read_text())
    harvest_config_file.write_text(json.dumps(content | {"galaxy_workflow_id": ""}))

    result = await _run_workflow(
        f"zenodo-harvest-{uuid.uuid4()}",
        galaxy_workflow_id="wf-form",
        raw_extensions=["SXM"],
    )

    assert result["galaxy"]["status"] == "ok"  # not galaxy_not_configured
    paths = [path for _, path in galaxy_config.requests]
    assert "/api/workflows/wf-form/invocations" in paths
    assert galaxy_config.work_lists[0]["raw_extensions"] == [".sxm"]
    run_config = json.loads((Path(result["run_dir"]) / RUN_CONFIG_FILE).read_text())
    assert run_config["harvest_config"]["galaxy_workflow_id"] == "wf-form"


@pytest.mark.asyncio
@pytest.mark.usefixtures("actions_fs", "nomad_config")
async def test_form_servers_are_used_in_every_step(
    fake_galaxy, fake_zenodo, harvest_config_file, monkeypatch
):
    # The config's servers refuse connections: every step must use the form's.
    content = json.loads(harvest_config_file.read_text())
    dead = "http://127.0.0.1:9"
    harvest_config_file.write_text(
        json.dumps(content | {"zenodo_url": dead, "galaxy_url": dead})
    )
    monkeypatch.setenv("ZENODO_TOKEN", "worker-token")
    _real_galaxy(fake_galaxy)

    result = await _run_workflow(
        f"zenodo-harvest-{uuid.uuid4()}",
        dry_run=False,
        zenodo_url=fake_zenodo.url,
        galaxy_url=fake_galaxy.url,
        galaxy_api_key="form-key",
    )

    assert result["galaxy"]["placeholder"] is False
    assert result["nomad"]["status"] == "ok"  # zips fetched, projects created
    assert fake_galaxy.api_keys == {"form-key"}
    assert set(fake_zenodo.auth_headers) == {None}
    run_config = json.loads((Path(result["run_dir"]) / RUN_CONFIG_FILE).read_text())
    assert run_config["harvest_config"]["galaxy_url"] == fake_galaxy.url


@pytest.mark.asyncio
async def test_workflow_galaxy_round_trip(actions_fs, galaxy_config):
    galaxy_config.job_states = ["running", "running", "ok"]  # needs two sleeps
    workflow_id = f"zenodo-harvest-{uuid.uuid4()}"

    result = await _run_workflow(workflow_id)

    # Two planned records, one record per work list (the default): two batches.
    assert result["galaxy"] == {
        "status": "ok",
        "batches": 2,
        "failed": 0,
        "history_ids": ["hist-1", "hist-1"],
        "placeholder": True,
    }
    assert [w["run_id"] for w in galaxy_config.work_lists] == [
        f"{workflow_id}-batch-001",
        f"{workflow_id}-batch-002",
    ]
    assert [len(w["records"]) for w in galaxy_config.work_lists] == [1, 1]
    run_dir = Path(result["run_dir"])
    for batch in result["batches"]:
        manifest = json.loads(Path(batch["galaxy"]["manifest_path"]).read_text())
        sent = run_dir / batch["folder"] / WORK_LIST_FILE
        assert manifest == json.loads(sent.read_text())  # the placeholder's echo
    summary = "/api/invocations/inv-1/jobs_summary"
    polls = [r for r in galaxy_config.requests if r[1] == summary]
    assert len(polls) == 4  # noqa: PLR2004  (3 for the first batch, 1 for the second)
    assert result["nomad"] == {"status": "skipped", "reason": "placeholder"}
    assert result["merge"] == {"status": "skipped", "reason": "placeholder"}


def _real_galaxy(galaxy, raw_files: dict | None = None) -> None:
    """Let the fake Galaxy convert like the real workflow, per work list.

    `raw_files` maps record ID → (sha256, path) of its one raw file; by
    default only the first record has one. A file in the record's
    `known_sha256` is skipped as already known; only records with a
    converted file get a project zip.
    """
    raw_files = raw_files or {RECORD: ("sha-a", "d/a.sxm")}

    def respond(work_list: dict) -> None:
        archives, files, results, zips = [], [], [], {}
        for record in work_list["records"]:
            record_id = record["record_id"]
            if record_id not in raw_files:
                continue
            sha256, path = raw_files[record_id]
            known = sha256 in record["known_sha256"]
            ids = {
                "concept_record_id": record["concept_record_id"],
                "record_id": record_id,
            }
            md5 = "zip-md5" if record_id == RECORD else f"zip-{record_id}"
            archives.append(ids | {"key": "d.zip", "md5": md5, "status": "extracted"})
            files.append(
                ids
                | {
                    "source": "archive",
                    "archive_key": "d.zip",
                    "path": path,
                    "size": 1,
                    "sha256": sha256,
                    "role": "raw",
                    "action": "already_known" if known else "process",
                }
            )
            if not known:
                results.append(
                    {"sha256": sha256, "status": "success", "nexus_path": "a/a.nxs"}
                )
                zips[record_id] = _project_zip()
        run = {"schema_version": 1, "run_id": work_list["run_id"]}
        manifest = run | {"tool_version": "0.1", "archives": archives, "files": files}
        galaxy.output = json.dumps(manifest).encode()
        galaxy.results = json.dumps(run | {"files": results}).encode()
        galaxy.collections = {"coll-1": zips}

    galaxy.on_invoke = respond
    galaxy.invocation_outputs |= {"results": {"id": "out-2", "src": "hda"}}
    galaxy.invocation_collections = {"projects": {"id": "coll-1", "src": "hdca"}}


@pytest.mark.asyncio
async def test_workflow_creates_projects_and_merges(
    actions_fs, nomad_config, fake_galaxy
):
    from nomad_eosc_galaxy_actions.actions.zenodo_harvest.state_store import StateStore  # noqa: PLC0415

    workflow_id = f"zenodo-harvest-{uuid.uuid4()}"
    _real_galaxy(fake_galaxy)

    result = await _run_workflow(workflow_id, dry_run=False)

    assert result["galaxy"]["placeholder"] is False
    assert result["nomad"] == {
        "status": "ok",
        "upload_ids": {RECORD: "up-1"},
        "created": [RECORD],
        "left_out": {},
    }
    assert result["merge"] == {
        "status": "ok",
        "success": 1,
        "failed": 0,
        "archives_resolved": 1,
        "archives_unresolved": 0,
        "retried": 0,
        "records_left_out": 0,
    }
    project = nomad_config.projects["up-1"]
    assert project["upload_name"] == f"zenodo_{CID}"
    files = project["files"]
    assert "a/a.nxs" in files
    assert json.loads(files["nomad.json"])["references"] == [
        "https://doi.org/10.5061/dryad.1g1jwsv49"
    ]
    harvest = json.loads(files["10.5061_dryad.1g1jwsv49/zenodo_harvest.json"])
    assert harvest["zenodo"]["record_id"] == RECORD
    assert harvest["files"] == [
        {
            "raw_path": "d/a.sxm",
            "raw_sha256": "sha-a",
            "nexus_path": "a/a.nxs",
            "nexus_sha256": hashlib.sha256(b"nexus").hexdigest(),
        }
    ]
    with StateStore(_state(actions_fs)) as store:
        assert store.snapshot()["files"][CID]["sha-a"]["upload_id"] == "up-1"
    report = json.loads(Path(result["report_path"]).read_text())
    assert report["records"][0]["upload_id"] == "up-1"
    assert report["failed_files"] == []


@pytest.mark.asyncio
async def test_every_written_file_has_its_schema_version(
    actions_fs, nomad_config, fake_galaxy
):
    from nomad_eosc_galaxy_actions.actions.zenodo_harvest import state_store  # noqa: PLC0415

    workflow_id = f"zenodo-harvest-{uuid.uuid4()}"
    _real_galaxy(fake_galaxy)

    result = await _run_workflow(workflow_id, dry_run=False)

    run_dir = Path(result["run_dir"])
    versions = {
        RUN_CONFIG_FILE: RUN_CONFIG_SCHEMA_VERSION,
        CANDIDATES_FILE: CANDIDATES_SCHEMA_VERSION,
        WORK_LIST_FILE: WORK_LIST_SCHEMA_VERSION,
        SKIPPED_FILES_FILE: SKIPPED_FILES_SCHEMA_VERSION,
        DUPLICATES_FILE: DUPLICATES_SCHEMA_VERSION,
        REPORT_FILE: REPORT_SCHEMA_VERSION,
    }
    batch_files = (WORK_LIST_FILE, DUPLICATES_FILE)
    for name, version in versions.items():
        folder = run_dir / "batch-001" if name in batch_files else run_dir
        content = json.loads((folder / name).read_text())
        assert content["schema_version"] == version, name
    assert json.loads((run_dir / WORK_LIST_FILE).read_text())["schema_version"] == (
        WORK_LIST_SCHEMA_VERSION
    )
    with state_store.StateStore(_state(actions_fs)) as store:
        assert store.schema_version == state_store.STATE_SCHEMA_VERSION


@pytest.mark.asyncio
async def test_secrets_from_the_form_are_never_written(
    actions_fs, nomad_config, fake_galaxy, fake_zenodo, caplog
):
    workflow_id = f"zenodo-harvest-{uuid.uuid4()}"
    _real_galaxy(fake_galaxy)
    secrets = {"galaxy_api_key": "form-key-123", "zenodo_token": "form-token-456"}

    with caplog.at_level("DEBUG"):
        result = await _run_workflow(workflow_id, dry_run=False, **secrets)

    assert result["nomad"]["created"] == [RECORD]
    assert fake_galaxy.api_keys == {"form-key-123"}  # not the worker's test-key
    assert set(fake_zenodo.auth_headers) == {"Bearer form-token-456"}
    sent_to_galaxy = (
        json.dumps(
            [fake_galaxy.history_payload, fake_galaxy.invocation_payload]
        ).encode()
        + fake_galaxy.uploaded
    )
    written = [p.read_bytes() for p in actions_fs.rglob("*") if p.is_file()]
    for secret in secrets.values():
        assert secret.encode() not in sent_to_galaxy
        assert not any(secret.encode() in content for content in written)
        assert secret not in caplog.text
        assert secret not in json.dumps(result)


@pytest.mark.asyncio
async def test_raw_file_already_in_a_project_is_skipped(
    actions_fs, nomad_config, fake_galaxy, caplog
):
    first = f"zenodo-harvest-{uuid.uuid4()}"
    _real_galaxy(fake_galaxy)
    await _run_workflow(first, dry_run=False)
    second = f"zenodo-harvest-{uuid.uuid4()}"

    with caplog.at_level("INFO"):
        result = await _run_workflow(second, dry_run=False)

    run_dir = Path(result["run_dir"])
    work_list = json.loads((run_dir / WORK_LIST_FILE).read_text())
    # Galaxy is told for every record, not only for the record it came from.
    assert all("sha-a" in r["known_sha256"] for r in work_list["records"])
    assert "Raw file d/a.sxm (sha256 sha-a) is already in NOMAD project up-1" in (
        caplog.text
    )
    report = json.loads(Path(result["report_path"]).read_text())
    [duplicate] = [f for f in report["skipped_files"] if f["reason"] == "duplicate"]
    assert (duplicate["key"], duplicate["upload_id"]) == ("d/a.sxm", "up-1")
    names = [p["upload_name"] for p in nomad_config.projects.values()]
    assert names == [f"zenodo_{CID}", STATE_PROJECT]  # no second harvest project


@pytest.mark.asyncio
async def test_duplicates_allowed_or_from_another_user(
    actions_fs, nomad_config, fake_galaxy
):
    first = f"zenodo-harvest-{uuid.uuid4()}"
    _real_galaxy(fake_galaxy)
    await _run_workflow(first, dry_run=False)

    for user_id, inputs in (("u1", {"allow_duplicate_files": True}), ("u2", {})):
        run_dir = actions_fs / "plan" / user_id
        run_dir.mkdir(parents=True)
        _search(run_dir)
        ActivityEnvironment().run(
            build_work_list,
            BuildWorkListInput(
                run_dir=str(run_dir), user_id=user_id, run_id="r", **inputs
            ),
        )
        work_list = json.loads((run_dir / WORK_LIST_FILE).read_text())
        others = [r for r in work_list["records"] if r["concept_record_id"] != CID]
        assert others and not any("sha-a" in r["known_sha256"] for r in others)


# Batches: one work list and one Galaxy run per `records_per_work_list` records

# The first three records of the recorded search, each with one raw file.
SECOND, THIRD = "10443995", "22806339"
THREE_FILES = {
    RECORD: ("sha-a", "d/a.sxm"),
    SECOND: ("sha-b", "d/b.sxm"),
    THIRD: ("sha-c", "d/c.sxm"),
}


@pytest.mark.asyncio
async def test_each_record_is_its_own_galaxy_run(actions_fs, nomad_config, fake_galaxy):
    _real_galaxy(fake_galaxy, THREE_FILES)
    workflow_id = f"zenodo-harvest-{uuid.uuid4()}"

    result = await _run_workflow(workflow_id, dry_run=False)

    assert [w["record_id"] for wl in fake_galaxy.work_lists for w in wl["records"]] == [
        RECORD,
        SECOND,
    ]
    assert sorted(result["nomad"]["upload_ids"]) == [SECOND, RECORD]
    assert result["merge"]["success"] == 2  # noqa: PLR2004
    run_dir = Path(result["run_dir"])
    assert sorted(p.name for p in run_dir.glob("batch-*")) == ["batch-001", "batch-002"]
    assert (run_dir / "batch-002" / PROJECTS_DIR / f"{SECOND}.zip").is_file()
    report = json.loads(Path(result["report_path"]).read_text())
    assert [b["folder"] for b in report["batches"]] == ["batch-001", "batch-002"]
    text = (run_dir / REPORT_MARKDOWN_FILE).read_text()
    assert "| Galaxy | ok: 2 batches |" in text
    assert (
        f"| batch-002 | {SECOND} | hist-1 | mistral-medium-3.5-e-infra.cz | "
        "ok: 1 created, 0 reused, 0 left out |" in (text)
    )


@pytest.mark.asyncio
async def test_empty_field_sends_all_records_in_one_work_list(
    actions_fs, nomad_config, fake_galaxy
):
    _real_galaxy(fake_galaxy, THREE_FILES)

    result = await _run_workflow(
        f"zenodo-harvest-{uuid.uuid4()}", dry_run=False, records_per_work_list=None
    )

    [work_list] = fake_galaxy.work_lists
    assert [r["record_id"] for r in work_list["records"]] == [RECORD, SECOND]
    assert result["galaxy"]["batches"] == 1
    assert len(result["nomad"]["created"]) == 2  # noqa: PLR2004


@pytest.mark.asyncio
async def test_file_already_converted_in_the_run_is_a_duplicate(
    actions_fs, nomad_config, fake_galaxy
):
    # The same raw file is in both records.
    _real_galaxy(
        fake_galaxy, {RECORD: ("sha-a", "d/a.sxm"), SECOND: ("sha-a", "x.sxm")}
    )

    result = await _run_workflow(f"zenodo-harvest-{uuid.uuid4()}", dry_run=False)

    first, second = fake_galaxy.work_lists
    assert "sha-a" not in first["records"][0]["known_sha256"]
    assert "sha-a" in second["records"][0]["known_sha256"]  # read again per batch
    assert result["nomad"]["created"] == [RECORD]
    report = json.loads(Path(result["report_path"]).read_text())
    [duplicate] = [f for f in report["skipped_files"] if f["reason"] == "duplicate"]
    assert (duplicate["record_id"], duplicate["upload_id"]) == (SECOND, "up-1")


@pytest.mark.asyncio
async def test_failed_batch_does_not_stop_the_others(
    actions_fs, nomad_config, fake_galaxy
):
    _real_galaxy(fake_galaxy, THREE_FILES)
    convert = fake_galaxy.on_invoke

    def first_fails(work_list):
        convert(work_list)
        first = len(fake_galaxy.work_lists) == 1
        fake_galaxy.invocation_states = ["failed" if first else "scheduled"]

    fake_galaxy.on_invoke = first_fails
    workflow_id = f"zenodo-harvest-{uuid.uuid4()}"

    with pytest.raises(WorkflowFailureError):
        await _run_workflow(workflow_id, dry_run=False)

    assert [p["upload_name"] for p in nomad_config.projects.values()] == [
        "zenodo_10443994",
        STATE_PROJECT,
    ]
    with StateStore(_state(actions_fs)) as store:
        assert store.known_sha256("10443994") == ["sha-b"]
        assert store.known_sha256(CID) == []  # retried by the next run
    [report_path] = actions_fs.rglob(REPORT_FILE)
    report = json.loads(report_path.read_text())
    assert report["failure"]["step"] == "galaxy"
    assert report["failure"]["error"].startswith("1 of 2 batches failed; batch-001:")
    left_out = {r["record_id"]: r["left_out"] for r in report["records"]}
    assert left_out == {RECORD: "batch_failed", SECOND: None}
    assert not list(actions_fs.rglob(ACTIVE_RUN_FILE))


@pytest.mark.asyncio
async def test_batches_after_the_project_limit_are_skipped(
    actions_fs, nomad_config, fake_galaxy
):
    from nomad.config import config  # noqa: PLC0415

    nomad_config.projects = {
        f"u{i}": {"upload_name": f"zenodo_{i}", "published": False}
        for i in range(project_limit(config.services.upload_limit) - 1)
    }
    _real_galaxy(fake_galaxy, THREE_FILES)

    result = await _run_workflow(
        f"zenodo-harvest-{uuid.uuid4()}", max_records=3, dry_run=False
    )

    assert len(fake_galaxy.work_lists) == 2  # noqa: PLR2004  (the third is not sent)
    assert result["nomad"]["created"] == [RECORD]  # the last one allowed
    assert result["nomad"]["left_out"] == {
        SECOND: "project_limit",
        THIRD: "project_limit",
    }
    assert result["batches"][2] == {
        "folder": "batch-003",
        "records": [THIRD],
        "skipped": "project_limit",
    }


def _publish_requests(fake_nomad) -> list:
    return [r for r in fake_nomad.requests if r[1].endswith("/action/publish")]


def _published(fake_nomad) -> list[str]:
    return [p["upload_name"] for p in fake_nomad.projects.values() if p["published"]]


@pytest.mark.asyncio
async def test_workflow_does_not_publish_without_the_flag(
    actions_fs, nomad_config, fake_galaxy
):
    _real_galaxy(fake_galaxy)

    result = await _run_workflow(f"zenodo-harvest-{uuid.uuid4()}", dry_run=False)

    assert result["publish"] == {"status": "skipped", "reason": "off"}
    assert _publish_requests(nomad_config) == []
    [markdown] = actions_fs.rglob(REPORT_MARKDOWN_FILE)
    assert "| NOMAD publish | skipped (off) |" in markdown.read_text()


@pytest.mark.asyncio
async def test_workflow_publishes_the_projects_but_not_the_state(
    actions_fs, nomad_config, fake_galaxy
):
    _real_galaxy(fake_galaxy)

    result = await _run_workflow(
        f"zenodo-harvest-{uuid.uuid4()}", dry_run=False, publish=True
    )

    assert result["publish"] == {"status": "ok", "published": ["up-1"], "failed": {}}
    assert _published(nomad_config) == [f"zenodo_{CID}"]  # the state stays private
    [markdown] = actions_fs.rglob(REPORT_MARKDOWN_FILE)
    text = markdown.read_text()
    assert "| NOMAD publish | ok: 1 published, 0 not published |" in text
    assert "Projects not published" not in text


@pytest.mark.asyncio
async def test_workflow_dry_run_does_not_publish(actions_fs, nomad_config, fake_galaxy):
    _real_galaxy(fake_galaxy)

    result = await _run_workflow(
        f"zenodo-harvest-{uuid.uuid4()}", dry_run=True, publish=True
    )

    assert result["publish"] == {"status": "skipped", "reason": "dry_run"}
    assert _publish_requests(nomad_config) == []


@pytest.mark.asyncio
async def test_refused_publish_keeps_the_project_and_the_run(
    actions_fs, nomad_config, fake_galaxy
):
    from nomad_eosc_galaxy_actions.actions.zenodo_harvest.state_store import StateStore  # noqa: PLC0415

    _real_galaxy(fake_galaxy)
    reason = "Cannot publish an upload that failed processing."
    nomad_config.publish_refused = {"up-1": reason}

    result = await _run_workflow(
        f"zenodo-harvest-{uuid.uuid4()}", dry_run=False, publish=True
    )

    assert result["publish"] == {
        "status": "ok",
        "published": [],
        "failed": {"up-1": reason},
    }
    assert result["merge"]["status"] == "ok"
    assert _published(nomad_config) == []
    with StateStore(_state(actions_fs)) as store:
        assert store.known_sha256(CID) != []  # merged before the publish
    [markdown] = actions_fs.rglob(REPORT_MARKDOWN_FILE)
    text = markdown.read_text()
    assert "| NOMAD publish | ok: 0 published, 1 not published |" in text
    assert "## Projects not published\n\n| NOMAD upload ID | Reason |" in text
    assert f"| up-1 | {reason} |" in text


@pytest.mark.asyncio
async def test_workflow_dry_run_changes_nothing(actions_fs, nomad_config, fake_galaxy):
    from nomad_eosc_galaxy_actions.actions.zenodo_harvest.state_store import StateStore  # noqa: PLC0415

    workflow_id = f"zenodo-harvest-{uuid.uuid4()}"
    _real_galaxy(fake_galaxy)

    result = await _run_workflow(workflow_id, dry_run=True)

    assert result["nomad"] == {"status": "skipped", "reason": "dry_run"}
    assert result["merge"] == {"status": "skipped", "reason": "dry_run"}
    assert _writes(nomad_config) == []
    with StateStore(_state(actions_fs)) as store:
        assert store.known_sha256(CID) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["results", "projects"])
async def test_workflow_fails_without_output(
    actions_fs, nomad_config, fake_galaxy, missing
):
    workflow_id = f"zenodo-harvest-{uuid.uuid4()}"
    _real_galaxy(fake_galaxy)
    fake_galaxy.invocation_outputs.pop(missing, None)
    fake_galaxy.invocation_collections.pop(missing, None)

    with pytest.raises(WorkflowFailureError) as error:
        await _run_workflow(workflow_id, dry_run=False)
    assert f"no output named {missing!r}" in str(error.value.cause)
    # No harvest project and no state; only the report goes to the state project.
    (state_project,) = nomad_config.projects.values()
    assert state_project["upload_name"] == STATE_PROJECT
    assert {path.split("/")[0] for path in state_project["files"]} == {"reports"}
    [report_path] = actions_fs.rglob(REPORT_FILE)
    assert json.loads(report_path.read_text())["failure"]["step"] == "galaxy"


@pytest.mark.asyncio
async def test_workflow_fails_when_galaxy_fails(actions_fs, galaxy_config):
    galaxy_config.invocation_states = ["failed"]

    with pytest.raises(WorkflowFailureError) as error:
        await _run_workflow(f"zenodo-harvest-{uuid.uuid4()}")
    assert "ended in state 'error'" in str(error.value.cause)
    assert ("GET", "/api/datasets/out-1/display") not in galaxy_config.requests
    # The failed run still writes its report.
    [report_path] = actions_fs.rglob(REPORT_FILE)
    failure = json.loads(report_path.read_text())["failure"]
    assert failure["step"] == "galaxy"
    assert "ended in state 'error'" in failure["error"]
    assert (
        "**Run failed** in step `galaxy`"
        in (report_path.parent / REPORT_MARKDOWN_FILE).read_text()
    )


@pytest.mark.asyncio
async def test_workflow_uses_the_report_of_a_partial_run(
    actions_fs, nomad_config, fake_galaxy
):
    from nomad_eosc_galaxy_actions.actions.zenodo_harvest.state_store import StateStore  # noqa: PLC0415

    _real_galaxy(fake_galaxy)
    fake_galaxy.job_states = [{"ok": 5, "error": 1, "paused": 2}]

    result = await _run_workflow(f"zenodo-harvest-{uuid.uuid4()}", dry_run=False)

    assert result["nomad"]["created"] == [RECORD]
    with StateStore(_state(actions_fs)) as store:
        assert store.known_sha256(CID) == ["sha-a"]


@pytest.mark.asyncio
async def test_workflow_fails_when_a_partial_run_has_no_report(
    actions_fs, nomad_config, fake_galaxy
):
    from nomad_eosc_galaxy_actions.actions.zenodo_harvest.state_store import StateStore  # noqa: PLC0415

    _real_galaxy(fake_galaxy)
    fake_galaxy.job_states = [{"ok": 2, "error": 1, "paused": 3}]
    fake_galaxy.dataset_states = {"out-2": "paused"}  # `report` never ran

    with pytest.raises(WorkflowFailureError) as error:
        await _run_workflow(f"zenodo-harvest-{uuid.uuid4()}", dry_run=False)

    assert "failed or paused jobs and without a report" in str(error.value.cause)
    assert ("GET", "/api/datasets/out-1/display") not in fake_galaxy.requests
    with StateStore(_state(actions_fs)) as store:
        assert store.known_sha256(CID) == []  # handled again by the next run


@pytest.mark.asyncio
async def test_workflow_cancels_a_stuck_galaxy_run(
    actions_fs, nomad_config, fake_galaxy
):
    from nomad_eosc_galaxy_actions.actions.zenodo_harvest.state_store import StateStore  # noqa: PLC0415

    _real_galaxy(fake_galaxy)
    fake_galaxy.invocation_states = ["ready"]
    fake_galaxy.job_states = [{"ok": 2, "error": 1, "paused": 1}]

    with pytest.raises(WorkflowFailureError) as error:
        await _run_workflow(f"zenodo-harvest-{uuid.uuid4()}", dry_run=False)

    assert "stopped on paused jobs and was cancelled" in str(error.value.cause)
    assert fake_galaxy.cancelled
    # Each batch is cancelled after the same number of polls; the next batch still runs.
    polls = fake_galaxy.requests.count(("GET", "/api/invocations/inv-1/jobs_summary"))
    assert len(fake_galaxy.work_lists) > 1
    assert polls == len(fake_galaxy.work_lists) * GALAXY_STUCK_POLLS
    with StateStore(_state(actions_fs)) as store:
        assert store.known_sha256(CID) == []  # handled again by the next run


@pytest.mark.asyncio
async def test_workflow_waits_through_a_short_stuck_gap(
    actions_fs, nomad_config, fake_galaxy
):
    _real_galaxy(fake_galaxy)
    gap = GALAXY_STUCK_POLLS - 1
    fake_galaxy.invocation_states = ["ready"] * gap + ["scheduled"]
    fake_galaxy.job_states = [{"ok": 1, "paused": 1}] * gap + ["ok"]

    result = await _run_workflow(f"zenodo-harvest-{uuid.uuid4()}", dry_run=False)

    assert not fake_galaxy.cancelled
    assert result["nomad"]["created"] == [RECORD]


@pytest.mark.asyncio
async def test_workflow_stops_waiting_for_galaxy_after_3_days(
    actions_fs, galaxy_config
):
    galaxy_config.invocation_states = ["ready"]  # never ends
    galaxy_config.job_states = ["running"]

    with pytest.raises(WorkflowFailureError) as error:
        await _run_workflow(f"zenodo-harvest-{uuid.uuid4()}", max_records=1)

    assert "Timed out waiting for Galaxy invocation inv-1" in str(error.value.cause)
    # 30 s doubling to 10 min: 5 short waits, then one poll per 10 min for 3 days.
    summary = ("GET", "/api/invocations/inv-1/jobs_summary")
    polls = galaxy_config.requests.count(summary)
    assert 425 < polls < 445  # noqa: PLR2004


@pytest.mark.asyncio
async def test_workflow_fails_without_manifest_output(actions_fs, galaxy_config):
    galaxy_config.invocation_outputs = {}  # workflow lacks the 'manifest' label

    with pytest.raises(WorkflowFailureError) as error:
        await _run_workflow(f"zenodo-harvest-{uuid.uuid4()}")
    assert "no output named 'manifest'" in str(error.value.cause)


@pytest.mark.asyncio
async def test_workflow_skips_galaxy_without_work(
    actions_fs, galaxy_config, fake_zenodo
):
    fake_zenodo.pages = {1: {"hits": {"hits": []}, "links": {}}}

    result = await _run_workflow(f"zenodo-harvest-{uuid.uuid4()}")

    assert result["galaxy"] == {"status": "skipped", "reason": "no_work"}
    assert galaxy_config.requests == []


# Repeated runs


@pytest.mark.asyncio
async def test_workflow_repeats_weekly(actions_fs, harvest_config_file, fake_zenodo):
    workflow_id = f"zenodo-harvest-{uuid.uuid4()}"

    result = await _run_workflow(workflow_id, repeat_every_days=7, max_runs=2)

    assert result["run_number"] == 2  # noqa: PLR2004
    assert result["run_id"] == f"{workflow_id}-run-002"
    instance_dir = Path(result["run_dir"]).parent  # the Action instance's folder
    assert str(instance_dir).startswith(str(actions_fs / workflow_id))
    first, second = (
        json.loads((instance_dir / f"run-00{n}" / RUN_CONFIG_FILE).read_text())
        for n in (1, 2)
    )
    assert first["run_id"] == f"{workflow_id}-run-001"
    # Start to start, so the weekday stays the same; the test server skips the wait.
    gap = datetime.fromisoformat(second["started_at"]) - datetime.fromisoformat(
        first["started_at"]
    )
    assert timedelta(days=7) <= gap < timedelta(days=7, minutes=1)
    # Each run searches Zenodo and writes its own report.
    assert len(fake_zenodo.requests) == 2 * len(fake_zenodo.pages)
    assert (instance_dir / "run-001" / REPORT_FILE).is_file()
    assert Path(result["report_path"]).parent == instance_dir / "run-002"


@pytest.mark.asyncio
async def test_failed_run_ends_the_repeated_runs(actions_fs, galaxy_config):
    galaxy_config.job_states = ["error"]

    with pytest.raises(WorkflowFailureError):
        await _run_workflow(
            f"zenodo-harvest-{uuid.uuid4()}", repeat_every_days=7, max_runs=None
        )

    [report_path] = actions_fs.rglob(REPORT_FILE)  # no second run
    assert report_path.parent.name == "run-001"
    assert json.loads(report_path.read_text())["failure"]["step"] == "galaxy"
    assert not list(actions_fs.rglob(ACTIVE_RUN_FILE))


@pytest.mark.asyncio
async def test_stopping_ends_the_repeated_runs(actions_fs, harvest_config_file):
    task_queue = f"test-{uuid.uuid4()}"
    async with await WorkflowEnvironment.start_time_skipping(
        data_converter=NOMAD_CONVERTER
    ) as env:
        async with Worker(
            env.client,
            task_queue=task_queue,
            workflows=[ZenodoHarvestWorkflow],
            activities=ALL_ACTIVITIES,
            activity_executor=ThreadPoolExecutor(max_workers=2),
        ):
            handle = await env.client.start_workflow(
                ZenodoHarvestWorkflow.run,
                _workflow_input(repeat_every_days=7, max_runs=None),
                id=f"zenodo-harvest-{uuid.uuid4()}",
                task_queue=task_queue,
            )
            await handle.cancel()  # what NOMAD's Stop button does

            with pytest.raises(WorkflowFailureError):
                await handle.result()
    # Stopping is no failure, so no failure report is written.
    for report_path in actions_fs.rglob(REPORT_FILE):
        assert json.loads(report_path.read_text())["failure"] is None
    assert not list(actions_fs.rglob(ACTIVE_RUN_FILE))


# Report


def test_write_report_after_placeholder(tmp_path):
    # The placeholder echoes the work list as manifest, which is no manifest.
    work_list = {"run_id": "run-1", "records": [{"record_id": "101"}]}
    for name in (WORK_LIST_FILE, MANIFEST_FILE):
        (tmp_path / name).write_text(json.dumps(work_list))
    steps = {"galaxy": {"status": "ok", "placeholder": True}}

    result = ActivityEnvironment().run(
        write_report, WriteReportInput(run_dir=str(tmp_path), steps=steps)
    )

    report = json.loads(Path(result.report_path).read_text())
    assert Path(result.report_path) == tmp_path / REPORT_FILE
    assert [r["record_id"] for r in report["records"]] == ["101"]
    assert report["failed_files"] == []
    assert Path(result.markdown_path).read_text().startswith("# Zenodo harvest")


def _report_run(tmp_path, **values) -> WriteReportResult:
    run_config = {"run_id": "run-1", "started_at": "2026-11-06T11:00:00+01:00"}
    (tmp_path / RUN_CONFIG_FILE).write_text(json.dumps(run_config))
    steps = {"galaxy": {"status": "skipped", "reason": "no_work"}}
    return ActivityEnvironment().run(
        write_report, WriteReportInput(run_dir=str(tmp_path), steps=steps, **values)
    )


def test_write_report_saves_a_copy_in_the_state_project(
    tmp_path, harvest_config_file, fake_nomad
):
    result = _report_run(tmp_path, user_id="u1", dry_run=False)

    folder = "reports/2026-11-06T10-00-00Z"  # start time in UTC
    assert result.nomad_folder == folder
    (state_project,) = fake_nomad.projects.values()
    assert state_project["upload_name"] == STATE_PROJECT
    files = state_project["files"]
    assert files[f"{folder}/{REPORT_FILE}"] == Path(result.report_path).read_bytes()
    assert files[f"{folder}/{REPORT_MARKDOWN_FILE}"].startswith(b"# Zenodo harvest")


@pytest.mark.parametrize("values", [{}, {"user_id": "u1"}, {"dry_run": False}])
def test_write_report_saves_no_copy_in_dry_runs(
    tmp_path, harvest_config_file, fake_nomad, values
):
    """Dry runs (the default) and inputs without a user leave NOMAD alone."""
    assert _report_run(tmp_path, **values).nomad_folder is None
    assert fake_nomad.projects == {}


def test_write_report_without_nomad_still_writes_the_report(
    tmp_path, harvest_config_file, fake_nomad, monkeypatch
):
    monkeypatch.delenv("NOMAD_PAT")  # NOMAD cannot be reached

    result = _report_run(tmp_path, user_id="u1", dry_run=False)

    assert result.nomad_folder is None
    assert Path(result.report_path).is_file()


@pytest.mark.parametrize(
    ("started_at", "expected"),
    [
        ("2026-11-06T10:00:00.123456+00:00", "reports/2026-11-06T10-00-00Z"),
        (None, "reports/a_b-run-001"),  # no start time: the run ID, made safe
    ],
)
def test_report_folder(started_at, expected):
    assert report_folder(started_at, "a:b-run-001") == expected


def _email_input(tmp_path) -> EmailReportInput:
    steps = {"galaxy": {"status": "skipped", "reason": "no_work"}}
    written = ActivityEnvironment().run(
        write_report, WriteReportInput(run_dir=str(tmp_path), steps=steps)
    )
    return EmailReportInput(
        report_path=written.report_path,
        markdown_path=written.markdown_path,
        user_id="u1",
    )


def test_email_report_without_smtp(tmp_path, monkeypatch):
    from nomad.config import config  # noqa: PLC0415

    monkeypatch.setattr(config, "mail", Mail())

    result = ActivityEnvironment().run(email_report, _email_input(tmp_path))

    assert (result.sent, result.reason) == (False, "smtp_not_configured")


def test_email_report_with_incomplete_smtp(tmp_path, monkeypatch):
    from nomad.config import config  # noqa: PLC0415

    monkeypatch.setattr(config, "mail", Mail(enabled=True, host="127.0.0.1"))
    monkeypatch.setattr(config.mail, "from_address", "")

    with pytest.raises(ApplicationError, match="mail.from_address") as error:
        ActivityEnvironment().run(email_report, _email_input(tmp_path))
    assert error.value.non_retryable


# The ELN's user (task 8): a real NOMAD user object, without NOMAD's user management.


def test_user_card_of_a_nomad_user():
    from nomad.datamodel import User  # noqa: PLC0415

    user = User(
        user_id="u1",
        first_name="Ada",
        last_name="Lovelace",
        email="ada@example.org",
        affiliation="Example Institute",
        affiliation_address="1 Example Street, Berlin",
    )

    assert user_card(user) == {
        "name": "Ada Lovelace",
        "email": "ada@example.org",
        "affiliation": "Example Institute",
        "address": "1 Example Street, Berlin",
    }


def test_user_card_keeps_only_the_values_a_user_has():
    from nomad.datamodel import User  # noqa: PLC0415

    card = user_card(User(user_id="u1", first_name="Ada", last_name="Lovelace"))

    assert card == {"name": "Ada Lovelace"}
    assert user_card(None) is None
