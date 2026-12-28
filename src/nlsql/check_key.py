"""Free check, before a paid run, that the OpenAI key works and can use the model.

    python -m nlsql.check_key gpt-6-luna

Looks the model up in OpenAI's model list, which is not billed. Prints the HTTP status only,
never OpenAI's message, because that message can repeat part of the key.
"""
import sys

from . import agent


def problem(model: str) -> str | None:
    """Why a run with `model` cannot start, or None."""
    if agent.openai_key() is None:
        return "The OPENAI_API_KEY secret is missing."
    try:
        agent._get_openai().with_options(max_retries=2, timeout=30).models.retrieve(model)
    except Exception as e:
        status = getattr(e, "status_code", None)
        if status == 401:
            return "OpenAI rejected the key in OPENAI_API_KEY (401)."
        if status == 404:
            return f"This OpenAI key has no access to {model} (404)."
        if status == 403:  # a restricted key may call models without being allowed to list them
            print("note: the key may not read the model list (403), so it was not checked")
            return None
        return f"OpenAI could not be reached ({status or type(e).__name__})."
    return None


def main() -> None:
    if why := problem(sys.argv[1]):
        print(f"::error::{why} No model was called and nothing was spent.")  # GitHub shows ::error::
        sys.exit(1)
    print(f"key ok for {sys.argv[1]}")


def _selfcheck():
    from unittest import mock

    class Fail(Exception):
        def __init__(self, status):
            super().__init__("Incorrect API key provided: sk-secret")
            self.status_code = status

    def client(status):
        c = mock.MagicMock()
        if status:
            c.with_options.return_value.models.retrieve.side_effect = Fail(status)
        return mock.patch.object(agent, "_get_openai", lambda: c)

    with mock.patch.object(agent, "openai_key", lambda: "k"):
        for status, want in [(None, None), (403, None), (401, "rejected"), (404, "no access"),
                             (500, "reached")]:
            with client(status), mock.patch("builtins.print"):
                got = problem("m")
            assert (got is None) if want is None else (want in got and "sk-" not in got), (status, got)
    with mock.patch.object(agent, "openai_key", lambda: None):
        assert "missing" in problem("m")
    print("check_key selfcheck ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["_selfcheck"]:
        _selfcheck()
    else:
        main()
