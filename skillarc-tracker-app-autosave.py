# SkillArc tracker, the web page version — now it saves by itself
# Omeri Irakoze, Dec 10 2026
#
# What this is, in plain words:
# This is layer four of the app. Layer one was storage and logic
# with no screen. Layer two added the screen. Layer three added
# the brain: the app can ask Gemini for a hint. This layer makes
# the saving automatic. The app now asks Gemini for two things in
# one message: the hint for the student, and the error name for
# the database. You type the work and click one button. Gemini
# answers with the hint, the app reads the error name off the
# last line, and saves the attempt by itself.
#
# You stay the checker. Gemini can name the wrong error, and the
# SkillArc tests proved that. So the form stays below, and if the
# saved label is wrong you fix it there. The app does the work,
# you keep the judgment.
#
# How to run it:
#   pip3 install google-genai
#   python3 -m streamlit run skillarc-tracker-app-autosave.py
# Then open the link it prints, usually http://localhost:8501
# To stop it, press Ctrl+C in the terminal.
#
# Put this file in the same folder as the old one, next to
# skillarc_tracker.db, so it reads the same memory. Your 11
# attempts are still there, including "forgot the chain rule"
# at 2 times. One more, and it becomes a pattern.
#
# The API key: Gemini needs a key, and the key is free.
# Get one at Google AI Studio: https://aistudio.google.com
# Sign in with your Google account, click "Get API key",
# then "Create API key", and copy it. No card needed.
# The app reads the key from the GEMINI_API_KEY environment
# variable if it is set, or you can paste it in the box on the
# page. The pasted key is only used while the app runs, and it is
# never saved in any file. Never paste the key into code.

import os
import sqlite3
from datetime import date

import streamlit as st

# The Gemini step needs Google's SDK. If it is not installed yet,
# the rest of the app still works, and the page tells you how to
# install it. Install with: pip3 install google-genai
try:
    from google import genai
    from google.genai import types

    GENAI_AVAILABLE = True
except ImportError:
    GENAI_AVAILABLE = False

# The database lives next to this file, so the script version and
# both web versions share the same memory.
HERE = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(HERE, "skillarc_tracker.db")

# The model to ask. gemini-3.5-flash-lite is fast and cheap, the right
# default for short hints. (gemini-2.5-flash was retired for new
# users in Dec 2026: the API itself returns 404 for it and points
# to gemini-3.5-flash-lite.)
MODEL_NAME = "gemini-3.5-flash-lite"

# The errors the Gem kept making in the 41 tests. Picking from a
# list keeps the words the same every time, and the counting only
# works when the words match exactly.
COMMON_ERRORS = [
    "lost the minus sign",
    "invented parentheses",
    "ignored the check line",
    "read a handwritten 7 as a 1",
    "flipped max and min",
    "over-flagged limit notation",
    "gave a full worked example",
    "forgot the chain rule",
    "Other (type it below)",
]

# The Gem's instructions, moved into the app. This is the same
# idea as a Gem: standing orders sent with every request.
# This time the orders ask for two things: a hint for the student,
# and, on the very last line, the error name for the database.
# The last line must look exactly like this:
#   Error: forgot the chain rule
# If there is no clear error, the last line must say:
#   Error: none
SKILLARC_INSTRUCTIONS = (
    "You give hints only. Never give the full answer. "
    "Name the error, ask one question, and stop. "
    "Then, on the very last line of your answer, name the error "
    "for the record, using one of these exact phrases: "
    + ", ".join(COMMON_ERRORS[:-1])
    + ". Write it exactly like this: Error: <one of those phrases>. "
    "If there is no clear error, write exactly: Error: none"
)


def connect():
    # Open the database file, or make it if it is not there yet.
    return sqlite3.connect(DB_FILE)


