# Principle Machine 0.1.0

Release date: 2026-07-27

This is the first public research snapshot associated with:

Tian Yuan. *Principles as Dynamics: A Program-Governed World Simulation
Prototype*. DOI: https://doi.org/10.5281/zenodo.21622085

Software archive DOI: https://doi.org/10.5281/zenodo.21623899

## Included

- formal natural-language-to-IR workflow and candidate adjudication;
- 34 executable physical relation/law templates;
- formula chains with transactional rollback;
- object state machines, phases, events, timelines, and evidence export;
- hybrid continuous-discrete simulation with branching and explicit commit;
- timeline plots and a replaceable 3D animation observation layer;
- 204 deterministic regression tests;
- confirmatory and exploratory paper experiment artifacts.

## Evidence boundary

The package includes `tests/` and `paper_experiments/`. It intentionally
excludes the development-time directories `test/`, `test1/`, and `test2/`,
root-level timestamped exports, local run records, caches, PDF build tooling,
and local model credentials.

The release is a proof-of-concept research prototype. It is not a general 3D
physics engine and must not be used for safety-critical decisions.
