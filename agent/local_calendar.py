"""The user's own appointments, created by the agent. Stored apart from the read-only mock data."""
import json
from pathlib import Path
from typing import Protocol

from .config import REPO_ROOT

# One JSON line per appointment. var/ is in .gitignore; the mock data are never written to.
CALENDAR_FILE = REPO_ROOT / "var" / "calendar.jsonl"


class AppointmentStore(Protocol):
    def add(self, appointment: dict) -> None:
        """Saves one appointment for good."""
        ...

    def read_all(self) -> list[dict]:
        """All saved appointments, oldest first."""
        ...


class LocalCalendar:
    """Appends appointments to a JSONL file, creating the folder on the first write."""

    def __init__(self, path: Path = CALENDAR_FILE):
        self.path = path

    def add(self, appointment: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(appointment, ensure_ascii=False) + "\n")

    def read_all(self) -> list[dict]:
        """All saved appointments, oldest first. Empty if nothing was saved yet."""
        if not self.path.exists():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]
