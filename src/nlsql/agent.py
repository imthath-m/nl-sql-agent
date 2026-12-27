"""NL->SQL generator: first-pass generation and error-driven repair.

Contracts:
  generate_sql(question, evidence, schema_ddl) -> one SQLite SQL string (phase-1 baseline).
  repair_sql(question, evidence, schema_ddl, prev_sql, error) -> a corrected SQL string.
Both are single LLM calls (config.PROVIDER) with no execution. The executor loop (loop.solve) drives
retries; these functions just turn a prompt into SQL. Keep both surfaces stable.
"""
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Callable

from . import config

_client = None  # google.genai.Client, built lazily (gemini provider only)
_oai_client = None  # openai.OpenAI, built lazily (openai provider only)
_client_lock = threading.Lock()  # ponytail: serialize lazy init; concurrent workers else build+GC-close duplicate clients

# Per-thread token accounting so the runners can attribute cost/latency per example
# (each example is solved on one worker thread). Opt-in: reset before an example,
# read after. When unused it just accumulates harmlessly.
_usage = threading.local()


def reset_usage() -> None:
    _usage.prompt = 0
    _usage.output = 0
    _usage.calls = 0


def get_usage() -> dict:
    """Tokens + LLM calls recorded on this thread since the last reset_usage()."""
    return {
        "prompt_tokens": getattr(_usage, "prompt", 0),
        "output_tokens": getattr(_usage, "output", 0),
        "llm_calls": getattr(_usage, "calls", 0),
    }


def _record_usage(resp) -> None:
    um = getattr(resp, "usage_metadata", None)
    _usage.calls = getattr(_usage, "calls", 0) + 1
    if um is not None:
        _usage.prompt = getattr(_usage, "prompt", 0) + (um.prompt_token_count or 0)
        # Gemini 2.5 thinking tokens are billed as output; count them or cost is undercounted.
        _usage.output = getattr(_usage, "output", 0) + (um.candidates_token_count or 0) + (
            getattr(um, "thoughts_token_count", 0) or 0
        )

_PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"


def load_prompt(name: str) -> str:
    """Versioned prompt template from src/nlsql/prompts/<name>.txt (".txt" optional)."""
    fname = name if name.endswith(".txt") else name + ".txt"
    return (_PROMPTS_DIR / fname).read_text()


PROMPT = load_prompt("generator_v1")

REPAIR_PROMPT = """Your previous SQLite query failed to run. Fix it.

Database schema:
{schema}

External knowledge (use it): {evidence}

Question: {question}

Your previous query:
{prev_sql}

The database returned this error:
{error}

Rules:
- Output ONLY the corrected SQL query. No prose, no markdown, no code fences.
- Use exact table/column names from the schema; quote names with spaces in backticks.
- Return only the columns the question asks for.
"""


# Dialect adaptation (phase 7). Templates are written for SQLite and used untouched for it, so
# phases 1-6 (and the versioned prompt files) stay byte-identical. For the warehouses the dialect
# name is swapped in and a few rules appended. The cache key hashes the final prompt, so
# dialects never share a cached reply.
_DIALECTS = {
    "bigquery": (
        "BigQuery GoogleSQL",
        "- This is BigQuery GoogleSQL. Reference tables as `project.dataset.table` in backticks.\n"
        "- Use SAFE_CAST, EXTRACT(part FROM ts), DATE_SUB/DATE_DIFF, and UNNEST() for ARRAY/STRUCT fields.\n"
        "- Prefer standard SQL functions; there is no SQLite-style `strftime` or `||`-only concat (use CONCAT).\n",
    ),
    "snowflake": (
        "Snowflake SQL",
        "- This is Snowflake SQL. Reference tables as DATABASE.SCHEMA.TABLE; identifiers are case-insensitive.\n"
        "- Use DATEADD/DATEDIFF, TO_DATE/TO_TIMESTAMP, ILIKE, QUALIFY, and FLATTEN() for semi-structured fields.\n",
    ),
}


def _for_dialect(template: str, dialect: str) -> str:
    """A SQLite prompt template adapted to `dialect`; unknown dialects fall back to SQLite."""
    if dialect not in _DIALECTS:
        return template
    name, rules = _DIALECTS[dialect]
    return template.replace("SQLite", name) + rules


def _get_client():
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:  # double-checked: only one Client ever built
                from google import genai  # lazy: the openai path never needs it

                _client = genai.Client()  # reads GEMINI_API_KEY or Vertex env automatically
    return _client


OPENAI_KEY_MSG = (
    "no OpenAI credentials. Set OPENAI_API_KEY, or NLSQL_OPENAI_PROXY_KEY=1 if a network "
    "proxy injects the key (requests are then sent, and billed, through that proxy)."
)