def setup(db):
    # Make one table. One row per attempt.
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS attempts (
            id INTEGER PRIMARY KEY,
            student TEXT,
            problem TEXT,
            error TEXT,
            day TEXT
        )
        """
    )
    db.commit()


def seed(db):
    # Seed data, so you can see it work on the first run.
    # This is Maya from Test Pack 2, the student who keeps losing
    # the minus sign. Five problems, same error, in a row.
    already = db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    if already == 0:
        for problem in [
            "cos x",
            "1 over x",
            "e to the minus x",
            "cos of 2x",
            "minus 3x squared plus 5x",
        ]:
            add_attempt(db, "Maya", problem, "lost the minus sign")
        add_attempt(db, "Maya", "limit at minus 1", "lost the minus sign in arithmetic")


def add_attempt(db, student, problem, error):
    # Write one row. Returns the row id, so the page can fix it
    # later if the label turns out wrong.
    cursor = db.execute(
        "INSERT INTO attempts (student, problem, error, day) VALUES (?, ?, ?, ?)",
        (student, problem, error, str(date.today())),
    )
    db.commit()
    return cursor.lastrowid


def fix_attempt(db, row_id, new_error):
    # Change the error on one saved row. This is the checker step:
    # if Gemini named the wrong error, fix it here and the counts
    # move with it.
    db.execute("UPDATE attempts SET error = ? WHERE id = ?", (new_error, row_id))
    db.commit()


def get_counts(db):
    # Count each error, most common first.
    return db.execute(
        "SELECT error, COUNT(*) FROM attempts GROUP BY error ORDER BY COUNT(*) DESC"
    ).fetchall()


def get_attempts(db):
    # Every row, newest first.
    return db.execute(
        "SELECT student, problem, error, day FROM attempts ORDER BY id DESC"
    ).fetchall()


def split_hint_and_error(answer):
    # Gemini's answer ends with a line like "Error: forgot the
    # chain rule". Split it off, so the student only sees the hint
    # and the app gets a clean error name for the database.
    # Returns (hint text, error name or None).
    lines = answer.strip().splitlines()
    if not lines:
        return answer, None
    last = lines[-1].strip()
    if last.lower().startswith("error:"):
        error = last[len("error:"):].strip()
        if error.lower() == "none" or not error:
            return "\n".join(lines[:-1]).strip(), None
        return "\n".join(lines[:-1]).strip(), error
    return answer, None


def get_hint(api_key, student_work, temperature):
    # The API call: the door to Gemini. The message is the
    # instructions first, then the student work. Temperature 0
    # means steady and predictable. Temperature 1 means varied
    # and surprising. Try the same work at 0 and at 1 and watch
    # the answer change.
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=SKILLARC_INSTRUCTIONS + "\n\nStudent work:\n" + student_work,
        config=types.GenerateContentConfig(temperature=temperature),
    )
    return response.text


# --- The page ---

st.set_page_config(page_title="SkillArc tracker", layout="centered")

st.title("SkillArc tracker")
st.write(
    "The Gem forgets everything when the chat ends. This is the memory. "
    "Save each attempt, and it tells you when the same error keeps coming back."
)

db = connect()
setup(db)
seed(db)

st.header("Ask Gemini for a hint")
st.write(
    "Type in the student's work. The app sends it to Gemini with "
    "the Gem's instructions. Gemini answers with a hint, names the "
    "error on the last line, and the app saves the attempt by itself. "
    "If the saved label is wrong, fix it below. You stay the checker."
)
if not GENAI_AVAILABLE:
    st.warning(
        "The Gemini step needs one more install. In Terminal, run: "
        "pip3 install google-genai — then restart the app."
    )
else:
    api_key = os.environ.get("GEMINI_API_KEY") or ""
    if api_key:
        st.caption("Key found in this Terminal session.")
    else:
        api_key = st.text_input(
            "Gemini API key",
            type="password",
            help="Paste your key here. It is only used while the app runs, never saved. Get a free key at https://aistudio.google.com",
        )
    student_work = st.text_area(
        "Student work", placeholder="e.g. d/dx sin(x²) = cos(x²)"
    )
    temperature = st.slider(
        "Temperature",
        0.0,
        1.0,
        0.0,
        0.1,
        help="0 is steady and predictable. 1 is varied and surprising. Try the same work at 0 and at 1 and watch the answer change.",
    )
    if st.button("Get a hint from Gemini"):
        if not api_key:
            st.warning("Add your API key first. Get a free one at https://aistudio.google.com")
        elif not student_work.strip():
            st.warning("Write the student work first, so Gemini has something to look at.")
        else:
            with st.spinner("Asking Gemini..."):
                try:
                    answer = get_hint(api_key, student_work.strip(), temperature)
                    hint, error = split_hint_and_error(answer)
                    st.write(hint)
                    if error:
                        row_id = add_attempt(
                            db,
                            "Maya",
                            student_work.strip(),
                            error,
                        )
                        st.session_state["last_saved_id"] = row_id
                        st.session_state["last_saved_error"] = error
                        st.success(f"Saved by itself: {error}.")
                    else:
                        st.info(
                            "Gemini could not name a clear error, so nothing "
                            "was saved. Use the form below if you want to save it."
                        )
                except Exception as e:
                    st.error(f"Gemini could not answer: {e}")

# The checker step: if Gemini named the wrong error, fix the last
# saved row here. The counts move with the fix.
if st.session_state.get("last_saved_id"):
    st.subheader("Check the saved error")
    st.write(f'Last saved as: {st.session_state["last_saved_error"]}')
    fix_choice = st.selectbox(
        "If that label is wrong, pick the right one:",
        COMMON_ERRORS,
        key="fix_choice",
    )
    if st.button("Fix saved error"):
        new_error = fix_choice
        fix_attempt(db, st.session_state["last_saved_id"], new_error)
        st.session_state["last_saved_error"] = new_error
        st.success(f"Fixed. That attempt now counts as: {new_error}.")

st.header("Add an attempt")
st.write("The old way still works. Use it when there is no hint to ask for.")
student = st.text_input("Student", value="Maya")
problem = st.text_input("Problem", placeholder="e.g. derivative of cos x")
error_choice = st.selectbox("What went wrong?", COMMON_ERRORS)
error_other = ""
if error_choice == "Other (type it below)":
    error_other = st.text_input("Other error", placeholder="e.g. forgot the chain rule")

if st.button("Save attempt"):
    error = error_other.strip() if error_choice == "Other (type it below)" else error_choice
    if not problem.strip():
        st.warning("Write the problem first, so the row means something later.")
    elif not error:
        st.warning("Pick an error, or type one in.")
    else:
        add_attempt(db, student.strip() or "Maya", problem.strip(), error)
        st.success(f"Saved: {error}.")

st.header("What keeps coming back")
for error, count in get_counts(db):
    if count >= 3:
        # Three times is the line: "you missed this" has to become
        # "you missed this again".
        st.error(f"{error}: {count} times. This is the pattern.")
        st.write("This is the tweak they keep missing.")
        st.write("This is the knowledge to strengthen.")
    elif count == 2:
        st.warning(f"{error}: {count} times. Watch this one, it came back.")
    else:
        st.info(f"{error}: {count} time. New so far.")

st.header("All attempts")
rows = get_attempts(db)
st.dataframe(
    [
        {"Student": s, "Problem": p, "Error": e, "Day": d}
        for s, p, e, d in rows
    ],
    width="stretch",
)

st.caption("Saved in skillarc_tracker.db, next to this file. The rows stay there.")
db.close()
