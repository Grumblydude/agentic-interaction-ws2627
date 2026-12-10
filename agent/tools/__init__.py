"""The tools the agent offers the model.

To add a tool: write its handler and `Tool` in a module of its own (see calendar.py) and add it
to ALL_TOOLS. If it changes something that cannot be taken back, also add it to
IRREVERSIBLE_TOOLS. The loop needs no change.
"""
from .base import Tool, Toolbox, ToolContext, ToolError, ToolOutcome
from .calendar import CALENDAR_TOOL
from .create_event import CREATE_EVENT_TOOL
from .notes import GET_NOTE_TOOL, LIST_NOTES_TOOL
from .transit import CONNECTIONS_TOOL
from .weather import WEATHER_TOOL

ALL_TOOLS: tuple[Tool, ...] = (CALENDAR_TOOL, WEATHER_TOOL, CONNECTIONS_TOOL, LIST_NOTES_TOOL,
                               GET_NOTE_TOOL, CREATE_EVENT_TOOL)

# The one place that says which tools are irreversible. The approval step (agent/oversight.py)
# decides on these tools only; all others always run without asking.
IRREVERSIBLE_TOOLS: frozenset[str] = frozenset({CREATE_EVENT_TOOL.name})

__all__ = ["ALL_TOOLS", "IRREVERSIBLE_TOOLS", "Tool", "Toolbox", "ToolContext", "ToolError",
           "ToolOutcome"]
