"""Entry point: python -m agent "<task>" answers one task; without a task it starts a chat;
python -m agent --trigger runs once without a task and acts only on a signal (see trigger.py).

CONDITION=preview or CONDITION=direct must be set (see oversight.py); without it the agent
does not start.
"""
import sys
import time
from datetime import datetime

from .config import RunSettings, load_config, load_run_settings, now_override
from .data import HttpDataSource
from .facts import data_now, describe_data
from .local_calendar import LocalCalendar
from .loop import MAX_STEPS, AgentError, elapsed_ms, run_agent
from .model import ChatModel, OpenAIChatModel
from .oversight import Oversight, make_oversight
from .runlog import RunLog
from .tools import ALL_TOOLS, Toolbox
from .guard import filter_value
from .trigger import ContextError, decide, load_context, parse_now, task_for

TRIGGER_FLAG = "--trigger"


def main(argv: list[str] | None = None) -> int:
    # When output is piped on Windows, the console code page cannot encode every character of an
    # answer (e.g. "→"). Replace those instead of crashing after the answer has been logged.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    argv = sys.argv[1:] if argv is None else argv
    triggered = TRIGGER_FLAG in argv
    task = None if triggered else (" ".join(argv) or None)
    origin = "trigger" if triggered else "request"

    try:
        settings = load_run_settings()
    except RuntimeError as err:  # no or unknown CONDITION: stop before anything runs
        return _fail(RunLog(origin=origin), task, str(err), reason="config", steps=0, duration_ms=0)

    if triggered:
        if argv != [TRIGGER_FLAG]:
            return _fail(RunLog(condition=settings.condition, origin=origin), None,
                         f"{TRIGGER_FLAG} takes no task: the agent decides from the context.",
                         reason="usage", steps=0, duration_ms=0)
        return trigger(settings)
    if task is None:
        return chat(settings)
    return ask(task, settings)


def chat(settings: RunSettings) -> int:
    """Interactive mode: one conversation, so follow-up questions see the earlier ones.

    The whole chat is one run with one log file; every question in it is logged from
    user_task to final (or error). 'new' starts a fresh conversation, 'exit' ends the chat.
    """
    print("Assistant for calendar, weather and trains. 'new' starts over, 'exit' quits.")
    log = RunLog(condition=settings.condition)
    oversight = make_oversight(settings.condition, log, auto_approve=settings.auto_approve)
    session = None  # set up on the first question, so 'exit' needs no configuration
    messages: list[dict] = []
    while True:
        try:
            task = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if task.lower() in ("exit", "quit"):
            return 0
        if task.lower() in ("new", "/new"):
            messages.clear()
            print("New conversation.")
            continue
        if not task:
            continue

        if session is None:
            try:
                session = _connect(log)
            except RuntimeError as err:
                return _fail(log, task, str(err), reason="config", steps=0, duration_ms=0)
        model, toolbox, facts = session

        before = len(messages)
        code = answer_task(task, model, toolbox, log, facts=facts, messages=messages,
                           oversight=oversight, prefix="Agent: ")
        if code != 0:
            # Forget the failed question, so the conversation stays as it was before it.
            del messages[before:]


def ask(task: str, settings: RunSettings) -> int:
    """Sets up model, tools and log from the configuration and answers one task."""
    log = RunLog(condition=settings.condition)
    try:
        model, toolbox, facts = _connect(log)
    except RuntimeError as err:
        return _fail(log, task, str(err), reason="config", steps=0, duration_ms=0)
    oversight = make_oversight(settings.condition, log, auto_approve=settings.auto_approve)
    return answer_task(task, model, toolbox, log, facts=facts, oversight=oversight)


