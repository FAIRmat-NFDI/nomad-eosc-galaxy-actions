# SPDX-FileCopyrightText: The nomad-eosc-galaxy-actions Authors
#
# This file is part of nomad-eosc-galaxy-actions.
#
# SPDX-License-Identifier: Apache-2.0
"""Pydantic models for the zenodo-harvest action's workflow and activities."""

import json
import re
from datetime import timedelta
from typing import Any

from pydantic import (
    AliasChoices,
    BaseModel,
    Field,
    SecretStr,
    field_serializer,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema
from temporalio import workflow

from nomad_eosc_galaxy_actions.actions.zenodo_harvest.harvest_config import (
    installation_config,
)
from nomad_eosc_galaxy_actions.credentials import reveal

# The form's defaults: this installation's harvest config, read once at start-up.
# The run uses the form's values; an empty field uses the config's value.
FORM_CONFIG = installation_config()
RECORD_ID_PATTERN = r"^\d+$"
# Galaxy may need most of a day for one large record (14–19 h seen on usegalaxy.eu).
SINGLE_RUN_GALAXY_WAIT = timedelta(days=3)
# Renamed from `allow_duplicate_projects`: inputs saved before still load.
DUPLICATE_FILES_ALIAS = AliasChoices(
    "allow_duplicate_files", "allow_duplicate_projects"
)
# Shown as suggestions under the form's query field (JSON schema `examples`).
# Each one found records on Zenodo on 2026-11-09.
ZENODO_QUERY_EXAMPLES = [
    '("scanning tunneling microscopy" OR STM) AND (Nanonis OR ".sxm") '
    "AND resource_type.type:dataset",
    '(STM OR "scanning tunneling microscopy") AND ".sxm" '
    "AND publication_date:[2024-01-01 TO *]",
    'title:"scanning tunneling" AND resource_type.type:dataset',
    "(STM OR AFM) AND Nanonis AND access_right:open",
]

# Multimodal models of LLM Hub on usegalaxy.eu (2026-11-12): the workflow uses
# "Multimodal models" only. Qwen3.8-27B is left out: it ran out of tokens.
LLM_MODEL_EXAMPLES = [
    "mistral-medium-3.5-e-infra.cz",
    "mistral-small-4-llmlb-freiburg",
    "gemma-4-31b-llmlb-freiburg",
]


def _normalize_extensions(values: list[str] | None) -> list[str] | None:
    """`SXM`, `.sxm ` → `.sxm`; empty entries and repeats are dropped.

    An empty result is None: the form leaves the list to the harvest config.
    """
    if values is None:
        return None
    normalized = [f".{v.strip().lstrip('.').lower()}" for v in values if v.strip(" .")]
    return list(dict.fromkeys(normalized)) or None


def _normalize_items(
    values: list[str] | None, *, lower: bool = False
) -> list[str] | None:
    """Spaces, empty entries and repeats are dropped; empty is None (see above)."""
    if values is None:
        return None
    items = (v.strip().lower() if lower else v.strip() for v in values)
    return list(dict.fromkeys(item for item in items if item)) or None


class ConfigOverrides(BaseModel):
    """Form values that replace the harvest config's ones for one run.

    `schema_version`, the size limits, `nomad_url`, `state_dir` and `eln_user`
    stay in the harvest config only.
    """

    zenodo_url: str | None = Field(
        None, description="Replaces the config's zenodo_url."
    )
    zenodo_query: str | None = Field(
        None, description="Replaces the config's zenodo_query."
    )
    zenodo_request_delay: float | None = Field(
        None, description="Replaces the config's delay, if longer."
    )
    raw_extensions: list[str] | None = Field(
        None, description="Replaces the config's raw_extensions."
    )
    context_extensions: list[str] | None = Field(
        None, description="Replaces the config's context_extensions."
    )
    ignore_patterns: list[str] | None = Field(
        None, description="Replaces the config's ignore_patterns."
    )
    licenses: list[str] | None = Field(
        None, description="Replaces the config's licenses; must be a subset of them."
    )
    galaxy_url: str | None = Field(
        None, description="Replaces the config's galaxy_url."
    )
    galaxy_workflow_id: str | None = Field(
        None, description="Replaces the config's galaxy_workflow_id."
    )
    llm_model: str | None = Field(None, description="Replaces the config's llm_model.")


class ZenodoHarvestWorkflowInput(BaseModel):
    """Input of one harvest run. NOMAD renders the `/actions` form from it.

    No `upload_id` is needed: a harvest run does not work inside an existing
    project; it creates its own projects, one per Zenodo concept record.
    """

    user_id: str = Field(
        ..., description="Unique identifier for the user who initiated the workflow."
    )
    dry_run: bool = Field(
        False,
        description="Convert, but create no NOMAD projects and keep the state "
        "unchanged. Example: on for a first test.",
    )
    publish: bool = Field(
        False,
        description="Publish the projects this run creates or updates. Cannot be "
        "undone; ignored in a dry run. Example: off",
    )
    galaxy_url: str | None = Field(
        FORM_CONFIG.galaxy_url,
        description="Galaxy server. If empty, the harvest config's one is used. "
        "If another server is used, its API key needs to be supplied.",
    )
    galaxy_workflow_id: str | None = Field(
        FORM_CONFIG.galaxy_workflow_id or None,
        description="ID of the harvest workflow in Galaxy. If empty, the harvest "
        "config's ID is used. Example: a82009b719022643",
    )
    zenodo_url: str | None = Field(
        FORM_CONFIG.zenodo_url,
        description="Zenodo server. If empty, the harvest config's server is used. "
        "Gets no worker token. Example: https://sandbox.zenodo.org",
    )
    zenodo_request_delay: float | None = Field(
        FORM_CONFIG.zenodo_request_delay,
        ge=0,
        description="Seconds between Zenodo requests. If empty or shorter, the "
        "harvest config's delay is used. Example: 5",
    )
    zenodo_query: str | None = Field(
        FORM_CONFIG.zenodo_query,
        description="Zenodo search query. If empty, the config's is used. Click for "
        "examples. Example: STM AND resource_type.type:dataset",
        examples=ZENODO_QUERY_EXAMPLES,
    )
    zenodo_record_ids: list[str] = Field(
        default_factory=list,
        description="Only these Zenodo records (record or concept IDs), in place "
        "of the query. Example: 15147607",
    )
    # The lists replace the config's lists; to extend one, give its old items too.
    raw_extensions: list[str] | None = Field(
        FORM_CONFIG.raw_extensions,
        description="Raw file extensions converted to NeXus. Replaces the config's "
        "list; if empty, the config's is used. Example: .sxm",
    )
    context_extensions: list[str] | None = Field(
        FORM_CONFIG.context_extensions,
        description="Extensions of files that describe the experiment; replaces the "
        "harvest config's list. Example: .txt",
    )
    ignore_patterns: list[str] | None = Field(
        FORM_CONFIG.ignore_patterns,
        description="Glob patterns of files to skip; replaces the harvest config's "
        "list. Example: __MACOSX/*",
    )
    licenses: list[str] | None = Field(
        FORM_CONFIG.licenses,
        description="Zenodo license IDs to accept, out of the harvest config's. "
        "If empty, all of them are accepted. Example: cc-by-4.0",
    )
    max_records: int | None = Field(
        1,
        ge=1,
        description="At most this many Zenodo records with new work. If empty, no "
        "limit. Example: 6, with records_per_work_list 2 → 3 runs",
    )
    records_per_work_list: int | None = Field(
        1,
        ge=1,
        description="Zenodo records per Galaxy run. If empty, all go into one run. "
        "Example: 2 with max_records 6 → 3 Galaxy runs of 2 records",
    )
    repeat_every_days: int | None = Field(
        7,
        ge=1,
        description="Repeat the run every N days until stopped. If empty, it runs "
        "once. Example: 7",
    )
    max_runs: int | None = Field(
        1,
        ge=1,
        description="With repeat_every_days: number of runs, the first included. "
        "Example: 4 → this run and 3 repeats",
    )
    allow_duplicate_files: bool = Field(
        False,
        validation_alias=DUPLICATE_FILES_ALIAS,
        description="Also convert raw files already in another of your NOMAD "
        "projects. Example: off",
    )
    use_llm: bool = Field(
        True,
        description="An LLM (Galaxy's LLM Hub) fills empty ELN fields; only values "
        "quoted from the dataset are kept. Example: on",
    )
    llm_model: str | None = Field(
        FORM_CONFIG.llm_model,
        description="LLM Hub multimodal model. If empty, the config's is used. "
        "Example: gemma-4-31b-llmlb-freiburg",
        examples=LLM_MODEL_EXAMPLES,
    )
    # An empty secret stays None but is left out of the saved input: on a rerun
    # the GUI refuses a null in a password field ("must be string").
    galaxy_api_key: SecretStr | None = Field(
        None,
        exclude_if=lambda value: value is None,
        description="Your Galaxy API key (User > Preferences > Manage API Key). "
        "If empty, the worker's GALAXY_API_KEY is used.",
    )
    zenodo_token: SecretStr | None = Field(
        None,
        exclude_if=lambda value: value is None,
        description="Optional Zenodo token for larger search pages. If empty, "
        "the worker's ZENODO_TOKEN is used.",
    )
    # Set by the workflow when it continues as new; SkipJsonSchema keeps it
    # out of the JSON schema, so the form does not show it.
    run_number: SkipJsonSchema[int] = 1

    @field_validator("raw_extensions", "context_extensions")
    @classmethod
    def _check_extensions(cls, value: list[str] | None) -> list[str] | None:
        return _normalize_extensions(value)

    @field_validator("ignore_patterns")
    @classmethod
    def _check_patterns(cls, value: list[str] | None) -> list[str] | None:
        return _normalize_items(value)

    @field_validator("licenses")
    @classmethod
    def _check_licenses(cls, value: list[str] | None) -> list[str] | None:
        """Zenodo license IDs are lowercase, e.g. cc-by-4.0."""
        return _normalize_items(value, lower=True)

    @field_validator("galaxy_url", "zenodo_url")
    @classmethod
    def _check_url(cls, value: str | None) -> str | None:
        """`https://usegalaxy.eu/` → `https://usegalaxy.eu`; http(s) only."""
        if value is None:
            return None
        if not value.startswith(("https://", "http://")):
            raise ValueError(f"give a URL starting with https://, got {value!r}")
        return value.rstrip("/")

    @model_validator(mode="after")
    def _own_galaxy_key_for_own_galaxy(self) -> "ZenodoHarvestWorkflowInput":
        """The worker's GALAXY_API_KEY is only sent to the harvest config's Galaxy.

        Checked when NOMAD validates the form. Skipped in workflow code, which must
        not read files; the activities check it again (`_config_server`).
        """
        if workflow.in_workflow() or not self.galaxy_url:
            return self
        config_galaxy = installation_config().galaxy_url
        if self.galaxy_url != config_galaxy and not reveal(self.galaxy_api_key):
            raise ValueError(
                "galaxy_url is not the harvest config's: also give your galaxy_api_key"
            )
        return self

    @field_validator("zenodo_record_ids")
    @classmethod
    def _check_record_ids(cls, value: list[str]) -> list[str]:
        """Spaces and repeats are dropped; each ID must be a number."""
        ids = list(dict.fromkeys(v.strip() for v in value if v.strip()))
        if bad := [v for v in ids if not re.fullmatch(RECORD_ID_PATTERN, v)]:
            raise ValueError(f"Zenodo record IDs are numbers, got {bad}")
        return ids

    @field_validator(
        "galaxy_url",
        "galaxy_workflow_id",
        "zenodo_url",
        "zenodo_query",
        "llm_model",
        mode="before",
    )
    @classmethod
    def _empty_is_none(cls, value: str | None) -> str | None:
        return value.strip() or None if isinstance(value, str) else value

    @field_validator("zenodo_query")
    @classmethod
    def _decode_query_copied_from_json(cls, value: str | None) -> str | None:
        """`"(\\"STM\\" OR ...)"`, copied from a JSON file, is decoded once.

        Zenodo would read it as one phrase and find nothing. A plain phrase
        such as `"STM data"` has no escaped quotes and is kept.
        """
        if not (value and value[0] == value[-1] == '"' and '\\"' in value):
            return value
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            return value
        return decoded.strip()  # still has a quote, so never empty

    @field_serializer("galaxy_api_key", "zenodo_token", when_used="json")
    def _dump_secret(self, value: SecretStr | None) -> str | None:
        return reveal(value)

    def config_overrides(self) -> dict[str, Any]:
        """Keyword arguments for the activity inputs based on ConfigOverrides."""
        return {name: getattr(self, name) for name in ConfigOverrides.model_fields}

    def galaxy_wait(self) -> timedelta:
        """Longest wait for one Galaxy invocation: the repeat interval, so a run
        gives up before the next one is due; else `SINGLE_RUN_GALAXY_WAIT`."""
        if self.repeat_every_days and self.max_runs != 1:
            return timedelta(days=self.repeat_every_days)
        return SINGLE_RUN_GALAXY_WAIT


class GalaxyKeyInput(ConfigOverrides):
    """Base of activity inputs that call Galaxy with the user's API key.

    The form's values come along, so every call goes to the form's galaxy_url.
    """

    galaxy_api_key: SecretStr | None = Field(
        None, description="From the form; empty uses the worker's GALAXY_API_KEY."
    )

    @field_serializer("galaxy_api_key", when_used="json")
    def _dump_secret(self, value: SecretStr | None) -> str | None:
        return reveal(value)


class PrepareRunInput(ConfigOverrides):
    """Input for the activity that sets up the run's artifacts folder."""

    action_instance_id: str
    user_id: str = Field(..., description="Only one run per user at a time.")
    run_id: str = Field(
        ..., description="Unique per run; equals action_instance_id for one run."
    )
    run_folder: str | None = Field(
        None, description="Subfolder of a repeated run; empty for one run."
    )
    started_at: str = Field(
        ..., description="ISO 8601 start time, taken from the workflow clock."
    )
    galaxy_wait: timedelta = Field(
        SINGLE_RUN_GALAXY_WAIT, description="Longest wait for one Galaxy invocation."
    )
    dry_run: bool
    max_records: int | None = None
    zenodo_record_ids: list[str] = Field(
        default_factory=list, description="Records searched in place of the query."
    )


class PrepareRunResult(BaseModel):
    run_dir: str = Field(..., description="This run's artifacts directory.")
    run_config_path: str = Field(
        ..., description="Path of run_config.json inside run_dir."
    )


class SearchZenodoInput(ConfigOverrides):
    """Input for the activity that searches Zenodo."""

    run_dir: str
    record_ids: list[str] = Field(
        default_factory=list, description="If set, these records, not the query."
    )
    zenodo_token: SecretStr | None = Field(
        None, description="From the form; empty uses the worker's ZENODO_TOKEN."
    )

    @field_serializer("zenodo_token", when_used="json")
    def _dump_secret(self, value: SecretStr | None) -> str | None:
        return reveal(value)


class SearchZenodoResult(BaseModel):
    """Only counts and a path: the records themselves stay in candidates.json,
    because Temporal limits the size of activity results."""

    candidates_path: str
    candidates: int
    rejected: int


class BuildWorkListInput(ConfigOverrides):
    """Input for the activity that compares the candidates with the state."""

    run_dir: str
    user_id: str = Field(..., description="Whose state and projects to compare with.")
    run_id: str = Field(..., description="Written into the work list for Galaxy.")
    max_records: int | None = Field(
        None, description="Limit for records with work; empty means no limit."
    )
    allow_duplicate_files: bool = Field(False, validation_alias=DUPLICATE_FILES_ALIAS)
    dry_run: bool = Field(False, description="Do not save the state synced from NOMAD.")


class BuildWorkListResult(BaseModel):
    work_list_path: str
    records: int = Field(..., description="Records with something to download.")
    record_ids: list[str] = Field(..., description="Their IDs, in work list order.")
    files: int = Field(..., description="Files to download, context files included.")
    skipped: int = Field(..., description="Files not downloaded, with a reason.")
    galaxy_configured: bool = Field(
        ...,
        description="A Galaxy workflow ID is set in the form or the harvest config.",
    )


class PrepareBatchInput(BaseModel):
    """Input for the activity that writes the work list of one batch."""

    run_dir: str
    folder: str = Field(..., description="The batch's subfolder, e.g. batch-001.")
    user_id: str
    run_id: str = Field(..., description="The batch's own run ID, sent to Galaxy.")
    record_ids: list[str]
    allow_duplicate_files: bool = Field(False, validation_alias=DUPLICATE_FILES_ALIAS)


class PrepareBatchResult(BaseModel):
    batch_dir: str
    work_list_path: str


class RunGalaxyInput(GalaxyKeyInput):
    """Input for the activity that sends the work list to Galaxy."""

    work_list_path: str
    run_id: str
    use_llm: bool = Field(True, description="Run the workflow's LLM ELN step.")


class RunGalaxyResult(BaseModel):
    history_id: str
    invocation_id: str
    llm: str = Field(
        "off", description="LLM of the ELN step: the model, or off and why."
    )


class PollGalaxyInput(GalaxyKeyInput):
    invocation_id: str


class PollGalaxyResult(BaseModel):
    done: bool
    state: str


class CollectGalaxyOutputsInput(PollGalaxyInput):
    partial: bool = Field(
        ..., description="Some jobs failed or are paused: keep only finished outputs."
    )
    names: list[str] | None = Field(
        None, description="Outputs to collect; all if empty."
    )


class CollectGalaxyOutputsResult(BaseModel):
    outputs: dict[str, str] = Field(
        ..., description="Output name → Galaxy dataset or collection ID."
    )


class FetchManifestInput(GalaxyKeyInput):
    """Input for the activity that downloads Galaxy's manifest and results."""

    run_dir: str
    user_id: str = Field(..., description="Whose projects count for duplicates.")
    work_list_path: str = Field(
        ..., description="The work list sent to Galaxy, to check the manifest."
    )
    manifest_dataset_id: str
    results_dataset_id: str | None = Field(
        None, description="Missing in the placeholder workflow."
    )


class FetchManifestResult(BaseModel):
    manifest_path: str
    results_path: str | None = None
    placeholder: bool = Field(
        ...,
        description="True if Galaxy returned the work list unchanged (placeholder "
        "workflow), so there is nothing to merge into the state.",
    )


class FetchProjectsInput(GalaxyKeyInput):
    """Input for the activity that downloads the project zips from Galaxy."""

    run_dir: str
    collection_id: str = Field(
        ..., description="Galaxy collection: one zip per Zenodo record version."
    )


class FetchProjectsResult(BaseModel):
    zip_paths: dict[str, str] = Field(..., description="Record ID → local zip.")


class CreateProjectsInput(ConfigOverrides):
    """Input for the activity that creates one NOMAD project per zip.

    The form's zenodo_url is needed for the projects' references.
    """

    work_list_path: str
    manifest_path: str = Field(..., description="For the checksums of each project.")
    results_path: str
    user_id: str = Field(
        ..., description="Owner of the projects when no nomad_url is configured."
    )
    zip_paths: dict[str, str] = Field(..., description="Record ID → local zip.")


class CreateProjectsResult(BaseModel):
    upload_ids: dict[str, str] = Field(..., description="Record ID → upload ID.")
    created: list[str] = Field(..., description="Records with a new project.")
    left_out: dict[str, str] = Field(
        ..., description="Record ID → reason, for records without a project."
    )


class PublishProjectsInput(ConfigOverrides):
    """Input for the activity that publishes the projects of one batch."""

    user_id: str = Field(
        ..., description="Owner of the projects when no nomad_url is configured."
    )
    upload_ids: list[str] = Field(..., description="Projects to publish.")


class PublishProjectsResult(BaseModel):
    published: list[str] = Field(..., description="Upload IDs now published.")
    failed: dict[str, str] = Field(..., description="Upload ID → why it stays private.")


class MergeStateInput(BaseModel):
    """Input for the activity that merges Galaxy's outputs into the state."""

    manifest_path: str
    results_path: str
    user_id: str = Field(..., description="Whose state is updated.")
    upload_ids: dict[str, str] = Field(
        default_factory=dict, description="Record ID → NOMAD upload ID."
    )
    left_out: list[str] = Field(
        default_factory=list,
        description="Record IDs not merged (no project), so the next run retries them.",
    )


class FinishRunInput(BaseModel):
    """Input for the activity that ends the user's active run."""

    user_id: str
    run_id: str


class WriteReportInput(BaseModel):
    """Input for the activity that writes the run's report."""

    run_dir: str
    steps: dict[str, Any] = Field(
        ..., description="Summaries of the galaxy, nomad and merge steps."
    )
    user_id: str | None = Field(
        None, description="Whose state project gets a copy; empty: no copy."
    )
    dry_run: bool = Field(True, description="A dry run saves no copy in NOMAD.")


class WriteReportResult(BaseModel):
    report_path: str = Field(..., description="report.json, for programs.")
    markdown_path: str = Field(..., description="report.md, for people.")
    nomad_folder: str | None = Field(
        None, description="Folder of the copy in the state project, if saved."
    )


class EmailReportInput(BaseModel):
    """Input for the activity that emails the report."""

    report_path: str
    markdown_path: str
    user_id: str = Field(..., description="Recipient: the user who started the run.")


class EmailReportResult(BaseModel):
    sent: bool
    reason: str | None = Field(None, description="Why no email was sent.")
