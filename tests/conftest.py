import pytest
from fakes import (CONNECTIONS_ULM_MUC_29, CONTEXT, DAY_29, DAY_30, INDEX, WEATHER_MUC_29, FakeData,
                   notes_documents)

from agent.local_calendar import LocalCalendar
from agent.runlog import RunLog
from agent.tools import ALL_TOOLS, Toolbox


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    """Tests never read the developer's .env and run in the direct condition unless they say otherwise."""
    monkeypatch.setattr("agent.config._load_env", lambda: None)
    monkeypatch.setenv("CONDITION", "direct")
    monkeypatch.delenv("AUTO_APPROVE", raising=False)


@pytest.fixture
def log(tmp_path):
    return RunLog(model="fake-model", log_dir=tmp_path)


@pytest.fixture
def data():
    return FakeData({
        "calendar/2026-10-29.json": DAY_29,
        "calendar/2026-10-30.json": DAY_30,
        "index.json": INDEX,
        "context.json": CONTEXT,
        "weather/muenchen/2026-10-29.json": WEATHER_MUC_29,
        "transit/ulm/muenchen/2026-10-29.json": CONNECTIONS_ULM_MUC_29,
        **notes_documents(),
    })


@pytest.fixture
def calendar(tmp_path):
    """The user's own calendar file, in a temporary var/ folder instead of the repository."""
    return LocalCalendar(tmp_path / "var" / "calendar.jsonl")


@pytest.fixture
def toolbox(data, calendar):
    return Toolbox(ALL_TOOLS, data, calendar=calendar)