def openai_key() -> str | None:
    """The key to send, or None. A keyless placeholder is used only on explicit opt-in."""
    if os.environ.get("OPENAI_API_KEY"):
        return os.environ["OPENAI_API_KEY"]
    return "proxy-injected" if os.environ.get("NLSQL_OPENAI_PROXY_KEY") == "1" else None


def _get_openai():
    """OpenAI client. Raises before any request when no key is configured."""
    global _oai_client
    if _oai_client is None:
        with _client_lock:
            if _oai_client is None:
                key = openai_key()
                if key is None:
                    raise RuntimeError(OPENAI_KEY_MSG)
                from openai import OpenAI

                _oai_client = OpenAI(api_key=key, max_retries=0)
    return _oai_client


def reasoning_effort() -> str:
    return os.environ.get("NLSQL_REASONING_EFFORT", "low")


def _openai_kwargs(model: str) -> dict:
    """gpt-4* take temperature=0; newer models reject it, so send reasoning_effort instead."""
    if model.startswith("gpt-4"):
        return {"temperature": 0}
    return {"reasoning_effort": reasoning_effort()}


def run_config(model: str) -> dict:
    """What produced a response. Part of the cache key, and stamped on checkpointed rows so a
    resume never mixes rows from different settings. Effort is None when it is not sent."""
    effort = _openai_kwargs(model).get("reasoning_effort") if config.PROVIDER == "openai" else None
    return {"provider": config.PROVIDER, "model": model, "reasoning_effort": effort}


def _call_llm(prompt: str, model: str) -> tuple[str, dict]:
    """One provider call -> (text, usage dict for the cache). Records thread usage."""
    if config.PROVIDER == "openai":
        resp = _get_openai().chat.completions.create(
            model=model, messages=[{"role": "user", "content": prompt}], **_openai_kwargs(model)
        )
        u = resp.usage
        _usage.calls = getattr(_usage, "calls", 0) + 1
        pt, ct = (u.prompt_tokens or 0, u.completion_tokens or 0) if u else (0, 0)
        _usage.prompt = getattr(_usage, "prompt", 0) + pt
        _usage.output = getattr(_usage, "output", 0) + ct  # includes reasoning tokens
        return resp.choices[0].message.content or "", {"prompt_tokens": pt, "completion_tokens": ct}
    resp = _get_client().models.generate_content(model=model, contents=prompt)
    _record_usage(resp)
    um = getattr(resp, "usage_metadata", None)
    usage = {k: getattr(um, k, None) for k in
             ("prompt_token_count", "candidates_token_count", "thoughts_token_count")}
    return resp.text or "", usage


