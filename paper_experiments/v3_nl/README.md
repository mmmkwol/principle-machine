# V3 natural-language experiments

Execution instructions: `docs/PAPER_V3_EXPERIMENT_TASKS.md`

Status:

- Direct-LLM baseline: complete, 30 runs, 2026-07-26.
- Principle Machine prototype: complete, 30 runs, 2026-07-27.
- Prototype exports: 35 Markdown records and 65 PNG assets.
- Scored results: `SCORECARD.csv`.
- Human-readable results: `RESULTS_SUMMARY.md`.
- Environment and deviations: `environment.md` and `anomalies.md`.
- Post-experiment fixes: `post_fix/` (kept separate from frozen raw results).
- End-to-end white-box case: complete; pre-commit and post-commit records are in
  `end_to_end/formal/`.
- Incomplete operator attempts are preserved separately in `end_to_end/attempts/`
  and are not counted as program failures.

Artifact layout:

```text
v3_nl/
  SCORECARD.csv
  raw/
    prototype/
    direct_llm/
  post_fix/
  end_to_end/
    formal/
    attempts/
  anomalies.md
  environment.md
```

The five B3 prototype runs each contain an initial clarification record and a
post-supplement execution record, so 30 runs produce 35 Markdown files.

Do not place API keys or other credentials in this directory.
