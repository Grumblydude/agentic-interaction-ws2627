"""create_event and the local calendar file it writes to."""
from datetime import datetime

import pytest
from fakes import BUFFER, FakeData

from agent.local_calendar import LocalCalendar
from agent.tools import ALL_TOOLS, Toolbox


def test_writes_one_line_with_the_fields_of_the_mock_data(toolbox, calendar, data):
    outcome = toolbox.run("create_event", {**BUFFER, "location": " O27/3302 "})

    assert outcome.ok
    (saved,) = calendar.read_all()
    assert saved == outcome.result["appointment"]
    assert set(saved) == {"id", "date", "start", "end", "all_day", "title", "location"}
    assert (saved["date"], saved["start"], saved["end"], saved["title"]) == (
        "2026-10-29", "17:00", "18:00", "Buffer")
    assert saved["all_day"] is False
    assert saved["location"] == "O27/3302"
    assert saved["id"].startswith("local-")
    assert data.requested == ["calendar/2026-10-29.json"]  # only read, to check for overlaps


def test_location_is_optional(toolbox, calendar):
    toolbox.run("create_event", BUFFER)

    assert calendar.read_all()[0]["location"] is None


def test_every_appointment_gets_its_own_line_and_id(toolbox, calendar):
    toolbox.run("create_event", BUFFER)
    toolbox.run("create_event", {**BUFFER, "start": "18:00", "end": "19:00"})

    saved = calendar.read_all()
    assert len(saved) == 2
    assert saved[0]["id"] != saved[1]["id"]


@pytest.mark.parametrize("change", [
    {"date": "29.10.2026"},
    {"start": "5pm"},
    {"start": "24:00"},
    {"end": "17:60"},
    {"end": "16:00"},          # before start
    {"end": "17:00"},          # same as start
    {"title": "   "},
    {"title": None},
    {"location": 5},
])
def test_invalid_arguments_write_nothing(toolbox, calendar, change):
    outcome = toolbox.run("create_event", {**BUFFER, **change})

    assert not outcome.ok
    assert outcome.result["error"]
    assert calendar.read_all() == []


def test_without_a_calendar_store_nothing_can_be_created(data):
    outcome = Toolbox(ALL_TOOLS, data).run("create_event", BUFFER)

    assert not outcome.ok
    assert "not available" in outcome.result["error"]


def test_calendar_file_and_folder_are_created_on_the_first_write(tmp_path):
    calendar = LocalCalendar(tmp_path / "var" / "calendar.jsonl")
    assert calendar.read_all() == []

    calendar.add({"title": "x"})

    assert calendar.path.read_text(encoding="utf-8") == '{"title": "x"}\n'


def test_lookups_still_read_only_the_mock_data(toolbox, data):
    toolbox.run("create_event", {**BUFFER, "date": "2026-10-30"})

    data.requested.clear()  # create_event read the day to check for overlaps

    outcome = toolbox.run("get_calendar_day", {"date": "2026-10-30"})

    assert [e["title"] for e in outcome.result["events"]] == ["Review"]  # not the new Buffer
    assert data.requested == ["calendar/2026-10-30.json"]


# --- strict: set for triggered runs, where every warning is a refusal ---------------------------

def guarded(data, calendar) -> Toolbox:
    return Toolbox(ALL_TOOLS, data, calendar=calendar, strict=True)


def test_guard_refuses_an_overlap_with_the_mock_calendar(data, calendar):
    """DAY_29 has the standup 09:00-10:00: the 09:12 train would leave during it."""
    outcome = guarded(data, calendar).run(
        "create_event", {"date": "2026-10-29", "start": "09:12", "end": "10:31", "title": "Travel"})

    assert not outcome.ok
    assert "overlaps 'Standup' (09:00-10:00)" in outcome.result["error"]
    assert calendar.read_all() == []


