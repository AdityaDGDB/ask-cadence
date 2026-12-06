import os

import httpx
import streamlit as st
from google import genai
from google.genai import errors

from agent import MODEL, Answer, ask
from db import Database
from keys import key_from_env_file

ACCENT = "#4F46E5"
USER_AVATAR = ":material/person:"
BOT_AVATAR = ":material/graphic_eq:"

st.set_page_config(page_title="Ask Cadence", page_icon="🎧", layout="centered")

st.html("""
<style>
.block-container { padding-top: 2.5rem; padding-bottom: 6rem; }
.hero {
  background: linear-gradient(135deg, #4F46E5 0%, #7C3AED 55%, #A855F7 100%);
  border-radius: 20px; padding: 28px 30px 24px; color: #fff;
  box-shadow: 0 10px 30px -12px rgba(79, 70, 229, .55);
}
.hero-top { display: flex; align-items: center; gap: 14px; }
.hero-logo {
  width: 46px; height: 46px; border-radius: 14px; background: rgba(255,255,255,.18);
  display: flex; align-items: center; justify-content: center; font-size: 24px;
}
.hero h1 { color: #fff; font-size: 2rem; margin: 0; padding: 0; line-height: 1.1; }
.hero-sub { margin: 12px 0 16px; opacity: .92; font-size: 1.02rem; line-height: 1.5; }
.pills { display: flex; flex-wrap: wrap; gap: 8px; }
.pill {
  background: rgba(255,255,255,.16); border: 1px solid rgba(255,255,255,.25);
  border-radius: 999px; padding: 4px 12px; font-size: .8rem; font-weight: 500;
}
.stat {
  background: #fff; border: 1px solid #E4E7EF; border-radius: 14px;
  padding: 12px 14px; text-align: left;
}
.stat-value { font-size: 1.35rem; font-weight: 700; color: #111827; }
.stat-label { font-size: .78rem; color: #6B7280; text-transform: uppercase; letter-spacing: .04em; }
.section-label { font-size: .85rem; font-weight: 600; color: #6B7280; margin: 6px 0 2px; }
div[data-testid="stChatMessage"] {
  background: #fff; border: 1px solid #E4E7EF; border-radius: 16px; padding: 14px 16px;
}
section.main div[data-testid="stButton"] button,
div[data-testid="stMainBlockContainer"] div[data-testid="stButton"] button {
  justify-content: flex-start; text-align: left; min-height: 64px; padding: 10px 16px;
  background: #fff; transition: border-color .15s, box-shadow .15s;
}
div[data-testid="stMainBlockContainer"] div[data-testid="stButton"] button:hover {
  border-color: #4F46E5; box-shadow: 0 4px 14px -6px rgba(79, 70, 229, .45);
}
div[data-testid="stMainBlockContainer"] div[data-testid="stButton"] button p { text-align: left; }
section[data-testid="stSidebar"] hr { margin: 14px 0; }
.side-brand { font-weight: 700; font-size: 1.15rem; color: #111827; }
.side-muted { color: #6B7280; font-size: .85rem; line-height: 1.5; }
</style>
""")


@st.cache_resource(show_spinner="Loading data…")
def load_db() -> Database:
    return Database()


@st.cache_data(show_spinner=False)
def load_stats() -> dict:
    df, _ = load_db().query("""
        SELECT COUNT(*) AS streams, COUNT(DISTINCT user_id) AS listeners,
               (SELECT COUNT(*) FROM tracks) AS tracks, COUNT(DISTINCT country) AS markets
        FROM streams""")
    return df.iloc[0].to_dict()


def compact(n: float) -> str:
    return f"{n / 1000:.0f}K" if n >= 10_000 else f"{n:,.0f}"


def render(answer: Answer) -> None:
    st.markdown(answer.text.replace("$", "\\$"))
    for step in answer.steps:
        data = step.data
        if data is not None and step.x in data.columns and step.y in data.columns:
            if step.chart == "bar":
                st.bar_chart(data, x=step.x, y=step.y, color=ACCENT, sort=False, height=300)
            elif step.chart == "line":
                st.line_chart(data, x=step.x, y=step.y, color=ACCENT, height=300)
    if answer.steps:
        with st.expander("SQL and results", icon=":material/code:"):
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
stats = load_stats()
st.session_state.setdefault("history", [])
st.session_state.setdefault("chat", [])

examples = [
    (":material/skip_next:", "Which listening source gets skipped most?"),
    (":material/schedule:", "What time of day do people listen the most?"),
    (":material/trending_up:", "How did monthly streams change from 2024 to 2025?"),
    (":material/public:", "Which countries have the most Premium listeners?"),
]

with st.sidebar:
    st.html('<div class="side-brand">🎧 Ask Cadence</div>'
            '<div class="side-muted">An AI data assistant for the Cadence music '
            'streaming dataset.</div>')
    st.divider()
    st.markdown("**How it works**")
    st.html('<div class="side-muted">1. You ask a question in plain English.<br>'
            '2. Gemini writes a read-only SQL query.<br>'
            '3. The app runs it and charts the result.<br>'
            '4. Gemini explains what it found.</div>')
    st.divider()
    st.markdown("**Dataset**")
    st.html('<div class="side-muted">Simulated plays from Jan 2024 to Dec 2025: '
            'two tables, <code>streams</code> and <code>tracks</code>.</div>')
    st.divider()
    if st.button("New chat", icon=":material/add_comment:", use_container_width=True):
        st.session_state.history, st.session_state.chat = [], []
        st.rerun()
    st.caption(f"Model: `{MODEL}`")

st.html(f"""
<div class="hero">
  <div class="hero-top"><div class="hero-logo">🎧</div><h1>Ask Cadence</h1></div>
  <div class="hero-sub">Ask anything about two years of music streaming data. Gemini writes
  the SQL, runs it, charts the result and explains what it means.</div>
  <div class="pills"><span class="pill">Text-to-SQL</span><span class="pill">Auto charts</span>
  <span class="pill">Read-only &amp; safe</span><span class="pill">Shows its work</span></div>
</div>
""")

cols = st.columns(4)
for col, (label, value) in zip(cols, [("Streams", stats["streams"]), ("Listeners", stats["listeners"]),
                                      ("Tracks", stats["tracks"]), ("Markets", stats["markets"])]):
    col.html(f'<div class="stat"><div class="stat-value">{compact(value)}</div>'
             f'<div class="stat-label">{label}</div></div>')

picked = None
if not st.session_state.chat:
    st.html('<div class="section-label">Try asking</div>')
    grid = st.columns(2)
    for i, (icon, q) in enumerate(examples):
        if grid[i % 2].button(q, icon=icon, use_container_width=True, key=f"ex{i}"):
            picked = q

for question, answer in st.session_state.chat:
    st.chat_message("user", avatar=USER_AVATAR).write(question)
    with st.chat_message("assistant", avatar=BOT_AVATAR):
        render(answer)

question = st.chat_input("Ask about streams, artists, countries, skips…") or picked
if question:
    st.chat_message("user", avatar=USER_AVATAR).write(question)
    with st.chat_message("assistant", avatar=BOT_AVATAR):
        if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
            st.error("No API key. Add GEMINI_API_KEY=... to the .env file.")
            st.stop()
        try:
            with st.spinner("Writing SQL and crunching numbers…"):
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
