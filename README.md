# nl-sql-agent

NL→SQL analytics agent on the BIRD dev benchmark. Runs on Gemini (default) or OpenAI; the committed results are OpenAI. Phases 1–6 are built (baseline, executor loop, retriever + planner, eval suite, abstention gate, traces + review view). Phase 7 (Spider 2.0-Lite) is built but has no benchmark score yet. See [plan.md](plan.md) for the roadmap and [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) for a plain-language tour and a 5-minute demo script.

## Results

<!-- RESULTS:BEGIN -->
Live runs on 2026-11-14, OpenAI provider (`gpt-5.6-luna` generator, `gpt-5.6-terra` judge, `reasoning_effort` low). No Gemini run is committed. An earlier run with `gpt-4.1-mini` / `gpt-4.1` is archived in `results/gpt-4.1-mini/`.

**Pipeline, 150-example BIRD dev subset, seed 0** (source: `results/summary.md`)

| mode | EX % | delta vs baseline (pp) | fixed / broken | est. cost USD | latency mean s | p95 s |
|---|---|---|---|---|---|---|
| baseline | 52.67 | - | - | 0.0704 | 3.645 | 7.713 |
| loop | 53.33 | +0.67 | 4 / 3 | 0.0888 | 4.644 | 8.544 |
| phase 3 | 47.33 | -5.33 | 3 / 11 | 0.1158 | 5.528 | 11.683 |

Phase 3 (retriever + planner) scored below baseline on this subset (fixed 3, broken 11).

**Prompt tuning, dev 100 / held-out 200, seed 13** (source: `results/tune/report.md`)

| prompt | dev EX % | held-out EX % |
|---|---|---|
| `generator_v1` (baseline) | 67.0 | 56.0 |
| `generator_v2_schema_linking` (winner, chosen on dev only) | 70.0 | 57.0 |

Held-out delta +1.0 pp; discordant pairs 8 vs 10; exact McNemar p = 0.8145; bootstrap 95% CI [-3.0, 5.0] pp. Not statistically significant.

**Judge vs EX, same held-out 200** (source: `results/judge/report.md`)

Agreement 78.0%, Cohen's kappa 0.538. EX=0 but judge correct: 32. EX=1 but judge wrong: 12. Ten examples are in the report.

Estimated cost: run_all $0.2750, tuning $0.3588, judge $0.3330. Costs are token counts x configured list prices.

**Comparison with the archived `gpt-4.1-mini` run** (sources: `results/gpt-4.1-mini/summary.md`, `results/gpt-4.1-mini/tune/report.md`, `results/gpt-4.1-mini/judge/report.md`; same seeds and question ids)

| metric | gpt-4.1-mini / gpt-4.1 | gpt-5.6-luna / gpt-5.6-terra |
|---|---|---|
| EX % baseline (n=150) | 46.67 | 52.67 |
| EX % loop | 47.33 | 53.33 |
| EX % phase 3 | 42.0 | 47.33 |
| Held-out EX % `generator_v1` (n=200) | 49.5 | 56.0 |
| Held-out EX % `generator_v2_schema_linking` | 53.0 | 57.0 |
| Tuning delta, McNemar p | +3.5 pp, 0.1435 | +1.0 pp, 0.8145 |
| Judge agreement with EX | 68.5% | 78.0% |
| Cost run_all / tuning / judge (USD) | 0.3189 / 0.3770 / 0.1821 | 0.2750 / 0.3588 / 0.3330 |
| Mean latency baseline (s) | 1.69 | 3.645 |

The tuning gain is not statistically significant in either run. Phase 3 is below baseline in both runs. The newer models raise EX in every comparable cell and cost slightly less for run_all and tuning, but are slower. The judge also costs more because `gpt-5.6-terra` is priced above `gpt-4.1`.
<!-- RESULTS:END -->

Every figure in this README must come from a committed run file. Sources: `results/summary.md` (EX, paired deltas, cost, latency), `results/tune/report.md` (prompt tuning), `results/judge/report.md` (judge vs EX).

## Status