def test_guard_allows_an_appointment_that_only_touches_another(data, calendar):
    outcome = guarded(data, calendar).run(
        "create_event", {"date": "2026-10-29", "start": "10:00", "end": "10:45", "title": "Travel"})

    assert outcome.ok
    assert len(calendar.read_all()) == 1


def test_guard_refuses_an_overlap_with_an_appointment_created_before(data, calendar):
    """A second triggered run must not add the same travel block again."""
    toolbox = guarded(data, calendar)
    first = toolbox.run("create_event", BUFFER)
    second = toolbox.run("create_event", BUFFER)

    assert first.ok and not second.ok
    assert len(calendar.read_all()) == 1


def test_guard_ignores_all_day_events(calendar):
    data = FakeData({"calendar/2026-10-29.json": {"events": [{"all_day": True, "title": "Holiday"}]}})

    assert guarded(data, calendar).run("create_event", BUFFER).ok


def test_guard_refuses_a_start_in_the_past(data, calendar):
    toolbox = Toolbox(ALL_TOOLS, data, calendar=calendar, now=NOW, strict=True)

    outcome = toolbox.run("create_event", {**BUFFER, "start": "07:00", "end": "07:15"})

    assert not outcome.ok and "in the past" in outcome.result["error"]
    assert calendar.read_all() == []


def test_guard_refuses_a_day_without_calendar_data(data, calendar):
    outcome = guarded(data, calendar).run("create_event", {**BUFFER, "date": "2026-12-24"})

    assert not outcome.ok and "no data for 2026-12-24" in outcome.result["error"]


# --- warnings: requested runs create the appointment and say what is wrong ---------------------

NOW = datetime(2026, 10, 29, 7, 20)


def test_an_overlap_is_created_with_a_warning(toolbox, calendar):
    """A task the user asked for may overlap: their choice, but they get told."""
    outcome = toolbox.run(
        "create_event", {"date": "2026-10-29", "start": "09:30", "end": "10:30", "title": "Call"})

    assert outcome.ok
    assert outcome.result["warnings"] == ["It overlaps 'Standup' (09:00-10:00) on 2026-10-29."]
    assert "tell the user" in outcome.result["message"]
    assert len(calendar.read_all()) == 1


def test_the_same_appointment_twice_is_named_as_such(toolbox):
    toolbox.run("create_event", BUFFER)

    second = toolbox.run("create_event", BUFFER)

    assert second.result["warnings"] == ["It is the same as 'Buffer' (17:00-18:00) on 2026-10-29."]


def test_a_start_in_the_past_is_warned_about(data, calendar):
    toolbox = Toolbox(ALL_TOOLS, data, calendar=calendar, now=NOW)

    outcome = toolbox.run("create_event", {**BUFFER, "start": "07:00", "end": "07:15"})

    assert outcome.result["warnings"] == [
        "2026-10-29 07:00 is in the past: it is now 2026-10-29 07:20."]


def test_a_day_without_calendar_data_is_warned_about(toolbox):
    outcome = toolbox.run("create_event", {**BUFFER, "date": "2026-12-24"})

    assert outcome.ok
    assert "could not be checked" in outcome.result["warnings"][0]


def test_no_problem_no_warnings(data, calendar):
    outcome = Toolbox(ALL_TOOLS, data, calendar=calendar, now=NOW).run("create_event", BUFFER)

    assert "warnings" not in outcome.result


def test_check_warns_before_anything_is_written(toolbox, calendar):
    """What the preview shows before asking (Toolbox.check)."""
    warnings = toolbox.check("create_event", {**BUFFER, "start": "09:30", "end": "10:30"})

    assert warnings == ("It overlaps 'Standup' (09:00-10:00) on 2026-10-29.",)
    assert calendar.read_all() == []


def test_check_leaves_invalid_calls_to_the_tool_itself(toolbox):
    assert toolbox.check("create_event", {"date": "tomorrow"}) == ()
    assert toolbox.check("get_calendar_day", {"date": "2026-10-29"}) == ()
    assert toolbox.check("book_ticket", {}) == ()
