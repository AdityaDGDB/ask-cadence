"""Offline tests: no API key or network needed."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from google.genai import types

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent import MAX_STEPS, ask  # noqa: E402
from db import MAX_ROWS, Database  # noqa: E402
from keys import PATTERN  # noqa: E402

DB = Database()


def fake_client(*responses):
    queue = list(responses)
    return NS(models=NS(generate_content=lambda **_: queue.pop(0)))


def response(part):
    content = types.Content(role="model", parts=[part])
    return NS(candidates=[NS(content=content, finish_reason=types.FinishReason.STOP)])


def tool_use(sql):
    args = {"sql": sql, "chart": "none", "x": "", "y": ""}
    return response(types.Part(function_call=types.FunctionCall(id="t1", name="run_sql", args=args)))


def text(value):
    return response(types.Part(text=value))


class DatabaseTests(unittest.TestCase):
    def test_matches_published_findings(self):
        df, _ = DB.query("SELECT source, AVG(skipped) r FROM streams GROUP BY source")
        rates = dict(zip(df.source, df.r))
        self.assertAlmostEqual(rates["Radio"], 0.41, delta=0.01)
        self.assertAlmostEqual(rates["Search"], 0.11, delta=0.01)

    def test_categories_are_clean(self):
        df, _ = DB.query("SELECT DISTINCT device FROM streams")
        self.assertEqual(len(df), 5)

    def test_writes_are_blocked(self):
        for sql in ["DELETE FROM streams", "DROP TABLE tracks", "PRAGMA table_info(streams)",
                    "ATTACH 'x.db' AS x", "SELECT 1; DROP TABLE tracks"]:
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                DB.query(sql)

    def test_rows_are_capped(self):
        df, truncated = DB.query("SELECT * FROM streams")
        self.assertEqual((len(df), truncated), (MAX_ROWS, True))


class KeyTests(unittest.TestCase):
    def test_accepts_common_line_formats(self):
        for line in ['GEMINI_API_KEY=abc.1-2_3', 'GOOGLE_API_KEY="abc.1-2_3"',
                     'export GEMINI_API_KEY=abc.1-2_3', '$env:GEMINI_API_KEY = "abc.1-2_3"']:
            with self.subTest(line=line):
                self.assertEqual(PATTERN.search(line).group(1), "abc.1-2_3")


class AgentTests(unittest.TestCase):
    def test_runs_sql_then_answers(self):
        history = []
        client = fake_client(tool_use("SELECT COUNT(*) n FROM tracks"), text("1,200 tracks."))
        answer = ask(client, DB, history, "How many tracks?")
        self.assertEqual(answer.text, "1,200 tracks.")
        self.assertEqual(int(answer.steps[0].data.n[0]), 1200)
        self.assertEqual(len(history), 4)

    def test_sql_error_is_returned_to_model(self):
        answer = ask(fake_client(tool_use("SELECT nope"), text("Sorry.")), DB, [], "?")
        self.assertIsNotNone(answer.steps[0].error)

    def test_failed_turn_leaves_history_untouched(self):
        history = []
        ask(fake_client(*[tool_use("SELECT 1")] * MAX_STEPS), DB, history, "?")
        self.assertEqual(history, [])


if __name__ == "__main__":
    unittest.main()
