"""The agent loop: Gemini writes SQL, we run it, Gemini explains the result."""
import os
from dataclasses import dataclass, field

import pandas as pd
from google.genai import types

from db import SCHEMA, Database

MODEL = os.environ.get("ASK_CADENCE_MODEL", "gemini-3.5-flash-lite")
MAX_STEPS = 8

SYSTEM = f"""You are Ask Cadence, a data analyst for a music streaming service.
Answer questions by querying the SQLite database with the run_sql tool.

{SCHEMA}

- Base every number on a query result; never estimate.
- Aggregate in SQL and keep results small.
- Set chart to "bar" for comparisons or "line" for trends over time, otherwise "none".
- Answer in 2-4 plain sentences: the finding first, then anything that qualifies it.
- If the data cannot answer the question, say so."""

TOOL = types.FunctionDeclaration(
    name="run_sql",
    description="Run one read-only SQLite SELECT and optionally chart the result.",
    parameters_json_schema={
        "type": "object",
        "properties": {
            "sql": {"type": "string"},
            "chart": {"type": "string", "enum": ["bar", "line", "none"]},
            "x": {"type": "string", "description": "Result column for the x axis, or empty."},
            "y": {"type": "string", "description": "Numeric result column for the y axis, or empty."},
        },
        "required": ["sql", "chart", "x", "y"],
    },
)

CONFIG = types.GenerateContentConfig(
    system_instruction=SYSTEM,
    tools=[types.Tool(function_declarations=[TOOL])],
    # We run the tool ourselves so every query can be shown in the UI.
    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
)


@dataclass
class Step:
    sql: str
    chart: str = "none"
    x: str = ""
    y: str = ""
    data: pd.DataFrame | None = None
    error: str | None = None


@dataclass
class Answer:
    text: str
    steps: list[Step] = field(default_factory=list)


def _run_tool(db: Database, args) -> tuple[Step, str]:
    if not isinstance(args, dict) or not isinstance(args.get("sql"), str):
        return Step(sql="", error="Invalid input."), "Invalid input: 'sql' must be a string."
    step = Step(args["sql"], args.get("chart", "none"), args.get("x", ""), args.get("y", ""))
    try:
        step.data, truncated = db.query(step.sql)
    except ValueError as exc:
        step.error = str(exc)
        return step, f"SQL error: {exc}"
    note = "\n(truncated: aggregate or add LIMIT)" if truncated else ""
    return step, step.data.to_csv(index=False) + note


def ask(client, db: Database, history: list, question: str) -> Answer:
    """Answer one question. `history` is extended only if the turn completes."""
    contents = history + [types.Content(role="user", parts=[types.Part(text=question)])]
    steps: list[Step] = []

    for _ in range(MAX_STEPS):
        response = client.models.generate_content(model=MODEL, contents=contents, config=CONFIG)
        candidate = response.candidates[0] if response.candidates else None
        if candidate is None or candidate.content is None or not candidate.content.parts:
            return Answer("Gemini returned no answer. Try rephrasing the question.", steps)
        if candidate.finish_reason not in (None, types.FinishReason.STOP):
            return Answer("The answer was stopped early. Try a narrower question.", steps)

        # Append the model's turn unchanged: it carries thought signatures.
        contents.append(candidate.content)
        calls = [p.function_call for p in candidate.content.parts if p.function_call]
        if not calls:
            history[:] = contents
            text = "".join(p.text for p in candidate.content.parts if p.text and not p.thought)
            return Answer(text, steps)

        results = []
        for call in calls:
            step, output = _run_tool(db, call.args)
            steps.append(step)
            key = "error" if step.error else "result"
            results.append(types.Part(function_response=types.FunctionResponse(
                id=call.id, name=call.name, response={key: output})))
        contents.append(types.Content(role="user", parts=results))

    return Answer("I couldn't finish within the step limit. Try a simpler question.", steps)
