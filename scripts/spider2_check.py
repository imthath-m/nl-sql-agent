#!/usr/bin/env python3
"""Offline check of the phase-7 loader and scorer against a real Spider2 clone (no model calls).

    PYTHONPATH=src python scripts/spider2_check.py        # SPIDER2_DIR as for run_spider2
    PYTHONPATH=src python scripts/spider2_check.py --sqlite   # only the SQLite questions, plus 3

1. Layout: how many questions find their gold tables, schema, documents and SQLite file.
2. Scorer: spider2_score vs the official evaluate.py on every gold table, as is and altered
   (rows shuffled, case changed, numbers nudged, ...). Needs pandas; skipped without it.
   Only the comparison functions are lifted out of evaluate.py, the script itself is not run.
3. --sqlite (instead of 2): run the released gold SQL on the real databases, score the results with
   both scorers (ours only without pandas), and size the prompts. Some released gold SQL is out of
   step with its gold table, so it need not all pass. Fails when a question has no database, when
   the scorers disagree, or when nothing passes.
Exits non-zero when a question has no gold table or an unexpected score difference shows up.
"""
import ast
import io
import math
import os
import random
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

from nlsql import config, spider2, spider2_score, warehouse

MAX_ROWS = 300  # gold tables longer than this are cut, for both scorers, to keep the check short
# Malformed file (stray carriage returns) that pandas and the csv module split differently. The same
# question has three other accepted tables, which agree.
KNOWN_DIFFERENT = {"sf_bq193_c.csv"}


@lru_cache(maxsize=32)
def _our_gold(path: str) -> tuple:
    header, rows = _read_csv(path)
    return header, rows[:MAX_ROWS]


@lru_cache(maxsize=32)
def _their_gold(path: str):
    import pandas as pd

    return pd.read_csv(path, nrows=MAX_ROWS)


_read_csv, spider2_score.read_csv = spider2_score.read_csv, _our_gold


def layout(examples: list) -> bool:
    found, missing = Counter(), Counter()
    for ex in examples:
        for part, check in {
            "gold tables": lambda: spider2.gold_results(ex["instance_id"])[0],
            "gold SQL": lambda: spider2.gold_sql(ex["instance_id"]),
            "schema / SQLite file": lambda: spider2.load_tables(ex["db"], ex["platform"]),
            "document": lambda: not ex["external_knowledge"] or spider2.external_knowledge(ex),
        }.items():
            try:
                ok = bool(check())
            except FileNotFoundError:
                ok = False
            (found if ok else missing)[part, ex["platform"]] += 1
    print(f"{len(examples)} questions: {dict(Counter(e['platform'] for e in examples))}")
    for part, platform in sorted({*found, *missing}):
        n = found[part, platform]
        print(f"  {part:21} {platform:10} {n}/{n + missing[part, platform]}")
    return not any(part == "gold tables" for part, _ in missing)


def official():
    """The official per-question scorer, reading predictions from an in-memory CSV."""
    import re

    import pandas as pd

    src = (Path(config.SPIDER2_DIR) / "evaluation_suite" / "evaluate.py").read_text()
    want = {"compare_multi_pandas_table", "compare_pandas_table", "resolve_gold_paths"}
    defs = [n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name in want]
    assert {d.name for d in defs} == want, "evaluate.py changed, update this check"
    ns = {"pd": pd, "math": math, "os": os, "re": re, "Path": Path}
    exec(compile(ast.Module(defs, []), "evaluate.py", "exec"), ns)

    def score(iid: str, pred_csv: str) -> int:
        rules = spider2._eval_rules(spider2._gold_dir() / "spider2lite_eval.jsonl")[iid]
        paths, single = ns["resolve_gold_paths"](iid, str(spider2._gold_dir() / "exec_result"))
        try:  # evaluate.py scores any exception as 0
            pred, golds = pd.read_csv(io.StringIO(pred_csv)), [_their_gold(str(p)) for p in paths]
            compare = ns["compare_pandas_table"] if single else ns["compare_multi_pandas_table"]
            return compare(pred, golds[0] if single else golds, rules["condition_cols"],
                           rules["ignore_order"])
        except Exception:
            return 0

    return score