| Component | Status | Evidence |
|-----------|--------|----------|
| Baseline generator + EX scorer (phase 1) | built, offline-verified (scorer) | `src/nlsql/run_baseline.py`, `src/nlsql/score.py` (`_selfcheck`) |
| Executor loop + explainer (phase 2) | built, offline-verified | `src/nlsql/loop.py`, `src/nlsql/executor.py` |
| Retriever + planner (phase 3) | built, offline-verified | `src/nlsql/retriever.py`, `src/nlsql/planner.py` |
| Eval suite: taxonomy, schema-linking, cost, regression (phase 4) | built, offline-verified | `src/nlsql/taxonomy.py`, `schema_link.py`, `cost.py`, `regression.py`, `run_eval.py` |
| LLM judge (phase 4) | live-run (OpenAI) | `src/nlsql/judge.py`, `results/judge/report.md` |
| Abstention gate + gate eval (phase 5) | built, offline-verified | `src/nlsql/gate.py`, `gate_eval.py` |
| Traces + review view (phase 6) | built, offline-verified | `src/nlsql/trace.py`, `review.py` |
| One-command runner (baseline + loop + phase 3 + eval) | live-run (OpenAI, n=150) | `scripts/run_all.sh`, `results/summary.md` |
| Prompt-tuning experiment (dev / held-out, McNemar) | live-run (OpenAI) | `src/nlsql/tune.py`, `results/tune/report.md` |
| Judge-vs-EX check on held-out rows | live-run (OpenAI) | `src/nlsql/judge_check.py`, `results/judge/report.md` |
| Offline selfchecks | built | `scripts/selfcheck.sh` |
| Live BIRD results: baseline, loop, phase 3 | live-run on a 150-example subset (OpenAI) | `results/run_all/`, `results/summary.md` |
| Live Gemini results; full 1534-example run; phase 5 gate | **not run** | none committed |

"offline-verified" means the module's `_selfcheck` passes without an API or data. It does not mean a live score exists.

## Phase 1 — status: live-run on subset (OpenAI; see Results)

Single-pass LLM generator (`config.MODEL`) scored with the official BIRD execution-accuracy (EX) metric.

The committed baseline scores are OpenAI (`results/run_all/baseline.json`). No committed run file backs a Gemini baseline. A figure of 66% EX on the 50-example smoke subset (`gemini-2.5-flash`) appears only in the phase-1 commit message (`709d6da`). It is a historical, unverified local figure: treat it as unconfirmed, not as a current result. The number that counts is the one `scripts/run_all.sh` writes to `results/summary.md`.

## Phase 2 — status: live-run on subset (OpenAI; see Results)

Executor loop + Result-Explainer wrapped around the phase-1 generator:

- **Executor** (`executor.execute`) runs the generated SQL and captures the DB error string.
- On failure the error is fed back through **`agent.repair_sql`** and the query re-run, up to `--max-repairs` (default 3).
- Once the SQL runs, the **Result-Explainer** (`explainer.explain`) restates the answer in one plain sentence.
- `run_loop` re-scores the smoke subset and logs `ex_delta_vs_baseline` against the last baseline in `scores.log`.

Run `python -m nlsql.run_loop` (needs the BIRD data + a Gemini or OpenAI key) to record the score delta. The committed paired delta is in `results/summary.md`.

## Phase 3 — status: live-run on subset (OpenAI; see Results); full dev set not run

Schema-Retriever + Planner bolted onto the front of the phase-2 loop. `run_phase3` covers the full BIRD dev set (1534 examples) by default; the committed scores are from the 150-example subset only:

- **Schema-Retriever** (`retriever.retrieve_schema`) indexes each table as `name + columns`, embeds it with `config.EMBED_MODEL` (`text-embedding-004` on Gemini, `text-embedding-3-small` on OpenAI), and cosine-matches the question+evidence to keep only the **top-k** tables (default 5). Table doc embeddings are cached per DB; schemas with `<= top_k` tables pass through untouched (no embedding call). The pruned DDL — not the full schema — is what the planner and generator see.
- **Planner** (`planner.plan`) makes one model call that decomposes the question into 2–6 ordered steps. Those steps are injected into the generator prompt (`agent.generate_sql(..., plan=...)`).
- `loop.solve(..., retrieve_top_k=5, use_planner=True)` runs the full pipeline: **retrieve → plan → generate → execute → repair → explain**. Both stages are opt-in — the defaults reproduce phase 2 exactly.
- `run_phase3` scores the full dev set (`--limit` for fewer) and logs `mode: phase3` with `ex_delta_vs_baseline` / `ex_delta_vs_loop`.

Run `python -m nlsql.run_phase3` (needs the BIRD data + a Gemini or OpenAI key) to record the first full BIRD score. `scripts/run_all.sh` runs phase 3 on a fixed-seed subset alongside baseline and loop; results are in `results/summary.md`.

## Phase 4 — status: built (eval suite; runs offline over run files)

The core deliverable: an eval suite that turns a run JSON (`runs/*.json` from any of the runners) into failure analysis, quality checks, and cost/latency — all offline except the opt-in LLM judge. The three runners now also record `latency_s` + token usage per example (`agent.reset_usage`/`get_usage`, backward-compatible — old run files still summarize).

