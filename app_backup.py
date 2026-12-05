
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