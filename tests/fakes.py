"""Test doubles: a scripted model and an in-memory DATA_BASE_URL, so tests need no network or key."""
import json
from pathlib import Path

from agent.model import ModelReply, ToolCall


class FakeData:
    """Maps paths to JSON documents. A missing path is "no data" (like HTTP 404);
    an exception as value is raised, like a failing request."""

    def __init__(self, documents: dict | None = None):
        self.documents = documents or {}
        self.requested: list[str] = []

    def get_json(self, path: str):
        self.requested.append(path)
        value = self.documents.get(path)
        if isinstance(value, Exception):
            raise value
        return value


class ScriptedModel:
    """Returns the scripted replies in order. An exception in the script is raised instead.
    `repeat_last=True` keeps returning the last reply, for step-limit tests."""

    name = "fake-model"

    def __init__(self, *replies, repeat_last: bool = False):
        self.replies = list(replies)
        self.repeat_last = repeat_last
        self.requests: list[list[dict]] = []
        self.tool_schemas: list[list[dict]] = []

    def complete(self, messages: list[dict], tools: list[dict]) -> ModelReply:
        self.requests.append([dict(message) for message in messages])
        self.tool_schemas.append(tools)
        if not self.replies:
            raise AssertionError("ScriptedModel ran out of replies.")
        reply = self.replies[0] if self.repeat_last and len(self.replies) == 1 else self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def calendar_calls(*dates: str) -> ModelReply:
    """A model reply that calls get_calendar_day once per date, all in one step."""
    return ModelReply(tool_calls=tuple(
        ToolCall(id=f"call_{date}", name="get_calendar_day", arguments=json.dumps({"date": date}))
        for date in dates
    ))


def tool_calls(*calls: tuple[str, dict]) -> ModelReply:
    """A model reply with the given (tool name, arguments) calls, all in one step."""
    return ModelReply(tool_calls=tuple(
        ToolCall(id=f"call_{i}_{name}", name=name, arguments=json.dumps(args))
        for i, (name, args) in enumerate(calls)
    ))


BUFFER = {"date": "2026-10-29", "start": "17:00", "end": "18:00", "title": "Buffer"}


def create_event_calls(*appointments: dict) -> ModelReply:
    """A model reply that calls create_event once per appointment, all in one step."""
    return tool_calls(*(("create_event", appointment) for appointment in appointments))


def raw_call(name: str, arguments: str, call_id: str = "call_raw") -> ModelReply:
    """A model reply with one tool call whose arguments are given as raw text."""
    return ModelReply(tool_calls=(ToolCall(id=call_id, name=name, arguments=arguments),))


def answer(text: str) -> ModelReply:
    return ModelReply(content=text)


def read_log(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def events(path: Path) -> list[str]:
    return [record["event"] for record in read_log(path)]


DAY_29 = {
    "date": "2026-10-29",
    "events": [
        {"id": "t-1", "start": "09:00", "end": "10:00", "title": "Standup", "location": "O27/3302"},
    ],
}
DAY_30 = {
    "date": "2026-10-30",
    "events": [
        {"id": "t-2", "start": "14:00", "end": "15:00", "title": "Review", "location": "online"},
    ],
}
INDEX = {"days": {"first": "2026-10-26", "last": "2026-11-08"}, "cities": {"ulm": "Ulm", "muenchen": "München"}}
CONTEXT = {"now": "2026-10-29T07:20", "home": "Ulm"}
TRAVEL_SIGNAL = {"type": "travel_time",
                 "note": "Zwischen Standup in Ulm (bis 10:00) und Werkstattbesuch in München "
                         "(ab 11:00) liegt keine Reisezeit im Kalender."}
# Like context.json of the mock data (exercise 6).
TRIGGER_CONTEXT = {"now": "2026-10-29T07:20", "quiet_hours": ["22:00", "07:00"], "home": "Ulm",
                   "signals": [TRAVEL_SIGNAL]}
WEATHER_MUC_29 = {"city": "München", "date": "2026-10-29", "temp_c": 8, "condition": "Schauer",
                  "rain_probability": 0.6, "wind_kmh": 18}
CONNECTIONS_ULM_MUC_29 = {
    "from": "Ulm",
    "to": "München",
    "date": "2026-10-29",
    "connections": [
        {"departure": "08:12", "arrival": "09:33", "changes": 0, "train": "ICE 596", "price_eur": 29.9},
    ],
}
