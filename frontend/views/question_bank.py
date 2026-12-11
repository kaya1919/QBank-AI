"""Question Bank: find a question, then edit or delete it, or add one by hand."""

from typing import Any

import streamlit as st

from frontend.api_client import ApiClientError, QBankApiClient
from frontend.ui import FORMAT_NAMES, page_head
from frontend.views.common import (
    DIFFICULTIES,
    QUESTION_TYPES,
    api_call,
    flash,
    question_browser,
    show_flash,
    subject_chapter_topic,
)

SECTION_MANAGE = "Browse & manage"
SECTION_ADD = "Add question"
OBJECTIVE_TYPES = {"MCQ"}
ASSERTION_REASON = "AR"
CASE = "CASE"


def _parse_options(raw: str) -> list[str]:
    return [line.strip() for line in raw.splitlines() if line.strip()]


def _parse_scheme(raw: str) -> list[dict[str, Any]] | None:
    """Read marking-scheme lines written as: point | marks."""
    points = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        text, _, marks = line.rpartition("|") if "|" in line else (line, "", "")
        try:
            value = float(marks) if marks.strip() else None
        except ValueError:
            text, value = line, None
        points.append({"point": text.strip(), "marks": value})
    return points or None


def _scheme_text(scheme: list[dict[str, Any]] | None) -> str:
    lines = []
    for point in scheme or []:
        marks = point.get("marks")
        lines.append(
            f"{point.get('point', '')} | {marks:g}" if marks else str(point.get("point", ""))
        )
    return "\n".join(lines)


@st.dialog("Edit question", width="large")
def _edit_dialog(client: QBankApiClient, question: dict[str, Any]) -> None:
    code = st.selectbox(
        "Question type",
        QUESTION_TYPES,
        index=QUESTION_TYPES.index(question["question_type"]),
        format_func=FORMAT_NAMES.get,
        key=f"edit_type_{question['question_id']}",
    )
    topics = api_call(lambda: client.list_topics(chapter_id=question["chapter_id"])) or []
    topic_names = {topic["topic_id"]: topic["topic_name"] for topic in topics}
    topic_ids = list(topic_names)

    with st.form(f"edit_{question['question_id']}"):
        text = st.text_area(
            "Passage" if code == CASE else "Question text",
            value=question["question_text"],
            height=130,
            max_chars=12000,
        )
        first, second = st.columns(2)
        difficulty = first.selectbox(
            "Difficulty",
            DIFFICULTIES,
            index=DIFFICULTIES.index(question["difficulty"]),
            format_func=str.title,
        )
        topic_id = second.selectbox(
            "Topic",
            topic_ids,
            index=topic_ids.index(question["topic_id"])
            if question.get("topic_id") in topic_ids
            else None,
            format_func=topic_names.get,
            placeholder="No topic",
        )
        options_text = ""
        scheme_text = ""
        answer = question["answer"]
        explanation = question.get("explanation") or ""
        parts = question.get("sub_parts") or []
        edited_parts: list[dict[str, Any]] = []

        if code in OBJECTIVE_TYPES:
            options_text = st.text_area(
                "Options, one per line", value="\n".join(question.get("options") or [])
            )
        if code == CASE and parts:
            for index, part in enumerate(parts):
                st.markdown(
                    f"**Part {part.get('label', index + 1)}** ({part.get('marks', '')} marks)"
                )
                part_text = st.text_area(
                    "Sub-question", value=part.get("text", ""), key=f"p_t_{index}"
                )
                part_answer = st.text_input(
                    "Answer", value=part.get("answer", ""), key=f"p_a_{index}"
                )
                edited_parts.append(part | {"text": part_text, "answer": part_answer})
        else:
            if code == ASSERTION_REASON:
                st.caption("Choose one of the four standard options as the correct answer.")
            answer = st.text_area(
                "Correct answer" if code in OBJECTIVE_TYPES else "Answer", value=answer
            )
        if code not in OBJECTIVE_TYPES and code not in {ASSERTION_REASON, CASE}:
            scheme_text = st.text_area(
                "Marking scheme, one point per line, written as: point | marks",
                value=_scheme_text(question.get("marking_scheme")),
            )
        else:
            explanation = st.text_area("Explanation, optional", value=explanation)
        saved = st.form_submit_button("Save changes", key="btn_blue_question_save")

    if saved:
        payload: dict[str, Any] = {
            "question_text": text,
            "question_type": code,
            "difficulty": difficulty,
            "topic_id": topic_id,
            "explanation": explanation or None,
        }
        if code in OBJECTIVE_TYPES:
            payload["options"] = _parse_options(options_text)
        elif code != ASSERTION_REASON:
            payload["options"] = None
        if edited_parts:
            payload["sub_parts"] = edited_parts
            payload["answer"] = "\n".join(
                f"{part.get('label', '')} {part['answer']}" for part in edited_parts
            )
        else:
            payload["answer"] = answer
        if scheme_text:
            payload["marking_scheme"] = _parse_scheme(scheme_text)
        if question["question_type"] != code:
            # The stored marks belong to the old format; let the API apply the new one's.
            payload["marks"] = None
        try:
            client.update_question(question["question_id"], payload)
        except ApiClientError as exc:
            st.error(str(exc))
        else:
            flash("Question saved.")
            st.rerun()