def _strip_fence(text: str) -> str:
    """Defensive: drop ```sql ... ``` fences if the model adds them anyway."""
    m = re.search(r"```(?:sql)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    sql = (m.group(1) if m else text).strip()
    return sql.rstrip(";").strip()


def _cache_path(prompt: str, model: str) -> Path | None:
    """Opt-in response cache: only when NLSQL_CACHE_DIR is set (off by default)."""
    d = os.environ.get("NLSQL_CACHE_DIR")
    if not d:
        return None
    key = hashlib.sha256(json.dumps([run_config(model), prompt], sort_keys=True).encode()).hexdigest()
    return Path(d) / f"{key}.json"


def _complete(
    prompt: str, model: str | None, retries: int = 3, cacheable: Callable[[str], bool] = bool
) -> str:
    """One LLM call (config.PROVIDER), backing off on transient API/rate-limit errors. Returns clean SQL.

    Only non-empty replies that pass `cacheable` are cached, so a bad reply can be retried later.
    """
    model = model or config.MODEL
    cache = _cache_path(prompt, model)
    if cache is not None and cache.exists():
        # cache hit: no API call, so record nothing (zero tokens / zero llm_calls)
        return _strip_fence(json.loads(cache.read_text())["text"])
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            text, usage = _call_llm(prompt, model)
            if cache is not None and text.strip() and cacheable(text):
                cache.parent.mkdir(parents=True, exist_ok=True)
                tmp = cache.with_suffix(f".{threading.get_ident()}.tmp")
                tmp.write_text(json.dumps({"model": model, "text": text, "usage": usage}))
                tmp.replace(cache)  # atomic: concurrent workers never read a half-written file
            return _strip_fence(text)
        except Exception as e:  # transient API/rate-limit errors -> backoff and retry
            last_err = e
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
    raise RuntimeError(f"generation failed after {retries} tries: {last_err}")


def _plan_block(plan: list[str] | None) -> str:
    """Render an optional phase-3 planner plan into the prompt (empty when no plan)."""
    if not plan:
        return ""
    return "\nPlan (follow these steps):\n" + "\n".join(f"- {s}" for s in plan) + "\n"


def list_models() -> list[str]:
    import os
    region = os.environ.get("GOOGLE_CLOUD_LOCATION", "(unset)")
    print(f"Vertex AI region: {region} (catalog only — inference availability may differ)")
    return [m.name for m in _get_client().models.list()]

def probe_model(model_name: str) -> bool:
    try:
        _get_client().models.get(model=model_name)
        return True
    except Exception:
        return False


def generate_sql(
    question: str,
    evidence: str,
    schema_ddl: str,
    model: str | None = None,
    retries: int = 3,
    plan: list[str] | None = None,
    prompt_template: str | None = None,
    dialect: str = "sqlite",
) -> str:
    """prompt_template: optional generator template (same placeholders as PROMPT); default v1."""
    prompt = _for_dialect(prompt_template or PROMPT, dialect).format(
        schema=schema_ddl,
        evidence=evidence or "(none)",
        question=question,
        plan=_plan_block(plan),
    )
    return _complete(prompt, model, retries)


def repair_sql(
    question: str,
    evidence: str,
    schema_ddl: str,
    prev_sql: str,
    error: str,
    model: str | None = None,
    retries: int = 3,
    dialect: str = "sqlite",
) -> str:
    """Re-generate the SQL given the query that failed and the DB's error message."""
    prompt = _for_dialect(REPAIR_PROMPT, dialect).format(
        schema=schema_ddl,
        evidence=evidence or "(none)",
        question=question,
        prev_sql=prev_sql,
        error=error,
    )
    return _complete(prompt, model, retries)


def _selfcheck():
    """Cache and credential rules, with the provider call stubbed (no network)."""
    import tempfile
    from unittest import mock

    env = {k: v for k, v in os.environ.items() if not k.startswith(("NLSQL_", "OPENAI_"))}
    calls = []

    def reply(text):
        def stub(prompt, model):
            calls.append(model)
            return text, {}
        return mock.patch(f"{__name__}._call_llm", stub)

    with tempfile.TemporaryDirectory() as td, mock.patch.dict(
        os.environ, {**env, "NLSQL_CACHE_DIR": td}, clear=True
    ), mock.patch.object(config, "PROVIDER", "openai"):
        with reply("SELECT 1"):
            assert _complete("p", "gpt-5.6-luna") == _complete("p", "gpt-5.6-luna") == "SELECT 1"
            assert len(calls) == 1  # second call was a cache hit
            os.environ["NLSQL_REASONING_EFFORT"] = "high"
            _complete("p", "gpt-5.6-luna")
            assert len(calls) == 2, "a different reasoning effort must miss the cache"
            with mock.patch.object(config, "PROVIDER", "gemini"):
                _complete("p", "gpt-5.6-luna")
            assert len(calls) == 3, "a different provider must miss the cache"
            _complete("p", "gpt-4.1-mini")
            del os.environ["NLSQL_REASONING_EFFORT"]
            _complete("p", "gpt-4.1-mini")
            assert len(calls) == 4, "effort is not sent to gpt-4*, so it must not split the cache"

        # empty or rejected replies are never cached
        with reply(" "):
            assert _complete("empty", "m") == ""
        with reply("junk"):
            assert _complete("empty", "m", cacheable=lambda t: False) == "junk"
        with reply("SELECT 2"):
            assert _complete("empty", "m") == "SELECT 2"

        # dialects: SQLite prompts are untouched, warehouse ones differ and never share a cached reply
        assert _for_dialect(PROMPT, "sqlite") is PROMPT
        bq = _for_dialect(PROMPT, "bigquery")
        assert "BigQuery" in bq and "expert SQLite" not in bq and "Snowflake" not in bq
        before = len(calls)
        with reply("SELECT 3"):
            for dialect in ("sqlite", "bigquery", "snowflake", "bigquery"):
                generate_sql("q", "", "s", "m", dialect=dialect)
                repair_sql("q", "", "s", "bad", "err", "m", dialect=dialect)
        assert len(calls) - before == 6, "three dialects x two prompts, the repeat is cached"

        # no key: refuse before building a client; a proxy-injected key needs explicit opt-in
        with mock.patch(f"{__name__}._oai_client", None):
            os.environ["OPENAI_API_KEY"] = ""
            assert openai_key() is None
            try:
                _get_openai()
                raise AssertionError("built an OpenAI client without a key")
            except RuntimeError as e:
                assert "OPENAI_API_KEY" in str(e)
            os.environ["NLSQL_OPENAI_PROXY_KEY"] = "1"
            assert openai_key() == "proxy-injected"
            os.environ["OPENAI_API_KEY"] = "k"
            assert openai_key() == "k"
    print("agent selfcheck ok")


if __name__ == "__main__":
    _selfcheck()
