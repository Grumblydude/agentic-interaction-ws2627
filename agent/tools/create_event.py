"""create_event: adds an appointment to the user's own calendar file (var/calendar.jsonl).

This tool writes. It is listed in IRREVERSIBLE_TOOLS (agent/tools/__init__.py), so in the preview
condition it only runs after the user said yes.

Before writing, `check_event` looks for problems the code can decide for certain: an overlap
with an appointment of that day (mock data or created earlier), a start in the past, a day the
calendar has no data for. These are warnings: the appointment is still created, and the warnings
go to the model and the user (preview shows them before asking, direct in its report). In a
strict run (--trigger, nobody asked for it) every warning is a refusal instead.
"""
import uuid
from datetime import datetime

from ..data import DataError
from .args import optional_text, require_date, require_text, require_time
from .base import Tool, ToolContext, ToolError


def _validated(args: dict) -> tuple[str, str, str]:
    day = require_date(args)
    start = require_time(args, "start")
    end = require_time(args, "end")
    if end <= start:  # HH:MM strings compare like times
        raise ToolError(f"end {end} must be after start {start} on the same day.")
    return day, start, end


def check_event(args: dict, ctx: ToolContext) -> list[str]:
    """Warnings about the planned appointment. Raises ToolError for invalid arguments."""
    day, start, end = _validated(args)
    title = args.get("title")
    warnings = []

    if ctx.now is not None and datetime.fromisoformat(f"{day}T{start}") < ctx.now:
        warnings.append(f"{day} {start} is in the past: it is now {ctx.now:%Y-%m-%d %H:%M}.")

    try:
        listed = ctx.data.get_json(f"calendar/{day}.json")
    except DataError:
        listed = None
    if listed is None:
        warnings.append(f"The calendar has no data for {day}, so overlaps with appointments "
                        "there could not be checked.")
    existing = [e for e in (listed or {}).get("events", []) if isinstance(e, dict)]
    if ctx.calendar is not None:
        existing += [a for a in ctx.calendar.read_all() if a.get("date") == day]

    for other in existing:
        if other.get("all_day") or not other.get("start") or not other.get("end"):
            continue
        if not (start < other["end"] and other["start"] < end):
            continue  # touching (10:00-11:00 after one that ends at 10:00) is fine
        same = (other["start"], other["end"], other.get("title")) == (start, end, title)
        what = "is the same as" if same else "overlaps"
        warnings.append(f"It {what} {other.get('title')!r} ({other['start']}-{other['end']}) "
                        f"on {day}.")
    return warnings


def create_event(args: dict, ctx: ToolContext) -> dict:
    day, start, end = _validated(args)
    title = require_text(args, "title")
    location = optional_text(args, "location")
    if ctx.calendar is None:
        raise ToolError("Creating appointments is not available.")

    warnings = check_event(args, ctx)
    if warnings and ctx.strict:
        raise ToolError("Nothing was created: " + " ".join(warnings) + " Nobody asked for this "
                        "run, so it creates nothing with a problem.")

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
    result = {"created": True, "appointment": appointment}
    if warnings:
        result["warnings"] = warnings
        result["message"] = "Created, but tell the user about the warnings."
    return result


CREATE_EVENT_TOOL = Tool(
    name="create_event",
    description=(
        "Creates an appointment in the user's calendar and saves it right away. "
        "Use it only when the user asks to add, block or schedule something. "
        "New appointments are saved separately and do not show up in get_calendar_day. "
        "The result lists warnings, e.g. an overlap with another appointment."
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
    check=check_event,
)
