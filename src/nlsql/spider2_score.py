"""Spider 2.0-Lite result scorer: compare a predicted result table against the gold CSV(s).

Phase-7 component. Spider 2.0-Lite ships gold *execution results* and scores your query's
output table against them. This is a dependency-free port of the official evaluator
(xlang-ai/Spider2, spider2-lite/evaluation_suite/evaluate.py, `--mode exec_result`), which
round-trips results through pandas CSVs. What that means, and what we reproduce:

  - several gold files: matching any one of them is a pass.
  - condition columns: only the listed gold columns must be found; none listed = all of them.
    The prediction may carry extra columns, in any order.
  - row order counts unless the question's config says `ignore_order`.
  - cells are typed per column, as pandas.read_csv would (int, float, bool, else text).
    Numbers match within an absolute 1e-2; text must match exactly, case included.
    Empty/NULL cells count as 0.

`compare` takes two row tables; `score` takes the `(path, condition_cols)` pairs that
spider2.gold_results emits. Tested against the official code: see scripts/spider2_check.py.
"""
import csv
import math
import re
from datetime import datetime, time

TOLERANCE = 1e-2

_NA = {"", "#N/A", "#N/A N/A", "#NA", "-1.#IND", "-1.#QNAN", "-NaN", "-nan", "1.#IND", "1.#QNAN",
       "<NA>", "N/A", "NA", "NULL", "NaN", "None", "n/a", "nan", "null"}  # pandas defaults
_BOOL = {"True": True, "TRUE": True, "true": True, "False": False, "FALSE": False, "false": False}
_INT = re.compile(r"\s*[+-]?\d+\s*")
_FLOAT = re.compile(r"\s*[+-]?((\d+\.?\d*|\.\d+)(e[+-]?\d+)?|inf|infinity)\s*", re.IGNORECASE)


def read_csv(path: str) -> tuple[list, list]:
    """(header, rows) from a gold exec_result CSV. rows is a list of string tuples."""
    csv.field_size_limit(2**31 - 1)  # some gold cells exceed the 128 KB default
    with open(path, newline="", encoding="utf-8") as f:
        r = [row for row in csv.reader(f) if row]  # blank lines are skipped, as in pandas
    if not r:
        return [], []
    pad = [""] * len(r[0])  # short rows are padded with NULLs, as in pandas
    return r[0], [tuple(row + pad[len(row):]) for row in r[1:]]


def _typed(cells: list) -> list:
    """One column's values, typed the way pandas.read_csv types the column. NULL becomes 0."""
    text = ["" if v is None else str(v) for v in cells]
    # pandas writes an all-midnight datetime column as bare dates
    if all(v is None or (isinstance(v, datetime) and v.time() == time() and not v.tzinfo) for v in cells):
        text = [s[:10] for s in text]
    present = [s for s in text if s not in _NA]
    if all(_INT.fullmatch(s) for s in present):
        cast = int if len(present) == len(text) else float  # a NULL turns ints into floats
    elif all(_FLOAT.fullmatch(s) for s in present):
        cast = float
    elif all(s in _BOOL for s in present):
        cast = _BOOL.get
    else:
        cast = str
    return [0 if s in _NA else cast(s) for s in text]


def _columns(rows: list, ignore_order: bool, keep: list | None = None) -> list[list]:
    """Typed columns of a row table (`keep` = column positions), sorted when order is ignored."""
    cols = [_typed(list(c)) for c in zip(*rows)]
    if keep:
        cols = [cols[i] for i in keep]
    values = [v for c in cols for v in c]
    # pandas gives an all-numeric table one type: floats if any column is float, or if only some
    # columns need 64 unsigned bits (long visitor ids). This affects the text sort below.
    unsigned = {any(isinstance(v, int) and v >= 2**63 for v in c) for c in cols}
    if not any(isinstance(v, (str, bool)) for v in values) and (
        any(isinstance(v, float) for v in values) or len(unsigned) > 1
    ):
        cols = [[float(v) for v in c] for c in cols]
    return [sorted(c, key=str) for c in cols] if ignore_order else cols


