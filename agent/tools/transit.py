"""get_connections: train connections between two places on one day."""
from .args import known_places, require_date, require_place, unknown_place
from .base import Tool, ToolContext, ToolError

NO_DATA_MESSAGE = (
    "There are no connections in the data for this route and day, so they are unknown. "
    "Do not make up trains, times or prices."
)


def get_connections(args: dict, ctx: ToolContext) -> dict:
    day = require_date(args)
    places = known_places(ctx.data)
    origin, origin_known = require_place(args, "origin", places)
    destination, destination_known = require_place(args, "destination", places)
    if not origin_known:
        return unknown_place(origin, places)
    if not destination_known:
        return unknown_place(destination, places)
    if origin == destination:
        raise ToolError("origin and destination are the same place.")

    result = ctx.data.get_json(f"transit/{origin}/{destination}/{day}.json")
    if result is None:
        return {"origin": origin, "destination": destination, "date": day,
                "no_data": True, "message": NO_DATA_MESSAGE}
    return _mark_departed(result, day, ctx)


def _mark_departed(result: dict, day: str, ctx: ToolContext) -> dict:
    """Marks trains of today that left before now with "departed": true. Comparing two
    times is the code's job; the model only has to leave those trains out."""
    connections = result.get("connections")
    if ctx.now is None or day != f"{ctx.now:%Y-%m-%d}" or not isinstance(connections, list):
        return result
    now = f"{ctx.now:%H:%M}"
    marked = [{**c, "departed": True}
              if isinstance(c, dict) and isinstance(c.get("departure"), str) and c["departure"] < now
              else c for c in connections]
    return {**result, "connections": marked}


CONNECTIONS_TOOL = Tool(
    name="get_connections",
    description=(
        "Returns the train connections from one place to another on one day: departure, "
        "arrival, train, number of changes and price in EUR. Trains of today that have "
        "already left are marked departed. Use it for questions about how to travel "
        "between places."
    ),
    parameters={
        "type": "object",
        "properties": {
            "origin": {"type": "string", "description": "Place id to start from, e.g. ulm."},
            "destination": {"type": "string", "description": "Place id to travel to."},
            "date": {"type": "string", "description": "The day, formatted as YYYY-MM-DD."},
        },
        "required": ["origin", "destination", "date"],
        "additionalProperties": False,
    },
    handler=get_connections,
)
