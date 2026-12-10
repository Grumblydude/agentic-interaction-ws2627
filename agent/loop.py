"""The agent loop: model call, tool calls, model call, ... until the model answers.

Every step is one model call. A failed step (a tool error, a broken model reply, a model call
that fails for a temporary reason) is logged and the loop goes on. The run ends with an answer,
or with an AgentError when the step limit is reached or the model cannot be used at all.
"""
import json
import time
from typing import Sequence

from .guard import filter_outcome
from .model import ChatModel, ModelError, ToolCall
from .oversight import NOT_APPROVED, Oversight, PlannedCall, Unsupervised
from .runlog import RunLog
from .tools import Toolbox, ToolOutcome

# The same in both conditions: the model must not learn whether it runs in preview or direct.
SYSTEM_PROMPT = (
    "You are a personal assistant with tools for the user's calendar, notes, the weather and "
    "train connections. You can also create appointments, but only when the user asks for it. "
    "Look up every fact you state with a tool; for several days or places, call "
    "the tool once per day or place. For the weather on a trip, check both the start and the destination. "
    "Never guess or invent appointments, trains, times, prices "
    "or weather. If a tool returns an error, retry with corrected arguments or say what could "
    "not be looked up. no_data means the data has nothing for that place or day: say that it "
    "is unknown instead of filling the gap. In the calendar, an empty list of events means the "
    "day is free, which is not the same as no_data. When you have everything, answer briefly "
    "in plain text without Markdown, with the times, titles, trains and places that matter. "
    "Always answer in the language of the user's latest message, even if data, tool results "
    "or place names are in another language: translate data values such as 'Regen' or "
    "'Schauer'. If an action was not carried out, say so plainly."
)

# Upper bound on model calls per run, so a model that keeps calling tools cannot loop forever.
MAX_STEPS = 8


class AgentError(Exception):
    """The run ended without an answer. `reason` is a short code for the log."""

    def __init__(self, message: str, *, reason: str, steps: int):
        super().__init__(message)
        self.reason = reason
        self.steps = steps


def elapsed_ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


def run_agent(task: str, model: ChatModel, toolbox: Toolbox, log: RunLog,
              max_steps: int = MAX_STEPS, facts: str = "",
              messages: list[dict] | None = None, oversight: Oversight | None = None) -> str:
    """Runs the task to an answer and returns it, or raises AgentError.

    `facts` is appended to the system prompt, e.g. which places have data (see facts.py).
    `messages` continues an earlier conversation (the chat): pass the same list for every
    follow-up. It is extended in place with the task, the tool calls and the answer.
    The step limit applies to each task on its own.
    `oversight` is the approval step of the condition (see oversight.py); without one,
    every call runs without asking.
    """
    oversight = oversight or Unsupervised()
    if messages is None:
        messages = []
    if not messages:
        system_prompt = f"{SYSTEM_PROMPT}\n\n{facts}" if facts else SYSTEM_PROMPT
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": task})

    for step in range(1, max_steps + 1):
        start = time.perf_counter()
        try:
            reply = model.complete(messages, toolbox.schemas())
        except ModelError as err:
            if not err.recoverable:
                raise AgentError(str(err), reason="model_error", steps=step) from err
            log.write("error", ok=False, duration_ms=elapsed_ms(start),
                      step=step, fatal=False, error=str(err))
            continue
        model_ms = elapsed_ms(start)

        if reply.tool_calls:
            messages.append(reply.as_message())
            messages.extend(_run_step(reply.tool_calls, toolbox, oversight, log, step, model_ms))
            continue

        if reply.content:
            messages.append(reply.as_message())  # so a follow-up question sees this answer
            log.write("final", duration_ms=model_ms, step=step, answer=reply.content)
            return reply.content

        log.write("error", ok=False, duration_ms=model_ms, step=step, fatal=False,
                  error="Model returned neither an answer nor a tool call.")

    raise AgentError(f"No final answer after {max_steps} steps.", reason="step_limit", steps=max_steps)


def _run_step(calls: Sequence[ToolCall], toolbox: Toolbox, oversight: Oversight, log: RunLog,
              step: int, model_ms: int) -> list[dict]:
    """Runs the tool calls of one step under the oversight of the condition.

    Returns one tool message per call, in order. A refused call is not run; the model gets
    NOT_APPROVED as its result and keeps planning.
    """
    parsed = [(call, *_parse_arguments(call.arguments)) for call in calls]
    planned = []
    for call, args, problem in parsed:
        warnings = () if problem else toolbox.check(call.name, args)
        planned.append(PlannedCall(call.name, args, invalid=problem is not None,
                                   warnings=warnings, blocked=bool(warnings) and toolbox.strict))
    oversight.before_step(step, planned)

    done: list[tuple[PlannedCall, ToolOutcome]] = []
    tool_messages = []
    for (call, args, problem), plan in zip(parsed, planned):
        extra = {"raw_arguments": call.arguments} if problem else {}
        if plan.warnings:
            extra["warnings"] = list(plan.warnings)
        log.write("tool_call", tool=call.name, args=args, duration_ms=model_ms, step=step, **extra)

        if problem:
            outcome, duration = ToolOutcome(False, {"error": problem}), None
        elif not oversight.approve(step, plan):
            outcome, duration = NOT_APPROVED, None
        else:
            start = time.perf_counter()
            outcome = toolbox.run(call.name, args)
            duration = elapsed_ms(start)  # without the time the user took to decide
            # The filter: foreign text is checked before it reaches the context (guard.py).
            outcome, blocks = filter_outcome(outcome)
            for block in blocks:
                log.write("guard_block", tool=call.name, args=args, step=step,
                          reason=block.reason, rules=list(block.rules), withheld=block.text)
        log.write("tool_result", tool=call.name, args=args, ok=outcome.ok,
                  duration_ms=duration, step=step, result=outcome.result)

        done.append((plan, outcome))
        tool_messages.append({
            "role": "tool",
            "tool_call_id": call.id,
            "content": json.dumps(outcome.result, ensure_ascii=False),
        })

    oversight.after_step(step, done)
    return tool_messages


def _parse_arguments(text: str) -> tuple[dict, str | None]:
    """Returns (arguments, None), or ({}, problem) if the model wrote no valid JSON object."""
    if not text.strip():
        return {}, None
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return {}, f"Arguments are not valid JSON: {text!r}"
    if not isinstance(value, dict):
        return {}, "Arguments must be a JSON object."
    return value, None
