"""create_event and the local calendar file it writes to."""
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
    assert data.requested == []  # the mock data are neither read nor changed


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

    outcome = toolbox.run("get_calendar_day", {"date": "2026-10-30"})

    assert [e["title"] for e in outcome.result["events"]] == ["Review"]
    assert data.requested == ["calendar/2026-10-30.json"]


# --- no_overlaps: set for triggered runs, which must never double-book -------------------------

def guarded(data, calendar) -> Toolbox:
    return Toolbox(ALL_TOOLS, data, calendar=calendar, no_overlaps=True)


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


def test_requested_runs_may_still_overlap(toolbox, calendar):
    """Without the guard (a task the user asked for) overlapping is the user's choice."""
    outcome = toolbox.run(
        "create_event", {"date": "2026-10-29", "start": "09:30", "end": "10:30", "title": "Call"})

    assert outcome.ok
