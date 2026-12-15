# Welcome to the `nomad-eosc-galaxy-actions` documentation

A NOMAD Actions plugin for the EOSC demonstrator with Galaxy.

## What this plugin does

[NOMAD](https://nomad-lab.eu){:target="_blank" rel="noopener"} is FAIRmat's research data platform for Materials Science; [Galaxy](https://usegalaxy.eu){:target="_blank" rel="noopener"} is a widely-used scientific workflow platform. This NOMAD plugin connects the two through [**NOMAD Actions**](https://docs.nomad-lab.eu/howto/plugins/types/actions.html){:target="_blank" rel="noopener"} (NOMAD's plugin entry point for long-running asynchronous tasks). Each Action sends data to a Galaxy workflow, waits for the run, and stores the result in NOMAD. Galaxy does the computing; NOMAD keeps the data and its searchable description.

The plugin has two Actions:

| Action | Data comes from | Galaxy does | Result in NOMAD |
|---|---|---|---|
| `find_peaks` | An XPS entry in NOMAD | Finds the peaks of the spectrum | A new entry with the peaks, in the same project |
| `zenodo_harvest` | Open datasets on [Zenodo](https://zenodo.org){:target="_blank" rel="noopener"} | Downloads the files, builds the metadata (ELN), converts raw SPM files to NeXus | One project per Zenodo dataset, linked to its DOI |

### `find_peaks` Action: XPS peak finding

`find_peaks` sends an XPS spectrum to a Galaxy workflow bundling its [`XPS peak finding` tool](https://usegalaxy.eu/?tool_id=pynxtools_peak_finding){:target="_blank" rel="noopener"} (built on [`pynxtools-xps`](https://github.com/FAIRmat-NFDI/pynxtools-xps){:target="_blank" rel="noopener"}) for peak detection, and links the annotated result back into NOMAD as a new entry once the Galaxy run completes.

The round trip end to end:

```text
Entry in NOMAD --> Action trigger --> NOMAD Action --> Galaxy workflow run
                                                            │
New NOMAD entry <-------------------------------------------┘
```

### `zenodo_harvest` Action: SPM datasets from Zenodo

`zenodo_harvest` finds openly licensed scanning probe microscopy (SPM) datasets on Zenodo, for example STM, STS and AFM data. A Galaxy workflow downloads them, fills an electronic lab notebook (ELN) for each raw file (optionally with a large language model, LLM) and converts the raw files to [NeXus](https://www.nexusformat.org){:target="_blank" rel="noopener"} with [`pynxtools-spm`](https://github.com/FAIRmat-NFDI/pynxtools-spm){:target="_blank" rel="noopener"}. The Action stores each dataset as a NOMAD project that links back to its Zenodo DOI. It remembers what it has done, so a weekly run only handles new files.

```text
Zenodo search --> NOMAD Action --> Galaxy workflow run --> NOMAD projects
                       ▲                                        │
                       └──── state: which files are done ◄──────┘
```

### Why

This is an interoperability demonstrator in the context of the [German node of the European Open Science Cloud (EOSC)](https://eosc.eu/building-the-eosc-federation/eosc-node-germany){:target="_blank" rel="noopener"}. It cuts both ways: for NOMAD, the concrete goal is to show that a NOMAD-stored dataset can be processed by an external workflow platform like Galaxy without leaving NOMAD's data model, and that the round trip is reproducible and inspectable on both sides; for Galaxy, it shows that Galaxy can interface with other platforms under the EOSC node, with NOMAD as an example. See [Explanation > NOMAD, Galaxy and Actions](explanation/basics.md) for the full technical picture.

## Introduction

<div markdown="block" class="home-grid">
<div markdown="block">

### Tutorial

New to this plugin? Or are you from the Galaxy team and want to see the round trip work without a NOMAD deployment? Start here.

- [Tutorials > Find peaks in an XPS spectrum](tutorial/find_peaks.md)
- [Tutorials > Harvest SPM datasets from Zenodo](tutorial/zenodo_harvest.md)

</div>
<div markdown="block">

### How-to guides

How-to guides provide step-by-step instructions for a wide range of tasks, with the overarching topics:

- [How-to guides > Install this plugin](how_to/install_this_plugin.md)
- [How-to guides > Find peaks in a spectrum](how_to/find_peaks.md)
- [How-to guides > Run a Zenodo harvest](how_to/run_zenodo_harvest.md)
- [How-to guides > Configure the Zenodo harvest](how_to/configure_zenodo_harvest.md)
- [How-to guides > Rerun a failed Zenodo harvest](how_to/rerun_zenodo_harvest.md)
- [How-to guides > Contribute to this plugin](how_to/contribute_to_this_plugin.md)
- [How-to guides > Contribute to the documentation](how_to/contribute_to_the_documentation.md)

</div>

<div markdown="block">

### Explanation

The Explanation section provides background knowledge on this plugin:

- [Explanation > NOMAD, Galaxy and Actions](explanation/basics.md)
- [Explanation > Find peaks](explanation/find_peaks.md)
- [Explanation > Zenodo harvest](explanation/zenodo_harvest.md)
- [Explanation > Zenodo harvest Galaxy workflow](explanation/zenodo_harvest_workflow.md)

</div>
<div markdown="block">

### Reference

The Reference section lists all settings and files:

- [Reference > Find peaks settings](reference/find_peaks.md)
- [Reference > Zenodo harvest settings](reference/zenodo_harvest.md)
- [Reference > Zenodo harvest files](reference/zenodo_harvest_files.md)

</div>
</div>

<h2> Contact </h2>

For questions or suggestions:

- Open an issue on the [`nomad-eosc-galaxy-actions` GitHub](https://github.com/FAIRmat-NFDI/nomad-eosc-galaxy-actions/issues){:target="_blank" rel="noopener"}
- Join our [Discord channel](https://discord.gg/Gyzx3ukUw8){:target="_blank" rel="noopener"}
- Get in contact with our [lead developers](contact.md).

<h2>Project and community</h2>

The work is funded by the Deutsche Forschungsgemeinschaft (DFG, German Research Foundation) - [460197019 (FAIRmat)](https://gepris.dfg.de/project/460197019?lang=en){:target="_blank" rel="noopener"}.