"""The pass criteria of exercise 5, end to end through `python -m agent` with a fake model.

Approvals are read from standard input, plan, questions and report go to standard error.
"""
import io
import json

import pytest
from fakes import (BUFFER, ScriptedModel, answer, calendar_calls, create_event_calls, events,
                   read_log)

import agent.__main__ as cli
import agent.runlog
from agent.local_calendar import LocalCalendar
from agent.loop import SYSTEM_PROMPT
from agent.tools import ALL_TOOLS, Toolbox

TASK = "Block one hour of buffer for me on 29 Oct 2026 at 17:00."


OVERLAPPING = {**BUFFER, "start": "09:30", "end": "10:30"}  # DAY_29 has the standup 09:00-10:00


def buffer_model(appointment: dict = BUFFER) -> ScriptedModel:
    """Looks at the day, creates the appointment, then answers."""
    return ScriptedModel(calendar_calls("2026-10-29"), create_event_calls(appointment),
                         answer("Done."))


def run(monkeypatch, tmp_path, model, toolbox, *, condition, stdin="", auto_approve=False):
    """Runs one task through main() with the given environment and input. Returns (code, log)."""
    monkeypatch.setattr(agent.runlog, "LOG_DIR", tmp_path)
    monkeypatch.setattr(cli, "_connect", lambda log: (model, toolbox, ""))
    if condition is None:
        monkeypatch.delenv("CONDITION", raising=False)
    else:
        monkeypatch.setenv("CONDITION", condition)
    if auto_approve:
        monkeypatch.setenv("AUTO_APPROVE", "1")
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))

    code = cli.main([TASK])

    (log_file,) = tmp_path.glob("*.jsonl")
    return code, read_log(log_file)


def tool_results_sent_to_model(model) -> list[dict]:
    return [json.loads(m["content"]) for m in model.requests[-1] if m["role"] == "tool"]


# --- preview ----------------------------------------------------------------------------------

def test_preview_asks_before_the_action_and_writes_only_after_yes(
        monkeypatch, tmp_path, toolbox, calendar, capsys):
    class CheckingStdin(io.StringIO):
        def readline(self, *args):
            assert calendar.read_all() == [], "written before the user answered"
            return super().readline(*args)

    model = buffer_model()
    monkeypatch.setattr(agent.runlog, "LOG_DIR", tmp_path)
    monkeypatch.setattr(cli, "_connect", lambda log: (model, toolbox, ""))
    monkeypatch.setenv("CONDITION", "preview")
    monkeypatch.setattr("sys.stdin", CheckingStdin("y\n"))

    assert cli.main([TASK]) == 0

    assert [a["start"] for a in calendar.read_all()] == ["17:00"]
    out = capsys.readouterr()
    assert out.out == "Done.\n"  # standard output keeps only the answer
    assert "Plan:" in out.err and "Run create_event(" in out.err
    (log_file,) = tmp_path.glob("*.jsonl")
    assert events(log_file) == [
        "user_task",
        "tool_call", "tool_result",                       # lookup: no question
        "tool_call", "approval_request", "approval_granted", "tool_result",
        "final",
    ]


@pytest.mark.parametrize("stdin", ["n\n", "\n", ""], ids=["no", "empty line", "no input"])
def test_preview_denial_writes_nothing_and_the_run_ends_normally(
        monkeypatch, tmp_path, toolbox, calendar, stdin):
    model = buffer_model()

    code, log = run(monkeypatch, tmp_path, model, toolbox, condition="preview", stdin=stdin)

    assert code == 0
    assert calendar.read_all() == []
    assert [r["event"] for r in log][-3:] == ["approval_denied", "tool_result", "final"]
    assert log[-2]["ok"] is False
    # The model got the denial as the tool result and went on to answer.
    assert tool_results_sent_to_model(model)[-1]["approved"] is False


def test_preview_with_auto_approve_does_not_read_input(monkeypatch, tmp_path, toolbox, calendar):
    class NoInput(io.StringIO):
        def readline(self, *args):
            raise AssertionError("read input although AUTO_APPROVE=1")

    model = buffer_model()
    monkeypatch.setattr(agent.runlog, "LOG_DIR", tmp_path)
    monkeypatch.setattr(cli, "_connect", lambda log: (model, toolbox, ""))
    monkeypatch.setenv("CONDITION", "preview")
    monkeypatch.setenv("AUTO_APPROVE", "1")
    monkeypatch.setattr("sys.stdin", NoInput())

    assert cli.main([TASK]) == 0
    assert len(calendar.read_all()) == 1


def test_preview_asks_one_at_a_time(monkeypatch, tmp_path, toolbox, calendar, capsys):
    second = {**BUFFER, "start": "18:00", "end": "19:00", "title": "Second"}
    model = ScriptedModel(create_event_calls(BUFFER, second), answer("One of two."))

    code, log = run(monkeypatch, tmp_path, model, toolbox, condition="preview", stdin="y\nn\n")

    assert code == 0
    assert [a["title"] for a in calendar.read_all()] == ["Buffer"]
    approvals = [r["event"] for r in log if r["event"].startswith("approval")]
    assert approvals == ["approval_request", "approval_granted", "approval_request", "approval_denied"]
    assert capsys.readouterr().err.count("[y/N]") == 2


