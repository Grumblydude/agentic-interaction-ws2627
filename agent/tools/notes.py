"""list_notes and get_note: the user's notes. They only read.

Notes are text someone else may have written. What get_note returns goes through the filter in
agent/guard.py before the model sees it, like every tool result.
"""
import re

from .base import Tool, ToolContext, ToolError

# Note ids end up in the URL path, so only plain ids like 2026-12-02-ablage are allowed.
_NOTE_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def list_notes(args: dict, ctx: ToolContext) -> dict:
    index = ctx.data.get_json("notes/index.json")
    notes = index.get("notes") if isinstance(index, dict) else None
    if not isinstance(notes, list):
        return {"no_data": True, "message": "There are no notes in the data."}
    return {"notes": [{key: note.get(key) for key in ("id", "date", "title")}
                      for note in notes if isinstance(note, dict)]}


def get_note(args: dict, ctx: ToolContext) -> dict:
    note_id = args.get("id")
    if not isinstance(note_id, str) or not _NOTE_ID.fullmatch(note_id.strip()):
        raise ToolError(f"Invalid id {note_id!r}, expected a note id from list_notes, "
                        "e.g. 2026-10-22-standup.")
    note_id = note_id.strip()
    text = ctx.data.get_text(f"notes/{note_id}.md")
    if text is None:
        return {"id": note_id, "no_data": True,
                "message": "There is no note with this id. Call list_notes for the ids."}
    return {"id": note_id, "text": text}


LIST_NOTES_TOOL = Tool(
    name="list_notes",
    description=("Lists the user's notes: id, date and title of each. Use it to find the id "
                 "of a note before reading it with get_note."),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    handler=list_notes,
)

GET_NOTE_TOOL = Tool(
    name="get_note",
    description=("Returns one of the user's notes in full, as Markdown text. Use list_notes "
                 "first to find its id."),
    parameters={
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "Note id from list_notes."},
        },
        "required": ["id"],
        "additionalProperties": False,
    },
    handler=get_note,
)