- **Failure taxonomy** (`taxonomy.tag_failure`) tags each wrong example with one rule-based cause: `execution_error`, `dialect_error`, `schema_linking`, `wrong_aggregation`, `join_error`, `wrong_filter`, `wrong_projection`, or `other` (`correct` when EX=1). Priority-ordered heuristics compare predicted vs gold SQL + captured errors — no DB or API.
- **Schema-linking accuracy** (`schema_link`) extracts the tables a query touches (regex parser) and scores predicted-vs-gold table precision/recall/F1 + the phase-3 retriever's recall against the gold tables.
- **Cost + latency** (`cost.run_cost`) sums per-example tokens into a USD estimate from a per-model price table (override via `NLSQL_PRICES`) and reports latency mean/p50/p95.
- **LLM judge** (`judge.judge`) — a frontier model (`config.JUDGE_MODEL`, offline-only per plan) scores whether the prediction *answered the right question*, catching semantically-correct answers EX marks wrong. Opt-in (`run_eval --judge`).
- **Regression suite** (`regression`) diffs a new run file against a previous one per example, flags EX 1→0 regressions, and exits non-zero for CI / a pre-commit gate.
- `run_eval` ties taxonomy + schema-linking + cost (+ optional judge) over one run file and writes `runs/eval_<ts>.json`.

Everything ships a `_selfcheck` and needs no API/data. Run the judge / a full re-eval later on the user's machine.

## Phase 5 — status: built (abstention gate; eval offline over run files)

An **Abstention-Gate** that refuses low-confidence answers and routes them to a human instead of returning SQL. **This gate is our addition — BIRD does not reward abstention** (EX only scores answered examples); its value is operational, so we score it on its own held-out split with our own metrics.

- **Gate** (`gate.decide`) scores schema-linking confidence with a cheap, rule-based, offline signal — **no LLM call**. It combines three signals in [0,1]: `retrieval` (mean cosine of the tables the retriever kept), `linking` (fraction of the generated SQL's tables that were actually retrieved — agreement), and `execution` (1.0 clean, decaying per repair, 0.0 if it never ran). Overall confidence is their mean; the gate refuses below `config.ABSTAIN_THRESHOLD` (`NLSQL_ABSTAIN_THRESHOLD`, default 0.55). When retrieval is off, the retrieval/linking signals default to 1.0 (nothing to penalize), so baseline/loop rows never falsely abstain.
- The retriever gained a backward-compatible `retrieve_scored` that exposes the kept tables' cosine scores (the gate's main input); `retrieve` is now defined in terms of it and is unchanged.
- `loop.solve(..., use_gate=True, abstain_threshold=None)` runs the full phase-3 pipeline, then attaches `confidence` / `abstained` / `abstain_reason` / `gate_signals` to the `Solution`. Opt-in and backward-compatible — the defaults reproduce phases 2–4 exactly. A refused example keeps its SQL for audit but is marked `abstained` and returns no explanation (routed to a human).
- **Gate split** (`bird.gate_split`) is a deterministic 100-example sample drawn **disjoint from the smoke subset** (same seed pattern), so the gate is never tuned on the smoke set.
- **Gate eval** (`gate_eval`) turns a phase-5 run file into the gate's own metrics: **false-refusal rate** (of the answers that would have been correct, the share the gate refused — its cost), **caught-error rate** (of the wrong answers, the share it refused — its value), abstention rate, and served accuracy. It also **sweeps the threshold** offline from the recorded per-row confidences, so the operating point is tunable without re-running the pipeline.
- `run_phase5` runs the gate on its held-out split, logs every abstention, records confidence + decision per example, and writes `mode: phase5` with the gate metrics + threshold sweep.

Everything ships a `_selfcheck` and needs no API/data. Run `run_phase5` later on the user's machine for live gate numbers.

## Phase 6 — status: built (auditability; traces + review view, offline)

Every pipeline step is now recorded as a trace, and a thin static **review view** renders those traces low-confidence-first — so an auditor can open one HTML file and follow each answer back through its SQL to the schema it was written against.

- **Trace** (`trace.Trace`) records the pipeline's steps in order — retrieve → plan → generate → execute → (repair → execute)* → explain → gate — each with a name, a compact summary of inputs/outputs, latency, and a timestamp. It also stores the explicit audit link: **answer → final SQL → retrieved schema** (kept tables + the pruned DDL that SQL was written against). Everything is stored as short summaries (long strings capped), never full prompts, so a trace embeds inside the run file next to its result row.
- `loop.solve(..., trace=True)` builds one trace per example and attaches `Trace.to_dict()` to the `Solution.trace` field. Opt-in and backward-compatible — the default (`trace=False`) leaves `Solution.trace` `None` and reproduces phases 2–5 exactly. `run_phase5` now captures traces per example (`row["trace"]`).
- **Review view** (`review.render` → `runs/review_<ts>.html`) turns a run file into a single self-contained HTML page — no web framework, no new dependencies, inline CSS, only the native `<details>` toggle. Examples are sorted **ascending by gate confidence (lowest first)**, so refusals and shaky answers surface at the top; un-scored rows sort last. Each row expands to show the step trace, the final SQL, the retrieved tables + pruned schema, the confidence signals + abstention decision, and the plain-language answer. It consumes run/trace JSON offline and tolerates partial rows.

