"""Settings from the environment, with .env as fallback."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent

REQUIRED = ("OPENAI_BASE_URL", "MODEL", "OPENAI_API_KEY", "DATA_BASE_URL")

# The two study conditions. Only the approval step differs between them (agent/oversight.py).
CONDITIONS = ("preview", "direct")


@dataclass(frozen=True)
class Config:
    openai_base_url: str
    model: str
    openai_api_key: str
    data_base_url: str


@dataclass(frozen=True)
class RunSettings:
    condition: str      # "preview" or "direct"
    auto_approve: bool  # AUTO_APPROVE=1: preview approves without asking


def _load_env() -> None:
    # override=False: variables already set in the environment win over .env.
    load_dotenv(REPO_ROOT / ".env", override=False)


def load_run_settings() -> RunSettings:
    """CONDITION and AUTO_APPROVE. RuntimeError if CONDITION is missing or not a known condition."""
    _load_env()
    condition = os.environ.get("CONDITION")
    if condition not in CONDITIONS:
        found = "is not set" if condition is None else f"is {condition!r}"
        raise RuntimeError(
            f"CONDITION {found}. Set CONDITION=preview or CONDITION=direct to start the agent."
        )
    return RunSettings(condition=condition, auto_approve=os.environ.get("AUTO_APPROVE") == "1")


def now_override() -> str | None:
    """NOW, e.g. 2026-10-29T23:10: replaces now from context.json (exercise 6). None if unset."""
    _load_env()
    return os.environ.get("NOW") or None


def load_config() -> Config:
    _load_env()
    missing = [name for name in REQUIRED if not os.environ.get(name)]
    if missing:
        raise RuntimeError(f"Missing settings: {', '.join(missing)} (see .env.example)")
    return Config(
        openai_base_url=os.environ["OPENAI_BASE_URL"],
        model=os.environ["MODEL"],
        openai_api_key=os.environ["OPENAI_API_KEY"],
        data_base_url=os.environ["DATA_BASE_URL"].rstrip("/"),
    )
