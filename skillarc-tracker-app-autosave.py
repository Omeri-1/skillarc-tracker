# SkillArc tracker — dashboard (version 3)
# Omeri Irakoze, Dec 10 2026
#
# What this is, in plain words:
# This is layer five of the app, the growth view. Layer four saved
# mistakes by itself. This layer answers the next question Omeri
# asked on Dec 10: beyond tracking the mistakes, can it track the
# whole student, so it can spot weak spots and where growth is
# needed?
#
# It does that with the three things he named:
#   1. Successes too, not just mistakes. Every attempt now records
#      right or wrong, and which topic it was (limits, derivatives,
#      integrals, and so on). So the app knows the full picture,
#      not just the failures.
#   2. Two more signals. How many hints the student needed before
#      getting it right, and whether the same error keeps coming
#      back in new forms (same error, different problems).
#   3. A scoreboard. One page per student: each topic with
#      attempts, how many right, and whether it is getting better
#      or worse over the days. And one line at the top:
#      "focus here next".
#
# Honest limits, kept from the Dec 10 chat:
# The app can only see what goes through it. It cannot see effort,
# or what the student does outside the app. Gemini's labels can
# still be wrong, so the checker step matters even more as the
# app grows. And a trend needs enough attempts before it means
# anything — the scoreboard says so plainly when there are not
# enough yet.
#
# Two fixes in this version:
#   - The Day column now uses Davidson time (America/New_York),
#     not the server's UTC date. The live page used to show the
#     next day in the evening. That was a real quirk, now fixed.
#   - The browser tab gets a small chart icon, so the page no
#     longer shows the plain Streamlit mark.
#
# How to run it:
#   pip3 install google-genai
#   python3 -m streamlit run skillarc-tracker-app-growth.py
# Then open the link it prints, usually http://localhost:8501
# To stop it, press Ctrl+C in the terminal.
#
# Put this file in the same folder as the old one, next to
# skillarc_tracker.db, so it reads the same memory. Old rows keep
# working: they were mistakes, so they count as wrong, with no
# topic yet. New rows carry the topic, right or wrong, and hints.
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
from datetime import datetime

import streamlit as st

# Davidson time, so the Day column is Omeri's day, not the
# server's day. zoneinfo is built into Python 3.9 and later.
try:
    from zoneinfo import ZoneInfo

    LOCAL_TZ = ZoneInfo("America/New_York")
except Exception:
    LOCAL_TZ = None


def today_local():
    # The date in Davidson, NC. Falls back to the server date
    # only if the timezone is somehow unavailable.
    if LOCAL_TZ is not None:
        return datetime.now(LOCAL_TZ).date()
    return datetime.now().date()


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
# all the web versions share the same memory.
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

# Topics for the scoreboard. Every attempt gets one, so the app
# can say where the student is strong and where they are weak.
TOPICS = [
    "Limits",
    "Derivatives",
    "Integrals",
    "Algebra and arithmetic",
    "Checking and notation",
]

# A best guess at the topic, from the error name, so the auto-save
# still works with one click. The student or teacher can fix the
# topic later in the manual form if the guess is wrong.
ERROR_TO_TOPIC = {
    "lost the minus sign": "Algebra and arithmetic",
    "lost the minus sign in arithmetic": "Algebra and arithmetic",
    "invented parentheses": "Algebra and arithmetic",
    "ignored the check line": "Checking and notation",
    "read a handwritten 7 as a 1": "Checking and notation",
    "flipped max and min": "Derivatives",
    "over-flagged limit notation": "Limits",
    "gave a full worked example": "Checking and notation",
    "forgot the chain rule": "Derivatives",
}

