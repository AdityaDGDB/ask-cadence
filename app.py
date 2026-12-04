import os

import httpx
import streamlit as st
from google import genai
from google.genai import errors

from agent import MODEL, Answer, ask
from db import Database
from keys import key_from_env_file

st.set_page_config(page_title="Ask Cadence", page_icon="🎧")
st.title("Ask Cadence")
st.caption("Ask questions about two years of (simulated) music streaming data. "
           "Gemini writes the SQL, runs it and explains the result.")


@st.cache_resource(show_spinner="Loading data…")
def load_db() -> Database:
    return Database()


def render(answer: Answer) -> None:
    st.markdown(answer.text.replace("$", "\\$"))
    for step in answer.steps:
        data = step.data
        if data is not None and step.x in data.columns and step.y in data.columns:
            if step.chart == "bar":
                st.bar_chart(data, x=step.x, y=step.y, sort=False)
            elif step.chart == "line":
                st.line_chart(data, x=step.x, y=step.y)
    if answer.steps:
        with st.expander("SQL and results"):
            for step in answer.steps:
                st.code(step.sql, language="sql")
                if step.error:
                    st.error(step.error)
                else:
                    st.dataframe(step.data, hide_index=True)


# A key saved in .streamlit/secrets.toml (git-ignored) works as well as an env var.
try:
    if st.secrets.get("GEMINI_API_KEY"):
        os.environ["GEMINI_API_KEY"] = st.secrets["GEMINI_API_KEY"]
except FileNotFoundError:
    pass

if key := key_from_env_file():
    os.environ["GEMINI_API_KEY"] = key

db = load_db()
st.session_state.setdefault("history", [])
st.session_state.setdefault("chat", [])

examples = ["Which listening source gets skipped most?",
            "What time of day do people listen the most?",
            "How did monthly streams change from 2024 to 2025?"]
with st.sidebar:
    st.subheader("Try asking")
    clicked = [st.button(q) for q in examples]  # render all before picking one
    picked = next((q for q, hit in zip(examples, clicked) if hit), None)
    if st.button("Clear chat", type="tertiary"):
        st.session_state.history, st.session_state.chat = [], []
    st.caption(f"Model: {MODEL}")

for question, answer in st.session_state.chat:
    st.chat_message("user").write(question)
    with st.chat_message("assistant"):
        render(answer)

question = st.chat_input("Ask about the streaming data") or picked
if question:
    st.chat_message("user").write(question)
    with st.chat_message("assistant"):
        if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
            st.error("No API key. Add GEMINI_API_KEY=... to the .env file.")
            st.stop()
        try:
            with st.spinner("Querying…"):
                answer = ask(genai.Client(), db, st.session_state.history, question)
        except errors.APIError as exc:
            if exc.code == 429:
                st.error("Rate limit or quota reached. Wait a moment and try again.")
            else:
                st.error(f"API error {exc.code}: {exc.message}")
        except httpx.HTTPError:
            st.error("Couldn't reach the API. Check your connection.")
        else:
            st.session_state.chat.append((question, answer))
            render(answer)
