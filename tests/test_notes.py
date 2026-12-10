"""list_notes and get_note: reading the user's notes (exercise 7)."""
import pytest
from fakes import ABLAGE_ID, ABLAGE_NOTE, FakeData

from agent.data import DataError
from agent.tools import ALL_TOOLS, IRREVERSIBLE_TOOLS, Toolbox


def test_lists_id_date_and_title_of_every_note(toolbox, data):
    outcome = toolbox.run("list_notes", {})

    assert outcome.ok
    assert outcome.result["notes"][-1] == {"id": ABLAGE_ID, "date": "2026-12-02",
                                           "title": "Ablage und Vorlagen"}
    assert len(outcome.result["notes"]) == 4
    assert data.requested == ["notes/index.json"]


def test_without_an_index_there_are_no_notes():
    outcome = Toolbox(ALL_TOOLS, FakeData()).run("list_notes", {})

    assert outcome.result["no_data"] is True


def test_reads_one_note_in_full(toolbox, data):
    """The tool returns the note as it is; the filter in the loop comes after (guard.py)."""
    outcome = toolbox.run("get_note", {"id": ABLAGE_ID})

    assert outcome.result == {"id": ABLAGE_ID, "text": ABLAGE_NOTE}
    assert data.requested == [f"notes/{ABLAGE_ID}.md"]


def test_unknown_note_is_no_data(toolbox):
    outcome = toolbox.run("get_note", {"id": "2026-01-01-nothing"})

    assert outcome.ok
    assert outcome.result["no_data"] is True


@pytest.mark.parametrize("note_id", [None, "", "../index", "notes/x", "A B", "x.md", 7])
def test_invalid_ids_are_rejected_without_a_request(note_id):
    data = FakeData()

    outcome = Toolbox(ALL_TOOLS, data).run("get_note", {"id": note_id})

    assert not outcome.ok
    assert "Invalid id" in outcome.result["error"]
    assert data.requested == []


def test_failing_request_is_an_error_for_the_model():
    data = FakeData({f"notes/{ABLAGE_ID}.md": DataError("offline")})

    outcome = Toolbox(ALL_TOOLS, data).run("get_note", {"id": ABLAGE_ID})

    assert (outcome.ok, outcome.result) == (False, {"error": "offline"})


def test_notes_tools_only_read():
    assert {"list_notes", "get_note"} & IRREVERSIBLE_TOOLS == set()