# The Gem's instructions, moved into the app. This is the same
# idea as a Gem: standing orders sent with every request.
# This time the orders ask for three things: a hint for the
# student, then two record lines at the end, the topic and the
# error name. The last two lines must look exactly like this:
#   Topic: Derivatives
#   Error: forgot the chain rule
# If the work is right, the error line must say:
#   Error: none
# The topic line matters: it is how the scoreboard knows which
# topic a success belongs to, not only which topic a mistake
# belongs to.
SKILLARC_INSTRUCTIONS = (
    "You give hints only. Never give the full answer. "
    "Name the error, ask one question, and stop. "
    "If the work is correct, say so in one short line and stop. "
    "Then end your answer with two record lines. "
    "First line: Topic: <one of these exact words: "
    + ", ".join(TOPICS)
    + ">. Second line: Error: <one of these exact phrases: "
    + ", ".join(COMMON_ERRORS[:-1])
    + ">. If there is no error, write exactly: Error: none"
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
    # Growth view columns, added to old databases without losing
    # any rows. Old rows were mistakes, so they count as wrong.
    columns = [row[1] for row in db.execute("PRAGMA table_info(attempts)")]
    if "topic" not in columns:
        db.execute("ALTER TABLE attempts ADD COLUMN topic TEXT")
    if "correct" not in columns:
        db.execute("ALTER TABLE attempts ADD COLUMN correct INTEGER DEFAULT 0")
    if "hints_needed" not in columns:
        db.execute("ALTER TABLE attempts ADD COLUMN hints_needed INTEGER DEFAULT 1")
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
            add_attempt(db, "Maya", problem, "lost the minus sign",
                        topic="Algebra and arithmetic", correct=0, hints_needed=1)
        add_attempt(db, "Maya", "limit at minus 1", "lost the minus sign in arithmetic",
                    topic="Algebra and arithmetic", correct=0, hints_needed=1)
        # Two successes, so the scoreboard shows growth from the
        # first open, not only failures. One needed no hint, one
        # needed two: that difference is the hints signal.
        add_attempt(db, "Maya", "derivative of x cubed", "none — got it right",
                    topic="Derivatives", correct=1, hints_needed=0)
        add_attempt(db, "Maya", "limit as x approaches 9", "none — got it right",
                    topic="Limits", correct=1, hints_needed=2)


def add_attempt(db, student, problem, error, topic=None, correct=0, hints_needed=1):
    # Write one row. Returns the row id, so the page can fix it
    # later if the label turns out wrong.
    cursor = db.execute(
        "INSERT INTO attempts (student, problem, error, day, topic, correct, hints_needed) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (student, problem, error, str(today_local()), topic, correct, hints_needed),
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
    # Count each error, most common first. Only wrong attempts
    # count here: a success is not a mistake.
    return db.execute(
        "SELECT error, COUNT(*) FROM attempts WHERE correct = 0 "
        "GROUP BY error ORDER BY COUNT(*) DESC"
    ).fetchall()


def get_error_shapes(db):
    # Signal two: how many different problems each error showed
    # up on. Same error on different problems means it is coming
    # back in new forms, not just the same problem repeated.
    return {
        error: problems
        for error, problems in db.execute(
            "SELECT error, COUNT(DISTINCT problem) FROM attempts "
            "WHERE correct = 0 GROUP BY error"
        ).fetchall()
    }


def get_attempts(db):
    # Every row, newest first.
    return db.execute(
        "SELECT student, problem, error, day, topic, correct, hints_needed "
        "FROM attempts ORDER BY id DESC"
    ).fetchall()


def scoreboard(db, student):
    # One row per topic for one student: attempts, how many right,
    # the share right, and the trend. Trend compares the last 3
    # attempts in that topic with the ones before them. It needs
    # at least 4 attempts in a topic before it says anything.
    rows = db.execute(
        "SELECT topic, correct FROM attempts WHERE student = ? ORDER BY id",
        (student,),
    ).fetchall()
    by_topic = {}
    for topic, correct in rows:
        by_topic.setdefault(topic or "Not tagged yet", []).append(correct)
    board = []
    for topic, results in by_topic.items():
        total = len(results)
        right = sum(results)
        share = right / total if total else 0
        if total < 4:
            trend = "Not enough yet"
        else:
            recent = results[-3:]
            earlier = results[:-3]
            recent_share = sum(recent) / len(recent)
            earlier_share = sum(earlier) / len(earlier) if earlier else 0
            if recent_share > earlier_share:
                trend = "Getting better"
            elif recent_share < earlier_share:
                trend = "Slipping"
            else:
                trend = "Steady"
        board.append((topic, total, right, share, trend))
    # Weakest first, so the focus line is easy to find.
    board.sort(key=lambda row: (row[3], -row[1]))
    return board


def focus_next(board):
    # The topic to work on next: the lowest share right among
    # topics with at least 2 attempts. If nothing has 2 yet,
    # the honest answer is to keep adding attempts.
    tried = [row for row in board if row[1] >= 2]
    if not tried:
        return "Keep adding attempts, then the focus will show here."
    topic = tried[0][0]
    share = tried[0][3]
    return f"Focus here next: {topic} ({share:.0%} right so far)."


def split_hint_and_record(answer):
    # Gemini's answer ends with two record lines:
    #   Topic: Derivatives
    #   Error: forgot the chain rule
    # Split them off, so the student only sees the hint and the
    # app gets clean labels for the database.
    # Returns (hint text, error name or None, topic or None).
    # Error None means the work was right.
    lines = answer.strip().splitlines()
    error = None
    topic = None
    kept = []
    for line in lines:
        text = line.strip()
        lowered = text.lower()
        if lowered.startswith("error:"):
            value = text[len("error:"):].strip()
            error = None if value.lower() == "none" or not value else value
        elif lowered.startswith("topic:"):
            value = text[len("topic:"):].strip()
            # Match the topic list exactly, whatever case Gemini used.
            for known in TOPICS:
                if value.lower() == known.lower():
                    topic = known
                    break
        else:
            kept.append(line)
    return "\n".join(kept).strip(), error, topic


def get_hint(api_key, student_work, temperature, photo=None):
    # The API call: the door to Gemini. The message is the
    # instructions first, then the student work. Temperature 0
    # means steady and predictable. Temperature 1 means varied
    # and surprising. Try the same work at 0 and at 1 and watch
    # the answer change.
    client = genai.Client(api_key=api_key)
    if photo:
        # A photo of handwritten work: Gemini reads the writing
        # in the image first, then follows the same hint rules.
        image_bytes, image_type = photo
        contents = [
            SKILLARC_INSTRUCTIONS
            + "\n\nThe student work is in the photo. Read the handwriting "
            "carefully, line by line, before you judge it."
            + ("\n\nStudent note:\n" + student_work if student_work else ""),
            types.Part.from_bytes(data=image_bytes, mime_type=image_type),
        ]
    else:
        contents = SKILLARC_INSTRUCTIONS + "\n\nStudent work:\n" + student_work
    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=contents,
        config=types.GenerateContentConfig(temperature=temperature),
    )
    return response.text


# --- The page ---
#
# Dashboard layout (version 3): one wide page, no long scroll.
# Left side is the work: ask Gemini, check the saved label.
# Right side is the dashboard: scoreboard on top, patterns
# under it, both visible without scrolling. The manual form
# and the full table sit below, side by side.

st.set_page_config(page_title="SkillArc tracker", page_icon="📈", layout="wide")

# A little breathing room taken back at the top, so the
# dashboard starts high on the page.
st.markdown(
    """
    <style>
    .block-container { padding-top: 2.4rem; padding-left: 2rem; padding-right: 2rem; }
    html { font-size: 14px; }
    [data-testid="stVerticalBlock"] { gap: 0.55rem; }
    [data-testid="stMetricValue"] { font-size: 1.45rem; }
    [data-testid="stMetricLabel"] { font-size: 0.85rem; }
    [data-testid="stMetric"] {
        background: rgba(120, 140, 180, 0.10);
        border-radius: 10px;
        padding: 0.45rem 0.8rem;
    }
    [data-testid="stProgress"] div[role="progressbar"] > div,
    [data-testid="stProgressBar"] > div {
        background-color: #3fae8a !important;
    }
    [data-testid="stSlider"] div[role="slider"] {
        background-color: #3d6fb4 !important;
        border-color: #3d6fb4 !important;
    }
    button[kind="primary"] {
        background-color: #3d6fb4;
        border-color: #3d6fb4;
        color: #ffffff;
    }
    button[kind="primary"]:hover,
    button[kind="primary"]:active,
    button[kind="primary"]:focus {
        background-color: #2e9e77;
        border-color: #2e9e77;
        color: #ffffff;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def banner(text, kind):
    # Soft coloured strip. Softer than the built in red, so it
    # stays readable, and it works on light and dark pages.
    colours = {
        "pattern": "rgba(214, 90, 90, 0.16)",
        "watch": "rgba(222, 168, 74, 0.16)",
        "new": "rgba(90, 140, 214, 0.16)",
        "focus": "rgba(90, 180, 140, 0.16)",
    }
    st.markdown(
        f'<div style="background:{colours[kind]}; border-radius:8px; '
        f'padding:0.4rem 0.7rem; margin:0.25rem 0;">{text}</div>',
        unsafe_allow_html=True,
    )


def section_title(text, colour, tint):
    # A coloured bar on the left and a soft tint behind the
    # words. Each part of the page gets its own colour:
    # blue for the work, teal for the dashboard, amber for
    # patterns, purple for adding, grey for the table.
    st.markdown(
        f'<div style="border-left:5px solid {colour}; background:{tint}; '
        f'border-radius:6px; padding:0.32rem 0.7rem; margin-bottom:0.45rem; '
        f'font-size:1.08rem; font-weight:700;">{text}</div>',
        unsafe_allow_html=True,
    )


st.markdown("## SkillArc tracker")
st.caption(
    "The Gem forgets. This is the memory: every attempt saved, "
    "patterns flagged, growth on the scoreboard."
)

db = connect()
setup(db)
seed(db)

# The numbers at a glance, across the top.
total_attempts = db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
total_right = db.execute(
    "SELECT COUNT(*) FROM attempts WHERE correct = 1"
).fetchone()[0]
patterns = sum(1 for _, count in get_counts(db) if count >= 3)
students_count = db.execute(
    "SELECT COUNT(DISTINCT student) FROM attempts"
).fetchone()[0]
m1, m2, m3, m4 = st.columns(4)
m1.metric("Attempts saved", total_attempts)
m2.metric(
    "Got right",
    f"{total_right} of {total_attempts}"
    + (f" ({total_right / total_attempts:.0%})" if total_attempts else ""),
)
m3.metric("Patterns flagged", patterns)
m4.metric("Students", students_count)

left, right = st.columns([1.1, 1], gap="large")

with left:
    with st.container(border=True):
        section_title("Ask Gemini for a hint", "#5a8cd6", "rgba(90,140,214,0.12)")
        st.caption("Hint only, never the answer. The attempt saves by itself.")
        flash = st.session_state.pop("flash", None)
        if flash:
            st.success(flash)
        if not GENAI_AVAILABLE:
            st.warning(
                "The Gemini step needs one more install. In Terminal, run: "
                "pip3 install google-genai — then restart the app."
            )
        else:
            api_key = os.environ.get("GEMINI_API_KEY") or ""
            if not api_key:
                api_key = st.text_input(
                    "Gemini API key",
                    type="password",
                    help="Paste your key here. It is only used while the app runs, never saved. Get a free key at https://aistudio.google.com",
                )
            student_work = st.text_area(
                "Student work", placeholder="e.g. d/dx sin(x²) = cos(x²)", height=76
            )
            with st.expander("Or use a photo of the work"):
                # The camera stays off until the user asks for it.
                # It only opens on the button click, and it closes
                # again the moment a photo is taken.
                if st.session_state.get("photo_bytes"):
                    st.image(st.session_state["photo_bytes"], width=260)
                    if st.button("Remove photo"):
                        st.session_state.pop("photo_bytes", None)
                        st.session_state.pop("photo_type", None)
                        st.rerun()
                elif st.session_state.get("camera_open"):
                    camera_photo = st.camera_input("Take a photo")
                    if camera_photo is not None:
                        st.session_state["photo_bytes"] = camera_photo.getvalue()
                        st.session_state["photo_type"] = (
                            camera_photo.type or "image/jpeg"
                        )
                        st.session_state["camera_open"] = False
                        st.rerun()
                    if st.button("Close camera"):
                        st.session_state["camera_open"] = False
                        st.rerun()
                else:
                    if st.button("Open camera"):
                        st.session_state["camera_open"] = True
                        st.rerun()
                uploaded_photo = st.file_uploader(
                    "Or upload a photo", type=["png", "jpg", "jpeg"]
                )
                if uploaded_photo is not None and not st.session_state.get(
                    "photo_bytes"
                ):
                    st.image(uploaded_photo, width=260)
            with st.expander("Hint settings"):
                temperature = st.slider(
                    "Temperature",
                    0.0,
                    1.0,
                    0.0,
                    0.1,
                    help="0 is steady and predictable. 1 is varied and surprising. Try the same work at 0 and at 1 and watch the answer change.",
                )
            if st.button("Get a hint from Gemini", type="primary"):
                if not api_key:
                    st.warning("Add your API key first. Get a free one at https://aistudio.google.com")
                elif (
                    not student_work.strip()
                    and not st.session_state.get("photo_bytes")
                    and uploaded_photo is None
                ):
                    st.warning("Write the student work or add a photo first, so Gemini has something to look at.")
                else:
                    problem_label = student_work.strip() or "photo of student work"
                    photo = None
                    if st.session_state.get("photo_bytes"):
                        photo = (
                            st.session_state["photo_bytes"],
                            st.session_state.get("photo_type", "image/jpeg"),
                        )
                    elif uploaded_photo is not None:
                        photo = (
                            uploaded_photo.getvalue(),
                            uploaded_photo.type or "image/jpeg",
                        )
                    with st.spinner("Asking Gemini..."):
                        try:
                            answer = get_hint(
                                api_key, student_work.strip(), temperature, photo=photo
                            )
                            hint, error, topic = split_hint_and_record(answer)
                            st.session_state["last_hint"] = hint
                            if topic is None and error:
                                # Gemini forgot the topic line. Fall back to
                                # the best guess from the error name.
                                topic = ERROR_TO_TOPIC.get(error)
                            if error:
                                row_id = add_attempt(
                                    db,
                                    "Maya",
                                    problem_label,
                                    error,
                                    topic=topic,
                                    correct=0,
                                    hints_needed=1,
                                )
                                st.session_state["last_saved_id"] = row_id
                                st.session_state["last_saved_error"] = error
                                st.session_state["last_saved_problem"] = problem_label
                                st.session_state["last_saved_topic"] = topic
                                st.session_state["flash"] = f"Saved by itself: {error}."
                            else:
                                # No error means the work was right. A
                                # success is saved too, with its topic, so
                                # the scoreboard sees the win.
                                row_id = add_attempt(
                                    db,
                                    "Maya",
                                    problem_label,
                                    "none — got it right",
                                    topic=topic,
                                    correct=1,
                                    hints_needed=0,
                                )
                                st.session_state["last_saved_id"] = row_id
                                st.session_state["last_saved_error"] = "none — got it right"
                                st.session_state["last_saved_problem"] = problem_label
                                st.session_state["last_saved_topic"] = topic
                                st.session_state["flash"] = "Saved by itself: correct."
                            # Redraw the page, so the numbers at the
                            # top and the dashboard on the right
                            # already include this attempt.
                            st.rerun()
                        except Exception as e:
                            st.error(f"Gemini could not answer: {e}")
            if st.session_state.get("last_hint"):
                st.write(st.session_state["last_hint"])

        # The checker step: if Gemini named the wrong error, fix
        # the last saved row here. The counts move with the fix.
        if st.session_state.get("last_saved_id"):
            st.subheader("Check the saved error")
            st.write(f'Last saved as: {st.session_state["last_saved_error"]}')
            fix_choice = st.selectbox(
                "If that label is wrong, pick the right one:",
                COMMON_ERRORS,
                key="fix_choice",
            )
            c1, c2 = st.columns(2)
            if c1.button("Fix saved error"):
                fix_attempt(db, st.session_state["last_saved_id"], fix_choice)
                st.session_state["last_saved_error"] = fix_choice
                st.session_state["flash"] = f"Fixed. That attempt now counts as: {fix_choice}."
                st.rerun()
            # Signal one, first half: if the student gets it right
            # after this hint, save that success. One hint was
            # needed, and the scoreboard can now see the win.
            if c2.button("They got it right after this hint"):
                add_attempt(
                    db,
                    "Maya",
                    st.session_state.get("last_saved_problem", ""),
                    st.session_state.get("last_saved_error", ""),
                    topic=st.session_state.get("last_saved_topic"),
                    correct=1,
                    hints_needed=1,
                )
                st.session_state["flash"] = "Saved as a success: got it right after 1 hint."
                st.rerun()

    with st.container(border=True):
        section_title("Add an attempt", "#9a7fd4", "rgba(154,127,212,0.12)")
        student = st.text_input("Student", value="Maya")
        problem = st.text_input("Problem", placeholder="e.g. derivative of cos x")
        topic_choice = st.selectbox("Topic", TOPICS)
        result_choice = st.radio(
            "How did it go?",
            ["Got it wrong", "Got it right"],
            horizontal=True,
        )
        hints_needed = st.number_input(
            "Hints needed before getting it right",
            min_value=0,
            max_value=5,
            value=0 if result_choice == "Got it right" else 1,
            help="0 means no hint at all. A student who gets it right only after 3 hints is still struggling, even with no mistake to count.",
        )
        error_choice = None
        error_other = ""
        if result_choice == "Got it wrong":
            # Only ask what went wrong when something went wrong.
            error_choice = st.selectbox("What went wrong?", COMMON_ERRORS)
            if error_choice == "Other (type it below)":
                error_other = st.text_input("Other error", placeholder="e.g. forgot the chain rule")

        if st.button("Save attempt"):
            error = error_other.strip() if error_choice == "Other (type it below)" else error_choice
            if not problem.strip():
                st.warning("Write the problem first, so the row means something later.")
            elif result_choice == "Got it wrong" and not error:
                st.warning("Pick an error, or type one in.")
            else:
                add_attempt(
                    db,
                    student.strip() or "Maya",
                    problem.strip(),
                    error if result_choice == "Got it wrong" else "none — got it right",
                    topic=topic_choice,
                    correct=1 if result_choice == "Got it right" else 0,
                    hints_needed=int(hints_needed),
                )
                st.session_state["flash"] = "Saved."
                st.rerun()

with right:
    with st.container(border=True):
        section_title("Scoreboard", "#3fae8a", "rgba(63,174,138,0.12)")
        students = [row[0] for row in db.execute("SELECT DISTINCT student FROM attempts").fetchall()]
        score_student = st.selectbox("Student", students or ["Maya"])
        board = scoreboard(db, score_student)
        banner(focus_next(board), "focus")
        for topic, total, right_count, share, trend in board:
            st.write(f"**{topic}** — {right_count} right out of {total} ({share:.0%}). {trend}.")
            st.progress(share)
        # Signal one, second half: the average hints on
        # successes. A high number means the student leans on
        # hints even when they get there.
        hint_rows = db.execute(
            "SELECT AVG(hints_needed) FROM attempts WHERE student = ? AND correct = 1",
            (score_student,),
        ).fetchone()[0]
        if hint_rows is None:
            st.write("No successes saved yet, so hints-before-right has nothing to average.")
        else:
            st.write(f"On the work they got right, they needed {hint_rows:.1f} hints on average.")

    with st.container(border=True):
        section_title("What keeps coming back", "#dea84a", "rgba(222,168,74,0.12)")
        shapes = get_error_shapes(db)
        for error, count in get_counts(db):
            problems = shapes.get(error, 1)
            if count >= 3:
                # Three times is the line: "you missed this" has
                # to become "you missed this again".
                banner(f"{error}: {count} times. This is the pattern.", "pattern")
                st.write("This is the tweak they keep missing. This is the knowledge to strengthen.")
            elif count == 2:
                banner(f"{error}: {count} times. Watch this one, it came back.", "watch")
            else:
                banner(f"{error}: {count} time. New so far.", "new")
            if problems >= 2:
                st.caption(f"Same error on {problems} different problems, so it is coming back in new forms.")

    with st.container(border=True):
        section_title("All attempts", "#8a94a6", "rgba(138,148,166,0.12)")
        rows = get_attempts(db)
        st.dataframe(
            [
                {
                    "Student": s,
                    "Problem": p,
                    "Error": e,
                    "Topic": t or "Not tagged yet",
                    "Right?": "Yes" if c else "No",
                    "Hints": h,
                    "Day": d,
                }
                for s, p, e, d, t, c, h in rows
            ],
            width="stretch",
            height=230,
        )
        st.caption("Saved in skillarc_tracker.db, next to this file. The rows stay there. Days are Davidson time.")

db.close()
