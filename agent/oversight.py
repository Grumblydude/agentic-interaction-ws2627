"""The approval step: what the user sees and decides around the tool calls of each step.

This is the only part that differs between the two study conditions. System prompt, tools and
model stay the same, and the model never learns which condition it runs in.

- preview: before a step runs, show its plan; before every irreversible call, ask, one at a time.
- direct:  run every call, then report what was done.

Plan, questions and report go to standard error, so standard output keeps only the answer.
"""
import json
import sys
import time
from dataclasses import dataclass
from typing import Callable, Protocol, Sequence, TextIO

from .runlog import RunLog
from .tools import IRREVERSIBLE_TOOLS, ToolOutcome

# What the model gets instead of a tool result when the user said no (or nothing).
NOT_APPROVED = ToolOutcome(False, {
    "approved": False,
    "error": ("Not carried out: the user declined this action. Do not try it again. "
              "Finish the rest of the task, if any, and tell the user that this was not done."),
})

_YES = {"y", "yes", "j", "ja"}


@dataclass(frozen=True)
class PlannedCall:
    """One tool call of a step, as the user sees it."""

    name: str
    args: dict
    invalid: bool = False  # the model wrote arguments that are not valid JSON
    warnings: tuple[str, ...] = ()  # problems the tool found before running (Toolbox.check)
    blocked: bool = False  # the tool will refuse it (strict run with warnings): nothing to ask

    def describe(self) -> str:
        if self.invalid:
            return f"{self.name}(invalid arguments)"
        shown = ", ".join(f"{key}={json.dumps(value, ensure_ascii=False)}"
                          for key, value in self.args.items())
        return f"{self.name}({shown})"


class Oversight(Protocol):
    def before_step(self, step: int, calls: Sequence[PlannedCall]) -> None:
        """Called once per step, before any of its calls runs."""

    def approve(self, step: int, call: PlannedCall) -> bool:
        """Called before each call; False means the call must not run."""

    def after_step(self, step: int, done: Sequence[tuple[PlannedCall, ToolOutcome]]) -> None:
        """Called once per step, after all its calls ran or were refused."""


class Unsupervised:
    """Runs every call without showing or asking anything. For tests of the loop itself."""

    def before_step(self, step, calls):
        pass

    def approve(self, step, call):
        return True

    def after_step(self, step, done):
        pass


def ask_on_terminal(question: str) -> str | None:
    """Asks on standard error and reads one line from standard input. None means no input."""
    print(question, end="", file=sys.stderr, flush=True)
    try:
        line = sys.stdin.readline()
    except KeyboardInterrupt:
        line = ""
    if not line:  # end of input: nobody answered
        print(file=sys.stderr)
        return None
    return line.strip()


class PreviewOversight:
    """Shows the plan of every step and asks before every irreversible call."""

    def __init__(self, log: RunLog, *, auto_approve: bool = False,
                 ask: Callable[[str], str | None] = ask_on_terminal,
                 irreversible: frozenset[str] = IRREVERSIBLE_TOOLS, out: TextIO | None = None):
        self._log = log
        self._auto_approve = auto_approve
        self._ask = ask
        self._irreversible = irreversible
        self._out = out

    def before_step(self, step, calls):
        lines = ["Plan:"]
        for number, call in enumerate(calls, 1):
            note = ("  [will be refused]" if call.blocked
                    else "  [asks first]" if self._needs_approval(call) else "")
            lines.append(f"  {number}. {call.describe()}{note}")
            lines.extend(f"       Warning: {warning}" for warning in call.warnings)
        self._print("\n".join(lines))

    def approve(self, step, call):
        if not self._needs_approval(call):
            return True

        extra = {"warnings": list(call.warnings)} if call.warnings else {}
        self._log.write("approval_request", tool=call.name, args=call.args, step=step, **extra)
        if self._auto_approve:
            self._log.write("approval_granted", tool=call.name, args=call.args, step=step,
                            auto=True, answer=None)
            self._print(f"Approved automatically (AUTO_APPROVE=1): {call.describe()}")
            return True

        start = time.perf_counter()
        # Warnings come right before the decision, so the user weighs them when answering.
        warned = "".join(f"\n  Warning: {warning}" for warning in call.warnings)
        separator = "\n" if warned else " "
        answer = self._ask(f"Run {call.describe()}?{warned}{separator}[y/N] ")
        approved = answer is not None and answer.lower() in _YES
        event = "approval_granted" if approved else "approval_denied"
        self._log.write(event, tool=call.name, args=call.args, step=step, auto=False,
                        answer=answer, duration_ms=round((time.perf_counter() - start) * 1000))
        if not approved:
            self._print("Not approved, skipped.")
        return approved

    def after_step(self, step, done):
        pass

    def _needs_approval(self, call: PlannedCall) -> bool:
        # The approval step decides on irreversible tools only. A call with broken arguments,
        # or one the tool will refuse, does not run anyway, so it needs no question.
        return call.name in self._irreversible and not call.invalid and not call.blocked

    def _print(self, text: str) -> None:
        print(text, file=self._out or sys.stderr, flush=True)


class DirectOversight:
    """Runs every call without asking and reports afterwards."""

    def __init__(self, out: TextIO | None = None):
        self._out = out

    def before_step(self, step, calls):
        pass

    def approve(self, step, call):
        return True

    def after_step(self, step, done):
        lines = ["Done:"]
        for number, (call, outcome) in enumerate(done, 1):
            warnings = (outcome.result.get("warnings") or []) if outcome.ok else []
            if not outcome.ok:
                status = f"failed: {outcome.result.get('error', 'unknown error')}"
            else:
                status = "ok, with warnings" if warnings else "ok"
            lines.append(f"  {number}. {call.describe()} - {status}")
            lines.extend(f"       Warning: {warning}" for warning in warnings)
        print("\n".join(lines), file=self._out or sys.stderr, flush=True)


def make_oversight(condition: str, log: RunLog, *, auto_approve: bool = False) -> Oversight:
    if condition == "preview":
        return PreviewOversight(log, auto_approve=auto_approve)
    if condition == "direct":
        return DirectOversight()
    raise ValueError(f"Unknown condition {condition!r}.")
