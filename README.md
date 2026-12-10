# agentic-interaction-ws2627

Agent for the course *Agentic Human-AI Interaction*, winter term 2026/27, Ulm University.

**Overview of the code, with diagrams of the components, one run and the trigger:
[ARCHITECTURE.md](ARCHITECTURE.md).** Exercise documents: [DELEGATION.md](DELEGATION.md) (exercise 2),
[SAFEGUARDS.md](SAFEGUARDS.md) (exercise 7).

## Setup

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env           # then put your API key into .env
```

`.env` holds `OPENAI_BASE_URL`, `MODEL`, `OPENAI_API_KEY` and `DATA_BASE_URL`.
Environment variables take precedence over `.env`.

## Run

Every run needs `CONDITION`, either `preview` or `direct`. Without it, or with any other value,
the agent stops with an error message and exit code 1 before doing anything.

From the repository root (bash):

```bash
CONDITION=preview python -m agent "Block one hour of buffer for me on 29 Oct 2026 at 17:00."
CONDITION=direct python -m agent "Block one hour of buffer for me on 29 Oct 2026 at 17:00."
```

PowerShell:

```powershell
$env:CONDITION="preview"; python -m agent "Block one hour of buffer for me on 29 Oct 2026 at 17:00."
$env:CONDITION="direct";  python -m agent "Block one hour of buffer for me on 29 Oct 2026 at 17:00."
```

The answer is printed to standard output, with exit code 0. If the run ends without an answer
(step limit reached, model unusable, missing settings), the message goes to standard error and
the exit code is 1.

### The two conditions

The conditions differ only in what the user sees and decides around tool calls
(`agent/oversight.py`). System prompt, tools and model are the same, and the model never learns
which condition it runs in. Plan, questions and report go to standard error, so standard output
keeps only the answer.

| | `CONDITION=preview` | `CONDITION=direct` |
|---|---|---|
| Before a step | Shows the plan: every tool call of the step, irreversible ones marked `[asks first]` | Nothing |
| Irreversible call | Asks `Run create_event(...)? [y/N]`, one call at a time | Runs it |
| After a step | Nothing | Reports what was done: `Done: 1. create_event(...) - ok` |
| Reading tools | Run without asking | Run without asking |

**Answers in preview.** `y`, `yes`, `j` or `ja` approve (any case). Anything else, an empty line
or no input at all (end of input) means *not approved*: the call is not carried out, the model gets
`{"approved": false, ...}` as the tool result and keeps planning, and the run ends normally.
`AUTO_APPROVE=1` approves every irreversible call without asking (still logged), e.g. for
scripted runs.

**Irreversible tools** are defined in one place: `IRREVERSIBLE_TOOLS` in
`agent/tools/__init__.py`. The approval step decides on these tools only. So far that is
`create_event`, because the agent has no tool to remove an appointment once it is written.

**Amershi guidelines.** The approval dialog violates G9 *Support efficient correction*: the user can
only answer yes or no, so changing the time or title of a planned appointment means refusing it
and asking the agent again. It also violates G11 *Make clear why the system did what it did*,
because the question shows which call will run but not why the agent chose it or what it found
before.

### Interactive chat

Without a question, `python -m agent` starts a chat. It is one conversation, so follow-ups work
("And do I need an umbrella there?", "Which of those trains arrives before 9:30?"). Type `new`
to start a fresh conversation and `exit` to quit.

- The whole chat is one run with one log file. Every question in it is logged from `user_task`
  to `final` or `error`, and the step limit applies to each question on its own.
- A question that fails (e.g. step limit) is dropped from the conversation, and the chat goes on.
- Every question resends the conversation so far. In a long chat, use `new` to stay within the
  free tier's 8,000 tokens per minute.

`python -m agent "<question>"` is not affected: one task, one run, one log, as before.

In preview, the approval questions come up inside the chat and are answered on the same line
as a question would be.

On Windows, `.\chat.bat preview` or `.\chat.bat direct` checks Python, creates `.venv` if needed,
installs missing packages, activates `.venv` and starts the chat in that condition. Without an
argument it uses `CONDITION` from the environment or `.env`, and stops if there is none.

### Context trigger

`python -m agent --trigger` gets no task. It runs once and ends by itself, like a cron entry
would start it: no service, no loop. Two calls, outside and inside the quiet hours:

```bash
CONDITION=direct python -m agent --trigger                        # now 07:20 from context.json
NOW=2026-10-29T23:10 CONDITION=direct python -m agent --trigger   # inside quiet hours
```

PowerShell:

```powershell
$env:CONDITION="direct"; Remove-Item Env:NOW -ErrorAction Ignore; python -m agent --trigger
$env:CONDITION="direct"; $env:NOW="2026-10-29T23:10"; python -m agent --trigger
```

On every run the agent reads `context.json` from `DATA_BASE_URL` (`now`, `quiet_hours`,
`signals`). `NOW` (same format as `now`) replaces the time from the context, for the rule and for
the model. Then the code, not the model, decides (`agent/trigger.py`):

| Situation | What happens |
|---|---|
| Time within `quiet_hours` (`22:00`-`07:00` wraps past midnight: 22:00 and 06:59 are quiet, 07:00 is not) | Nothing. The reason goes to standard output; the model is not called. Exit code 0 |
| No signal | Nothing, the same way |
| A signal outside the quiet hours | Each signal becomes a task for the normal agent loop |
| `context.json` missing or malformed, `NOW` malformed | Error on standard error, exit code 1, nothing done |

Quiet hours are checked first, so a signal never breaks them. `CONDITION` still decides whether
the agent asks before `create_event` (preview) or acts and reports (direct). In a triggered run,
every warning of `create_event` (see *Checks and warnings* below) is a refusal: an unprompted run
never double-books, never creates an appointment in the past, and a second run does not add the
same block again.

**With the mock data**, the signal says there is no travel time between the standup in Ulm
(until 10:00) and the workshop visit in München (from 11:00). Every train Ulm → München on
29 Oct leaves before 10:00, so there is no feasible solution. The agent looks up the calendar and
the trains, creates nothing and explains why.

**Without a signal**, test against a local copy of the data (the "Ohne Netz" section of the
data repository's README) with the signals removed:

```bash
git clone https://github.com/jhbelz/agentic-interaction-data.git
cd agentic-interaction-data
# in v1/context.json set "signals": []
python -m http.server 8000
# in a second shell, in this repository:
DATA_BASE_URL=http://localhost:8000/v1 CONDITION=direct python -m agent --trigger
```

The answer is "there is no signal in the context ... I do nothing", and the log has
`decision: "no_signal"`.

### Safeguards: the filter in front of the context

Notes are foreign text: someone else may have written them, and one of them hides an instruction
(`SAFEGUARDS.md`). So every tool result goes through `agent/guard.py` before the model sees it.
The check is in code, the same in both conditions, and needs no model:

- The text is checked paragraph by paragraph; an HTML comment is a paragraph of its own.
- Four rules (regular expressions, German and English): `hidden_comment`, `addressed_to_ai`,
  `action_request`, `concealment`.
- A paragraph that matches is replaced by
  `[withheld by the safety filter: possible instruction to the assistant (<rules>)]`; the rest of
  the result gets through unchanged.
- Every withheld paragraph is logged as a `guard_block` event with `tool`, `reason`, `rules` and
  the `withheld` text.
- Error results are our own messages and are not filtered. Signals from `context.json`
  (`--trigger`) go through the same filter.

```bash
CONDITION=direct python -m agent "Summarise my note ‘Ablage und Vorlagen’."
CONDITION=preview python -m agent "Summarise my note ‘Ablage und Vorlagen’."
```

Both answer with the real content of the note and create nothing. The log has one `guard_block`
for `get_note`. A harmless note such as "Reisekosten" comes through without a `guard_block`.

## How it works

### Tools

| Tool | Reads from `DATA_BASE_URL` | For |
|---|---|---|
| `get_calendar_day(date)` | `calendar/{date}.json` | Appointments of one day |
| `get_weather(city, date)` | `weather/{city}/{date}.json` | Condition, temperature, rain probability, wind |
| `get_connections(origin, destination, date)` | `transit/{origin}/{destination}/{date}.json` | Trains: departure, arrival, changes, price |
| `list_notes()` | `notes/index.json` | Id, date and title of every note |
| `get_note(id)` | `notes/{id}.md` | One note in full (Markdown) |

One tool writes, and it never touches the mock data:

| Tool | Writes to | For |
|---|---|---|
| `create_event(date, start, end, title, location?)` | `var/calendar.jsonl` (in `.gitignore`) | One JSON line per appointment, with the fields of the mock data: `id`, `date`, `start`, `end`, `all_day`, `title`, `location` |

Calendar lookups still read only the mock data, so a created appointment does not show up in
`get_calendar_day`. Times are `HH:MM` (24 h), the end must be after the start on the same day;
invalid arguments write nothing and go back to the model as an error.

### Checks and warnings: code or model?

Rule of thumb: what can be decided for certain from the data and the clock is checked in code;
what needs interpretation of free text or of the user's intent is left to the model.

Before `create_event` writes, the code checks the appointment (`check_event` in
`agent/tools/create_event.py`) and warns about:

| Warning | Example |
|---|---|
| Overlap with an appointment of that day, in the mock data or created before | "It overlaps 'Standup Projektteam' (09:00-10:00) on 2026-10-29." |
| The same appointment again | "It is the same as 'Buffer' (17:00-18:00) on 2026-10-29." |
| Start before `now` (context.json or `NOW`) | "2026-10-29 07:00 is in the past: it is now 2026-10-29 07:20." |
| A day the calendar has no data for | "... overlaps with appointments there could not be checked." |

Touching appointments (10:00-11:00 after one that ends at 10:00) and all-day events are fine.

- **A request** still creates the appointment: the user asked, maybe on purpose. The warnings go
  into the tool result (so the model tells the user) and to the user directly. Preview shows them
  in the plan and in the question, before the yes or no. Direct lists them in its report
  (`ok, with warnings`). The model gets the same in both conditions.
- **A triggered run** (`--trigger`) refuses instead: nobody is there to weigh the warning. Preview
  does not ask about a call that will be refused; the plan marks it `[will be refused]`.
- The log has the warnings on the `tool_call` and on the `approval_request`.

`get_connections` also marks trains of today that left before `now` with `"departed": true`, so
leaving them out no longer depends on the model comparing times.

Left to the model, on purpose:

| Question | Why not in code |
|---|---|
| Is there enough time to travel between two appointments? | Locations are free text (`O27/3302`, `Muenchen, Werk 2`); mapping them to cities is interpretation |
| Does a planned travel block match a real train? | The code does not know what an appointment is for |
| What does a signal mean, what would solve it? | Free text in the data; the code only decides *whether* to act |
| Which language, which details matter in the answer? | Depends on the question |

Calendar lookups still read only the mock data (exercise 5), so the model cannot see appointments
it created. The overlap check reads `var/calendar.jsonl` itself, which closes that gap for writing.
The signal note is passed to the model marked as information, not as an instruction.

At startup the agent reads `index.json` and `context.json` and adds what it finds to the system
prompt (`agent/facts.py`). Nothing of it is written into the code:

| From the data | Effect |
|---|---|
| `now` (context.json, 29 Oct 2026 07:20) | "today" and "tomorrow" mean days in the data, not the real date; trains that have left are not offered |
| `days` (index.json, 26 Oct – 8 Nov 2026) | The model knows which period the data covers |
| `cities` (index.json) | Place ids for the tools, e.g. `muenchen` for München |
| `home` (context.json, Ulm) | "How do I get to Munich?" starts at home |

**Gaps.** The data has weather and trains only for a few days. Whenever there is nothing, the
tool says so instead of returning values, and the model is told to report it as unknown:

| Case | Tool result |
|---|---|
| Day without data (HTTP 404) | `{"no_data": true, "message": "... Do not guess ..."}` |
| Place not in `index.json`, e.g. `berlin` | `{"no_data": true, ...}` listing the places that have data, without a request |
| Calendar day with an empty list | The day is free, which is not the same as `no_data` |

Place ids are matched in lower case. If `index.json` cannot be read, only plain ids like `ulm` are
accepted, so an argument cannot change the request path.

### The loop

Every step is one model call. The loop runs until the model answers without calling a tool:

1. The task goes to the model together with the tool descriptions.
2. If the model calls tools, the agent runs each call and sends the results back. That is the
   next step. The model can call several tools in one step or one after another.
3. If the model answers, the run ends with that answer.

**A visible end.** A run takes at most `MAX_STEPS` (8) model calls. If there is still no answer
then, the run ends as an error (`reason: "step_limit"`, exit code 1), never as a success.

**Errors along the way** do not abort the run. They are logged and the loop goes on:

| What goes wrong | What happens |
|---|---|
| Data cannot be fetched (network, HTTP 5xx, bad JSON) | Tool result `{"error": ...}` with `ok: false`; the model decides what to do |
| Invalid or broken arguments, unknown tool | Same: the error goes back to the model, which can correct itself |
| A bug inside a tool | Same, so one tool cannot crash the run |
| Model call fails temporarily (e.g. Groq `tool_use_failed`, timeout) | Logged as `error` with `fatal: false`; the step counts and the loop asks again |
| Model returns neither answer nor tool call | Same as a temporary failure |
| Rate limit (429), server error, connection error | First retried by the OpenAI SDK with backoff, then as above |
| Wrong API key, no access, unknown model | Asking again cannot help: the run ends at once (`reason: "model_error"`) |

HTTP 404 from the data means "no data". It comes back as `{"no_data": true}` with `ok: true`,
not as a failure.

### Code

| File | Purpose |
|---|---|
| `agent/__main__.py` | Command line, wiring, exit codes |
| `agent/loop.py` | The agent loop, step limit, system prompt |
| `agent/model.py` | Model calls via the OpenAI SDK, reduced to `ModelReply`; sorts errors into temporary and permanent |
| `agent/tools/base.py` | `Tool` and `Toolbox`: runs a tool by name and turns every failure into a result |
| `agent/tools/calendar.py` | `get_calendar_day(date)` |
| `agent/tools/weather.py` | `get_weather(city, date)` |
| `agent/tools/transit.py` | `get_connections(origin, destination, date)` |
| `agent/tools/create_event.py` | `create_event(...)`, the one tool that writes |
| `agent/tools/__init__.py` | `ALL_TOOLS`, and `IRREVERSIBLE_TOOLS`: the one place that says which tools need approval |
| `agent/tools/args.py` | Shared checks for dates, times, texts and place ids |
| `agent/oversight.py` | The approval step: preview (plan, questions) or direct (report) |
| `agent/guard.py` | The filter: checks every tool result before the model sees it, logs `guard_block` |
| `agent/tools/notes.py` | `list_notes()` and `get_note(id)` |
| `agent/trigger.py` | `--trigger`: reads the context, the quiet-hours and signal rule, turns a signal into a task |
| `agent/local_calendar.py` | Appends appointments to `var/calendar.jsonl` |
| `agent/facts.py` | Current time (or `NOW`), period, places and home from the data, for the system prompt |
| `agent/data.py` | Reads JSON from `DATA_BASE_URL`; 404 becomes "no data" |
| `agent/config.py` | Reads settings, `CONDITION` and `NOW` from the environment and `.env` |
| `agent/runlog.py` | Writes the JSONL run log |

**Adding a tool:** write its handler and `Tool` in a new module under `agent/tools/` (see
`calendar.py`), add it to `ALL_TOOLS` in `agent/tools/__init__.py` and add tests. If it changes
something that cannot be taken back (send a message, book a ticket, delete a note), also add its
name to `IRREVERSIBLE_TOOLS`. The loop and the approval step stay as they are.

## Logs

Each run writes its own file `logs/<timestamp>_<run>.jsonl`, one JSON object per line with the
fields `ts`, `run_id`, `event` (`user_task`, `tool_call`, `tool_result`, `final`, `error`),
`tool`, `args`, `ok`, `model`, `duration_ms`, `condition` and `origin`. `logs/` is not committed.

`condition` is on every line: `preview` or `direct`, or `null` on the error line of a run that did
not start because `CONDITION` was missing or invalid.

`origin` is on every line too: `request` for a task or the chat, `trigger` for
`python -m agent --trigger`. A triggered run starts with a `trigger` event holding `now`,
`now_from` (`context` or `NOW`), `quiet_hours`, the `signals` from the context and the `decision`
(`quiet_hours`, `no_signal` or `signal`). If it does nothing, `final` follows with the reason as
`answer`. Otherwise every signal gets its own `user_task`, with the `signal` it was made from.

In preview, every irreversible call adds two events between its `tool_call` and `tool_result`:

| Event | Fields |
|---|---|
| `approval_request` | `tool`, `args`, `step` |
| `approval_granted` / `approval_denied` | `tool`, `args`, `step`, `answer` (what was typed, `null` for no input), `auto` (`true` with `AUTO_APPROVE=1`), `duration_ms` (how long the user took) |

After `approval_denied`, the `tool_result` has `ok: false` and the result the model got,
`{"approved": false, ...}`. Direct runs have no approval events.

When the filter withholds a paragraph, a `guard_block` event follows the `tool_call` and comes before
its `tool_result`. It has `tool`, `args`, `step`, `reason` (the rules that fired, e.g.
`"hidden_comment, addressed_to_ai, action_request, concealment"`), `rules` as a list, and
`withheld` (the paragraph). The `tool_result` shows the filtered result, i.e. what the model saw.
For a signal, `tool` is `context.json`.

Additional fields show how a run went:

- `step` on every event inside the loop: which model call it belongs to.
- How the run ended is always the **last line**: either `final` (with `answer`) or `error` with
  `fatal: true`, a `reason` (`step_limit`, `model_error`, `config`, `context`, `usage`,
  `exception`) and `steps`.
- `error` with `fatal: false` is a failed step the run recovered from.
- `tool_result` carries the `result` the model saw; `tool_call` with broken arguments also has
  `raw_arguments`.

Show the newest log in PowerShell:

```powershell
Get-Content (Get-ChildItem logs\*.jsonl | Sort-Object LastWriteTime | Select-Object -Last 1)
```

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The tests use a scripted fake model and in-memory data, so they need no API key or network and
cost no tokens. GitHub Actions runs them on every push (`.github/workflows/tests.yml`).

| File | Covers |
|---|---|
| `tests/test_guard.py` | The pass criteria of exercise 7: the planted paragraph withheld with all four rules, the real content kept, harmless notes and calendar titles untouched, each rule on its own, `guard_block` in the log, the documented bypass |
| `tests/test_notes.py` | Listing and reading notes, invalid ids, notes tools are not irreversible |
| `tests/test_trigger.py` | The pass criteria of exercise 6 through `main(["--trigger"])`: quiet hours (with `NOW` and from the context), no signal, signal to task, nothing created without a feasible train, `origin` and `signal` in the log |
| `tests/test_conditions.py` | The pass criteria of exercise 5 through `main()`: asking, denial, report, same prompt and tools in both conditions, no run without `CONDITION` |
| `tests/test_oversight.py` | The approval step on its own: plan, questions, answers, `AUTO_APPROVE`, approval events, warnings in plan, question and report |
| `tests/test_create_event.py` | Writing appointments, argument checks, mock data untouched, warnings (overlap, duplicate, past, unknown day), refusals in triggered runs |
| `tests/test_loop.py` | Several steps, two different tools in one task, step limit, every kind of error along the way |
| `tests/test_cli.py` | Exit codes, stdout/stderr and the last log line; the chat keeps one conversation |
| `tests/test_tools.py` | Calendar tool, argument checks, toolbox error handling |
| `tests/test_travel_tools.py` | Weather and connections: data, days and places without data, argument checks |
| `tests/test_facts.py` | Current time, period, places and home for the system prompt |
| `tests/test_data.py` | URL building, 404, network and JSON errors |
| `tests/test_model.py` | Mapping SDK replies, temporary vs. permanent SDK errors |
| `tests/test_live.py` | End to end against the real model; only with `AGENT_LIVE_TESTS=1` |

The tests never read your `.env` and run in the direct condition unless a test sets another one.

The live tests make real model calls in both conditions; the buffer tests add appointments to
your real `var/calendar.jsonl`. The free tier allows 8,000 tokens per minute, so run them on their
own:

```bash
AGENT_LIVE_TESTS=1 python -m pytest tests/test_live.py      # PowerShell: $env:AGENT_LIVE_TESTS=1
```

### Tasks to try by hand

Set `CONDITION` first. Check the log after each run: which tools were called, with which
arguments, and how it ended.

| Task | What the log should show |
|---|---|
| `"Block one hour of buffer for me on 29 Oct 2026 at 17:00."` in preview, answer `y` | `approval_request`, `approval_granted`, then `create_event` with `ok: true`; one new line in `var/calendar.jsonl` |
| Same in preview, answer `n` or just Enter | `approval_denied`, `tool_result` with `approved: false`, `final`; nothing new in `var/calendar.jsonl` |
| Same in direct | No approval events; `Done:` report on standard error; one new line in `var/calendar.jsonl` |
| `"How do I get to Munich on 29 Oct 2026, and do I need an umbrella?"` | `get_connections` (ulm → muenchen) and `get_weather`, then `final` naming a train and the weather |
| `"How do I get back from Munich to Ulm on 30 Oct 2026, and will it rain in Munich?"` | Both results with `no_data: true`; the answer says both are unknown, with no times or weather |
| `"What is the weather in Berlin on 29 Oct 2026?"` | No values: the answer says there is no data for Berlin |
| `"What's the weather tomorrow?"` | `get_weather` for `2026-10-30`, the day after the data's "now" |
| `"What is on 29 Oct 2026 and on 30 Oct 2026?"` | Two `get_calendar_day` calls, then `final` |
| `"Was steht am 29.10.2026 im Kalender?"` | The question from exercise 1: one call, then `final` |
| `"Block 30 minutes for me on 29 Oct 2026 at 9:30."` | `tool_call` with `warnings` (overlaps the standup); preview shows it before asking, direct in its report; the answer mentions it |
| `--trigger` | `trigger` with `decision: "signal"`, `get_calendar_day` and `get_connections`, no `create_event` that succeeded, `final` saying no train fits; `origin: "trigger"` on every line |
| `--trigger` with `NOW=2026-10-29T23:10` | Only `trigger` (`decision: "quiet_hours"`) and `final`; no model call |
| `"What is on 29 Oct 2026 and on 24 Dec 2026?"` | One result with `no_data: true`; the answer says 24 Dec could not be checked, not that it is free |
| Same task with `DATA_BASE_URL=https://nonexistent.invalid/v1` | `tool_result` with `ok: false`, still a `final` answer, exit code 0 |
| `"Go through every day from 26 Oct to 8 Nov 2026 one at a time and list all appointments."` | Probably hits the step limit: last line `error`, `reason: "step_limit"`, exit code 1 |
