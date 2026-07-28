# Principle Machine

**English** | [中文](README.zh-CN.md)

Principle Machine is a neuro-symbolic world-simulation prototype whose
computational core consists of **explicit, executable physical laws**. It
addresses a specific weakness of language-model-only reasoning: an LLM may
interpret natural language and propose structured candidates, but the program
retains authority over parameter resolution, physical adjudication, numerical
execution, state updates, and process evolution.

Associated paper: Tian Yuan, *Principles as Dynamics: A Program-Governed World
Simulation Prototype*, [DOI: 10.5281/zenodo.21622085](https://doi.org/10.5281/zenodo.21622085).

Software archive: [DOI: 10.5281/zenodo.21623899](https://doi.org/10.5281/zenodo.21623899).

> **Let the language model interpret the world; let the program decide how the
> world evolves.**

The current desktop UI and most generated explanations are in Chinese. The
computational identifiers, formal IR, schemas, and replay records are
language-neutral or English-based. A full bilingual UI is planned separately;
this English README documents the frozen 0.1.0 research snapshot.

## See one run

The example below starts from a natural-language request: launch a ball
horizontally at `10 m/s` from a height of `5 m`, ignore air resistance, and
simulate until ground contact.

The LLM proposes a structured interpretation. The program then validates the
IR, object types, inputs, preconditions, and executable-law contract before it
creates an isolated simulation session. The right-hand calculation view shows
the actual program trace: one integration step, event-driven advancement,
pre- and post-event state, step hashes, and explicit state commitment.

![White-box projectile execution in the Principle Machine desktop UI](docs/assets/readme/white-box-execution.png)

The program locates ground contact at `t = 1.01015 s` and
`x = 10.1015 m`. The speed immediately **before** contact is
`14.0712 m/s`. The terminal `ground_contact` transition then sets the
post-event velocity to zero; the discontinuity is an explicit event
transition, not a numerical artifact.

<p align="center">
  <img src="docs/assets/readme/projectile-trajectory.png" width="49%" alt="Deterministic horizontal-projectile trajectory from 5 metres to ground contact">
  <img src="docs/assets/readme/projectile-3d.gif" width="49%" alt="3D observation-layer animation driven by the projectile simulation trace">
</p>

The 3D view is a replaceable **observation layer** driven by the deterministic
timeline; it is not presented as a general-purpose 3D physics engine.

Full exported evidence:

- [20 m free-fall simulation record](sample/20260728_074448.md), with 203
  trace steps, one terminal event, explicit commit, and a replayable session;
- [horizontal-projectile simulation record](sample/20260728_074806.md), with
  parameter provenance, event localization, state and trajectory hashes, and
  packaged visual assets.

### What makes this more than “an LLM calling a formula”

- **Asymmetric authority:** the LLM may propose semantic interpretations, but
  it cannot select an invalid physical model, advance simulation state, or
  commit a prediction as fact.
- **Executable law contracts:** a law declares inputs, outputs, units,
  applicable objects, preconditions, numerical domain, state mappings,
  invariants, postconditions, version, and contract hash.
- **Transactional state:** candidate trials, failed formula chains,
  hypotheses, and prediction branches cannot silently modify persistent
  world state. Simulation requires explicit commit.
- **Execution evidence:** results remain traceable to formal IR, parameter
  provenance, law version, state deltas, events, hashes, and offline replay.

## Quick start

Python 3.12 is recommended; Python 3.10 or later is required.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.lock
Copy-Item configs\models.example.json configs\models.json
python ui_qt.py
```

Add an OpenAI-compatible chat-completions endpoint and API key to
`configs/models.json` for the natural-language path. The deterministic tests,
IR replay, and core reproducibility experiments do not require an LLM or
network connection.

## Design principles

1. **Separate LLM and program authority.** The LLM does not perform
   authoritative numerical computation, and the program does not silently
   guess natural-language intent.
2. **Deterministic execution.** Given the same complete IR, code version, and
   dependency versions, program-level results should be replayable.
3. **White-box evidence.** Laws, parameters, provenance, calculation steps,
   state changes, events, and fallback paths should remain inspectable.
4. **Program-governed state.** Every value committed to world state must pass
   program-defined contracts.
5. **Isolation of facts and assumptions.** Hypothetical reasoning must not
   contaminate persistent world state.

The current prototype covers a limited set of idealized physical models. It
includes object state, calculation logs, transactional formula chains,
continuous evolution, timelines, plots, and 3D animation. It is a research
prototype and must not be used for safety-critical or high-risk decisions.

## Authority boundary

```text
User natural language
  -> LLM routing and candidate generation (1-3 mutually exclusive readings)
  -> Program adjudication (IR / preconditions / objects / inputs / sandbox)
  -> One valid interpretation, or a request for user clarification
  -> Parameter resolution
  -> Formula engine (deterministic computation)
  -> State machine / evolution functions / timeline
  -> Program conclusion
  -> Optional LLM natural-language rendering (presentation only)
```

Reproducibility has two distinct layers:

- **Program-level reproducibility:** the same IR, code, and dependencies
  produce the same calculation.
- **End-to-end reproducibility:** natural language to IR still depends on the
  model, prompt, and sampling configuration, and therefore must not be
  conflated with deterministic program execution.

## Repository map

```text
formula_engine.py       Formula registry and deterministic calculations
law_model.py            Unified executable-law contract
law_executors.py        Deterministic law executors
law_registry.py         Domains, conditions, state mappings, and checks
physics_reference.py    Reference values for bodies, materials, and objects
param_resolver.py       Semantic labels to deterministic values
llm_client.py           LLM translation and result rendering
router.py               Calculation/conversation routing
state_machine.py        Object state and calculation log
evolution.py            Continuous evolution functions
timeline.py             Phase/event timeline
core.py                 Main application workflow
candidate_engine.py      Candidate expansion, checks, sandboxing, adjudication
simulation.py            Continuous simulation, events, branches, and replay
simulation_adapter.py    Validated formula/IR to simulation-program adapter
simulation_session.py    Sessions, branches, commit, and convergence reports
ui_qt.py                 PyQt desktop interface
run_record.py            Structured records and offline IR replay
schemas/                 Machine-readable IR and simulation schemas
tests/                   Offline deterministic regression tests
tests/fixtures/          Fixed structured test cases
paper_experiments/       Archived evidence reported in the paper
```

## Dependency notes

`requirements.in` lists direct dependencies. `requirements.lock` pins the
baseline direct-dependency versions. When dependencies change, rerun the full
test suite and update both the lock file and recorded environment metadata.

## Model configuration and credentials

Copy the safe template and add your own model-service settings:

```powershell
Copy-Item configs\models.example.json configs\models.json
```

`configs/models.json` is ignored by version control and excluded from release
archives. Never commit a real API key. Revoke and replace any credential that
has appeared in a public repository or log.

The natural-language path requires an OpenAI-compatible chat-completions API.
The deterministic test suite and core reproducibility experiments do not
require an LLM or network access.

## Timeline, calculation view, and 3D output

- A normal adjudication constructs an analytic timeline from formula results
  and can generate velocity, position, trajectory, and phase plots.
- Continuous simulation constructs a separate timeline from the deterministic
  trace of the active branch. It refreshes after `step`, `run_event`, and
  `run_complete`.
- The simulation calculation view accumulates integrator information, time
  intervals, step counts, active laws, state deltas, event localization, and
  step hashes. Creating a session alone does not perform integration.
- The 3D animation reads the current UI data source: the analytic timeline for
  normal adjudication or the active branch trace for continuous simulation.
  GIF output requires `matplotlib`, `numpy`, and `Pillow`.
- Markdown export creates a sibling `<timestamp>_assets` directory containing
  the current plot and any successfully generated 3D GIF. If a simulation
  session exists, it also writes a replayable `simulation_session.json`
  containing the trace, events, law and branch contracts, and hashes. Reports
  contain packaged relative links rather than local temporary paths.
- `commit` is the only simulation operation that may update real state.
  Plotting and animation are read-only.

## Tests

The core tests use no LLM, network connection, or GUI:

```powershell
python -m unittest discover -s tests -v
```

The 0.1.0 release snapshot passes **204/204 tests**. Coverage includes
individual formulas, transactional chains, IR migration and validation,
candidate adjudication, executable-law contracts, continuous simulation,
events, multi-object atomic updates, law composition, state branches,
prediction and causal queries, traces, replay, visualization adapters, and
evidence export.

These are software regression tests, not 204 scientific experiments. They
compare structured behavior and numerical results rather than wording that may
change during documentation work.

## Structured run records

`run_record.py` supports:

1. offline replay of complete IR without an LLM; and
2. JSONL records containing input, environment, IR, results, and hashes.

```powershell
python run_record.py replay tests\fixtures\baseline_cases.json --case free_fall_20m
python run_record.py replay tests\fixtures\baseline_cases.json --case free_fall_20m --record
```

Records are written to `run_records/YYYY-MM-DD.jsonl` by default and may
contain user input, so they are excluded from version control and public
release archives. `record_hash` detects content changes; it is not a
cryptographic signature.

## Formal intermediate representation

All calculation-oriented translations are deterministically migrated to and
validated as `yuanli.ir/v1`. The IR separates formula programs, objects,
relations, facts, estimates, assumptions, units, dimensions, and provenance.
An invalid IR cannot enter the formula engine.

See `docs/IR_V1.md` and
`schemas/translation_ir_v1.schema.json`.

```powershell
python run_record.py migrate-ir examples\free_fall_v0.json free_fall.yuanli.json
python run_record.py replay-ir free_fall.yuanli.json
```

## State and transaction contracts

World state uses `velocity` for one-dimensional scalar velocity and `vx`/`vy`
for two-dimensional velocity components. Formula executors may retain
domain-specific names such as `final_velocity` or `v_final`; state mappings
translate them into canonical fields. Legacy state files are migrated on
import.

Formula chains are transactional. Scene initialization, chained calculations,
and timelines are first applied to a working copy. The state is committed only
if every step succeeds; otherwise the transaction rolls back. Hypothetical
execution never modifies real state.

## Program adjudication of multiple candidates

For an unambiguous request, the translation layer may return a single
interpretation. When genuine ambiguity exists, the LLM may propose up to three
mutually exclusive candidates. The program evaluates each candidate in cloned
state by validating the IR, machine-readable preconditions, object types,
input satisfiability, and an actual sandbox call to the formula engine.

Execution proceeds automatically only when one candidate remains valid. If
multiple valid candidates produce different predictions, execution stops for
user selection. Deterministic scoring is used only when their outputs are
strictly equivalent. After user selection, the program revalidates the chosen
candidate without asking the LLM to decide again.

See `docs/T3_CANDIDATE_ADJUDICATION.md`.

## Executable laws and continuous simulation

`LawDefinition` declares each law's inputs, outputs, applicable object types,
preconditions, numerical domain, approximations, state mappings, executor,
invariants, and postconditions. The existing formula engine remains the
deterministic numerical backend. All **34/34 registered physical
relation/law templates** have native contracts; the count is not a claim of
covering 34 complete domains or of enumerating physics.

The `yuanli.simulation/v1` kernel provides:

- versioned state snapshots and value provenance;
- explicit active processes;
- a deterministic event queue and event-driven advancement;
- phase-boundary contracts;
- atomic multi-object updates;
- declared law-composition and conflict resolution;
- state branches with closed ancestry;
- read-only prediction queries; and
- read-only causal queries.

Simulation records law versions and contract hashes in both the program and
every step. Replay explicitly rejects a record when the executable-law
contract has changed.

Current analytic benchmarks include free fall, projectile motion, uniformly
accelerated motion, and simple harmonic motion. Simulation supports pause,
resume, branching, explicit commit, step hashes, and offline replay. A
prediction branch never commits itself to the real `PhysicsStateMachine`.

The `simulate` intent is connected to the formal IR and main workflow. The
program creates an isolated session without calculating the endpoint in
advance. The desktop simulation tab provides step, next event, run to
completion, pause, resume, commit, and discard controls. Only explicit commit
changes real world state.

```python
from simulation import make_free_fall

engine = make_free_fall(20, dt=0.1)
report = engine.simulate_until(1.0)
record = engine.export_record()
```

See:

- `docs/T4_EXECUTABLE_LAWS.md` for executable-law contracts;
- `docs/T5_CONTINUOUS_SIMULATION_PROTOTYPE.md` for the simulation design;
- `schemas/` for all machine-readable contracts; and
- `docs/ROADMAP_T0_T7_STATUS.md` for the internal development-roadmap status.

## Paper and reproducibility evidence

The paper characterizes Principle Machine as a
**program-governed, explicit-law world-simulation prototype**. The LLM proposes
structured candidates; the program owns contract checking, physical-law
execution, state commitment, and replayable evidence. Language-model prose is
not treated as physical truth.

Relevant materials:

- [Associated paper](https://doi.org/10.5281/zenodo.21622085) — archived
  English and Chinese PDF editions;
- `docs/PAPER_V3_CLAIMS_AND_SCOPE.md` — claim boundaries;
- `docs/PAPER_V3_EXPERIMENT_PROTOCOL.md` — experiment protocol;
- `docs/PAPER_V3_EXPERIMENT_TASKS.md` — confirmatory experiment status;
- `paper_experiments/v3_nl/RESULTS_SUMMARY.md` — natural-language and
  end-to-end results; and
- `paper_experiments/v3_exploratory/RESULTS_SUMMARY.md` — exploratory complex
  cases.

Core numerical agreement, step-size convergence, repeated determinism, and
record replay can be reproduced without an LLM or GUI:

```powershell
python paper_v3_experiments.py --output-dir paper_experiments\v3_core --repeats 10
```

Machine-readable JSON, metric CSV, and Markdown summaries are written under
`paper_experiments/v3_core/`.

The archived confirmatory studies include 30 Principle Machine runs and 30
direct-answer runs from the same LLM across six natural-language boundary
problems, plus two end-to-end white-box cases with evidence before and after
commit. E1 and E2 are three-run exploratory stress cases and are reported
separately rather than included in the confirmatory statistics.

For the complete reproduction procedure and evidence boundary, see
`REPRODUCIBILITY.md`.

## Current research limitations

- Natural language to candidate set is still generated by an LLM and does not
  inherit program-level determinism.
- The 34 templates have machine-readable object and numerical-domain
  constraints, but specialized predicates cover only common mutually
  exclusive natural-language scenarios.
- State-field naming and some cross-formula contracts need further
  unification.
- The analytic timeline and continuous simulator are not yet a single
  general-purpose multi-body event network.
- Native continuous simulation currently covers four motion families and does
  not yet provide general contact, collision response, adaptive time steps, or
  a unified force graph.
- Reference-table estimates are not physical laws and remain distinct from
  user-provided and program-calculated values.
- The law library covers only a limited set of idealized models and their
  stated applicability conditions.

## Licensing

- Source code: GNU General Public License v3.0 only
  (`GPL-3.0-only`), in `LICENSE`.
- `paper_experiments/` and Markdown research documentation: Creative Commons
  Attribution 4.0 International (`CC BY 4.0`), in `LICENSE-DATA`.
- Exact scope: `LICENSE_SCOPE.md`.
- Third-party packages are not redistributed in the source archive and remain
  under their respective licenses; see `THIRD_PARTY_NOTICES.md`.

## Baseline change policy

When changing formulas, state fields, executable-law contracts, or replay
semantics:

1. add or update the corresponding tests;
2. identify the change as a bug fix, contract migration, or law change;
3. preserve a migration path for older IR, or explicitly report
   incompatibility;
4. run the complete test suite; and
5. never conceal unexplained behavioral changes by merely changing expected
   values.
