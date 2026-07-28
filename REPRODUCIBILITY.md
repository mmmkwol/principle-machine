# Reproducing the Principle Machine 0.1.0 snapshot

Software archive: https://doi.org/10.5281/zenodo.21623899  
Associated paper: https://doi.org/10.5281/zenodo.21622085

## Scope

This archive separates two reproducibility layers:

1. **Program layer**: deterministic execution and offline replay from a fixed
   IR, code snapshot, dependency set, and runtime environment.
2. **Natural-language layer**: model-dependent translation from prompts to IR.
   The original model outputs are preserved as research artifacts, but exact
   regeneration also depends on provider, model version, prompt, and service
   behavior.

## Environment

The reported paper experiments used:

- Windows 10 10.0.19045;
- Python 3.13.9;
- direct dependencies pinned in `requirements.lock`;
- `Pro/deepseek-ai/DeepSeek-V3.2` through SiliconFlow for the natural-language
  experiments;
- temperature 0 and independent fresh conversations.

Python 3.12 is the recommended installation target; the source uses Python
3.10-or-newer syntax.

## Installation

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.lock
```

## Deterministic regression suite

No API key or network access is required:

```powershell
python -B -m unittest discover -s tests -v
```

Expected result for this snapshot: 204 tests pass.

## Deterministic paper experiment

Write a fresh result set to a new directory so that the archived evidence
remains unchanged:

```powershell
python -B paper_v3_experiments.py `
  --output-dir reproduction\v3_core `
  --repeats 10
```

Compare the generated JSON, CSV, and Markdown summaries with
`paper_experiments/v3_core/`.

## Desktop application

```powershell
python ui_qt.py
```

Natural-language operation requires a local model configuration:

```powershell
Copy-Item configs\models.example.json configs\models.json
```

Add credentials only to the local `configs/models.json`. That file is excluded
from the release and must never be uploaded.

## Archived evidence

- `paper_experiments/v3_core/`: deterministic A-series results;
- `paper_experiments/v3_nl/`: B-series paired natural-language results and
  end-to-end D evidence;
- `paper_experiments/v3_exploratory/`: post hoc E1/E2 evidence.

The development-time directories `test/`, `test1/`, and `test2/` are not part
of the scientific artifact.
