"""One run_spider2 run file as short Markdown, readable on a phone (GitHub run summary).

    python -m nlsql.spider2_report runs/spider2_<ts>.json

Exits non-zero, after printing, when no question got as far as an answer (e.g. no credit left).
"""
import json
import re
import sys
from pathlib import Path


def _plain(text, limit: int) -> str:
    """One line of text that cannot break or inject Markdown."""
    s = re.sub(r"sk-[\w*-]+", "[key]", " ".join(str(text).split()))
    s = s if len(s) <= limit else s[:limit - 1] + "…"
    return re.sub(r"([\\`*_\[\]<>|#~&@])", r"\\\1", s)


def _why(row: dict) -> str:
    if "error" in row:
        return f"stopped: {_plain(row['error'], 200)}"
    if not row.get("exec_ok"):
        errors = row.get("repair_errors") or ["no error recorded"]
        return f"SQL did not run: {_plain(errors[-1], 160)}"
    return "wrong answer"


def report(run: dict) -> str:
    s, rows = run["summary"], run["results"]
    cost, n = s["cost"], len(rows)
    right = sum(r["ex"] for r in rows)
    failed = [r for r in rows if not r["ex"]]
    out = [
        f"## {right} of {n} right ({s['ex_overall']:.1f}%)", "",
        "| | |", "|---|---|",
        f"| Model | {_plain(s['model'], 60)} |",
        f"| Estimated cost | ${cost['est_cost_usd']:.4f} |",
        f"| Tokens in / out | {cost['prompt_tokens']:,} / {cost['output_tokens']:,} |",
        f"| Model calls | {cost['llm_calls']} |",
        f"| SQL did not run | {sum(not r.get('exec_ok') for r in rows)} |",
        f"| Stopped by an error | {sum('error' in r for r in rows)} |",
        f"| Time | {s['elapsed_s'] / 60:.1f} min |", "",
        "Spider 2.0-Lite, SQLite questions only. The cost is tokens times listed prices, "
        "OpenAI's bill is the real figure.", "",
    ]
    if failed:
        out += [f"### Not right: {len(failed)}", ""]
        out += [f"- **{_plain(r['instance_id'], 40)}** ({_plain(r['db_id'], 40)}), {_why(r)}<br>"
                f"{_plain(r['question'], 220)}" for r in failed]
    return "\n".join(out) + "\n"


def nothing_answered(run: dict) -> bool:
    return all("error" in r and not r.get("exec_ok") for r in run["results"])


def main() -> None:
    run = json.loads(Path(sys.argv[1]).read_text())
    print(report(run))
    if nothing_answered(run):
        print("::error::No question got an answer, see the errors in the summary.", file=sys.stderr)
        sys.exit(1)


def _selfcheck():
    from . import cost

    def row(i, **k):
        return {"instance_id": f"local{i:03}", "db_id": "shop", "question": "how | many\n<b>orders</b>",
                "ex": 0, "exec_ok": True, "prompt_tokens": 1000, "output_tokens": 100, "llm_calls": 3,
                "latency_s": 1.0} | k

    rows = [row(1, ex=1), row(2), row(3, exec_ok=False, repair_errors=["no such column: x"]),
            row(4, exec_ok=False, error="RuntimeError: 401 bad key sk-proj-abc***xyz")]
    run = {"summary": {"ex_overall": 25.0, "model": "gpt-6-luna", "elapsed_s": 90.0,
                       "cost": cost.run_cost(rows, "gpt-6-luna")}, "results": rows}
    text = report(run)
    assert "## 1 of 4 right (25.0%)" in text and "| Estimated cost | $0.0006 |" in text, text
    assert "**local001**" not in text and "**local002** (shop), wrong answer" in text, text
    assert "SQL did not run: no such column: x" in text and "sk-proj" not in text, text
    assert "how \\| many \\<b\\>orders" in text, text  # question text stays text
    assert not nothing_answered(run) and nothing_answered({"results": rows[3:]})
    print("spider2_report selfcheck ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["_selfcheck"]:
        _selfcheck()
    else:
        main()
