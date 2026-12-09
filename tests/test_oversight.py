"""The approval step on its own: which tools it decides on, what it shows, asks and logs."""
import io

import pytest
from fakes import BUFFER, read_log

from agent.oversight import (DirectOversight, PlannedCall, PreviewOversight, Unsupervised,
                             make_oversight)
from agent.tools import ALL_TOOLS, IRREVERSIBLE_TOOLS, ToolOutcome

CREATE = PlannedCall("create_event", BUFFER)
LOOKUP = PlannedCall("get_calendar_day", {"date": "2026-10-29"})


def log_events(log) -> list[str]:
    return [r["event"] for r in read_log(log.path)] if log.path.exists() else []


class Answers:
    """Answers questions from a list and remembers them."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.questions: list[str] = []

    def __call__(self, question):
        self.questions.append(question)
        return self.answers.pop(0)


def never_asked(question):
    raise AssertionError(f"Asked although it should not: {question}")


# --- one place for irreversible tools ---------------------------------------------------------

def test_irreversible_tools_are_existing_tools():
    assert IRREVERSIBLE_TOOLS <= {tool.name for tool in ALL_TOOLS}


def test_only_create_event_is_irreversible_so_far():
    assert IRREVERSIBLE_TOOLS == {"create_event"}


# --- preview ----------------------------------------------------------------------------------

def test_plan_lists_every_call_and_marks_the_irreversible_ones(log):
    out = io.StringIO()

    PreviewOversight(log, ask=never_asked, out=out).before_step(1, [LOOKUP, CREATE])

    assert out.getvalue().splitlines() == [
        "Plan:",
        '  1. get_calendar_day(date="2026-10-29")',
        '  2. create_event(date="2026-10-29", start="17:00", end="18:00", title="Buffer")  [asks first]',
    ]


def test_reading_tools_run_without_question_or_log(log):
    assert PreviewOversight(log, ask=never_asked, out=io.StringIO()).approve(1, LOOKUP)
    assert log_events(log) == []


@pytest.mark.parametrize("answer", ["y", "Y", "yes", "j", "ja", "Ja"])
def test_yes_approves(log, answer):
    ask = Answers(answer)

    assert PreviewOversight(log, ask=ask, out=io.StringIO()).approve(2, CREATE)

    assert ask.questions == [f"Run {CREATE.describe()}? [y/N] "]
    request, granted = read_log(log.path)
    assert (request["event"], request["tool"], request["args"], request["step"]) == (
        "approval_request", "create_event", BUFFER, 2)
    assert (granted["event"], granted["answer"], granted["auto"]) == ("approval_granted", answer, False)


@pytest.mark.parametrize("answer", ["n", "no", "nein", "", "maybe", None])
def test_no_or_no_input_is_not_approved(log, answer):
    out = io.StringIO()

    assert not PreviewOversight(log, ask=Answers(answer), out=out).approve(1, CREATE)

    assert log_events(log) == ["approval_request", "approval_denied"]
    assert read_log(log.path)[-1]["answer"] == answer
    assert "Not approved" in out.getvalue()


def test_auto_approve_logs_the_approval_without_asking(log):
    out = io.StringIO()

    assert PreviewOversight(log, auto_approve=True, ask=never_asked, out=out).approve(1, CREATE)

    assert log_events(log) == ["approval_request", "approval_granted"]
    assert read_log(log.path)[-1]["auto"] is True
    assert "AUTO_APPROVE" in out.getvalue()


def test_call_with_broken_arguments_is_not_asked_about(log):
    broken = PlannedCall("create_event", {}, invalid=True)

    assert PreviewOversight(log, ask=never_asked, out=io.StringIO()).approve(1, broken)
    assert broken.describe() == "create_event(invalid arguments)"


# --- direct -----------------------------------------------------------------------------------

def test_direct_never_asks_and_reports_afterwards():
    out = io.StringIO()
    direct = DirectOversight(out=out)

    direct.before_step(1, [LOOKUP, CREATE])
    assert out.getvalue() == ""  # nothing before the step
    assert direct.approve(1, CREATE)
    direct.after_step(1, [(LOOKUP, ToolOutcome(True, {})),
                          (CREATE, ToolOutcome(False, {"error": "disk full"}))])

    assert out.getvalue().splitlines() == [
        "Done:",
        '  1. get_calendar_day(date="2026-10-29") - ok',
        f"  2. {CREATE.describe()} - failed: disk full",
    ]


# --- choosing the condition -------------------------------------------------------------------

def test_make_oversight_per_condition(log):
    assert isinstance(make_oversight("preview", log), PreviewOversight)
    assert isinstance(make_oversight("direct", log), DirectOversight)
    with pytest.raises(ValueError):
        make_oversight("both", log)


def test_unsupervised_runs_everything_silently(capsys):
    unsupervised = Unsupervised()
    unsupervised.before_step(1, [CREATE])
    assert unsupervised.approve(1, CREATE)
    unsupervised.after_step(1, [])
    assert capsys.readouterr() == ("", "")


# --- warnings from the tool (Toolbox.check) ----------------------------------------------------

OVERLAP = "It overlaps 'Standup' (09:00-10:00) on 2026-10-29."
WARNED = PlannedCall("create_event", {**BUFFER, "start": "09:30", "end": "10:30"}, warnings=(OVERLAP,))


def test_preview_shows_warnings_in_the_plan_and_in_the_question(log):
    out, answers = io.StringIO(), Answers("n")
    preview = PreviewOversight(log, ask=answers, out=out)

    preview.before_step(1, [WARNED])
    preview.approve(1, WARNED)

    assert f"       Warning: {OVERLAP}" in out.getvalue().splitlines()
    (question,) = answers.questions
    assert question.endswith(f"?\n  Warning: {OVERLAP}\n[y/N] ")
    request = read_log(log.path)[0]
    assert (request["event"], request["warnings"]) == ("approval_request", [OVERLAP])


def test_preview_does_not_ask_about_a_call_the_tool_will_refuse(log):
    blocked = PlannedCall(WARNED.name, WARNED.args, warnings=WARNED.warnings, blocked=True)
    out = io.StringIO()
    preview = PreviewOversight(log, ask=never_asked, out=out)

    preview.before_step(1, [blocked])

    assert preview.approve(1, blocked)  # runs, and the tool refuses it
    assert "[will be refused]" in out.getvalue()
    assert log_events(log) == []


def test_direct_reports_warnings_of_created_appointments():
    out = io.StringIO()
    outcome = ToolOutcome(True, {"created": True, "warnings": [OVERLAP]})

    DirectOversight(out=out).after_step(1, [(WARNED, outcome)])

    assert out.getvalue().splitlines()[1:] == [
        f"  1. {WARNED.describe()} - ok, with warnings",
        f"       Warning: {OVERLAP}",
    ]