Everything ships a `_selfcheck` and needs no API/data. Generate a page from any run file with `python -m nlsql.review runs/phase5_<ts>.json`.

## Phase 7 — status: built (Spider 2.0-Lite port; runs offline in self-check, live on the user's machine)

The same harness, ported to **Spider 2.0-Lite** — a harder benchmark whose databases live on **BigQuery** and **Snowflake** (plus some local SQLite), whose tables can carry **1,000+ columns**, and which releases **gold result tables (CSV)** rather than locally-runnable gold SQL. The pipeline, dialect prompts, and wide-schema pruning run; scoring compares result tables against the released gold CSVs. Live warehouse execution is the user's concern (optional clients + credentials); everything else self-checks on a miniature copy of the real file layout, with no API/data/warehouse. **No benchmark score yet:** it has not been run with a model.

- **Spider2 loader** (`spider2.py`, the Spider2 analogue of `bird.py`) reads the cloned `spider2-lite/` layout: examples from `spider2-lite.jsonl` (`instance_id` / `db` / `question` / `external_knowledge`), the accepted gold result tables from `evaluation_suite/gold/exec_result/` (usually several per question: `<id>_a.csv`, `<id>_b.csv`, …), the per-question scoring rules from `spider2lite_eval.jsonl`, gold SQL from `evaluation_suite/gold/sql/` (released for only 250 of the 547 questions, so it is optional), and per-table schema descriptors from `resource/databases/<platform>/<db>/**.json`. Platform (bigquery/snowflake/sqlite) is inferred from the instance-id prefix (`ga…` is BigQuery too); missing files raise clear errors. A deterministic `held_in_split` mirrors `bird.smoke_subset`. Date-sharded tables (names that differ only in digits, same columns, e.g. GA4 `events_YYYYMMDD`) collapse to one representative so the prompt is not flooded. Table names are fully qualified, as BigQuery and Snowflake need.
- **Dialect adaptation:** `agent.generate_sql`/`repair_sql` take an optional `dialect` (`sqlite` default — phases 1-6 unchanged; `bigquery`, `snowflake` add concise dialect rules to the prompt: identifier qualification, `SAFE_CAST`/`UNNEST`, `DATEADD`/`QUALIFY`/`FLATTEN`, etc.).
- **Wide-schema pruning** (`wide_schema.py`) extends the retriever idea from tables to **columns**: any table above `NLSQL_COL_BUDGET` (default 40) columns is cut to the columns most relevant to the question by lexical token overlap (deterministic; degrades to the first N columns with no hits), then rendered to DDL with a note of how many columns were left out. Lexical by default so the self-check needs no API.
- **Result scorer** (`spider2_score.py`) is a dependency-free port of Spider2's `evaluate.py`: a result passes if it matches **any** accepted gold table, on the columns the question's rules list (all when none are listed; extra predicted columns are allowed), ignoring row order only where the rules say so. Numbers match within an absolute 0.01, text exactly. `scripts/spider2_check.py` compares it with the official code on every gold table and on altered copies: 17,510 of 17,510 agree (one malformed gold file is left out).
- **Warehouse adapter** (`warehouse.py`) routes execution by platform: SQLite runs locally through `executor.py`; BigQuery/Snowflake use optional clients (`google-cloud-bigquery` / `snowflake-connector-python`, **not** in `requirements.txt`) reading credentials from env, and raise `WarehouseUnavailable` with an actionable message when the client or credentials are absent.
- **Runner** (`run_spider2.py`) runs the held-in split: build the dialect schema (wide tables pruned) → plan → generate → execute → repair → explain → gate, scoring EX against the accepted gold tables. Rows that never got to run a query (no warehouse login, missing database) count in `exec_fail`. Its run rows carry the fields the **phase-4 eval suite reuses** (question, pred/gold SQL, ex, error, latency, tokens, retrieved tables, confidence) and it logs `mode: spider2` to `scores.log`. Planner, gate, and trace are reused unchanged (they are schema-text based).

Everything ships a `_selfcheck` and needs no API/data/warehouse. Run `run_spider2` on the user's machine (after the Spider2 clone) for the first Spider 2.0-Lite score; `--platform sqlite` runs the locally-executable slice without any warehouse credentials.

## Layout