def trigger(settings: RunSettings) -> int:
    """--trigger: one run without a task, as a cron entry would start it.

    The code decides from context.json whether there is anything to do (trigger.decide); the
    model is only called when there is a signal outside the quiet hours. Every log line has
    origin "trigger"; the "trigger" event holds the time, the signals and the decision.
    """
    start = time.perf_counter()
    log = RunLog(condition=settings.condition, origin="trigger")
    try:
        config = load_config()
        log.model = config.model
        context = load_context(HttpDataSource(config.data_base_url), now_override())
    except RuntimeError as err:  # also ContextError
        reason = "context" if isinstance(err, ContextError) else "config"
        return _fail(log, None, str(err), reason=reason, steps=0, duration_ms=elapsed_ms(start))

    decision = decide(context)
    start_q, end_q = context.quiet_hours
    log.write("trigger", now=f"{context.now:%Y-%m-%dT%H:%M}", now_from=context.now_from,
              quiet_hours=[f"{start_q:%H:%M}", f"{end_q:%H:%M}"], signals=list(context.signals),
              decision=decision.reason)
    if not decision.act:
        print(decision.message)
        log.write("final", duration_ms=elapsed_ms(start), steps=0, answer=decision.message)
        return 0

    try:
        model, toolbox, facts = _connect(log, now=context.now, strict=True)
    except RuntimeError as err:
        return _fail(log, None, str(err), reason="config", steps=0, duration_ms=elapsed_ms(start))
    oversight = make_oversight(settings.condition, log, auto_approve=settings.auto_approve)
    codes = []
    for signal in context.signals:  # each signal is its own task and conversation
        # The signal is foreign text too: it goes through the same filter as tool results.
        checked, blocks = filter_value(signal)
        for block in blocks:
            log.write("guard_block", tool="context.json", reason=block.reason,
                      rules=list(block.rules), withheld=block.text)
        codes.append(answer_task(task_for(checked, context.now), model, toolbox, log,
                                 facts=facts, oversight=oversight, signal=signal))
    return max(codes)


def _connect(log: RunLog, now: datetime | None = None,
             strict: bool = False) -> tuple[ChatModel, Toolbox, str]:
    """Model, tools and system-prompt facts from the configuration. RuntimeError if settings are missing.

    `now` is the current time for the facts and the tools; without it, NOW or else now from
    context.json. `strict` makes create_event refuse instead of warn (triggered runs).
    """
    config = load_config()
    log.model = config.model
    if now is None and (override := now_override()):
        now = parse_now(override, "NOW")
    model = OpenAIChatModel(
        base_url=config.openai_base_url, api_key=config.openai_api_key, model=config.model
    )
    data = HttpDataSource(config.data_base_url)
    now = now or data_now(data)
    toolbox = Toolbox(ALL_TOOLS, data, calendar=LocalCalendar(), now=now, strict=strict)
    return model, toolbox, describe_data(data, now=now)


def answer_task(task: str, model: ChatModel, toolbox: Toolbox, log: RunLog,
                max_steps: int = MAX_STEPS, facts: str = "",
                messages: list[dict] | None = None, oversight: Oversight | None = None,
                prefix: str = "", signal: dict | None = None) -> int:
    """Runs one task. Answer to stdout and exit code 0, or error to stderr and exit code 1.

    `signal` is the context signal a triggered task was made from; it is logged with the task.
    """
    start = time.perf_counter()
    log.write("user_task", task=task, **({"signal": signal} if signal is not None else {}))
    try:
        answer = run_agent(task, model, toolbox, log, max_steps=max_steps, facts=facts,
                           messages=messages, oversight=oversight)
    except AgentError as err:
        return _fail(log, task, str(err), reason=err.reason, steps=err.steps,
                     duration_ms=elapsed_ms(start))
    except Exception as err:  # a bug must still end the run with a logged error, not a traceback
        return _fail(log, task, f"Unexpected error: {type(err).__name__}: {err}",
                     reason="exception", steps=None, duration_ms=elapsed_ms(start))

    print(f"{prefix}{answer}")
    return 0


def _fail(log: RunLog, task: str | None, message: str, *, reason: str, steps: int | None,
          duration_ms: int) -> int:
    log.write("error", ok=False, duration_ms=duration_ms, fatal=True, reason=reason,
              steps=steps, task=task, error=message)
    print(f"Error: {message}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
