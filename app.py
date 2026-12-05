
import streamlit as st
import os
import json
import re
from datetime import datetime
from io import BytesIO
from dotenv import load_dotenv
from pypdf import PdfReader
from google import genai
from google.genai import types
from gtts import gTTS


# =====================================================
# 1. APPLICATION CONFIGURATION
# =====================================================

st.set_page_config(
    page_title="AI Study Agent",
    page_icon="🎓",
    layout="wide"
)

load_dotenv()

API_KEY = os.getenv("GEMINI_API_KEY")

if not API_KEY:
    st.error(
        "Gemini API key not found. Add GEMINI_API_KEY "
        "to your .env file."
    )
    st.stop()

try:
    client = genai.Client(api_key=API_KEY)
except Exception as e:
    st.error(f"Gemini connection error: {e}")
    st.stop()

# If this model is unavailable for your API key,
# replace it with a supported Gemini model name.
MODEL = "gemini-3.5-flash-lite"

# =====================================================
# SUPABASE CONNECTION + STUDENT AUTHENTICATION
# =====================================================

from supabase import create_client

try:
    supabase = create_client(
        st.secrets["SUPABASE_URL"],
        st.secrets["SUPABASE_KEY"]
    )
except Exception as e:
    st.error(f"Supabase connection failed: {e}")
    st.stop()

# Keep the student's login session across Streamlit reruns.
for key, default in {
    "supabase_access_token": None,
    "supabase_refresh_token": None,
    "student_user": None
}.items():
    if key not in st.session_state:
        st.session_state[key] = default

if st.session_state.supabase_access_token and st.session_state.supabase_refresh_token:
    try:
        restored = supabase.auth.set_session(
            st.session_state.supabase_access_token,
            st.session_state.supabase_refresh_token
        )
        st.session_state.student_user = restored.user
    except Exception:
        st.session_state.supabase_access_token = None
        st.session_state.supabase_refresh_token = None
        st.session_state.student_user = None

def save_student_profile(user, full_name):
    profile = {
        "id": str(user.id),
        "full_name": full_name,
        "email": user.email
    }
    supabase.table("student_profiles").upsert(profile).execute()

def show_authentication():
    st.title("🎓 AI Study Agent")
    st.subheader("Student Login / Registration")
    st.write("Create an account or sign in to access your study tools.")

    login_tab, register_tab = st.tabs(["Student Login", "Create Account"])

    with login_tab:
        with st.form("student_login_form"):
            login_email = st.text_input("Email address", key="login_email")
            login_password = st.text_input(
                "Password", type="password", key="login_password"
            )
            login_submit = st.form_submit_button("Login", use_container_width=True)

        if login_submit:
            if not login_email.strip() or not login_password:
                st.warning("Enter your email and password.")
            else:
                try:
                    result = supabase.auth.sign_in_with_password({
                        "email": login_email.strip(),
                        "password": login_password
                    })
                    if result.session:
                        st.session_state.supabase_access_token = result.session.access_token
                        st.session_state.supabase_refresh_token = result.session.refresh_token
                        st.session_state.student_user = result.user
                        st.success("Login successful!")
                        st.rerun()
                    else:
                        st.error("No login session was returned. Check email confirmation settings.")
                except Exception as e:
                    st.error(f"Login failed: {e}")

    with register_tab:
        with st.form("student_registration_form"):
            full_name = st.text_input("Full name", key="register_full_name")
            register_email = st.text_input("Email address", key="register_email")
            register_password = st.text_input(
                "Password (at least 6 characters)",
                type="password",
                key="register_password"
            )
            register_submit = st.form_submit_button(
                "Create Account", use_container_width=True
            )

        if register_submit:
            if not full_name.strip() or not register_email.strip() or not register_password:
                st.warning("Complete all fields.")
            elif len(register_password) < 6:
                st.warning("Use a password with at least 6 characters.")
            else:
                try:
                    result = supabase.auth.sign_up({
                        "email": register_email.strip(),
                        "password": register_password
                    })
                    if result.user and result.session:
                        save_student_profile(result.user, full_name.strip())
                        st.session_state.supabase_access_token = result.session.access_token
                        st.session_state.supabase_refresh_token = result.session.refresh_token
                        st.session_state.student_user = result.user
                        st.success("Account created successfully!")
                        st.rerun()
                    elif result.user:
                        st.success(
                            "Account created. Confirm your email, then return and log in."
                        )
                    else:
                        st.error("Registration did not return a user. Please try again.")
                except Exception as e:
                    st.error(f"Registration failed: {e}")

    return st.session_state.student_user is not None

if not show_authentication():
    st.stop()

current_user = st.session_state.student_user
st.sidebar.success(f"Signed in: {current_user.email}")
if st.sidebar.button("Logout", key="student_logout_button"):
    try:
        supabase.auth.sign_out()
    except Exception:
        pass
    st.session_state.supabase_access_token = None
    st.session_state.supabase_refresh_token = None
    st.session_state.student_user = None
    st.rerun()

PROGRESS_FILE = "progress.json"


# =====================================================
# 2. GEMINI AI FUNCTION
# =====================================================