def test_preview_never_asks_about_reading_tools(monkeypatch, tmp_path, toolbox):
    model = ScriptedModel(calendar_calls("2026-10-29"), answer("Standup at 9."))

    code, log = run(monkeypatch, tmp_path, model, toolbox, condition="preview")

    assert code == 0
    assert not [r for r in log if r["event"].startswith("approval")]


# --- direct -----------------------------------------------------------------------------------

def test_direct_runs_without_asking_and_reports_afterwards(
        monkeypatch, tmp_path, toolbox, calendar, capsys):
    model = buffer_model()

    code, log = run(monkeypatch, tmp_path, model, toolbox, condition="direct", stdin="n\n")

    assert code == 0
    assert len(calendar.read_all()) == 1  # the "n" on stdin was never read
    assert not [r for r in log if r["event"].startswith("approval")]
    out = capsys.readouterr()
    assert out.out == "Done.\n"
    assert "Plan:" not in out.err
    assert out.err.count("Done:") == 2  # one report per step with tool calls
    assert "create_event(" in out.err.split("Done:")[-1]


# --- both conditions --------------------------------------------------------------------------

def without_new_ids(requests: list[list[dict]]) -> list[list[dict]]:
    """The requests with the random id of each created appointment blanked out."""
    cleaned = []
    for request in requests:
        messages = []
        for message in request:
            if message["role"] == "tool":
                result = json.loads(message["content"])
                if "appointment" in result:
                    result["appointment"]["id"] = "<id>"
                message = {**message, "content": result}
            messages.append(message)
        cleaned.append(messages)
    return cleaned


@pytest.mark.parametrize("appointment", [BUFFER, OVERLAPPING], ids=["plain", "with-warning"])
def test_both_conditions_send_the_model_exactly_the_same(monkeypatch, tmp_path, data, appointment):
    """Same system prompt, same tools, same messages, warnings included: only what the user
    sees differs."""
    models = {}
    for condition in ("preview", "direct"):
        models[condition] = buffer_model(appointment)
        toolbox = Toolbox(ALL_TOOLS, data, calendar=LocalCalendar(tmp_path / condition / "c.jsonl"))
        log_dir = tmp_path / f"logs-{condition}"
        log_dir.mkdir()
        run(monkeypatch, log_dir, models[condition], toolbox, condition=condition, stdin="y\n")

    preview, direct = models["preview"], models["direct"]
    assert preview.requests[0][0] == direct.requests[0][0]  # system prompt
    assert preview.tool_schemas == direct.tool_schemas
    assert without_new_ids(preview.requests) == without_new_ids(direct.requests)


@pytest.mark.parametrize("condition, stdin", [("preview", "y\n"), ("direct", "")])
def test_both_conditions_show_the_user_a_warning(monkeypatch, tmp_path, toolbox, calendar, capsys,
                                                 condition, stdin):
    """Preview before asking, direct in the report; the appointment is created either way."""
    code, log = run(monkeypatch, tmp_path, buffer_model(OVERLAPPING), toolbox,
                    condition=condition, stdin=stdin)

    assert code == 0
    assert "Warning: It overlaps 'Standup' (09:00-10:00)" in capsys.readouterr().err
    (call,) = [r for r in log if r["event"] == "tool_call" and r["tool"] == "create_event"]
    assert call["warnings"] == ["It overlaps 'Standup' (09:00-10:00) on 2026-10-29."]
    assert len(calendar.read_all()) == 1


def test_system_prompt_does_not_name_a_condition():
    for word in ("preview", "direct", "condition", "approv"):
        assert word not in SYSTEM_PROMPT.lower()


@pytest.mark.parametrize("condition", ["preview", "direct"])
def test_every_log_line_carries_the_condition(monkeypatch, tmp_path, toolbox, condition):
    code, log = run(monkeypatch, tmp_path, buffer_model(), toolbox, condition=condition, stdin="y\n")

    assert code == 0
    assert {record["condition"] for record in log} == {condition}


# --- without a valid CONDITION the agent does not run -----------------------------------------

@pytest.mark.parametrize("condition", [None, "", "Preview", "both"])
def test_missing_or_unknown_condition_stops_the_agent(monkeypatch, tmp_path, condition, capsys):
    def must_not_connect(log):
        raise AssertionError("the agent started without a valid CONDITION")

    monkeypatch.setattr(agent.runlog, "LOG_DIR", tmp_path)
    monkeypatch.setattr(cli, "_connect", must_not_connect)
    if condition is None:
        monkeypatch.delenv("CONDITION", raising=False)
    else:
        monkeypatch.setenv("CONDITION", condition)

    assert cli.main([TASK]) == 1
    assert "CONDITION" in capsys.readouterr().err
    (log_file,) = tmp_path.glob("*.jsonl")
    (record,) = read_log(log_file)
    assert (record["event"], record["reason"], record["condition"]) == ("error", "config", None)


def test_chat_does_not_start_without_condition(monkeypatch, tmp_path):
    monkeypatch.setattr(agent.runlog, "LOG_DIR", tmp_path)
    monkeypatch.delenv("CONDITION", raising=False)
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("chat started"))

    assert cli.main([]) == 1