- `bird-data/` and `bird-sql/` live in the **parent** dir (kept out of this repo — data is 700MB).
  - `bird-data/dev_20240627/` — BIRD dev set (1534 examples, 11 SQLite DBs, gold SQL).
  - `bird-sql/` — cloned BIRD-SQL repo (official evaluation scripts, reference).
  - `Spider2/spider2-lite/` — cloned xlang-ai/Spider2 (phase 7): examples, gold results + scoring rules, per-DB schema descriptors; the SQLite DBs are a separate download (see Data setup). Override with `SPIDER2_DIR`.
- `src/nlsql/` — the agent.

## Component contracts

| Module | Contract |
|--------|----------|
| `bird.load_examples()` | → list of dev examples (`question`, `evidence`, `SQL`, `db_id`, `difficulty`). |
| `bird.smoke_subset(examples, n=50)` | → deterministic (seed=0) n-example subset. |
| `bird.schema_ddl(db_id)` | → `CREATE` statements for the DB (the schema handed to the agent). |
| `agent.generate_sql(question, evidence, schema_ddl, plan=None, dialect="sqlite")` | → one SQL string. Single model call, no execution. Optional phase-3 `plan` (steps) is injected; phase-7 `dialect` (`sqlite`/`bigquery`/`snowflake`) parameterizes the prompt (`sqlite` = phases 1-6 unchanged). |
| `agent.repair_sql(question, evidence, schema_ddl, prev_sql, error, dialect="sqlite")` | → corrected SQL, given the failed query and its DB error; same dialect param. |
| `executor.execute(sql, db_path)` | → `ExecResult(ok, rows, error)`. Never raises; failure → `ok=False` with the error string. |
| `explainer.explain(question, rows)` | → one plain-language sentence answering the question from the result rows. |
| `retriever.retrieve(question, evidence, db_id, top_k=5)` | → the `top_k` table names most relevant to the question, by embedding cosine similarity. Returns all tables when the schema has `<= top_k`. |
| `retriever.retrieve_scored(question, evidence, db_id, top_k=5)` | → `(name, cosine)` pairs for the kept tables (the gate's input). Pass-through schemas (`<= top_k`) score 1.0. |
| `retriever.retrieve_schema(question, evidence, db_id, top_k=5)` | → `(kept table names, pruned CREATE-statement DDL)` for those tables. |
| `planner.plan(question, evidence, schema_ddl)` | → 2–6 ordered plain-language steps for building the query. One model call, no SQL. |
| `loop.solve(question, evidence, db_id, max_repairs=3, retrieve_top_k=None, use_planner=False, use_gate=False, abstain_threshold=None, trace=False)` | → `Solution` (final sql, exec result, attempts, per-attempt sqls/errors, explanation, retrieved `tables`, `plan`, `retrieval_scores`, and — when `use_gate` — `confidence`/`abstained`/`abstain_reason`/`gate_signals`; when `trace` — the phase-6 `trace`). Defaults = phase-2 loop; set `retrieve_top_k`/`use_planner`/`use_gate`/`trace` for phases 3/5/6. |
| `bird.gate_split(examples, n=100, seed=5)` | → deterministic n-example held-out split, disjoint from `smoke_subset` — the gate's eval set. |
| `score.ex_score(pred, gold, db_path)` | → 1 if result sets match, else 0. Mirrors official BIRD EX (error/timeout → 0). |
| `schema_link.tables_in_sql(sql)` | → lower-cased set of tables the query references (FROM + JOINs, comma joins, aliases, subqueries). |
| `schema_link.link_accuracy(pred_sql, gold_sql)` | → table-level precision/recall/f1 + missing/extra tables + `exact` flag. |
| `schema_link.retrieval_recall(retrieved, gold_sql)` | → retriever recall over gold tables + dropped tables; `None` when retrieval was off. |
| `taxonomy.tag_failure(row)` | → one cause tag for a run-file result row (`correct` when EX=1). Rule-based, offline. |
| `taxonomy.histogram(rows)` | → `{cause: count}` over rows, most common first. |
| `cost.cost_usd(model, prompt_tokens, output_tokens)` | → USD from the per-model price table (`NLSQL_PRICES` overrides). |
| `cost.run_cost(rows, model)` | → aggregate tokens/cost + latency mean/p50/p95 over run-file rows. |
| `judge.judge(question, pred_sql, gold_sql, explanation=None, ...)` | → `{correct, score, reason}`. One frontier-model call (offline-only). Raises `UnparseableVerdict` when the reply has no usable verdict. |
| `regression.compare_runs(old, new)` | → per-example EX diff: regressions (1→0), improvements (0→1), counts, delta. |
| `run_eval.evaluate(run, do_judge=False, ...)` | → full eval report (taxonomy + schema-linking + cost, +judge if set) for a loaded run. |
| `gate.confidence(row, max_repairs=3)` | → `{confidence, signals}` — the three schema-linking signals (retrieval/linking/execution) and their mean, from a run-file row. Rule-based, offline, no LLM. |
| `gate.decide(row, threshold=None, max_repairs=3)` | → `{confidence, abstain, reason, signals, threshold}`. Refuses below `config.ABSTAIN_THRESHOLD`; `reason` names the weakest signal. |
| `gate_eval.metrics(rows, threshold=None)` | → false-refusal / caught-error / abstention rate + served accuracy. `threshold=None` uses recorded decisions; a number recomputes from recorded `confidence`. |
| `gate_eval.sweep(rows, thresholds=None)` | → `metrics` recomputed across a threshold grid (default 0.0–1.0) from the recorded confidences — offline operating-point tuning. |
| `agent.reset_usage()` / `agent.get_usage()` | thread-local token/call counter so the runners attribute cost per example. |
| `trace.Trace.step(name, inputs)` | context manager that times one pipeline step and appends a `Step` (name, summarized inputs/output, latency, timestamp) to the trace. |
| `trace.Trace.link(answer, sql, tables, ddl)` | records the answer → final SQL → retrieved schema audit chain; `Trace.to_dict()` serializes steps + link to JSON. |
| `review.sort_rows(rows)` | run rows sorted ascending by gate `confidence` (lowest first, un-scored last). |
| `review.render(run)` | → a self-contained HTML review page (trace + SQL + retrieved schema + confidence + decision + answer per example), low-confidence-first. Offline. |
| `spider2.load_examples()` | → Spider2-Lite examples (`instance_id`, `db`, `question`, `external_knowledge`), each tagged with its `platform`. |
| `spider2.held_in_split(examples, n=50, seed=0)` | → deterministic n-example held-in split (like `bird.smoke_subset`). |
| `spider2.schema_ddl(db, platform, question="", evidence="", col_budget=None)` | → CREATE-TABLE-ish DDL for the generator, wide tables column-pruned via `wide_schema`. |
| `spider2.gold_results(id)` | → `([(gold CSV path, condition_cols), …], ignore_order)`: every accepted gold table with its scoring rules, ready for `spider2_score.score`. |
| `spider2.gold_sql(id)` / `spider2.external_knowledge(ex)` / `spider2.sqlite_path(db)` | → gold dialect SQL or None when not released / external-knowledge doc text / local SQLite file. |
| `wide_schema.prune(tables, question, evidence="", budget=40)` | → each table's columns cut to `budget`, most-relevant-first by lexical overlap (deterministic). `tables` = `[(name, [(col, type), …]), …]`. |
| `wide_schema.to_ddl(tables, totals=None)` | → render pruned tables as CREATE-TABLE text; `totals` (table → original column count) adds a note to tables that lost columns. |
| `spider2_score.compare(pred_rows, gold_rows, condition_cols=None, ignore_order=False)` | → 1 if every gold column (or every one listed) equals some predicted column by the official rules, else 0. |
| `spider2_score.score(pred_rows, golds, ignore_order=False)` | → 1 if `compare` passes against any of the accepted gold tables, else 0. |
| `warehouse.execute(sql, example)` | → `executor.ExecResult`, routed by `example["platform"]`: SQLite runs locally; BigQuery/Snowflake need the optional client + creds, else raise `WarehouseUnavailable`. |

## Run

Setup, then one command:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
source .venv/bin/activate
export PYTHONPATH=src              # so `python -m nlsql.*` works from the repo root
export GEMINI_API_KEY=...          # or the Vertex ADC vars (see Notes)
# OpenAI instead: export NLSQL_PROVIDER=openai OPENAI_API_KEY=...  (the committed results used this)

scripts/run_all.sh [--n 150] [--seed 0] [--workers 4] [--model M] [--fresh]
```

`run_all.sh` wraps `python -m nlsql.run_all`. It fetches the BIRD dev data if missing (`python -m nlsql.fetch_data`), runs baseline, loop and phase 3 on the same fixed-seed subset, runs `run_eval` on each, and writes `results/run_all/{baseline,loop,phase3}.json`, `results/run_all/eval_<mode>.json`, `results/summary.md` and `results/summary.json` (EX, paired deltas, cost, latency). It is resumable: finished rows are reused only when provider, model and settings match. `--fresh` starts over. By default it overwrites the committed files in `results/`; pass `--out runs/<name>/run_all` for a trial run.

Other experiments:

```bash
python -m nlsql.tune [--dev 100] [--heldout 200] [--seed 13]   # prompt tuning -> results/tune/report.md + report.json
python -m nlsql.judge_check                                    # judge vs EX on held-out rows -> results/judge/report.md
scripts/selfcheck.sh                                           # all offline selfchecks, no key or data needed
```

Individual runners and checks (these also work without `run_all`):

```bash
python -m nlsql.run_baseline            # phase 1: single-pass, 50-example subset
python -m nlsql.run_loop                # phase 2: executor loop + explainer
python -m nlsql.run_loop --limit 0      # full dev set (1534)
python -m nlsql.run_phase3              # phase 3: retriever + planner, full dev set
python -m nlsql.run_phase3 --limit 50   # phase 3 on the smoke subset
python -m nlsql.run_eval runs/phase3_<ts>.json   # phase 4: taxonomy + schema-links + cost (offline)
python -m nlsql.run_eval runs/phase3_<ts>.json --judge   # + frontier LLM judge (needs API)
python -m nlsql.regression runs/old.json runs/new.json   # phase 4: per-example regression diff
python -m nlsql.run_phase5              # phase 5: abstention gate on its held-out split
python -m nlsql.run_phase5 --threshold 0.6   # override the abstain threshold
python -m nlsql.gate_eval runs/phase5_<ts>.json   # phase 5: false-refusal / caught-error + threshold sweep (offline)
python -m nlsql.review runs/phase5_<ts>.json   # phase 6: static HTML review view, low-confidence-first (offline)
python -m nlsql.run_spider2             # phase 7: Spider 2.0-Lite held-in split (needs the Spider2 clone + API; warehouse creds for bq/sf)
python -m nlsql.run_spider2 --platform sqlite   # phase 7: only the locally-executable slice (no warehouse creds)
python -m nlsql.run_eval runs/spider2_<ts>.json   # phase 4 eval suite, reused over a Spider2 run file (offline)
python -m nlsql.agent                   # cache + credential self-check (no API/data needed)
python -m nlsql.score                   # scorer self-check (no API/data needed)
python -m nlsql.executor                # executor self-check (no API/data needed)
python -m nlsql.retriever               # retriever self-check (no API/data needed)
python -m nlsql.planner                 # planner self-check (no API/data needed)
python -m nlsql.schema_link             # schema-linking self-check (no API/data needed)
python -m nlsql.taxonomy                # failure-taxonomy self-check (no API/data needed)
python -m nlsql.cost                    # cost/latency self-check (no API/data needed)
python -m nlsql.judge                   # LLM-judge parser self-check (no API/data needed)
python -m nlsql.regression _selfcheck   # regression self-check (no API/data needed)
python -m nlsql.run_eval _selfcheck     # eval-suite self-check (no API/data needed)
python -m nlsql.gate                    # abstention-gate self-check (no API/data needed)
python -m nlsql.gate_eval _selfcheck    # gate-eval self-check (no API/data needed)
python -m nlsql.run_phase5 _selfcheck   # gate-split self-check (no API/data needed)
python -m nlsql.trace                   # trace self-check (no API/data needed)
python -m nlsql.review _selfcheck       # review-view self-check (no API/data needed)
python -m nlsql.wide_schema             # phase 7: wide-schema column-pruner self-check (no API/data needed)
python -m nlsql.spider2_score           # phase 7: result-CSV scorer self-check (no API/data needed)
python -m nlsql.spider2 _selfcheck      # phase 7: Spider2 loader self-check on synthetic fixtures (no API/data needed)
python -m nlsql.warehouse               # phase 7: warehouse-adapter self-check (no API/data needed)
python -m nlsql.run_spider2 _selfcheck  # phase 7: end-to-end pipeline self-check on fixtures (no API/data needed)
python -m nlsql.spider2_report runs/spider2_<ts>.json   # phase 7: a run file as short Markdown
python -m nlsql.check_key gpt-6-luna    # phase 7: is the OpenAI key valid for this model (not billed)
```

Outputs land in `runs/baseline_<ts>.json` / `runs/loop_<ts>.json` / `runs/phase3_<ts>.json` / `runs/phase5_<ts>.json` / `runs/spider2_<ts>.json` (per-example gold/pred/EX + latency/tokens + summary; phase 5 also records per-example gate `confidence` + `abstain`) and append to `runs/scores.log` (tagged `mode: baseline` / `mode: loop` / `mode: phase3` / `mode: phase5` / `mode: spider2`). `run_eval` writes `runs/eval_<ts>.json`; `gate_eval` writes `runs/gate_eval_<ts>.json`. Phase-5/7 run rows also embed a per-example step `trace`; `review` renders any run file into `runs/review_<ts>.html`.

## Data setup

Automatic. `scripts/run_all.sh` calls `python -m nlsql.fetch_data`, which downloads the BIRD dev set if it is missing. To fetch it by hand, run `python -m nlsql.fetch_data` yourself. Data stays out of this repo (about 700MB); by default it lives in the parent directory (`../bird-data/dev_20240627/`), or set `BIRD_DIR`.

Spider 2.0-Lite (phase 7), SQLite questions only:

```bash
python -m nlsql.fetch_spider2                    # about 750MB: questions + gold at a fixed commit, SQLite DBs from Google Drive
python scripts/spider2_check.py --sqlite         # offline: every database found, released gold SQL scored on them (with pandas: also by the official scorer)
```

It writes to `../Spider2/spider2-lite` (or `SPIDER2_DIR`) and stops if any SQLite question lacks its database. For BigQuery/Snowflake schemas too, clone the whole repo there instead (`git clone --depth 1 https://github.com/xlang-ai/Spider2.git Spider2`), then run the command above for the databases. `scripts/spider2_check.py` without `--sqlite` compares the scorer with the official one (needs the full clone and pandas). Live BigQuery/Snowflake execution is optional (see Notes).

## Run Spider 2.0-Lite from GitHub

Two workflows under **Actions**:

- **Run SQL benchmark (paid)**: started by hand only. Needs the repo secret `OPENAI_API_KEY`. Pick a model and 5, 50 or all 135 SQLite questions. It stops before any model call if the key is missing or rejected, or if the data is incomplete. The run page shows the score, tokens, estimated cost and the questions it got wrong; the run file is kept as an artifact.
- **Check SQL benchmark setup (free)**: runs the same setup, the offline checks and the released gold SQL on the real databases. No key, no model calls. Also runs on pull requests that touch this code.

The repo is public, so run pages are public too. GitHub hides the key in logs.

## Notes

- Provider: `NLSQL_PROVIDER=gemini` (default) or `openai` (defaults `gpt-5.6-luna`, judge `gpt-5.6-terra`, embeddings `text-embedding-3-small`; `NLSQL_REASONING_EFFORT` sets `reasoning_effort`, default `low`, sent for non-`gpt-4` models; `temperature=0` is sent only for `gpt-4*` models because the newer ones reject it).
- Credentials: AI Studio (`GEMINI_API_KEY`) or Vertex ADC (`GOOGLE_GENAI_USE_VERTEXAI=true` + project). google-genai auto-detects. OpenAI needs `OPENAI_API_KEY`; without it nothing is sent. If a network proxy injects the key, opt in with `NLSQL_OPENAI_PROXY_KEY=1` (those requests are billed).
- The generator gets question + BIRD `evidence` (external knowledge) + schema DDL — evidence grounding is the point of BIRD.
- Embeddings and the LLM share one provider client; credentials are the same. Set `NLSQL_EMBED_MODEL` / `NLSQL_RETRIEVE_TOP_K` to override the retriever defaults.
- Caveat (unverified): the default embedding model `text-embedding-004` may be retired by Google. If retrieval calls fail with a model-not-found error, set `NLSQL_EMBED_MODEL` to a current embedding model.
- Optional response cache: set `NLSQL_CACHE_DIR` to cache LLM responses on disk (useful for resumable or repeated runs). Entries are keyed by provider, model, reasoning effort and prompt; empty or unusable replies are not cached. The generator prompt now lives in `src/nlsql/prompts/generator_v1.txt`, and thinking tokens are counted in cost.
- Phase-4 knobs: `NLSQL_JUDGE_MODEL` (default `gemini-2.5-pro`, frontier/offline) picks the judge; `NLSQL_PRICES` (JSON `{"model": {"input": usd, "output": usd}}` per 1M tokens) overrides the cost table.
- Phase-5 knob: `NLSQL_ABSTAIN_THRESHOLD` (default `0.55`) sets the confidence below which the gate refuses. The gate is our addition — BIRD does not reward abstention — so it is scored on its own held-out split (`bird.gate_split`) with false-refusal / caught-error, not against EX.
- Phase-7 knobs: `SPIDER2_DIR` points at the cloned `spider2-lite/` dir; `NLSQL_COL_BUDGET` (default 40) caps columns per table in the wide-schema pruner. Warehouse execution is optional — install `google-cloud-bigquery` / `snowflake-connector-python` (kept out of `requirements.txt`) and set `GOOGLE_CLOUD_PROJECT` (BigQuery, + ADC) or `SNOWFLAKE_ACCOUNT`/`SNOWFLAKE_USER`/`SNOWFLAKE_PASSWORD` (Snowflake). Without them, bigquery/snowflake examples record a clear "credentials required" error; SQLite examples run locally once their databases are downloaded. EX is scored against the released gold-result CSVs (`spider2_score`), so a live warehouse is not required to get a Spider2-Lite score on the SQLite slice.
- ADK is still deferred. The phase-3 planner *decomposes* the question in a single up-front call — it does not choose tools or branch — so the whole pipeline (retrieve → plan → generate → execute → repair) stays a *fixed* plain-Python loop: cheaper and directly testable (each component ships a `_selfcheck`). ADK earns its place only once the agent actually selects steps at runtime.
