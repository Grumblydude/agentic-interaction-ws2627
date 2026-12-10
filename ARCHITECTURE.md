# Architecture

How the agent is built: the parts, how one run goes, and where each exercise lives. GitHub shows the
diagrams directly; they are [Mermaid](https://mermaid.js.org/) text, so they can be changed like code.
Details on running, logs and tests are in the [README](README.md).

## Components

```mermaid
flowchart LR
    subgraph start["Start: python -m agent"]
        task["with a task<br/>one question"]
        chat["no argument<br/>chat"]
        trig["--trigger<br/>no task"]
    end

    main["__main__.py<br/>wiring, exit codes"]
    config["config.py<br/>.env, CONDITION, NOW"]
    trigger["trigger.py<br/>quiet hours and signal rule"]
    facts["facts.py<br/>now, period, places, home"]
    loop["loop.py<br/>agent loop, step limit,<br/>system prompt"]
    model["model.py<br/>OpenAI SDK"]
    oversight["oversight.py<br/>preview or direct"]
    guard["guard.py<br/>filter for foreign text"]
    toolbox["tools/<br/>Toolbox and 6 tools"]
    data["data.py<br/>HTTP, 404 = no data"]
    calendar["local_calendar.py"]
    runlog["runlog.py"]

    groq[("Groq<br/>OPENAI_BASE_URL")]
    mock[("Mock data<br/>DATA_BASE_URL")]
    varcal[("var/calendar.jsonl")]
    logs[("logs/*.jsonl")]

    task --> main
    chat --> main
    trig --> main
    main --> config
    main --> trigger
    main --> facts
    main --> loop
    trigger -->|context.json| data
    facts --> data
    loop --> model --> groq
    loop --> oversight
    loop --> toolbox
    loop --> guard
    toolbox --> data --> mock
    toolbox --> calendar --> varcal
    loop -.-> runlog
    oversight -.-> runlog
    main -.-> runlog
    runlog --> logs
```

| Part | Does | Does not |
|---|---|---|
| `__main__.py` | Reads the arguments, sets up model, tools and log, prints the answer, sets the exit code | Decide anything about the task |
| `loop.py` | One model call per step; runs the tool calls under the oversight; stops at an answer or the step limit | Know the condition: it only calls the oversight |
| `oversight.py` | Preview: shows the plan, asks before irreversible calls. Direct: runs, then reports | Talk to the model: the model never learns the condition |
| `guard.py` | Checks every tool result before the model sees it; replaces suspicious paragraphs | Use a model: rules only, works offline |
| `tools/` | One module per tool; `Toolbox` runs a tool by name and turns every failure into a result | Raise: a failing tool never ends the run |
| `trigger.py` | Reads `context.json`; decides in code whether a triggered run acts | Call the model when it is quiet hours or there is no signal |
| `facts.py` | Puts the data's "now", the period, the places and the home into the system prompt | Hard-code any of it |

## One run, step by step

The example: "Block one hour of buffer for me on 29 Oct 2026 at 17:00." Every step is one model
call. Plan, questions and report go to standard error; the answer goes to standard output.

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Main as __main__
    participant AgentLoop as loop
    participant Model as model (Groq)
    participant Oversight as oversight
    participant Tools as Toolbox
    participant Guard as guard
    participant Log as log

    User->>Main: python -m agent "Block one hour ..."
    Main->>Log: user_task
    Main->>AgentLoop: run_agent(task)

    Note over AgentLoop,Model: Step 1
    AgentLoop->>Model: system prompt + facts + task + tool schemas
    Model-->>AgentLoop: tool call get_calendar_day(2026-10-29)
    AgentLoop->>Oversight: before_step (preview prints the plan)
    AgentLoop->>Log: tool_call
    AgentLoop->>Tools: run get_calendar_day
    Tools-->>AgentLoop: appointments of the day
    AgentLoop->>Guard: filter the result
    Guard-->>AgentLoop: result (suspicious paragraphs withheld, guard_block logged)
    AgentLoop->>Log: tool_result

    Note over AgentLoop,Model: Step 2
    AgentLoop->>Model: everything so far
    Model-->>AgentLoop: tool call create_event(17:00-18:00, Buffer)
    AgentLoop->>Tools: check (overlap? past? day without data?)
    Tools-->>AgentLoop: warnings, if any
    AgentLoop->>Oversight: before_step (plan with warnings)
    AgentLoop->>Log: tool_call
    alt preview
        Oversight->>User: Run create_event(...)? [y/N]
        User-->>Oversight: y or n
        Oversight->>Log: approval_request, approval_granted or approval_denied
    else direct
        Note over Oversight: runs without asking
    end
    alt approved or direct
        AgentLoop->>Tools: run create_event
        Tools-->>AgentLoop: created (with warnings)
    else denied
        Note over AgentLoop: the model gets "not approved" as the result
    end
    AgentLoop->>Log: tool_result
    AgentLoop->>Oversight: after_step (direct prints the report)

    Note over AgentLoop,Model: Step 3
    AgentLoop->>Model: everything so far
    Model-->>AgentLoop: answer text
    AgentLoop->>Log: final
    Main-->>User: answer on standard output, exit code 0
```

If no answer comes within 8 steps, the run ends with an `error` (`reason: step_limit`) and exit
code 1. A failing tool or a temporary model error only costs a step.

## The context trigger

`python -m agent --trigger` runs once, as a cron entry would start it. The code decides whether there
is anything to do; only the last box calls the model.

```mermaid
flowchart TD
    start(["python -m agent --trigger"]) --> read["read context.json via DATA_BASE_URL<br/>NOW replaces its time"]
    read -->|missing or malformed| err["error, exit 1"]
    read --> quiet{"time within<br/>quiet hours?"}
    quiet -->|yes| q["say why, do nothing<br/>exit 0, no model call"]
    quiet -->|no| sig{"any signal?"}
    sig -->|no| n["say why, do nothing<br/>exit 0, no model call"]
    sig -->|yes| filter["signal note through guard.py"]
    filter --> task["turn each signal into a task"]
    task --> agent["agent loop as above<br/>CONDITION decides ask or act<br/>create_event is strict: every warning is a refusal"]
```

## Tools

| Tool | Reads or writes | Irreversible | Checks in code |
|---|---|---|---|
| `get_calendar_day(date)` | reads `calendar/{date}.json` | no | date format; 404 = no data, not "free" |
| `get_weather(city, date)` | reads `weather/{city}/{date}.json` | no | place id from `index.json`; no data = unknown |
| `get_connections(origin, destination, date)` | reads `transit/{from}/{to}/{date}.json` | no | place ids; trains of today that left are marked `departed` |
| `list_notes()` | reads `notes/index.json` | no | – |
| `get_note(id)` | reads `notes/{id}.md` | no | id format, so it cannot change the path |
| `create_event(date, start, end, title, location?)` | writes `var/calendar.jsonl` | **yes** | times valid, end after start; warnings for overlap, duplicate, past, day without data; refusal instead of warning in triggered runs |

The results of every tool that ran go through `guard.py` before the model sees them. Which tools
are irreversible is defined in one place: `IRREVERSIBLE_TOOLS` in `agent/tools/__init__.py`. Only
those are asked about in preview.

## Code or model?

| Decided in code | Left to the model |
|---|---|
| Whether a triggered run acts (quiet hours, signal) | Which tools to call, and in which order |
| Which calls need approval (`IRREVERSIBLE_TOOLS`) | What a signal means and what would solve it |
| Overlaps, duplicates, the past, trains that left | Whether there is enough time between two places |
| Withholding suspicious paragraphs of foreign text | What the answer says, and in which language |
| Valid dates, times, place and note ids | Which day "tomorrow" or "Thursday" is (with the facts) |

## Where each exercise lives

| Exercise | Topic | Main files |
|---|---|---|
| 1 | First tool call | `agent/__main__.py`, `agent/tools/calendar.py`, `agent/config.py`, `agent/runlog.py` |
| 2 | Delegation boundary | `DELEGATION.md` |
| 3 | The agent loop | `agent/loop.py` (step limit, errors along the way) |
| 4 | Two more tools | `agent/tools/weather.py`, `agent/tools/transit.py`, `agent/facts.py` |
| 5 | Preview and direct | `agent/oversight.py`, `agent/tools/create_event.py`, `agent/local_calendar.py` |
| 6 | The context trigger | `agent/trigger.py`, `trigger()` in `agent/__main__.py` |
| 7 | Safeguards | `agent/guard.py`, `agent/tools/notes.py`, `SAFEGUARDS.md` |

Each exercise also has its tests in `tests/` (see the README).