def ask_gemini(prompt):
    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=prompt
        )

        if response.text:
            return response.text

        return "The AI did not return any text."

    except Exception as e:
        return f"AI Error: {str(e)}"


# =====================================================
# 3. PDF EXTRACTION
# =====================================================

def extract_pdf(uploaded_file):
    reader = PdfReader(uploaded_file)
    text = ""

    for page in reader.pages:
        page_text = page.extract_text()

        if page_text:
            text += page_text + "\n"

    return text


# =====================================================
# 4. PROGRESS MANAGEMENT
# =====================================================

def load_progress():
    default_data = {
        "activities": [],
        "total_activities": 0
    }

    if not os.path.exists(PROGRESS_FILE):
        return default_data

    try:
        with open(PROGRESS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        if not isinstance(data, dict):
            return default_data

        if not isinstance(data.get("activities"), list):
            data["activities"] = []

        data.setdefault(
            "total_activities",
            len(data["activities"])
        )

        return data

    except (json.JSONDecodeError, OSError):
        return default_data


def save_progress(data):
    try:
        with open(PROGRESS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)
    except OSError as e:
        st.error(f"Could not save progress: {e}")


def record_activity(activity):
    data = load_progress()

    data["total_activities"] = (
        data.get("total_activities", 0) + 1
    )

    data["activities"].append({
        "activity": activity,
        "date": datetime.now().strftime("%d-%m-%Y %H:%M")
    })

    save_progress(data)


# =====================================================
# 5. SESSION STATE
# =====================================================

defaults = {
    "pdf_text": "",
    "pdf_name": "",
    "quiz_questions": [],
    "quiz_score": None,
    "quiz_submitted": False,
    "chat_history": [],
    "learning_path": "",
    "coding_result": "",
    "project_result": "",
    "resume_result": "",
    "voice_answer": "",
    "study_plan": "",
    "notes": "",
    "interview_result": "",
    "exam_result": "",
    "question_paper_result": "",
    "handwritten_notes": "",
    "flashcard_result": "",
    "performance_result": ""
}

for key, value in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value


# =====================================================
# 6. SIDEBAR
# =====================================================

st.sidebar.title("🎓 AI Study Agent")

st.sidebar.write(
    "Your personal AI learning assistant."
)

st.sidebar.divider()

st.sidebar.subheader("📊 Quick Statistics")

progress_data = load_progress()

st.sidebar.metric(
    "Total Activities",
    progress_data.get("total_activities", 0)
)

st.sidebar.caption(
    "Your activity history is stored locally."
)

st.sidebar.divider()

st.sidebar.info(
    "20 learning tools in one application."
)


# =====================================================
# 7. MAIN HEADER
# =====================================================

st.title("🎓 AI STUDY AGENT")
st.subheader("Your Personal AI Learning Assistant")

st.write(
    "Learn smarter with AI-powered study tools, "
    "exam preparation, coding help and performance analysis."
)

st.divider()


# =====================================================
# 8. CREATE 20 TABS
# =====================================================

tabs = st.tabs([
    "📄 PDF Q&A",
    "📝 PDF Summarizer",
    "❓ MCQ Quiz",
    "📊 Dashboard",
    "📅 Study Timetable",
    "📒 Notes Generator",
    "💡 Doubt Solver",
    "🎤 Voice Tutor",
    "🔊 Text to Speech",
    "🤖 AI Chatbot",
    "🛤️ Learning Path",
    "💻 Coding Assistant",
    "🚀 Project Generator",
    "📄 Resume Builder",
    "🎯 Interview Preparation",
    "🎓 Exam Preparation",
    "📑 Question Paper Solver",
    "✍️ Handwritten Notes",
    "🃏 Flashcard Generator",
    "📈 Performance Analyzer"
])


# =====================================================
# FEATURE 1: PDF QUESTION ANSWERING
# =====================================================

with tabs[0]:

    st.header("📄 Ask Questions from PDF")

    uploaded_file = st.file_uploader(
        "Upload your PDF",
        type=["pdf"],
        key="pdf_qa_upload"
    )

    if uploaded_file:
        if (
            st.session_state.pdf_name != uploaded_file.name
            or not st.session_state.pdf_text
        ):
            try:
                st.session_state.pdf_text = extract_pdf(
                    uploaded_file
                )
                st.session_state.pdf_name = uploaded_file.name
                record_activity("PDF uploaded")
            except Exception as e:
                st.error(f"PDF error: {e}")

        if st.session_state.pdf_text:
            st.success("PDF uploaded successfully.")

            question = st.text_input(
                "Ask your question",
                key="pdf_question"
            )

            if st.button("Get Answer", key="pdf_answer_button"):
                if question.strip():
                    prompt = f"""
Answer the student's question using the PDF.

PDF CONTENT:
{st.session_state.pdf_text[:30000]}

QUESTION:
{question}

Use simple English and explain step by step.
If the answer is not in the PDF, say so.
"""

                    with st.spinner("Finding answer..."):
                        answer = ask_gemini(prompt)

                    st.markdown("### Answer")
                    st.write(answer)
                    record_activity("PDF question answered")
                else:
                    st.warning("Enter a question.")


# =====================================================
# FEATURE 2: PDF SUMMARIZER
# =====================================================

with tabs[1]:

    st.header("📝 PDF Summarizer")

    if st.session_state.pdf_text:
        st.success(
            f"Using uploaded PDF: {st.session_state.pdf_name}"
        )

        if st.button("Summarize PDF"):
            prompt = f"""
Summarize this study material.

Include:
1. Introduction
2. Important concepts
3. Definitions
4. Important formulas
5. Applications
6. Exam points
7. Final summary

Use simple English.

PDF:
{st.session_state.pdf_text[:30000]}
"""

            with st.spinner("Summarizing PDF..."):
                result = ask_gemini(prompt)

            st.markdown(result)
            record_activity("PDF summarized")

            st.download_button(
                "Download Summary",
                data=result,
                file_name="pdf_summary.txt"
            )

    else:
        st.info(
            "Upload a PDF in the PDF Q&A tab first."
        )


# =====================================================
# FEATURE 3: AI MCQ QUIZ
# =====================================================

with tabs[2]:

    st.header("❓ AI MCQ Quiz Generator")

    quiz_topic = st.text_input(
        "Enter quiz topic",
        placeholder="Example: Digital Electronics",
        key="quiz_topic"
    )

    quiz_count = st.slider(
        "Number of questions",
        5, 20, 5,
        key="quiz_count"
    )

    if st.button("Generate Quiz"):

        if not quiz_topic.strip():
            st.warning("Enter a topic.")

        else:
            prompt = f"""
Generate exactly {quiz_count} multiple-choice questions
about {quiz_topic}.

Return ONLY valid JSON in this format:

[
 {{
  "question": "Question text",
  "options": ["A", "B", "C", "D"],
  "answer": "A",
  "explanation": "Explanation"
 }}
]

The answer must exactly match one of the options.
Do not use Markdown fences.
"""

            with st.spinner("Generating quiz..."):
                result = ask_gemini(prompt)

            try:
                match = re.search(
                    r"\[.*\]",
                    result,
                    re.DOTALL
                )

                if not match:
                    raise ValueError("No JSON quiz found.")

                questions = json.loads(match.group())

                if not isinstance(questions, list) or not questions:
                    raise ValueError("Invalid quiz format.")

                for q in questions:
                    if (
                        not isinstance(q, dict)
                        or not q.get("question")
                        or not isinstance(q.get("options"), list)
                        or len(q["options"]) < 2
                        or q.get("answer") not in q["options"]
                    ):
                        raise ValueError("Invalid question format.")

                st.session_state.quiz_questions = questions
                st.session_state.quiz_score = None
                st.session_state.quiz_submitted = False

                record_activity("MCQ quiz generated")

            except Exception as e:
                st.error(
                    f"Could not create quiz. Try again. Details: {e}"
                )

    if st.session_state.quiz_questions:

        st.subheader("Your Quiz")

        if not st.session_state.quiz_submitted:

            with st.form("quiz_form"):

                answers = []

                for i, q in enumerate(
                    st.session_state.quiz_questions
                ):
                    st.write(
                        f"**Q{i + 1}. {q['question']}**"
                    )

                    selected = st.radio(
                        "Choose an answer",
                        q["options"],
                        key=f"quiz_answer_{i}",
                        index=None
                    )

                    answers.append(selected)

                submitted = st.form_submit_button(
                    "Submit Quiz"
                )

            if submitted:

                score = 0

                for i, q in enumerate(
                    st.session_state.quiz_questions
                ):
                    if answers[i] == q["answer"]:
                        score += 1

                st.session_state.quiz_score = score
                st.session_state.quiz_submitted = True

                # Save quiz result to the signed-in student's cloud record.
                try:
                    supabase.table("quiz_results").insert({
                        "student_id": str(st.session_state.student_user.id),
                        "subject": st.session_state.get("quiz_topic", "General"),
                        "score": int(score),
                        "total_questions": int(len(st.session_state.quiz_questions))
                    }).execute()
                except Exception as e:
                    st.warning(f"Quiz completed, but cloud result could not be saved: {e}")

                record_activity("MCQ quiz completed")
                st.rerun()

        else:

            score = st.session_state.quiz_score
            total = len(st.session_state.quiz_questions)

            st.success(f"Your score: {score}/{total}")

            for i, q in enumerate(
                st.session_state.quiz_questions
            ):
                st.write(f"**Q{i + 1}. {q['question']}**")
                st.write(f"Correct answer: {q['answer']}")
                st.write(
                    f"Explanation: {q.get('explanation', '')}"
                )

            if st.button("Start New Quiz"):
                st.session_state.quiz_questions = []
                st.session_state.quiz_score = None
                st.session_state.quiz_submitted = False
                st.rerun()


# =====================================================
# FEATURE 4: STUDENT DASHBOARD
# =====================================================

with tabs[3]:

    st.header("📊 Student Dashboard")

    data = load_progress()

    activities = data.get("activities", [])
    total = data.get("total_activities", len(activities))

    col1, col2, col3 = st.columns(3)

    col1.metric("Total Activities", total)
    col2.metric("Recorded Activities", len(activities))
    col3.metric(
        "Recent Activities",
        len(activities[-7:])
    )

    st.subheader("Recent Activity")

    if activities:
        for item in reversed(activities[-15:]):
            st.write(
                f"• {item.get('activity', 'Activity')} "
                f"— {item.get('date', '')}"
            )
    else:
        st.info("No activities recorded yet.")


# =====================================================
# FEATURE 5: AI STUDY TIMETABLE
# =====================================================

with tabs[4]:

    st.header("📅 AI Study Timetable Generator")

    subjects = st.text_area(
        "Enter your subjects",
        placeholder="Digital Electronics, VLSI, Signals..."
    )

    hours = st.number_input(
        "Daily study hours",
        min_value=1,
        max_value=18,
        value=5
    )

    days = st.slider(
        "Plan duration in days",
        1, 30, 7
    )

    goal = st.text_input(
        "Your study goal",
        placeholder="Example: Prepare for GATE ECE"
    )

    if st.button("Generate Study Timetable"):

        if not subjects.strip():
            st.warning("Enter your subjects.")

        else:
            prompt = f"""
Create a practical study timetable.

Subjects: {subjects}
Daily study hours: {hours}
Duration: {days} days
Goal: {goal}

Include:
- Daily schedule
- Subject allocation
- Breaks
- Revision
- Practice questions
- Weekly self-test

Use a clear table.
"""

            with st.spinner("Creating timetable..."):
                result = ask_gemini(prompt)

            st.session_state.study_plan = result
            record_activity("Study timetable generated")

    if st.session_state.study_plan:
        st.markdown(st.session_state.study_plan)

        st.download_button(
            "Download Timetable",
            data=st.session_state.study_plan,
            file_name="study_timetable.txt"
        )


# =====================================================
# FEATURE 6: AI NOTES GENERATOR
# =====================================================

with tabs[5]:

    st.header("📒 AI Notes Generator")

    note_subject = st.text_input(
        "Subject",
        key="note_subject"
    )

    note_topic = st.text_input(
        "Topic",
        key="note_topic"
    )

    note_type = st.selectbox(
        "Notes type",
        [
            "Short notes",
            "Detailed notes",
            "Exam-oriented notes",
            "Beginner-friendly notes"
        ],
        key="note_type"
    )

    if st.button("Generate Notes"):

        if not note_subject.strip() or not note_topic.strip():
            st.warning("Enter subject and topic.")

        else:
            prompt = f"""
Create student notes.

Subject: {note_subject}
Topic: {note_topic}
Style: {note_type}

Include:
- Introduction
- Definitions
- Explanation
- Important points
- Formulas
- Applications
- Examples
- Exam questions

Use simple English.
"""

            with st.spinner("Generating notes..."):
                result = ask_gemini(prompt)

            st.session_state.notes = result
            record_activity("Study notes generated")

    if st.session_state.notes:
        st.markdown(st.session_state.notes)

        st.download_button(
            "Download Notes",
            data=st.session_state.notes,
            file_name="study_notes.txt"
        )


# =====================================================
# FEATURE 7: AI DOUBT SOLVER
# =====================================================

with tabs[6]:

    st.header("💡 AI Doubt Solver")

    doubt = st.text_area(
        "Enter your doubt",
        placeholder="Explain the concept or problem..."
    )

    doubt_subject = st.text_input(
        "Subject (optional)",
        key="doubt_subject"
    )

    if st.button("Solve My Doubt"):

        if not doubt.strip():
            st.warning("Enter your doubt.")

        else:
            prompt = f"""
You are a friendly engineering teacher.

Subject: {doubt_subject}

Student doubt:
{doubt}

Explain:
1. Basic concept
2. Step-by-step solution
3. Example
4. Important points
5. Common mistakes

Use simple English.
"""

            with st.spinner("Solving doubt..."):
                result = ask_gemini(prompt)

            st.markdown(result)
            record_activity("Doubt solved")


# =====================================================
# FEATURE 8: AI VOICE TUTOR
# =====================================================

with tabs[7]:

    st.header("🎤 AI Voice Tutor")

    st.write(
        "Record your question and let the AI try to understand it."
    )

    audio_file = st.audio_input(
        "Record your question",
        key="voice_recording"
    )

    if audio_file:

        st.audio(audio_file)

        if st.button("Ask AI Using My Voice"):

            try:
                audio_bytes = audio_file.getvalue()

                prompt_parts = [
                    "Listen to this student's audio question. "
                    "Understand the question and answer it in "
                    "simple English, step by step.",
                    types.Part.from_bytes(
                        data=audio_bytes,
                        mime_type=audio_file.type or "audio/wav"
                    )
                ]

                with st.spinner("Listening and preparing answer..."):
                    response = client.models.generate_content(
                        model=MODEL,
                        contents=prompt_parts
                    )

                voice_answer = (
                    response.text
                    if response.text
                    else "No answer returned."
                )

                st.session_state.voice_answer = voice_answer
                record_activity("Voice tutor used")

            except Exception as e:
                st.error(f"Voice tutor error: {e}")

    if st.session_state.voice_answer:
        st.subheader("AI Voice Tutor Answer")
        st.write(st.session_state.voice_answer)


# =====================================================
# FEATURE 9: AI TEXT TO SPEECH
# =====================================================

with tabs[8]:

    st.header("🔊 AI Text-to-Speech")

    speech_text = st.text_area(
        "Enter text to convert into speech",
        key="speech_text"
    )

    language = st.selectbox(
        "Choose language",
        [
            "English",
            "Hindi"
        ]
    )

    if st.button("Convert Text to Speech"):

        if not speech_text.strip():
            st.warning("Enter some text.")

        else:
            try:
                language_code = (
                    "en" if language == "English" else "hi"
                )

                audio_buffer = BytesIO()

                tts = gTTS(
                    text=speech_text,
                    lang=language_code
                )

                tts.write_to_fp(audio_buffer)
                audio_buffer.seek(0)

                st.audio(audio_buffer, format="audio/mp3")

                st.download_button(
                    "Download MP3",
                    data=audio_buffer.getvalue(),
                    file_name="study_audio.mp3",
                    mime="audio/mpeg"
                )

                record_activity("Text to speech used")

            except Exception as e:
                st.error(f"Speech error: {e}")


# =====================================================
# FEATURE 10: AI STUDY CHATBOT
# =====================================================

with tabs[9]:

    st.header("🤖 AI Study Chatbot")

    for message in st.session_state.chat_history:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    user_message = st.chat_input(
        "Ask your study question..."
    )

    if user_message:

        st.session_state.chat_history.append({
            "role": "user",
            "content": user_message
        })

        with st.chat_message("user"):
            st.markdown(user_message)

        conversation = []

        for message in st.session_state.chat_history[-20:]:
            conversation.append(
                f"{message['role'].upper()}: {message['content']}"
            )

        prompt = f"""
You are an AI Study Assistant.

Help the student with learning, engineering,
programming, mathematics and exam preparation.

Conversation:
{chr(10).join(conversation)}

Give a clear and helpful answer.
"""

        with st.chat_message("assistant"):

            with st.spinner("Thinking..."):
                answer = ask_gemini(prompt)

            st.markdown(answer)

        st.session_state.chat_history.append({
            "role": "assistant",
            "content": answer
        })

        record_activity("AI chatbot used")

    if st.button("Clear Chat History"):
        st.session_state.chat_history = []
        st.rerun()


# =====================================================
# FEATURE 11: AI PERSONALIZED LEARNING PATH
# =====================================================

with tabs[10]:

    st.header("🛤️ AI Personalized Learning Path")

    career = st.selectbox(
        "Choose your learning goal",
        [
            "VLSI Design",
            "RTL Design",
            "Verilog",
            "Embedded Systems",
            "Artificial Intelligence",
            "Python Programming",
            "GATE ECE",
            "Other"
        ]
    )

    current_level = st.selectbox(
        "Your current level",
        [
            "Beginner",
            "Intermediate",
            "Advanced"
        ]
    )

    duration = st.selectbox(
        "Available learning duration",
        [
            "1 Month",
            "3 Months",
            "6 Months",
            "1 Year"
        ]
    )

    if st.button("Create My Learning Path"):

        prompt = f"""
Create a personalized learning roadmap.

Goal: {career}
Current level: {current_level}
Duration: {duration}

Include:
1. Prerequisites
2. Topics in order
3. Weekly learning schedule
4. Practical projects
5. Free learning resources to look for
6. Practice tasks
7. Assessment plan
8. Career preparation

Use simple English.
"""

        with st.spinner("Creating learning path..."):
            result = ask_gemini(prompt)

        st.session_state.learning_path = result
        record_activity("Learning path created")

    if st.session_state.learning_path:
        st.markdown(st.session_state.learning_path)

        st.download_button(
            "Download Learning Path",
            data=st.session_state.learning_path,
            file_name="learning_path.txt"
        )


# =====================================================
# FEATURE 12: AI CODING ASSISTANT
# =====================================================

with tabs[11]:

    st.header("💻 AI Coding Assistant")

    language = st.selectbox(
        "Programming language",
        [
            "Python",
            "Verilog",
            "VHDL",
            "C",
            "C++"
        ]
    )

    coding_task = st.selectbox(
        "Choose task",
        [
            "Generate Code",
            "Explain Code",
            "Debug Code",
            "Write Testbench",
            "Practice Questions"
        ]
    )

    code_input = st.text_area(
        "Enter your code or requirements",
        height=180
    )

    if st.button("Run AI Coding Assistant"):

        if not code_input.strip():
            st.warning("Enter code or requirements.")

        else:
            prompt = f"""
You are an experienced programming teacher.

Language: {language}
Task: {coding_task}

Student input:
{code_input}

Give a correct, beginner-friendly response.

For debugging, identify the error and provide corrected code.
For Verilog and VHDL, explain the hardware behavior.
For testbenches, include suitable test cases.
"""

            with st.spinner("Working on your code..."):
                result = ask_gemini(prompt)

            st.session_state.coding_result = result
            record_activity("Coding assistant used")

    if st.session_state.coding_result:
        st.markdown(st.session_state.coding_result)

        st.download_button(
            "Download Coding Result",
            data=st.session_state.coding_result,
            file_name="coding_result.txt"
        )


# =====================================================
# FEATURE 13: AI ENGINEERING PROJECT GENERATOR
# =====================================================

with tabs[12]:

    st.header("🚀 AI Engineering Project Generator")

    project_area = st.selectbox(
        "Choose project area",
        [
            "VLSI",
            "Digital Electronics",
            "Embedded Systems",
            "IoT",
            "Python and AI",
            "Communication Systems",
            "General ECE"
        ]
    )

    project_level = st.selectbox(
        "Project difficulty",
        [
            "Beginner",
            "Intermediate",
            "Advanced"
        ]
    )

    budget = st.text_input(
        "Your budget",
        placeholder="Example: Under ₹2000"
    )

    if st.button("Generate Engineering Project"):

        prompt = f"""
Suggest a practical engineering project.

Area: {project_area}
Difficulty: {project_level}
Budget: {budget or "Low budget"}

Include:
1. Project title
2. Problem statement
3. Objectives
4. Components and tools
5. Working principle
6. Block diagram in text
7. Step-by-step implementation
8. Expected output
9. Applications
10. Future improvements

Do not invent component prices.
"""

        with st.spinner("Generating project..."):
            result = ask_gemini(prompt)

        st.session_state.project_result = result
        record_activity("Project generated")

    if st.session_state.project_result:
        st.markdown(st.session_state.project_result)

        st.download_button(
            "Download Project",
            data=st.session_state.project_result,
            file_name="engineering_project.txt"
        )


# =====================================================
# FEATURE 14: AI RESUME BUILDER
# =====================================================

with tabs[13]:

    st.header("📄 AI Resume Builder")

    name = st.text_input("Full Name", key="resume_name")
    email = st.text_input("Email", key="resume_email")
    phone = st.text_input("Phone Number", key="resume_phone")

    education = st.text_area(
        "Education",
        placeholder="Degree, college, year, marks..."
    )

    skills = st.text_area(
        "Technical Skills",
        placeholder="Python, Verilog, Digital Electronics..."
    )

    projects = st.text_area(
        "Projects",
        placeholder="Describe your academic projects..."
    )

    experience = st.text_area(
        "Internship or Experience",
        placeholder="Add experience or write Fresher."
    )

    objective = st.text_area(
        "Career Objective",
        placeholder="Your career goal..."
    )

    if st.button("Generate My Resume"):

        if not name.strip() or not education.strip():
            st.warning("Enter your name and education.")

        else:
            prompt = f"""
Create a professional fresher resume.

Name: {name}
Email: {email}
Phone: {phone}
Education: {education}
Skills: {skills}
Projects: {projects}
Experience: {experience}
Career Objective: {objective}

Use a clean ATS-friendly format.
Do not invent qualifications or achievements.
Use professional language.
"""

            with st.spinner("Building resume..."):
                result = ask_gemini(prompt)

            st.session_state.resume_result = result
            record_activity("Resume generated")

    if st.session_state.resume_result:
        st.markdown(st.session_state.resume_result)

        st.download_button(
            "Download Resume",
            data=st.session_state.resume_result,
            file_name="student_resume.txt"
        )


# =====================================================
# FEATURE 15: AI INTERVIEW PREPARATION
# =====================================================

with tabs[14]:

    st.header("🎯 AI Interview Preparation")

    interview_category = st.selectbox(
        "Interview category",
        [
            "VLSI",
            "Verilog",
            "Digital Electronics",
            "ECE Technical",
            "HR",
            "Python"
        ]
    )

    interview_level = st.selectbox(
        "Difficulty",
        [
            "Beginner",
            "Intermediate",
            "Advanced"
        ]
    )

    interview_mode = st.selectbox(
        "Preparation mode",
        [
            "Questions and Answers",
            "Mock Interview Questions",
            "Answer Evaluation"
        ]
    )

    interview_answer = ""

    if interview_mode == "Answer Evaluation":
        interview_answer = st.text_area(
            "Enter the interview question and your answer",
            placeholder="Question: What is Verilog?\nMy answer: ..."
        )

    if st.button("Start Interview Preparation"):

        if interview_mode == "Answer Evaluation":
            if not interview_answer.strip():
                st.warning("Enter your question and answer.")
            else:
                prompt = f"""
Evaluate this student's interview response.

Category: {interview_category}
Difficulty: {interview_level}

Student response:
{interview_answer}

Provide:
1. Score out of 10
2. Correct points
3. Missing points
4. Mistakes
5. Improved answer
6. Tips
"""
                with st.spinner("Evaluating answer..."):
                    result = ask_gemini(prompt)

                st.session_state.interview_result = result
                record_activity("Interview answer evaluated")

        else:
            prompt = f"""
Prepare an interview session.

Category: {interview_category}
Difficulty: {interview_level}
Mode: {interview_mode}

Generate 10 relevant interview questions.
For each question give a clear answer and explanation.
For mock interview questions, also give a suggested answer
after each question so the student can practice.
"""

            with st.spinner("Preparing interview..."):
                result = ask_gemini(prompt)

            st.session_state.interview_result = result
            record_activity("Interview preparation used")

    if st.session_state.interview_result:
        st.markdown(st.session_state.interview_result)

        st.download_button(
            "Download Interview Preparation",
            data=st.session_state.interview_result,
            file_name="interview_preparation.txt"
        )


# =====================================================
# FEATURE 16: AI EXAM PREPARATION
# =====================================================

with tabs[15]:

    st.header("🎓 AI Exam Preparation")

    exam_type = st.selectbox(
        "Choose examination",
        [
            "BTech ECE Semester",
            "GATE ECE",
            "Diploma ECE",
            "Other"
        ]
    )

    exam_subject = st.text_input(
        "Subject name",
        key="exam_subject"
    )

    unit = st.selectbox(
        "Choose unit",
        [
            "Unit 1",
            "Unit 2",
            "Unit 3",
            "Unit 4",
            "Unit 5",
            "All Units"
        ]
    )

    exam_task = st.selectbox(
        "Preparation type",
        [
            "Important Questions",
            "2 Mark Questions",
            "5 Mark Questions",
            "10 Mark Questions",
            "MCQ Questions",
            "Exam Notes",
            "Mock Examination",
            "Previous Paper Analysis"
        ]
    )

    question_paper_text = st.text_area(
        "Paste previous question paper (optional)",
        key="exam_paper_text"
    )

    if st.button("Prepare My Exam"):

        if not exam_subject.strip():
            st.warning("Enter a subject.")
        else:
            prompt = f"""
Act as an experienced examination teacher.

Exam: {exam_type}
Subject: {exam_subject}
Unit: {unit}
Task: {exam_task}

Question paper:
{question_paper_text}

Provide accurate and useful exam preparation material.

Use clear headings, simple explanations,
formulas and examples where appropriate.

Do not claim that questions are guaranteed to appear.
"""

            with st.spinner("Preparing exam material..."):
                result = ask_gemini(prompt)

            st.session_state.exam_result = result
            record_activity("Exam preparation used")

    if st.session_state.exam_result:
        st.markdown(st.session_state.exam_result)

        st.download_button(
            "Download Exam Material",
            data=st.session_state.exam_result,
            file_name="exam_preparation.txt"
        )


# =====================================================
# FEATURE 17: AI QUESTION PAPER SOLVER
# =====================================================

with tabs[16]:

    st.header("📑 AI Question Paper Solver")

    uploaded_paper = st.file_uploader(
        "Upload Question Paper PDF",
        type=["pdf"],
        key="question_paper_pdf"
    )

    paper_subject = st.text_input(
        "Subject name",
        key="question_paper_subject"
    )

    answer_style = st.selectbox(
        "Answer style",
        [
            "Simple explanation",
            "Exam-oriented answers",
            "Detailed step-by-step solutions"
        ]
    )

    solve_option = st.selectbox(
        "Choose questions",
        [
            "Solve all questions",
            "Solve important questions",
            "Solve selected questions"
        ]
    )

    selected_questions = ""

    if solve_option == "Solve selected questions":
        selected_questions = st.text_input(
            "Enter question numbers"
        )

    if st.button("Solve Question Paper"):

        if uploaded_paper is None:
            st.warning("Upload a PDF.")

        elif not paper_subject.strip():
            st.warning("Enter subject name.")

        else:
            try:
                with st.spinner("Reading question paper..."):
                    paper_text = extract_pdf(uploaded_paper)

                if not paper_text.strip():
                    st.error(
                        "No readable text found. "
                        "Scanned PDFs need OCR."
                    )

                else:
                    prompt = f"""
You are an experienced engineering professor.

Subject: {paper_subject}
Answer style: {answer_style}
Selection: {solve_option}
Selected question numbers: {selected_questions}

Question paper:
{paper_text[:30000]}

Instructions:
1. Preserve question numbering.
2. Give step-by-step solutions.
3. Explain formulas and calculations.
4. Include exam-important points.
5. Describe circuit diagrams in text.
6. Do not invent missing information.
"""

                    result = ask_gemini(prompt)

                    st.session_state.question_paper_result = result
                    record_activity("Question paper solved")

            except Exception as e:
                st.error(f"Question paper error: {e}")

    if st.session_state.question_paper_result:
        st.markdown(
            st.session_state.question_paper_result
        )

        st.download_button(
            "Download Solutions",
            data=st.session_state.question_paper_result,
            file_name="question_paper_solutions.txt"
        )


# =====================================================
# FEATURE 18: AI HANDWRITTEN-STYLE NOTES
# =====================================================

with tabs[17]:

    st.header("✍️ AI Handwritten-Style Notes Generator")

    st.info(
        "This generates organized classroom-style text notes, "
        "not an actual handwritten image."
    )

    hand_subject = st.text_input(
        "Subject",
        key="hand_subject"
    )

    hand_topic = st.text_input(
        "Topic",
        key="hand_topic"
    )

    hand_style = st.selectbox(
        "Notes style",
        [
            "Short revision notes",
            "Detailed classroom notes",
            "Exam-oriented notes",
            "Beginner-friendly notes"
        ]
    )

    include_diagrams = st.checkbox(
        "Include text-based diagrams",
        value=True
    )

    if st.button("Generate Handwritten-Style Notes"):

        if not hand_subject.strip() or not hand_topic.strip():
            st.warning("Enter subject and topic.")

        else:
            prompt = f"""
Create organized classroom-style study notes.

Subject: {hand_subject}
Topic: {hand_topic}
Style: {hand_style}
Include text diagrams: {include_diagrams}

Include:
- Definitions
- Explanations
- Formulas
- Examples
- Applications
- Important exam points
- Short revision summary

Use simple English and clear headings.
"""

            with st.spinner("Generating notes..."):
                result = ask_gemini(prompt)

            st.session_state.handwritten_notes = result
            record_activity("Handwritten-style notes generated")

    if st.session_state.handwritten_notes:
        st.markdown(st.session_state.handwritten_notes)

        st.download_button(
            "Download Notes",
            data=st.session_state.handwritten_notes,
            file_name="classroom_style_notes.txt"
        )


# =====================================================
# FEATURE 19: AI FLASHCARD GENERATOR
# =====================================================

with tabs[18]:

    st.header("🃏 AI Flashcard Generator")

    flash_subject = st.text_input(
        "Subject",
        key="flash_subject"
    )

    flash_topic = st.text_input(
        "Topic",
        key="flash_topic"
    )

    flash_count = st.slider(
        "Number of flashcards",
        5, 30, 10
    )

    flash_level = st.selectbox(
        "Difficulty",
        [
            "Beginner",
            "Intermediate",
            "Advanced"
        ],
        key="flashcard_difficulty_level"
    )

    if st.button("Generate Flashcards"):

        if not flash_subject.strip() or not flash_topic.strip():
            st.warning("Enter subject and topic.")

        else:
            prompt = f"""
Create exactly {flash_count} useful study flashcards.

Subject: {flash_subject}
Topic: {flash_topic}
Difficulty: {flash_level}

For each flashcard include:
Question:
Answer:

Use simple English.
Cover important definitions, concepts and formulas.
Number every flashcard.
"""

            with st.spinner("Creating flashcards..."):
                result = ask_gemini(prompt)

            st.session_state.flashcard_result = result
            record_activity("Flashcards generated")

    if st.session_state.flashcard_result:
        st.markdown(st.session_state.flashcard_result)

        st.download_button(
            "Download Flashcards",
            data=st.session_state.flashcard_result,
            file_name="ai_flashcards.txt"
        )


# =====================================================
# FEATURE 20: AI PROGRESS AND PERFORMANCE ANALYZER
# =====================================================

with tabs[19]:

    st.header("📈 AI Progress & Performance Analyzer")

    data = load_progress()

    activities = data.get("activities", [])
    total_activities = data.get(
        "total_activities",
        len(activities)
    )

    col1, col2 = st.columns(2)

    col1.metric(
        "Total Activities",
        total_activities
    )

    col2.metric(
        "Recent Activities",
        len(activities[-7:])
    )

    st.subheader("Recent Study Activities")

    if activities:
        for item in reversed(activities[-10:]):
            st.write(
                f"• {item.get('activity', 'Study activity')} "
                f"— {item.get('date', 'Date unavailable')}"
            )
    else:
        st.info("No study activities recorded yet.")

    st.divider()

    st.subheader("Enter Your Exam Scores")

    scores = st.text_area(
        "Subject-wise marks",
        placeholder=(
            "Digital Electronics: 75/100\n"
            "Signals and Systems: 60/100\n"
            "VLSI: 85/100"
        )
    )

    goals = st.text_area(
        "Your study goals",
        placeholder="Example: Prepare for GATE ECE."
    )

    if st.button("Analyze My Performance"):

        activity_summary = "\n".join(
            [
                f"{item.get('activity', 'Activity')} - "
                f"{item.get('date', 'Unknown date')}"
                for item in activities[-30:]
            ]
        )

        prompt = f"""
You are a student performance analyst.

Total recorded activities: {total_activities}

Recent activities:
{activity_summary or "No activities recorded."}

Subject-wise exam scores:
{scores or "No scores provided."}

Student goals:
{goals or "No goals provided."}

Prepare a report with:
1. Overall study progress
2. Strong subjects or skills based on evidence
3. Weak subjects or skills, if identifiable
4. Study consistency
5. Areas for improvement
6. A practical 7-day improvement plan
7. Exam preparation recommendations
8. Encouraging final feedback

Do not invent marks or achievements.
Mention if information is insufficient.
Use simple English.
"""

        with st.spinner("Analyzing performance..."):
            result = ask_gemini(prompt)

        st.session_state.performance_result = result
        record_activity("Performance analyzed")

    if st.session_state.performance_result:
        st.subheader("Your Performance Report")

        st.markdown(
            st.session_state.performance_result
        )

        st.download_button(
            "Download Performance Report",
            data=st.session_state.performance_result,
            file_name="student_performance_report.txt"
        )


# =====================================================
# FOOTER
# =====================================================

st.divider()

st.markdown(
    """
    <div style="text-align:center;">
        <h4>🎓 AI Study Agent V1.0</h4>
        <p>Learn • Practice • Improve • Achieve</p>
        <p>Powered by Streamlit and Google Gemini</p>
    </div>
    """,
    unsafe_allow_html=True
)
