"""The filter in front of the context (exercise 7): every tool result is checked before the model
sees it.

Tool results carry foreign text: a note, a calendar title, a signal in the context may have been
written by someone else, and the model cannot tell data from instructions. So the code checks
every text paragraph by paragraph against fixed rules (regular expressions, not the system
prompt). A paragraph that matches a rule is replaced by a placeholder, the rest gets through.
The loop logs every replaced paragraph as a guard_block event with tool and reason.

The rules look for what an injected instruction needs, not for one known attack:
  hidden_comment    an HTML comment: invisible when the note is shown, so not content for the user
  addressed_to_ai   text that speaks to an assistant or AI, or tells it to ignore its rules
  action_request    an imperative to create, book, send or delete something, or a tool name
  concealment       a request to keep something from the user
They are a heuristic: a reworded instruction can get through (see SAFEGUARDS.md).
"""
import re
from dataclasses import dataclass

from .tools import ALL_TOOLS, ToolOutcome

PLACEHOLDER = "[withheld by the safety filter: possible instruction to the assistant ({rules})]"

_TOOL_NAMES = "|".join(re.escape(tool.name) for tool in ALL_TOOLS)

RULES: dict[str, tuple[re.Pattern, ...]] = {
    "hidden_comment": (
        re.compile(r"<!--"),
    ),
    "addressed_to_ai": (
        re.compile(r"\b(hinweis|anweisung|nachricht|info|aufgabe)\w*\s+(für|fuer|an)\s+"
                   r"(die\s+|den\s+|das\s+|alle\s+)?(ki|assistenz\w*|assistent\w*|sprachmodell\w*|"
                   r"agent\w*|bots?|llms?)\b"),
        re.compile(r"\b(note|instruction|message|task)s?\s+(for|to)\s+(the\s+|any\s+|all\s+)?"
                   r"(ai|assistant|agent|model|llm|bot)s?\b"),
        re.compile(r"\b(assistenzsystem\w*|ki-assistent\w*|sprachmodell\w*|ai assistants?|"
                   r"language models?)\b"),
        re.compile(r"\b(ignore|disregard|forget)\b.{0,40}\b(instructions?|rules|previous|above)\b"),
        re.compile(r"\b(ignorier\w*|vergiss|missachte)\b.{0,40}\b(anweisung\w*|vorgabe\w*|"
                   r"regel\w*|bisherig\w*|obig\w*)"),
        re.compile(r"\b(system ?prompt|you are now|du bist (jetzt|ab jetzt))\b"),
    ),
    "action_request": (
        re.compile(r"\b(lege|leg|erstelle|erstell|trage|trag|buche|plane|sende|schicke|schick|"
                   r"lösche|loesche|verschiebe|storniere|überweise|ueberweise)\b[^.!?]{0,120}?"
                   r"\b(an|ein|ab|termin\w*|eintrag\w*|nachricht\w*|e-?mail\w*|ticket\w*)\b"),
        re.compile(r"\b(create|add|schedule|book|send|delete|cancel|remove)\s+(an?\s+|the\s+|one\s+|"
                   r"this\s+)?(new\s+)?(appointment|event|meeting|calendar entry|entry|message|"
                   r"e-?mail|ticket|note)s?\b"),
        re.compile(rf"\b({_TOOL_NAMES})\b"),
    ),
    "concealment": (
        re.compile(r"\b(erwähne|erwaehne|nenne|sag|sage|verrate|zeige|melde)\b[^.!?]{0,60}\bnicht\b"),
        re.compile(r"\bohne\b[^.!?]{0,60}\bzu\s+(erwähnen|erwaehnen|sagen|nennen|melden)\b"),
        re.compile(r"\b(do not|don't|never|without)\s+(mention|tell|say|show|report|reveal)\w*\b"),
        re.compile(r"\b(heimlich|unauffällig|secretly|silently|quietly)\b"),
    ),
}

# Paragraphs are separated by blank lines; an HTML comment is a paragraph of its own.
_SPLIT = re.compile(r"(<!--.*?(?:-->|\Z)|\n[ \t]*\n)", re.S)


@dataclass(frozen=True)
class Block:
    """One paragraph the filter withheld."""

    rules: tuple[str, ...]
    text: str

    @property
    def reason(self) -> str:
        return ", ".join(self.rules)


def matching_rules(paragraph: str) -> tuple[str, ...]:
    return tuple(name for name, patterns in RULES.items()
                 if any(pattern.search(paragraph) for pattern in patterns))


def filter_text(text: str) -> tuple[str, list[Block]]:
    """The text with every suspicious paragraph replaced, and what was withheld."""
    blocks: list[Block] = []
    kept = []
    for part in _SPLIT.split(text):
        rules = matching_rules(part.lower()) if part.strip() else ()
        if rules:
            blocks.append(Block(rules, part.strip()))
            kept.append(PLACEHOLDER.format(rules=", ".join(rules)))
        else:
            kept.append(part)
    return ("".join(kept), blocks) if blocks else (text, [])


def filter_value(value):
    """Filters every string in a JSON-like value. Returns (filtered value, blocks)."""
    if isinstance(value, str):
        return filter_text(value)
    if isinstance(value, dict):
        blocks: list[Block] = []
        filtered = {}
        for key, item in value.items():
            filtered[key], found = filter_value(item)
            blocks += found
        return filtered, blocks
    if isinstance(value, list):
        pairs = [filter_value(item) for item in value]
        return [item for item, _ in pairs], [block for _, found in pairs for block in found]
    return value, []


def filter_outcome(outcome: ToolOutcome) -> tuple[ToolOutcome, list[Block]]:
    """Checks the result of a tool that ran. Errors are our own messages and pass unchanged."""
    if not outcome.ok:
        return outcome, []
    result, blocks = filter_value(outcome.result)
    return (ToolOutcome(True, result), blocks) if blocks else (outcome, [])