def _cols_match(a: list, b: list) -> bool:
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
            if not math.isclose(float(x), float(y), abs_tol=TOLERANCE):
                return False
        elif x != y:
            return False
    return True


def compare(pred_rows: list, gold_rows: list, condition_cols: list | None = None,
            ignore_order: bool = False) -> int:
    """1 if every gold column (or every one in `condition_cols`) equals some predicted column."""
    if not gold_rows or not pred_rows:  # an empty result only matches an empty gold table
        return int(not gold_rows and not pred_rows)
    gold = _columns(gold_rows, ignore_order, condition_cols)
    pred = _columns(pred_rows, ignore_order)
    return int(all(any(_cols_match(g, p) for p in pred) for g in gold))


def score(pred_rows: list, golds: list, ignore_order: bool = False) -> int:
    """1 if the predicted rows match any accepted gold table. `golds` = [(csv path, cols), ...]."""
    try:
        return int(any(compare(pred_rows, read_csv(str(path))[1], cols, ignore_order)
                       for path, cols in golds))
    except IndexError:  # a rule names a column its gold table lacks; the official scorer gives 0
        return 0


def _selfcheck():
    import os
    import tempfile

    gold = [("1", "a"), ("2", "b")]  # gold cells are always CSV text
    assert compare([(1, "a"), (2, "b")], gold) == 1
    assert compare([("a", 1), ("b", 2)], gold) == 1  # column order is free
    assert compare([(1, "a", "x"), (2, "b", "y")], gold) == 1  # extra columns are fine
    assert compare([(1,), (2,)], gold) == 0  # missing column
    assert compare([(1, "a")], gold) == 0  # missing row

    # row order counts unless the question says otherwise
    assert compare([(2, "b"), (1, "a")], gold) == 0
    assert compare([(2, "b"), (1, "a")], gold, ignore_order=True) == 1

    # condition columns: only those must match
    assert compare([(9, "a"), (9, "b")], gold) == 0
    assert compare([(9, "a"), (9, "b")], gold, [1]) == 1

    # text is exact, numbers are absolute 1e-2 (never relative), no $ or comma clean-up
    assert compare([(1, "A"), (2, "b")], gold) == 0
    assert compare([(1.005,)], [("1.0",)]) == 1
    assert compare([(1000.5,)], [("1000.0",)]) == 0
    assert compare([(1000,)], [("1,000",)]) == 0

    # one predicted column may satisfy two identical gold columns
    assert compare([(1,), (2,)], [("1", "1"), ("2", "2")]) == 1
    # NULL counts as 0; typing is per column, so "007" is 7 only in an all-numeric column
    assert compare([(None,), (2,)], [("0",), ("2",)]) == 1
    assert compare([(7,)], [("007",)]) == 1 and compare([(7,), ("x",)], [("007",), ("x",)]) == 0
    assert compare([(True,)], [("True",)]) == 1
    assert compare([(datetime(2020, 1, 2),)], [("2020-01-02",)]) == 1
    # empty results
    assert compare([], []) == 1 and compare([(1,)], []) == 0 and compare([], gold) == 0

    with tempfile.TemporaryDirectory() as tmp:
        paths = [os.path.join(tmp, f"q_{s}.csv") for s in "ab"]
        for path, body in zip(paths, ("n,label\n1,a\n\n2,b\n", "n,label,extra\n5,c\n")):
            with open(path, "w") as f:
                f.write(body)
        assert read_csv(paths[1])[1] == [("5", "c", "")]  # short row padded
        golds = [(paths[0], []), (paths[1], [0])]
        assert score([(1, "a"), (2, "b")], golds) == 1  # matches the first table
        assert score([(5,)], golds) == 1  # matches the second, on its condition column
        assert score([(6,)], golds) == 0
        assert score([(6,)], [(paths[0], [7])]) == 0  # rule points past the gold table's columns
    print("spider2_score selfcheck ok")


if __name__ == "__main__":
    _selfcheck()