def variants(rows: list, rng: random.Random) -> dict:
    """Predictions to score: the gold rows, and near misses that probe each scoring rule."""
    def each(f):
        return [tuple(f(v) for v in r) for r in rows]

    def num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    return {
        "as is": rows,
        "rows shuffled": rng.sample(rows, len(rows)),
        "columns reversed": [r[::-1] for r in rows],
        "extra column": [(*r, i) for i, r in enumerate(rows)],
        "first column dropped": [r[1:] for r in rows if len(r) > 1],
        "last column dropped": [r[:-1] for r in rows if len(r) > 1],
        "last row dropped": rows[:-1],
        "case changed": each(lambda v: v.swapcase() if isinstance(v, str) else v),
        "numbers +0.004": each(lambda v: v + 0.004 if num(v) else v),
        "numbers +0.5%": each(lambda v: v * 1.005 if num(v) else v),
        "numbers as $ text": each(lambda v: f"${v:,}" if num(v) else v),
        "nulls for zeros": each(lambda v: None if num(v) and v == 0 else v),
    }


def compare_one(iid: str) -> list:
    """[(variant, ours, theirs), ...] over every accepted gold table of one question."""
    import pandas as pd

    theirs, out = official(), []
    golds, ignore_order = spider2.gold_results(iid)
    for path in sorted(spider2._gold_dir().glob(f"exec_result/{iid}*.csv")):
        if path.name in KNOWN_DIFFERENT or path.stem not in (iid, *(f"{iid}_{c}" for c in "abcdefghijklmnopqrstuvwxyz")):
            continue
        df = _their_gold(str(path))
        cols = [[None if pd.isna(v) else v for v in df.iloc[:, i].tolist()] for i in range(df.shape[1])]
        for name, rows in variants(list(zip(*cols)), random.Random(0)).items():
            if not rows:
                continue
            text = pd.DataFrame(rows).to_csv(index=False)
            out.append((f"{name} [{path.name}]", spider2_score.score(rows, golds, ignore_order),
                        theirs(iid, text)))
    return out


def scorer(examples: list) -> bool:
    try:
        import pandas  # noqa: F401
    except ImportError:
        print("scorer: skipped, the comparison with evaluate.py needs pandas")
        return True
    with ProcessPoolExecutor() as pool:
        results = [r for rs in pool.map(compare_one, [e["instance_id"] for e in examples], chunksize=1)
                   for r in rs]
    diff = [r for r in results if r[1] != r[2]]
    passed = Counter(name.split(" [")[0] for name, _, theirs in results if theirs)
    print(f"scorer: {len(results) - len(diff)}/{len(results)} predictions score the same as evaluate.py")
    print(f"  official passes per variant: {dict(passed)}")
    for name, ours, theirs in diff[:20]:
        print(f"  DIFFERS {name}: ours={ours} official={theirs}")
    return not diff


def sqlite_run(examples: list) -> bool:
    global MAX_ROWS
    MAX_ROWS = None  # real results are compared whole
    try:
        theirs = official()
        import pandas as pd
    except ImportError:
        theirs = None
        print("official scorer: skipped, needs pandas")
    chars, seen, notes, differ = [], Counter(), [], 0
    for ex in examples:
        iid = ex["instance_id"]
        try:
            chars.append(len(spider2.schema_ddl(ex["db"], "sqlite", ex["question"])
                             + spider2.external_knowledge(ex)))
        except FileNotFoundError as e:
            notes.append(f"{iid}: {e}")
            continue
        if not (sql := spider2.gold_sql(iid)):
            continue
        res = warehouse.execute(sql, ex)
        ours = spider2_score.score(res.rows, *spider2.gold_results(iid)) if res.ok else 0
        seen["released"] += 1
        seen["right"] += ours
        if not res.ok:
            notes.append(f"{iid}: {res.error}")
            continue
        if theirs:
            other = theirs(iid, pd.DataFrame(res.rows).to_csv(index=False))
            if other != ours:
                differ += 1
                notes.append(f"{iid}: DIFFERS ours={ours} official={other}")
                continue
        if not ours:
            notes.append(f"{iid}: runs, but does not match its gold table")
    print(f"databases: {len(chars)}/{len(examples)} questions")
    print(f"gold SQL: {seen['right']}/{seen['released']} released queries score as right")
    if theirs:
        print(f"official scorer: disagrees on {differ}")
    if chars:
        print(f"prompt size: schema + document, mean {sum(chars) // len(chars):,} characters, "
              f"max {max(chars):,}")
    for n in notes:
        print(f"  {n}")
    return len(chars) == len(examples) and seen["right"] > 0 and not differ


if __name__ == "__main__":
    exs = spider2.load_examples()
    if sqlite := "--sqlite" in sys.argv[1:]:
        exs = [e for e in exs if e["platform"] == "sqlite"]
    ok = layout(exs)
    ok = (sqlite_run if sqlite else scorer)(exs) and ok
    sys.exit(0 if ok else 1)
