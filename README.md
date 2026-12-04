# Ask Cadence

Chat with a music streaming dataset. Gemini turns a question into SQL, runs it,
charts the result and explains it.

![Ask Cadence answering which listening source gets skipped most](docs/app.jpg)

    pip install -r requirements.txt
    # create a .env file containing GEMINI_API_KEY=your-key (git-ignored)
    python -m streamlit run app.py

## How it works
- `db.py`: cleans the CSVs into in-memory SQLite. Model-written SQL is read-only
  (SQLite authorizer), time limited and capped at 200 rows.
- `agent.py`: tool-use loop with the Gemini API.
- `app.py`: Streamlit chat UI that shows the SQL behind every answer.

Tests run offline: `python -m unittest discover tests`

The data is simulated. Questions count against your Gemini API quota or billing; set
`ASK_CADENCE_MODEL` to use a different model.
