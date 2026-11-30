"""create_event: adds an appointment to the user's own calendar file (var/calendar.jsonl).

This tool writes. It is listed in IRREVERSIBLE_TOOLS (agent/tools/__init__.py), so in the preview
condition it only runs after the user said yes.
"""
import uuid

from .args import optional_text, require_date, require_text, require_time
from .base import Tool, ToolContext, ToolError


def create_event(args: dict, ctx: ToolContext) -> dict:
    day = require_date(args)
    start = require_time(args, "start")
    end = require_time(args, "end")
    if end <= start:  # HH:MM strings compare like times
        raise ToolError(f"end {end} must be after start {start} on the same day.")
    title = require_text(args, "title")
    location = optional_text(args, "location")
    if ctx.calendar is None:
        raise ToolError("Creating appointments is not available.")

    # Same fields as the appointments in the mock data.
    appointment = {
        "id": f"local-{uuid.uuid4().hex[:8]}",
        "date": day,
        "start": start,
        "end": end,
        "all_day": False,
        "title": title,
        "location": location,
    }
    ctx.calendar.add(appointment)
    return {"created": True, "appointment": appointment}


CREATE_EVENT_TOOL = Tool(
    name="create_event",
    description=(
        "Creates an appointment in the user's calendar and saves it right away. "
        "Use it only when the user asks to add, block or schedule something. "
        "New appointments are saved separately and do not show up in get_calendar_day."
    ),
    parameters={
        "type": "object",
        "properties": {
            "date": {"type": "string", "description": "The day, formatted as YYYY-MM-DD."},
            "start": {"type": "string", "description": "Start time, HH:MM in 24-hour time."},
            "end": {"type": "string", "description": "End time on the same day, HH:MM."},
            "title": {"type": "string", "description": "Short title, e.g. Buffer."},
            "location": {"type": "string", "description": "Optional place or room."},
        },
        "required": ["date", "start", "end", "title"],
        "additionalProperties": False,
    },
    handler=create_event,
)