@st.dialog("Please confirm")
def _delete_dialog(client: QBankApiClient, question: dict[str, Any]) -> None:
    st.markdown("Delete this question from the bank? This cannot be undone.")
    delete_col, cancel_col = st.columns(2)
    if delete_col.button("Delete", key="btn_red_question_delete", width="stretch"):
        try:
            client.delete_question(question["question_id"])
        except ApiClientError as exc:
            st.error(str(exc))
        else:
            flash("Question deleted.")
            st.rerun()
    if cancel_col.button("Cancel", key="question_delete_cancel", width="stretch"):
        st.rerun()


def _render_add(client: QBankApiClient) -> None:
    page_head(
        "Add Question",
        "Write a question by hand. Marks follow the chosen type.",
        crumbs=["Dashboard", "Question Bank", "New Question"],
    )
    with st.container(key="card_question_add"):
        _, chapter_id, topic_id = subject_chapter_topic(client, "qa", active_only=True)
        first, second = st.columns(2)
        code = first.selectbox(
            "Question type", QUESTION_TYPES, format_func=FORMAT_NAMES.get, key="qa_type"
        )
        difficulty = second.selectbox(
            "Difficulty", DIFFICULTIES, index=1, format_func=str.title, key="qa_difficulty"
        )
        with st.form("question_add", clear_on_submit=True):
            text = st.text_area(
                "Passage and sub-questions" if code == CASE else "Question text",
                max_chars=12000,
                placeholder=(
                    "Assertion (A): ...\nReason (R): ..." if code == ASSERTION_REASON else None
                ),
            )
            options_text = ""
            if code in OBJECTIVE_TYPES:
                options_text = st.text_area("Options, one per line")
            answer = st.text_area(
                "Correct answer, exactly as written in the options"
                if code in OBJECTIVE_TYPES
                else "Correct answer, copied from a standard option"
                if code == ASSERTION_REASON
                else "Answer",
                max_chars=12000,
            )
            scheme_text = ""
            if code not in OBJECTIVE_TYPES and code not in {ASSERTION_REASON, CASE}:
                scheme_text = st.text_area(
                    "Marking scheme, optional, one point per line, written as: point | marks"
                )
            explanation = st.text_area("Explanation, optional", max_chars=10000)
            added = st.form_submit_button("Add question", key="btn_blue_question_add")
    if added:
        if not chapter_id:
            st.error("Choose a subject and chapter first.")
            return
        payload: dict[str, Any] = {
            "question_text": text,
            "question_type": code,
            "difficulty": difficulty,
            "answer": answer,
            "explanation": explanation or None,
            "chapter_id": chapter_id,
            "topic_id": topic_id,
            "marking_scheme": _parse_scheme(scheme_text),
        }
        if code in OBJECTIVE_TYPES:
            payload["options"] = _parse_options(options_text)
        created = api_call(lambda: client.create_question(payload), "Adding question...")
        if created:
            flash("Question added to the bank.")
            st.rerun()


def _render_manage(client: QBankApiClient) -> None:
    page_head(
        "Question Bank",
        "Find a question, open it, then edit or delete it.",
        crumbs=["Dashboard", "Question Bank"],
    )

    def actions(question: dict[str, Any]) -> None:
        if st.button(
            "Edit",
            key=f"btn_blue_edit_{question['question_id']}",
            icon=":material/edit:",
            width="content",
        ):
            _edit_dialog(client, question)
        if st.button(
            "Delete",
            key=f"btn_red_delete_{question['question_id']}",
            icon=":material/delete:",
            width="content",
        ):
            _delete_dialog(client, question)

    question_browser(
        client, "qb", actions, open_focused=lambda question: _edit_dialog(client, question)
    )


def render(client: QBankApiClient) -> None:
    show_flash()
    if not st.session_state.get("section_question_bank"):
        st.session_state["section_question_bank"] = SECTION_MANAGE
    section = st.segmented_control(
        "Section",
        [SECTION_MANAGE, SECTION_ADD],
        key="section_question_bank",
        required=True,
        label_visibility="collapsed",
    )
    if section == SECTION_ADD:
        _render_add(client)
    else:
        _render_manage(client)
