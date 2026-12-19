# Cadence · Ask Cadence (AI Data Assistant)

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?logo=streamlit&logoColor=white)
![Google Gemini](https://img.shields.io/badge/Google%20Gemini-8E75B2?logo=googlegemini&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)
![pandas](https://img.shields.io/badge/pandas-150458?logo=pandas&logoColor=white)
![Tests](https://img.shields.io/badge/tests-8%20passing-2EA44F)

Chat with a music streaming dataset in plain English. You ask a question, Gemini writes
a SQL query, the app runs it against the data, then charts the result and explains it.
Every answer shows the SQL behind it, so each number can be checked.

![Ask Cadence home screen](docs/home.jpg)

It is the conversational companion to the
[Cadence Power BI dashboard](https://github.com/AdityaDGDB/music-streaming-analytics):
same two CSV files, same cleaning rules, so both give the same numbers.

| Comparisons get a bar chart | Trends get a line chart | Every answer shows its SQL |
|---|---|---|
| ![Skip rate by listening source as a bar chart](docs/app.jpg) | ![Monthly streams 2024-2025 as a line chart](docs/trend.jpg) | ![SQL and results panel](docs/sql.jpg) |

## Features

- **Plain-English questions:** no SQL knowledge needed.
- **Automatic charts:** the model picks a bar chart for comparisons and a line chart for trends.
- **Transparent answers:** the SQL and result table behind every answer are one click away.
- **Follow-up questions:** the chat keeps context across turns.
- **Safe by design:** the model's SQL is read-only, time limited and row capped.

## Product thinking

| | |
|---|---|
| **Problem** | Business teams have questions every day ("which source gets skipped most?") but each one waits in an analyst's queue, and a dashboard only answers the questions someone predicted. |
| **User** | A content or marketing lead who knows the business, not SQL. |
| **Job to be done** | Get a trustworthy number, with a chart, in under a minute, and be able to check it. |
| **Why trust it** | Every answer shows its SQL and result table. The cleaning rules match the Power BI report, so both give the same numbers. |
| **Out of scope** | Writing to data, forecasting, questions the data can't answer (the agent says so instead of guessing). |

**Key decisions**

- **Show the working, always.** Trust is the product. A correct number nobody believes is worth nothing, so the SQL panel is one click away on every answer.
- **One tool, not many.** A single `run_sql` tool (that also picks the chart) is easier to evaluate and harder to misuse than a toolbox.
- **Small, fast model by default** (`flash-lite`). The hard part is the schema prompt, not raw model power, and analysts will ask many questions a day.
- **Guardrails in the database, not only in the prompt.** Prompts can be ignored; a SQLite authorizer can't.

**What I'd measure in production:** questions per active user per week · % of answers where the user opens the SQL panel (trust signal) · % of questions answered without an analyst · wrong-answer reports per 100 questions.

## Quick start

    pip install -r requirements.txt
    # create a .env file containing GEMINI_API_KEY=your-key (git-ignored)
    python -m streamlit run app.py

Open http://localhost:8501 and ask something like *"Which listening source gets skipped
most?"* or *"How did monthly streams change from 2024 to 2025?"*

---

## Architecture

```mermaid
flowchart LR
    U([User]) -->|question| UI[app.py<br/>Streamlit chat UI]
    UI -->|question + history| AG[agent.py<br/>tool-use loop]
    AG <-->|prompt, schema / tool calls| G[(Gemini API)]
    AG -->|run_sql| DB[db.py<br/>in-memory SQLite<br/>read-only]
    DB -->|rows as CSV| AG
    CSV[/data/streams.csv<br/>data/tracks.csv/] -->|clean with pandas<br/>once at startup| DB
    AG -->|answer + SQL + chart spec| UI
    UI -->|text, chart, SQL panel| U
    K[keys.py<br/>.env / secrets.toml] -.->|API key| UI
```

The app has three layers, each in its own file.

| Layer | File | Responsibility |
|---|---|---|
| Presentation | `app.py` | Chat UI, example questions, charts, SQL panel, error messages |
| Reasoning | `agent.py` | Prompt, tool definition and the loop that talks to Gemini |
| Data | `db.py` | Loads and cleans the CSVs, runs SQL safely |
| Config | `keys.py` | Finds the Gemini API key |

### How one question is answered

```mermaid
sequenceDiagram
    actor User
    participant UI as app.py
    participant Agent as agent.py
    participant Gemini
    participant DB as SQLite (db.py)

    User->>UI: "Which source gets skipped most?"
    UI->>Agent: ask(question, history)
    Agent->>Gemini: system prompt + schema + question
    Gemini-->>Agent: run_sql(SELECT source, AVG(skipped) ..., chart="bar")
    Agent->>DB: query(sql)
    DB-->>Agent: rows (max 200)
    Agent->>Gemini: rows as CSV
    Gemini-->>Agent: "Radio has the highest skip rate at 40.7% ..."
    Agent-->>UI: Answer(text, steps)
    UI-->>User: explanation + bar chart + SQL
```

Gemini can call the tool several times in one turn, for example to fix a failed query
or to look at the data from another angle. The loop stops when Gemini replies with text,
or after 8 steps.

### Data layer: `db.py`

- **Load once.** At startup both CSVs are read with pandas, cleaned and written to an
  in-memory SQLite database. Streamlit caches it (`st.cache_resource`), so this happens
  once per server, not once per question.
- **Clean like the dashboard.** The rules mirror the Power Query steps of the Power BI
  report:
  - country codes become country names
  - device, plan, artist and genre text is standardised
  - duplicate stream IDs and zero-second plays are removed
  - `stream_date` and `hour` columns are derived from `played_at`
- **Describe the schema.** `SCHEMA` is a short text description of both tables, their
  columns and allowed values, and how to calculate the core metrics (skip rate, listening
  hours, active listeners). It is put in the system prompt so Gemini writes correct SQL
  without seeing the raw data.

| Table | Rows | Key columns |
|---|---|---|
| `streams` | ~199k | `played_at`, `stream_date`, `hour`, `user_id`, `track_id`, `country`, `device`, `plan`, `source`, `seconds_played`, `skipped` |
| `tracks` | 1.2k | `track_id`, `track_name`, `artist`, `album`, `genre`, `label`, `release_date`, `duration_sec`, `bpm`, `energy` |

### Reasoning layer: `agent.py`

- **One tool.** Gemini gets a single function, `run_sql(sql, chart, x, y)`. Besides the
  query, it chooses how the result should be drawn: `bar` for comparisons, `line` for
  trends, or `none`.
- **Manual tool execution.** Automatic function calling is turned off. The app runs each
  call itself, so it can record every query and show it in the UI.
- **Grounded answers.** The system prompt requires every number to come from a query
  result, asks for 2–4 sentence answers with the finding first, and tells the model to say
  so when the data can't answer the question.
- **Errors go back to the model.** If a query fails, the SQLite error is returned to
  Gemini as the tool result, so it can correct the query on its next step.
- **Safe history.** The conversation is saved only after a turn completes, so follow-up
  questions keep context and a failed turn leaves no half-finished state behind.

### Presentation layer: `app.py`

- A light theme that matches the Cadence Power BI report: same indigo accent
  (`#4F46E5`), light canvas and rounded cards. It is set in `.streamlit/config.toml`,
  with a little extra CSS in `app.py`.
- A header card, plus dataset stats (streams, listeners, tracks, markets) that are
  queried live from the database.
- Four suggested questions on the empty screen, a *New chat* button and a short
  "How it works" guide in the sidebar.
- Each answer shows the explanation, then a chart if Gemini asked for one, then an
  expandable **SQL and results** panel with every query and its result table.
- Rate limits (HTTP 429), other API errors and network failures each show a clear
  message instead of a stack trace.

### Guardrails

The model only ever sees the schema and the results of its own queries, and those
queries are restricted:

| Risk | Protection |
|---|---|
| Changing or deleting data | A SQLite authorizer allows only `SELECT`/`READ`; writes, `ATTACH` and `PRAGMA` are denied |
| Long-running queries | A progress handler stops any query after 10 seconds |
| Huge results | Results are capped at 200 rows and the model is told to aggregate |
| Runaway loops | At most 8 model steps per question |
| Made-up numbers | Prompt rule plus the visible SQL panel, so every figure can be verified |
| Leaked keys | The key lives in a git-ignored `.env` or `.streamlit/secrets.toml` |

## Project structure

```
ask-cadence/
├── app.py              # Streamlit chat UI
├── agent.py            # Gemini tool-use loop
├── db.py               # CSV cleaning, SQLite, query guardrails
├── keys.py             # reads GEMINI_API_KEY from .env
├── data/
│   ├── streams.csv     # ~200k play events, 2024-2025
│   └── tracks.csv      # 1,200 tracks
├── tests/
│   └── test_app.py     # offline tests
├── .streamlit/config.toml  # theme
├── docs/               # screenshots
└── requirements.txt
```

## Tech stack

Python · Streamlit · Google Gemini API (`google-genai`) · SQLite · pandas

## Configuration

| Setting | Where | Default |
|---|---|---|
| `GEMINI_API_KEY` | `.env` file, environment variable or `.streamlit/secrets.toml` | required |
| `ASK_CADENCE_MODEL` | environment variable | `gemini-3.5-flash-lite` |

## Tests

The tests run offline. They use a fake Gemini client, so no API key or network is needed:

    python -m unittest discover tests

They check that:
- the numbers match the dashboard
- the categories are clean
- writes are blocked and results are capped
- the agent runs SQL and then answers
- SQL errors go back to the model
- a failed turn leaves the chat history untouched

## Notes

The data is simulated. Questions count against your Gemini API quota or billing.

Related projects: [PRD Review Panel](https://github.com/AdityaDGDB/prd-review-panel), [App Review Insights](https://github.com/AdityaDGDB/app-review-insights) and [Prompt A/B Evaluation](https://github.com/AdityaDGDB/prompt-ab-eval).
