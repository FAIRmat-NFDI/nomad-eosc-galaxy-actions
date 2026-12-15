# Zenodo harvest Galaxy workflow

The `zenodo_harvest` Action starts one Galaxy workflow run per batch: **Zenodo harvest for SPM data**. The workflow downloads the files of the work list, builds an ELN for each raw file, converts the raw files to NeXus and packs one project zip per Zenodo record. It only computes; it writes nothing to NOMAD.

This page explains each step: what goes in, where it comes from, and what comes out. The Action's side is explained in [Explanation > Zenodo harvest](zenodo_harvest.md).

The workflow file ships with this plugin: `actions/zenodo_harvest/data/Galaxy-Workflow-Zenodo_harvest_SPM.ga`. The tools are in the [galaxytools repository](https://github.com/bgruening/galaxytools/tree/master/tools){:target="_blank" rel="noopener"}: `zenodo_nomad_download`, `pynxtools_spm`, `nexus_eln`, `nexus_report_builder` and `llm_hub`.

## Overview

Most steps run once per raw file. Galaxy calls this *mapping over a collection*: a list of files goes in, and Galaxy runs the tool once for each element ([Galaxy training: mapping over collections](https://training.galaxyproject.org/training-material/faqs/galaxy/collections_mapping.html){:target="_blank" rel="noopener"}).

```mermaid
flowchart LR
  action(["NOMAD Action"]):::ext
  dl["1 Download<br/>zenodo_nomad_download"]:::dl
  files["2 ELN files<br/>pynxtools_spm_eln_files"]:::spm
  head["3 Raw file header<br/>spm_raw_header"]:::spm
  det["4 Detect technique<br/>(LLM)"]:::llm
  eln["5 Build and fill the ELN<br/>(rules, then LLM)"]:::eln
  conv["6 Convert<br/>pynxtools_spm_converter"]:::spm
  rep["7 Report<br/>nexus_report_builder"]:::rep
  action -->|work list| dl --> head --> det --> eln --> conv --> rep
  files --> det & eln
  rep -->|manifest, results, projects| action
  classDef dl fill:#cfe2ff,stroke:#3d6fb4,color:#000
  classDef spm fill:#d1f0d1,stroke:#3c8c3c,color:#000
  classDef eln fill:#fff1c2,stroke:#b38f00,color:#000
  classDef llm fill:#f6d5f0,stroke:#9c3d8c,color:#000
  classDef rep fill:#e2e2e2,stroke:#666,color:#000
  classDef ext fill:#fff,stroke:#999,color:#000,stroke-dasharray:4 3
```

| Step label | Tool | Runs | Main inputs (source) | Main outputs |
|---|---|---|---|---|
| `download` | `zenodo_nomad_download` | Once | `work list` (Action); record files (Zenodo) | Manifest, raw files, context bundles, context files |
| `eln_files` | `pynxtools_spm_eln_files` | Once | Optional `eln rules` and `eln instructions` (workflow inputs) | `eln_rules.yaml`, `eln_instructions.md` |
| `header` | `spm_raw_header` | Per raw file | Raw file (`download`) | Header JSON |
| `detect_input` | `nexus_llm_input`, stage `detect` | Per raw file | Bundle (`download`), header, rules, instructions | Text files for the LLM |
| `detect` | `llm_hub` | Per raw file, if `use llm` | Text files (`detect_input`), `llm model` | Answer: technique and scan mode, with quotes |
| `eln` | `nexus_eln_builder` | Per raw file | Bundle, header, rules, detection answer | Rule ELN, ELN report |
| `llm_input` | `nexus_llm_input`, stage `eln` | Per raw file | Bundle, rule ELN, header, rules, instructions | Text files for the LLM |
| `llm` | `llm_hub` | Per raw file, if `use llm` | Text files (`llm_input`), `llm model` | Answer: ELN values, with quotes |
| `merge` | `nexus_eln_llm_merge` | Per raw file | Bundle, rule ELN, answer, header, rules, instructions | `eln_data.yaml`, ELN LLM report |
| `convert` | `pynxtools_spm_converter` | Per raw file | Raw file (`download`), `eln_data.yaml` (`merge`) | NeXus file, status JSON, converter log |
| `report` | `nexus_report_builder` | Once | Manifest, raw and context files, the ELN reports (`eln`), the merged ELNs (`merge`) and the outputs of `convert` | `results.json`, project zips, logs, summary |

The steps `headers`, `detect_answers`, `elns`, `llm_answers` and `keep_*` are helper steps for failed jobs (see [When a job fails](#when-a-job-fails)).

### How Galaxy pairs the files of one raw file

The download step gives every raw file and its context bundle the same *element identifier*: `<record ID>-<first 12 characters of the SHA-256>-<file name>`, for example `17533355-bde42f7aaf67-const_dos_No14_003.sxm`. All later per-file outputs keep it. So Galaxy knows which header, ELN and answer belong to which raw file.

### Inputs and outputs the Action uses

The Action sends the inputs and reads the outputs **by their labels**, so the labels must not change when the workflow is edited.

| Label | Direction | Content |
|---|---|---|
| `work list` | Action → Galaxy | `work_list.json` of the batch |
| `use llm` | Action → Galaxy | The form's `use_llm` |
| `llm model` | Action → Galaxy | The form's `llm_model`, else the harvest config's |
| `manifest` | Galaxy → Action | What happened to every archive and file |
| `results` | Galaxy → Action | Conversion status per raw file |
| `projects` | Galaxy → Action | One NOMAD project zip per Zenodo record version with at least one converted file |

All other outputs (headers, ELNs, LLM answers and reports, NeXus files, logs, summary) stay in the Galaxy history for checking. The full list is in [Reference > Zenodo harvest settings > Galaxy workflow inputs and outputs](../reference/zenodo_harvest.md#galaxy-workflow-inputs-and-outputs).

## How the workflow finds its tools

### Tool IDs

Every Galaxy tool has an ID. A workflow names each tool step by its ID and version. The same tool can have two forms of ID:

| Form | Pattern | Where it is used |
|---|---|---|
| Short ID | `<tool id>` | A local Galaxy that loads the tools from a folder, for example with [Planemo](https://planemo.readthedocs.io){:target="_blank" rel="noopener"} |
| Full Tool Shed ID | `<tool shed>/repos/<owner>/<repository>/<tool id>/<version>` | A Galaxy server that installs the tools from a [Tool Shed](https://galaxyproject.org/toolshed/){:target="_blank" rel="noopener"}, such as usegalaxy.eu |

The parts of a full ID:

- `<tool shed>`: the host of the Tool Shed, for example `toolshed.g2.bx.psu.edu` for the main Tool Shed;
- `<owner>`: the Tool Shed account that published the tool;
- `<repository>`: the Tool Shed repository that holds the tool;
- `<tool id>`: the tool's short ID, the `id` in its XML file;
- `<version>`: the tool's version, the `version` in its XML file, for example `<package version>+galaxy<N>` when the tool wraps a package.

Tools that come with Galaxy itself, such as `__KEEP_SUCCESS_DATASETS__`, have only a short ID.

To see the full ID and the installed versions of a tool on a server, ask its API with the short ID:

```bash
curl "https://usegalaxy.eu/api/tools/<tool id>"
```

### How the workflow calls a tool

Each tool step of the workflow file stores a `tool_id` and a `tool_version`. When a run starts, Galaxy looks for a tool with exactly this ID and version. If one is missing, it refuses to start the run with the message "Workflow was not invoked; the following required tools are not installed: ...".

The workflow file of this plugin uses the **short IDs**, so it runs on a local Galaxy as it is. On a server that has the tools under their full IDs, open the imported workflow in the workflow editor and save it once. The editor links each step to the installed tool, so the saved workflow has the full IDs. Check that the server has the tool versions the workflow file names (see [How-to guides > Install this plugin > Import the `zenodo_harvest` workflow](../how_to/install_this_plugin.md#import-the-zenodo_harvest-workflow)).

### How the Action calls the workflow

The Action does not import or look up the workflow. For each batch it:

1. calls your copy of the workflow by its ID (`galaxy_workflow_id`);
2. creates a new history, `zenodo-harvest-<run ID>-batch-NNN`;
3. uploads `work_list.json` into it;
4. starts the workflow with the inputs `work list`, `use llm` and `llm model`, found by their **labels**, not by step numbers. So the workflow can be edited without breaking the Action, as long as the labels stay.

## 1. Download: `zenodo_nomad_download` tool

**Input:** `work_list.json` from the Action. It lists, per Zenodo record, the files to download (`key`, `size`, `md5`), the record's metadata, and `known_sha256`: raw files that must not be converted again. It also holds the rules to classify files (`raw_extensions`, `context_extensions`, `ignore_patterns`) and the size limits (`limits`). See [Reference > Zenodo harvest files > `work_list.json`](../reference/zenodo_harvest_files.md#work_listjson).

**What it does:**

1. Downloads each file with [zenodo_get](https://github.com/dvolgyes/zenodo_get){:target="_blank" rel="noopener"} and checks its MD5 against the work list.
2. Extracts `.zip` archives safely. An archive is refused, and nothing of it extracted, when a path is absolute, contains `..` or is a symbolic link ("zip slip"), or when its total extracted size is above `max_uncompressed_bytes` ("zip bomb"). Archives inside an archive are not extracted.
3. Gives each file a *role*:
    - `raw`: its extension is in `raw_extensions`. It is converted, unless its SHA-256 is in `known_sha256`.
    - `context`: its extension is in `context_extensions`, for example a readme. It describes the experiment.
    - `ignored`: it matches `ignore_patterns`, or has neither extension.
4. Finds the context of each raw file with the *folder rule*: the context files in the raw file's own folder and every parent folder of the same archive, plus the record's loose context files.
5. Reads the text of the context files. PDF text is read with [pdftotext](https://poppler.freedesktop.org/){:target="_blank" rel="noopener"}. A CSV file gives text only if it is at most 300 kB and not a table of numbers.

A file that cannot be handled is recorded in the manifest with its reason; the job still succeeds.

**Outputs:**

| Output | Format | Used by |
|---|---|---|
| Manifest | `manifest.json`: one row per archive and per file, with SHA-256, role, action and reason | `report`, the Action |
| Raw files | List of files | `header`, `convert`, `report` |
| Context bundles | One JSON per raw file: record metadata, the raw file, and the text of its context files | `detect_input`, `eln`, `llm_input`, `merge` |
| Context files | List of files | `report` (for `Complementaries`) |
| `no_answer`, `no_header`, `no_eln` | Fixed files | Helper steps, in place of a failed job |

The manifest and bundle keys are in [Reference > Zenodo harvest files](../reference/zenodo_harvest_files.md#manifestjson).

The manifest's `tool_version` is the converter's ID and version (the download step's `pipeline_version`). When it changes, the Action converts the files that failed before once more.

## 2. ELN files: `pynxtools_spm_eln_files` tool

The ELN tools hold no knowledge about SPM. That knowledge comes from [`pynxtools-spm`](https://github.com/FAIRmat-NFDI/pynxtools-spm){:target="_blank" rel="noopener"} as two files, written once per run:

- **ELN rules** (`eln_rules.yaml`): the NeXus definitions with their technique, raw file extensions, header markers and allowed scan modes; and which ELN fields may be filled and how they are checked.
- **ELN instructions** (`eln_instructions.md`): the text for the LLM. It has one section per job part: `# Detection`, `# Common`, one per definition (`# NXstm`, `# NXsts`, `# NXafm`) and `# Output`.

A short part of the rules:

```yaml
definitions:
  NXstm:
    technique: STM
    extensions: [.sxm, .sm4]
    header_markers: []
    scan_mode: [constant height, constant current]
  NXafm:
    technique: AFM
    extensions: [.spm, .txt, .flt]
    header_markers:
      - '\bFrequency_Shift\b'
    scan_mode: [contact mode, tapping mode, non-contact mode, peak force tapping mode]
fill:      # fields the LLM may fill when the rule ELN has no value
  - Sample.name
  - scan_mode
replace:   # fields the LLM always writes; the rule value is the fallback
  - experiment_description
header:    # fields that may be filled from the raw file header alone
  - Sample.name
  - scan_mode
exact:     # value must be one of the definition's allowed values
  - scan_mode
literal:   # value must stand in its quote
  - Instrument.hardware.model
```

The optional workflow inputs `eln rules` and `eln instructions` replace these files for one run, for example to test a fix before it goes into `pynxtools-spm`.

## 3. Raw file header: `spm_raw_header` tool

Reads each raw file's header (its metadata) with [gwyddionpy](https://github.com/FAIRmat-NFDI/gwyddionPy){:target="_blank" rel="noopener"} and writes it as JSON. gwyddionpy reads many SPM formats, also binary ones. For a file it cannot read, the tool writes the file's leading text. The ELN tools use the header to detect the technique and to check LLM quotes.

## 4–5. Technique detection and the ELN

The converter needs an *ELN* (`eln_data.yaml`) next to each raw file: metadata that the raw file does not hold, such as the technique, the NeXus definition, the sample and the user. Five steps build it. Three are from the `nexus_eln` tools and two are [LLM Hub](https://galaxyproject.org/news/2025-10-10-llm-hub/){:target="_blank" rel="noopener"} jobs:

```mermaid
flowchart TB
  bundle[/"context bundle<br/>(download)"/]
  header[/"header JSON<br/>(spm_raw_header)"/]
  rules[/"eln_rules.yaml, eln_instructions.md<br/>(eln_files)"/]
  detect_in["nexus_llm_input<br/>stage: detect"]:::eln
  llm1["llm_hub<br/>detection job"]:::llm
  builder["nexus_eln_builder"]:::eln
  eln_in["nexus_llm_input<br/>stage: eln"]:::eln
  llm2["llm_hub<br/>ELN job"]:::llm
  merge["nexus_eln_llm_merge"]:::eln
  out[/"eln_data.yaml<br/>(to the converter)"/]
  bundle & header & rules --> detect_in
  detect_in -->|"text files: Detection section,<br/>header, record.txt, context texts"| llm1
  llm1 -->|"answer: technique,<br/>scan mode, quotes"| builder
  bundle & header & rules --> builder
  builder -->|rule ELN| eln_in
  bundle & header & rules --> eln_in
  eln_in -->|"text files: Common + NX section + Output,<br/>base_eln.txt, header, record.txt, context texts"| llm2
  llm2 -->|"answer: ELN values, quotes"| merge
  builder -->|rule ELN| merge
  bundle & header & rules --> merge
  merge --> out
  classDef eln fill:#fff1c2,stroke:#b38f00,color:#000
  classDef llm fill:#f6d5f0,stroke:#9c3d8c,color:#000
```

The idea: first fill what rules can find, then let the LLM fill only the empty fields, and keep an LLM value only if its quote is found in the dataset's own files. Nothing is guessed.

### 4a. `nexus_llm_input` tool, stage `detect`

Writes the input of the detection job for one raw file.

- **Inputs:** context bundle (`download`), header (`spm_raw_header`), rules and instructions (`eln_files`).
- **Output:** a list of text files:
    - `eln_instructions.txt`: only the `Detection` section of the instructions;
    - `<raw file>_header.json` (or `_header.txt` for a text header);
    - `raw_file.txt`: the raw file's path and its context files, nearest folder first (folder and file names often name the sample);
    - `record.txt`: the record's title, keywords, related works and description;
    - one text file per context file with text.

The tool stops if a section is missing, or if it misses a technique, field or allowed value of the rules. So the two files stay in step.

### 4b. `llm_hub` tool, detection job

Sends the text files and a fixed prompt to the model in `llm model` (a *multimodal* model of the Galaxy server, that is, one that reads text and images, for example `mistral-medium-3.5-e-infra.cz` on usegalaxy.eu), at temperature 0. LLM Hub sends one chat request to the server's LLM service. The answer is a Markdown file with two YAML blocks: the values, and the evidence for each value.

````markdown
```yaml
technique: AFM
scan_mode: tapping mode
```

```yaml
evidence:
  technique:
    file: 4_readme.txt
    quote: "AFM data of NaCl islands on Cu(111)."
  scan_mode:
    file: 4_readme.txt
    quote: "Measured in tapping mode with a Cypher ES microscope at room-temperature."
```
````

The step is skipped when `use llm` is off.

### 4c. `nexus_eln_builder` tool

Builds the *rule ELN*: every value that rules can find, and nothing else.

- **Inputs:** context bundle, header, rules, and the detection answer (optional).
- **Technique and NeXus definition:** the first of
    1. the tool's **Experiment technique** parameter, if it is not `auto` (the workflow uses `auto`);
    2. the detection answer, if its quote is found in a source file (header, record text, context files);
    3. the rules' `header_markers` (regular expressions on the header), if only one technique matches;
    4. the raw file's extension, as listed in the rules (for example `.sxm` → STM, `.dat` → STS, `.spm` → AFM).
- **Other values:**
    - `identifier_collection`, `citeID`, `experiment_description`: the record's DOI, creators, title and description;
    - `Sample/name`, `Sample/description`, `scan_mode`: lines such as `Sample: Au(111)` or `Scan mode: constant current` in the context files; else `scan_mode` from the detection answer, if its quote is found and the value is allowed;
    - `User`: the person who runs the harvest, from the work list.
- **Outputs:** the rule ELN (YAML), and an ELN report that lists every technique candidate, any conflict, the fields not found, and the file each value came from.

A short rule ELN:

```yaml
# ELN built from Zenodo record 17202182 for T190613_004.sxm.
# Not found in the record or its context files: Sample.name.
experiment_technique: STM
definition: NXstm
identifier_collection: https://doi.org/10.5281/zenodo.17202182
citeID:
  doi:
  - 10.5281/zenodo.17202182
  author:
  - Doe, Jane
User:
- name: Test Person
  affiliation: Example Institute
  role: harvested and converted the data
scan_mode: constant current
```

### 5a. `nexus_llm_input` tool, stage `eln`

Writes the input of the ELN job for one raw file.

- **Inputs:** context bundle, rule ELN (`eln`), header, rules, instructions.
- **Output:** the same list as in stage `detect`, but `eln_instructions.txt` holds the `Common` section, the section of the ELN's definition (for example `NXstm`) and `Output`. It also adds `base_eln.txt`: the rule ELN, with the fields the LLM may fill set to `null`. `experiment_description` is always `null`, because the LLM writes it.

Without a known definition, only `base_eln.txt` is written.

### 5b. `llm_hub` tool, ELN job

Same as the detection job, with the ELN text files. The answer has the same two YAML blocks: the ELN keys with values, and the evidence per dotted field path, for example:

````markdown
```yaml
Sample:
  name: beta-Bi2Pd(001) single crystal
```

```yaml
evidence:
  Sample.name:
    file: readme.txt
    quote: "beta-Bi2Pd(001) single crystals"
```
````

### 5c. `nexus_eln_llm_merge` tool

Checks the LLM answer and merges the values that pass into the rule ELN.

- **Inputs:** context bundle, rule ELN, answer (`llm`), header, rules, instructions.
- **Which fields:** only the rules' `fill` fields that the rule ELN left empty, and the `replace` fields. Every other key of the answer is ignored. Values of the rule ELN are kept.
- **Checks per field:**
    - **Evidence:** the quote must be in a source file (context texts, `record.txt`, `raw_file.txt`, header), never in the instructions or the base ELN. A quote that is only a header key is no evidence.
    - **Header fields:** a quote found only in the header fills only the rules' `header` fields.
    - **Exact values** (`literal` fields): the value must stand in its quote.
    - **Allowed values** (`exact` fields, for example `scan_mode`): the value must be one of the definition's values.
    - **Formula:** it must stand as a word in its quote, with the same case.
    - **Copied examples:** a value taken from an `Example:` of the instructions is dropped, unless a source has it too.
    - **Clean-up:** formulas without spaces; names in ASCII (`β-Bi2 Pd` → `beta-Bi2Pd`).
- **Outputs:** `eln_data.yaml` (the ELN the converter reads), and an ELN LLM report: per field kept, dropped (with the reason) or not filled, with its quote and file.

Without an answer (LLM off, skipped step, or no YAML in the answer), the output is the rule ELN. A failed LLM job gives the status `llm_failed`, and the rule ELN is used.

### With `use llm` off

Both `llm_hub` steps are skipped. The builder then takes the technique from the header markers or the extension, and the merge step returns the rule ELN unchanged. Turn the LLM off on a Galaxy server without LLM Hub models, for example a local test Galaxy.

## 6. Convert: `pynxtools_spm_converter` tool

Converts each raw file and its `eln_data.yaml` to a NeXus file with [pynxtools](https://github.com/FAIRmat-NFDI/pynxtools){:target="_blank" rel="noopener"} and the `spm` reader. The NeXus definition comes from the ELN (`nxdl: auto`).

**Outputs:** the NeXus file, a converter log and a status JSON. A file that cannot be converted gives a `failed` status with the reason; the job still succeeds.

```json
{
  "sha256": "c941e1bfe10354165cd564e677a535cf88303e189e386e54f4b64603a9369fd9",
  "status": "failed",
  "error": "ValueError: No valid parser found to parse the file: 17533355-c941e1bfe103-broken.sxm",
  "raw_name": "17533355-c941e1bfe103-broken.sxm",
  "reader": "spm",
  "nxdl": "NXstm",
  "tool_version": "<converter version>"
}
```

## 7. Report: `nexus_report_builder` tool

Joins the manifest with the converter's outputs by SHA-256 and writes:

| Output | Content | Used by |
|---|---|---|
| `results` | `results.json`: status per raw file, and `nexus_path`, the NeXus file's path in the project zip | The Action (state) |
| `projects` | One zip per record version with at least one converted raw file, laid out as `<version DOI>/<raw file stem>/` and `<version DOI>/Complementaries/` | The Action (NOMAD projects) |
| `logs` | One log per record version, named after its DOI | People |
| `summary` | An HTML summary of the run | People |

A raw file that was sent for conversion but has no status gets `failed` with the error `no_result`.

## When a job fails

When a job fails, Galaxy pauses the jobs after it. A paused job never ends. A step that waits for a whole list would then wait forever, and the run would stop. So the workflow puts a fixed file in place of a failed or paused job, with Galaxy's [`__KEEP_SUCCESS_DATASETS__`](https://galaxyproject.github.io/foundry/patterns/collection-cleanup-after-mapover-failure/){:target="_blank" rel="noopener"} step:

| Failed job | Replaced by | Result for the file |
|---|---|---|
| `header` | `no_header` (step `headers`) | The ELN comes from the rules or the extension |
| `detect` or `detect_input` | `no_answer` (step `detect_answers`) | Rule ELN, status `llm_failed` |
| `eln` | `no_eln`, an empty ELN (step `elns`) | The converter reports `failed` (no definition) |
| `llm` or `llm_input` | `no_answer` (step `llm_answers`) | Rule ELN, status `llm_failed` |
| `merge` or `convert` crashes | Dropped by the `keep_*` steps | The report lists it as `failed` (`no_result`) |
| `download`, `eln_files` or `report` crashes | Nothing | No report: the batch fails, and its files come again in the next run |

How the Action stores each result:

| Result in Galaxy | Status in `state.json` | Next run |
|---|---|---|
| Converted | `success` | Left out |
| Conversion failed | `failed` | Left out; converted again when the converter version changes |
| No result (a job crashed or was dropped) | `retry` | Converted again. After 3 runs in a row without a result: `failed` |
| LLM failed (`llm_failed`, only in the Galaxy ELN LLM report) | Like any other file: `success` if the conversion with the rule ELN worked | Left out; not run again for the LLM values |

If the Galaxy run stays on paused jobs for 10 polls in a row, the Action cancels it. The batch fails, and its files stay for the next run.

## Related pages

- [Explanation > Zenodo harvest](zenodo_harvest.md)
- [Tutorials > Harvest SPM datasets from Zenodo](../tutorial/zenodo_harvest.md)
- [Reference > Zenodo harvest files](../reference/zenodo_harvest_files.md)
- [Reference > Zenodo harvest settings](../reference/zenodo_harvest.md)
