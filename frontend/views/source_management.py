"""Source Management: see Coverage, build the Curriculum, review Sources."""

from collections.abc import Callable
from html import escape
from typing import Any

import streamlit as st

from frontend.api_client import ApiClientError, QBankApiClient
from frontend.ui import (
    FORMAT_NAMES,
    banner,
    icon,
    md_safe,
    page_head,
)
from frontend.views.common import (
    CHAPTER_FIELDS,
    PAGE_GENERATOR,
    SECTION_COVERAGE,
    SECTION_CREATE,
    SECTION_SOURCES,
    SUBJECT_FIELDS,
    api_call,
    flash,
    go_to,
    id_select,
    open_academic,
    show_flash,
    subject_text,
)

CLASS_OPTIONS = ["6", "7", "8", "9", "10", "11", "12"]
ENTITIES = ["Subjects", "Chapters", "Topics"]
SINGULAR = {"Subjects": "Subject", "Chapters": "Chapter", "Topics": "Topic"}
LIST_PAGE_SIZE = 25


def _view_key(entity: str) -> str:
    return f"academic_view_{entity}"


def _set_view(entity: str, view: str, record_id: int | None = None) -> None:
    st.session_state[_view_key(entity)] = view
    st.session_state[f"academic_record_{entity}"] = record_id


def _apply_filter(entity: str, **values: Any) -> None:
    st.session_state[f"academic_filter_{entity}"] = values
    st.session_state[f"academic_offset_{entity}"] = 0


@st.dialog("Please confirm")
def _confirm_delete(what: str, name: str, on_delete: Callable[[], None]) -> None:
    st.markdown(f"Delete {what} **{name}**? This cannot be undone.")
    delete_col, cancel_col = st.columns(2)
    if delete_col.button("Delete", key="btn_red_confirm_delete", width="stretch"):
        try:
            on_delete()
        except ApiClientError as exc:
            st.error(str(exc))
        else:
            flash(f"Deleted {name}.")
            st.rerun()
    if cancel_col.button("Cancel", key="confirm_cancel", width="stretch"):
        st.rerun()


def _form_row(label: str) -> Any:
    """A label-left, field-right row, laid out like the reference Add screens."""
    label_col, field_col = st.columns([1, 7])
    label_col.markdown(f'<div class="form-label">{label} :</div>', unsafe_allow_html=True)
    return field_col


def _name_filter(column: Any, entity: str) -> str:
    """A search box that narrows the list as you type."""
    return (
        column.text_input(
            f"Find {entity.lower()}",
            key=f"academic_find_{entity}",
            placeholder=f"Find {entity.lower()} by name…",
            label_visibility="collapsed",
        )
        .strip()
        .casefold()
    )


def _matching(rows: list[dict[str, Any]], field: str, needle: str) -> list[dict[str, Any]]:
    return [row for row in rows if needle in str(row.get(field, "")).casefold()] if needle else rows


def _paged(entity: str, rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    offset_key = f"academic_offset_{entity}"
    offset = int(st.session_state.get(offset_key) or 0)
    if offset >= len(rows):
        offset = 0
    return rows[offset : offset + LIST_PAGE_SIZE], offset


def _pager(entity: str, total: int, offset: int) -> None:
    if total <= LIST_PAGE_SIZE:
        return
    offset_key = f"academic_offset_{entity}"
    previous_col, status_col, next_col = st.columns([1, 2, 1], vertical_alignment="center")
    previous_col.button(
        "‹ Previous",
        key=f"{entity}_previous",
        disabled=offset == 0,
        on_click=lambda: st.session_state.update({offset_key: max(offset - LIST_PAGE_SIZE, 0)}),
    )
    status_col.caption(f"Showing {offset + 1}–{min(offset + LIST_PAGE_SIZE, total)} of {total}")
    next_col.button(
        "Next ›",
        key=f"{entity}_next",
        disabled=offset + LIST_PAGE_SIZE >= total,
        on_click=lambda: st.session_state.update({offset_key: offset + LIST_PAGE_SIZE}),
    )


# --- Grouped lists --------------------------------------------------------------------
# The curriculum lists are grouped under their parent (class, subject or chapter) rather
# than drawn as one wide table: subjects as cards, chapters and topics as rows.

SUBJECT_GRID_COLUMNS = 4
OVERALL_CODE = "__OVERALL__"
AVATAR_COLORS = ["#4f46e5", "#0891b2", "#059669", "#d97706", "#db2777", "#7c3aed", "#2563eb"]


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _counts(*pairs: tuple[int | None, str]) -> str:
    """Counts such as "6 topics · 34 questions", with the numbers in bold."""
    return " · ".join(
        f"<b>{count or 0:,}</b> {escape(word if (count or 0) == 1 else word + 's')}"
        for count, word in pairs
    )


def _by_class(row: dict[str, Any]) -> tuple[int, str]:
    """Groups run class 6 before class 10, then by subject. The sort is stable, so the
    API's order (each record's own order number) holds inside a group."""
    label = str(row.get("subject_label") or f"Class {row.get('class_name', '')}")
    digits = "".join(character for character in label.split("·")[0] if character.isdigit())
    return (int(digits) if digits else 99, label.casefold())


def _by_chapter(row: dict[str, Any]) -> tuple[int, str, str]:
    return (*_by_class(row), str(row.get("chapter_name") or "").casefold())


def _grouped(rows: list[dict[str, Any]], field: str) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(str(row.get(field) or "—"), []).append(row)
    return groups


def _group_head(title: str, note: str, symbol: str) -> None:
    st.markdown(
        f'<div class="cu-group">{icon(symbol)}<b>{escape(title)}</b>'
        f"<span>{escape(note)}</span></div>",
        unsafe_allow_html=True,
    )


def _row_actions(entity: str, record_id: int, name: str, on_delete: Callable[[], None]) -> None:
    with st.container(horizontal=True, key=f"cuact_{entity}_{record_id}", gap="small"):
        st.button(
            ":material/edit:",
            key=f"icon_edit_{entity}_{record_id}",
            help=f"Edit {name}",
            on_click=_set_view,
            args=(entity, "edit", record_id),
        )
        if st.button(
            ":material/delete:", key=f"icon_del_{entity}_{record_id}", help=f"Delete {name}"
        ):
            _confirm_delete(SINGULAR[entity].lower(), name, on_delete)


def _curriculum_row(
    entity: str,
    record: dict[str, Any],
    name: str,
    counts: str,
    tags: str = "",
    actions: Callable[[], None] | None = None,
) -> None:
    """One chapter or topic: its order, name, code and counts, then edit and delete."""
    order = record.get("order_no")
    badge = f'<span class="cu-order">{order}</span>' if order is not None else ""
    if record.get("status") != "ACTIVE":
        tags += '<span class="cu-tag off">Inactive</span>'
    code = record.get("code")
    code_html = f'<span class="cu-code">{escape(code)}</span>' if code else ""
    record_id = record[f"{SINGULAR[entity].lower()}_id"]
    with st.container(key=f"curow_{entity}_{record_id}"):
        main_col, count_col, action_col = st.columns([5, 3, 1.1], vertical_alignment="center")
        main_col.markdown(
            f'<div class="cu-name">{badge}<b title="{escape(name)}">{escape(name)}</b>'
            f"{code_html}{tags}</div>",
            unsafe_allow_html=True,
        )
        count_col.markdown(f'<div class="cu-counts">{counts}</div>', unsafe_allow_html=True)
        with action_col:
            if actions:
                actions()


def _default_topic_note() -> None:
    st.markdown(
        f'<div class="cu-default" title="Every chapter keeps this topic">'
        f"{icon('lock')}Default</div>",
        unsafe_allow_html=True,
    )


def _subject_card(client: QBankApiClient, subject: dict[str, Any]) -> None:
    name = subject["subject_name"]
    color = AVATAR_COLORS[subject["subject_id"] % len(AVATAR_COLORS)]
    initials = "".join(word[0] for word in name.split()[:2]).upper() or "?"
    off = "" if subject["status"] == "ACTIVE" else '<span class="cu-tag off">Inactive</span>'
    code = subject.get("code")
    code_html = f'<span class="cu-code">{escape(code)}</span>' if code else ""
    with st.container(key=f"cusubj_{subject['subject_id']}"):
        st.markdown(
            f'<div class="cu-subj"><span class="cu-avatar" style="--av:{color}">'
            f'{escape(initials)}</span><div><b title="{escape(name)}">{escape(name)}</b>'
            f'<div class="cu-subj-tags">{code_html}{off}</div></div></div>'
            f'<div class="cu-subj-nums"><span><b>{subject.get("chapter_count", 0):,}</b>'
            f"{'chapter' if subject.get('chapter_count') == 1 else 'chapters'}</span>"
            f"<span><b>{subject.get('question_count', 0):,}</b>"
            f"{'question' if subject.get('question_count') == 1 else 'questions'}</span></div>",
            unsafe_allow_html=True,
        )
        _row_actions(
            "Subjects",
            subject["subject_id"],
            name,
            lambda subject_id=subject["subject_id"]: client.delete_subject(subject_id),
        )


# --- Subjects -------------------------------------------------------------------------


def _subjects_list(client: QBankApiClient) -> None:
    page_head("Subjects List", crumbs=["Dashboard", "Subjects"])
    with st.container(key="card_subjects_list"):
        find_col, add_col = st.columns([6, 1.2], vertical_alignment="center")
        needle = _name_filter(find_col, "Subjects")
        add_col.button(
            "Add new",
            key="btn_blue_subject_new",
            width="stretch",
            on_click=_set_view,
            args=("Subjects", "add"),
        )
        subjects = api_call(client.list_subjects)
        if subjects is None:
            return
        if not subjects:
            st.info("No subjects yet. Press Add New to create the first one.")
            return
        subjects = _matching(subjects, "subject_name", needle)
        if not subjects:
            st.caption("No subject matches that name.")
            return
        rows, offset = _paged("Subjects", sorted(subjects, key=_by_class))
        for class_name, members in _grouped(rows, "class_name").items():
            _group_head(f"Class {class_name}", _plural(len(members), "subject"), "school")
            for start in range(0, len(members), SUBJECT_GRID_COLUMNS):
                columns = st.columns(SUBJECT_GRID_COLUMNS)
                for column, subject in zip(
                    columns, members[start : start + SUBJECT_GRID_COLUMNS], strict=False
                ):
                    with column:
                        _subject_card(client, subject)
        _pager("Subjects", len(subjects), offset)


def _subject_add(client: QBankApiClient) -> None:
    page_head("Add Subject", crumbs=["Dashboard", "Subjects", "New Subject"])
    with st.container(key="card_subject_add"), st.form("subject_add", clear_on_submit=True):
        class_name = _form_row("Class").selectbox(
            "Class",
            CLASS_OPTIONS,
            index=None,
            placeholder="Select Class First",
            label_visibility="collapsed",
        )
        subject_name = _form_row("Subject Name").text_input(
            "Subject Name", label_visibility="collapsed", max_chars=100
        )
        add_col, back_col, _ = st.columns([0.6, 0.8, 8])
        added = add_col.form_submit_button("Add", key="btn_blue_subject_add")
        back = back_col.form_submit_button("← Back", key="btn_red_subject_back")
    if back:
        _set_view("Subjects", "list")
        st.rerun()
    if added:
        if not class_name or not subject_name.strip():
            st.error("Choose a class and enter the subject name.")
            return
        created = api_call(
            lambda: client.create_subject({"subject_name": subject_name, "class_name": class_name})
        )
        if created:
            st.session_state["academic_saved_note"] = f"{created['subject_label']} added."
            st.rerun()


def _subject_edit(client: QBankApiClient, subject: dict[str, Any]) -> None:
    page_head("Edit Subject", crumbs=["Dashboard", "Subjects", subject["subject_name"]])
    with st.container(key="card_subject_edit"), st.form("subject_edit"):
        classes = (
            CLASS_OPTIONS
            if subject["class_name"] in CLASS_OPTIONS
            else [subject["class_name"], *CLASS_OPTIONS]
        )
        class_name = _form_row("Class").selectbox(
            "Class",
            classes,
            index=classes.index(subject["class_name"]),
            label_visibility="collapsed",
        )
        subject_name = _form_row("Subject Name").text_input(
            "Subject Name",
            value=subject["subject_name"],
            label_visibility="collapsed",
            max_chars=100,
        )
        code = _form_row("Subject Code").text_input(
            "Subject Code",
            value=subject.get("code") or "",
            label_visibility="collapsed",
            max_chars=64,
        )
        order = _form_row("Subject Order").number_input(
            "Subject Order",
            value=subject.get("order_no"),
            min_value=0,
            step=1,
            label_visibility="collapsed",
        )
        status = _form_row("Status").selectbox(
            "Status",
            ["ACTIVE", "INACTIVE"],
            index=0 if subject["status"] == "ACTIVE" else 1,
            format_func=str.title,
            label_visibility="collapsed",
        )
        save_col, back_col, _ = st.columns([0.8, 0.8, 8])
        saved = save_col.form_submit_button("Save", key="btn_blue_subject_save")
        back = back_col.form_submit_button("← Back", key="btn_red_subject_editback")
    if back:
        _set_view("Subjects", "list")
        st.rerun()
    if saved:
        result = api_call(
            lambda: client.update_subject(
                subject["subject_id"],
                {
                    "subject_name": subject_name,
                    "class_name": class_name,
                    "code": code or None,
                    "order_no": int(order) if order is not None else None,
                    "status": status,
                },
            )
        )
        if result:
            flash(f"{result['subject_label']} saved.")
            _set_view("Subjects", "list")
            st.rerun()


# --- Chapters -------------------------------------------------------------------------


def _chapters_list(client: QBankApiClient) -> None:
    page_head("Chapters List", crumbs=["Dashboard", "Chapters"])
    subjects = api_call(client.list_subjects)
    if subjects is None:
        return
    with st.container(key="card_chapters_list"):
        select_col, find_col, add_col = st.columns([2.6, 2.6, 1.2], vertical_alignment="center")
        with select_col:
            subject_id = id_select(
                "Subject",
                subjects,
                "chapters_filter_subject",
                "All subjects",
                **SUBJECT_FIELDS,
                label_visibility="collapsed",
                on_change=lambda: _apply_filter(
                    "Chapters", subject_id=st.session_state.get("chapters_filter_subject")
                ),
            )
        needle = _name_filter(find_col, "Chapters")
        add_col.button(
            "Add new",
            key="btn_blue_chapter_new",
            width="stretch",
            on_click=_set_view,
            args=("Chapters", "add"),
        )
        del subject_id

        if not subjects:
            st.info("Chapters belong to a subject, so add a subject first.")
            st.button(
                "Add a subject",
                key="btn_blue_chapters_to_subject",
                on_click=open_academic,
                args=("Subjects",),
            )
            return

        applied = st.session_state.get("academic_filter_Chapters") or {}
        chapters = api_call(lambda: client.list_chapters(subject_id=applied.get("subject_id")))
        if chapters is None:
            return
        if not chapters:
            st.info("No chapters to show. Press Add New to create one.")
            return
        chapters = _matching(chapters, "chapter_name", needle)
        if not chapters:
            st.caption("No chapter matches that name.")
            return
        rows, offset = _paged("Chapters", sorted(chapters, key=_by_class))
        for label, members in _grouped(rows, "subject_label").items():
            with st.container(key=f"cugroup_chapters_{members[0]['subject_id']}"):
                _group_head(label, _plural(len(members), "chapter"), "menu_book")
                for chapter in members:
                    _curriculum_row(
                        "Chapters",
                        chapter,
                        chapter["chapter_name"],
                        _counts(
                            (chapter.get("topic_count"), "topic"),
                            (chapter.get("source_count"), "PDF"),
                            (chapter.get("question_count"), "question"),
                        ),
                        actions=lambda chapter=chapter: _row_actions(
                            "Chapters",
                            chapter["chapter_id"],
                            chapter["chapter_name"],
                            lambda: client.delete_chapter(chapter["chapter_id"]),
                        ),
                    )
        _pager("Chapters", len(chapters), offset)


def _chapter_add(client: QBankApiClient) -> None:
    page_head("Add Chapter", crumbs=["Dashboard", "Chapters", "New Chapter"])
    subjects = api_call(lambda: client.list_subjects(active_only=True))
    if subjects is None:
        return
    with st.container(key="card_chapter_add"):
        with _form_row("Subject"):
            subject_id = id_select(
                "Subject",
                subjects,
                "chapter_add_subject",
                "Select Subject First",
                **SUBJECT_FIELDS,
                label_visibility="collapsed",
            )
        with st.form("chapter_add", clear_on_submit=True):
            chapter_name = _form_row("Chapter Name").text_input(
                "Chapter Name", label_visibility="collapsed", max_chars=200
            )
            add_col, back_col, _ = st.columns([0.6, 0.8, 8])
            added = add_col.form_submit_button("Add", key="btn_blue_chapter_add")
            back = back_col.form_submit_button("← Back", key="btn_red_chapter_back")
    if back:
        _set_view("Chapters", "list")
        st.rerun()
    if added:
        if not subject_id or not chapter_name.strip():
            st.error("Choose a subject and enter the chapter name.")
            return
        created = api_call(
            lambda: client.create_chapter({"subject_id": subject_id, "chapter_name": chapter_name})
        )
        if created:
            st.session_state["academic_saved_note"] = (
                f"{created['chapter_name']} added to {created['subject_label']}. "
                "You can add the next chapter right away."
            )
            st.rerun()


def _chapter_edit(client: QBankApiClient, chapter: dict[str, Any]) -> None:
    page_head("Edit Chapter", crumbs=["Dashboard", "Chapters", chapter["chapter_name"]])
    subjects = api_call(client.list_subjects) or []
    subject_names = {subject["subject_id"]: subject_text(subject) for subject in subjects}
    with st.container(key="card_chapter_edit"), st.form("chapter_edit"):
        subject_ids = list(subject_names)
        subject_id = _form_row("Subject").selectbox(
            "Subject",
            subject_ids,
            index=subject_ids.index(chapter["subject_id"])
            if chapter["subject_id"] in subject_ids
            else 0,
            format_func=subject_names.get,
            label_visibility="collapsed",
        )
        chapter_name = _form_row("Chapter Name").text_input(
            "Chapter Name",
            value=chapter["chapter_name"],
            label_visibility="collapsed",
            max_chars=200,
        )
        code = _form_row("Chapter Code").text_input(
            "Chapter Code",
            value=chapter.get("code") or "",
            label_visibility="collapsed",
            max_chars=64,
        )
        order = _form_row("Chapter Order").number_input(
            "Chapter Order",
            value=chapter.get("order_no"),
            min_value=0,
            step=1,
            label_visibility="collapsed",
        )
        status = _form_row("Status").selectbox(
            "Status",
            ["ACTIVE", "INACTIVE"],
            index=0 if chapter["status"] == "ACTIVE" else 1,
            format_func=str.title,
            label_visibility="collapsed",
        )
        save_col, back_col, _ = st.columns([0.8, 0.8, 8])
        saved = save_col.form_submit_button("Save", key="btn_blue_chapter_save")
        back = back_col.form_submit_button("← Back", key="btn_red_chapter_editback")
    if back:
        _set_view("Chapters", "list")
        st.rerun()
    if saved:
        result = api_call(
            lambda: client.update_chapter(
                chapter["chapter_id"],
                {
                    "subject_id": subject_id,
                    "chapter_name": chapter_name,
                    "code": code or None,
                    "order_no": int(order) if order is not None else None,
                    "status": status,
                },
            )
        )
        if result:
            flash(f"{result['chapter_name']} saved.")
            _set_view("Chapters", "list")
            st.rerun()


# --- Topics ---------------------------------------------------------------------------


def _apply_topic_filter() -> None:
    _apply_filter(
        "Topics",
        subject_id=st.session_state.get("topics_filter_subject"),
        chapter_id=st.session_state.get("topics_filter_chapter"),
    )


def _clear_topic_chapter() -> None:
    st.session_state["topics_filter_chapter"] = None
    _apply_topic_filter()


def _topics_list(client: QBankApiClient) -> None:
    page_head("Topics List", crumbs=["Dashboard", "Topics"])
    subjects = api_call(client.list_subjects)
    if subjects is None:
        return
    with st.container(key="card_topics_list"):
        subject_col, chapter_col, find_col, add_col = st.columns(
            [2.2, 2.6, 2.2, 1.2], vertical_alignment="bottom"
        )
        with subject_col:
            subject_id = id_select(
                "SUBJECT",
                subjects,
                "topics_filter_subject",
                "All subjects",
                **SUBJECT_FIELDS,
                on_change=_clear_topic_chapter,
            )
        filter_chapters = (
            api_call(lambda: client.list_chapters(subject_id=subject_id)) or []
            if subject_id
            else []
        )
        with chapter_col:
            id_select(
                "CHAPTER",
                filter_chapters,
                "topics_filter_chapter",
                "All chapters" if subject_id else "Choose a subject first",
                **CHAPTER_FIELDS,
                disabled=not subject_id,
                on_change=_apply_topic_filter,
            )
        with find_col:
            needle = _name_filter(st, "Topics")
        add_col.button(
            "Add new",
            key="btn_blue_topic_new",
            width="stretch",
            on_click=_set_view,
            args=("Topics", "add"),
        )

        applied = st.session_state.get("academic_filter_Topics") or {}
        topics = api_call(
            lambda: client.list_topics(
                chapter_id=applied.get("chapter_id"), subject_id=applied.get("subject_id")
            )
        )
        if topics is None:
            return
        if not topics:
            st.info("No topics to show. Press Add New to create one.")
            return
        topics = _matching(topics, "topic_name", needle)
        if not topics:
            st.caption("No topic matches that name.")
            return
        rows, offset = _paged("Topics", sorted(topics, key=_by_chapter))
        for members in _grouped(rows, "chapter_id").values():
            first = members[0]
            label = (
                f":material/topic: **{md_safe(first['chapter_name'])}** · "
                f"{md_safe(first['subject_label'])} · {_plural(len(members), 'topic')}"
            )
            # Closed until clicked, so a long curriculum stays a short list of chapters.
            with (
                st.container(key=f"cugroup_topics_{first['chapter_id']}"),
                st.expander(label, expanded=False),
            ):
                for topic in members:
                    overall = topic.get("code") == OVERALL_CODE
                    _curriculum_row(
                        "Topics",
                        topic | {"code": None} if overall else topic,
                        topic["topic_name"],
                        _counts((topic.get("question_count"), "question")),
                        tags='<span class="cu-tag whole">Whole chapter</span>' if overall else "",
                        actions=_default_topic_note
                        if overall
                        else lambda topic=topic: _row_actions(
                            "Topics",
                            topic["topic_id"],
                            topic["topic_name"],
                            lambda: client.delete_topic(topic["topic_id"]),
                        ),
                    )
        _pager("Topics", len(topics), offset)


def _clear_add_chapter() -> None:
    st.session_state["topic_add_chapter"] = None


def _topic_add(client: QBankApiClient) -> None:
    page_head("Add Topic", crumbs=["Dashboard", "Topics", "New Topic"])
    subjects = api_call(lambda: client.list_subjects(active_only=True))
    if subjects is None:
        return
    with st.container(key="card_topic_add"):
        with _form_row("Subject"):
            subject_id = id_select(
                "Subject",
                subjects,
                "topic_add_subject",
                "Select Subject First",
                **SUBJECT_FIELDS,
                label_visibility="collapsed",
                on_change=_clear_add_chapter,
            )
        chapters = (
            api_call(lambda: client.list_chapters(subject_id=subject_id, active_only=True)) or []
            if subject_id
            else []
        )
        with _form_row("Chapter"):
            chapter_id = id_select(
                "Chapter",
                chapters,
                "topic_add_chapter",
                "Select Chapter" if subject_id else "Select Subject First",
                **CHAPTER_FIELDS,
                label_visibility="collapsed",
                disabled=not subject_id,
            )
        with st.form("topic_add", clear_on_submit=True):
            topic_name = _form_row("Topic Name").text_input(
                "Topic Name", label_visibility="collapsed", max_chars=200
            )
            add_col, back_col, _ = st.columns([0.6, 0.8, 8])
            added = add_col.form_submit_button("Add", key="btn_blue_topic_add")
            back = back_col.form_submit_button("← Back", key="btn_red_topic_back")
    if back:
        _set_view("Topics", "list")
        st.rerun()
    if added:
        if not chapter_id or not topic_name.strip():
            st.error("Choose a subject and chapter, and enter the topic name.")
            return
        created = api_call(
            lambda: client.create_topic({"chapter_id": chapter_id, "topic_name": topic_name})
        )
        if created:
            st.session_state["academic_saved_note"] = (
                f"{created['topic_name']} added to {created['chapter_name']}. "
                "You can add the next topic right away."
            )
            st.rerun()


def _topic_edit(client: QBankApiClient, topic: dict[str, Any]) -> None:
    page_head("Edit Topic", crumbs=["Dashboard", "Topics", topic["topic_name"]])
    chapters = api_call(lambda: client.list_chapters(subject_id=topic["subject_id"])) or []
    chapter_names = {chapter["chapter_id"]: chapter["chapter_name"] for chapter in chapters}
    with st.container(key="card_topic_edit"), st.form("topic_edit"):
        chapter_ids = list(chapter_names)
        chapter_id = _form_row("Chapter").selectbox(
            "Chapter",
            chapter_ids,
            index=chapter_ids.index(topic["chapter_id"])
            if topic["chapter_id"] in chapter_ids
            else 0,
            format_func=chapter_names.get,
            label_visibility="collapsed",
        )
        topic_name = _form_row("Topic Name").text_input(
            "Topic Name", value=topic["topic_name"], label_visibility="collapsed", max_chars=200
        )
        code = _form_row("Topic Code").text_input(
            "Topic Code", value=topic.get("code") or "", label_visibility="collapsed", max_chars=64
        )
        order = _form_row("Topic Order").number_input(
            "Topic Order",
            value=topic.get("order_no"),
            min_value=0,
            step=1,
            label_visibility="collapsed",
        )
        status = _form_row("Status").selectbox(
            "Status",
            ["ACTIVE", "INACTIVE"],
            index=0 if topic["status"] == "ACTIVE" else 1,
            format_func=str.title,
            label_visibility="collapsed",
        )
        save_col, back_col, _ = st.columns([0.8, 0.8, 8])
        saved = save_col.form_submit_button("Save", key="btn_blue_topic_save")
        back = back_col.form_submit_button("← Back", key="btn_red_topic_editback")
    if back:
        _set_view("Topics", "list")
        st.rerun()
    if saved:
        result = api_call(
            lambda: client.update_topic(
                topic["topic_id"],
                {
                    "chapter_id": chapter_id,
                    "topic_name": topic_name,
                    "code": code or None,
                    "order_no": int(order) if order is not None else None,
                    "status": status,
                },
            )
        )
        if result:
            flash(f"{result['topic_name']} saved.")
            _set_view("Topics", "list")
            st.rerun()


# --- Sections -------------------------------------------------------------------------


def _record_for_edit(client: QBankApiClient, entity: str) -> dict[str, Any] | None:
    record_id = st.session_state.get(f"academic_record_{entity}")
    id_fields = {"Subjects": "subject_id", "Chapters": "chapter_id", "Topics": "topic_id"}
    loaders = {
        "Subjects": client.list_subjects,
        "Chapters": client.list_chapters,
        "Topics": client.list_topics,
    }
    records = api_call(loaders[entity]) or []
    return next((record for record in records if record[id_fields[entity]] == record_id), None)


def _on_entity_change() -> None:
    entity = st.session_state.get("academic_entity")
    st.session_state["academic_entity_saved"] = entity
    if entity:
        _set_view(entity, "list")


ENTITY_ICONS = {"Subjects": "school", "Chapters": "menu_book", "Topics": "topic"}
ENTITY_HINTS = {
    "Subjects": "A subject for each class",
    "Chapters": "Chapters under a subject",
    "Topics": "Topics inside a chapter",
}


def _tile_label(name: str, count: int | None) -> str:
    """Icon and name on the first line, the count and what it holds below."""
    first = f":material/{ENTITY_ICONS[name]}: **{name}**"
    return first if count is None else f"{first}  \n{count:,} · {ENTITY_HINTS[name]}"


def _render_create(client: QBankApiClient) -> None:
    """The curriculum: Subjects › Chapters › Topics, chosen from a row of tiles."""
    if "academic_entity" not in st.session_state:
        st.session_state["academic_entity"] = st.session_state.get(
            "academic_entity_saved", "Subjects"
        )
    stats = api_call(client.stats) or {}
    counts = {
        "Subjects": stats.get("subjects"),
        "Chapters": stats.get("chapters"),
        "Topics": stats.get("topics"),
    }
    with st.container(key="curriculum_tiles"):
        entity = st.radio(
            "Curriculum",
            ENTITIES,
            key="academic_entity",
            horizontal=True,
            label_visibility="collapsed",
            on_change=_on_entity_change,
            format_func=lambda name: _tile_label(name, counts[name]),
        )

    views: dict[str, dict[str, Callable[..., None]]] = {
        "Subjects": {"list": _subjects_list, "add": _subject_add, "edit": _subject_edit},
        "Chapters": {"list": _chapters_list, "add": _chapter_add, "edit": _chapter_edit},
        "Topics": {"list": _topics_list, "add": _topic_add, "edit": _topic_edit},
    }
    with st.container():
        note = st.session_state.pop("academic_saved_note", None)
        if note:
            banner(note)
        view = st.session_state.get(_view_key(entity), "list")
        if view == "edit":
            record = _record_for_edit(client, entity)
            if record is None:
                _set_view(entity, "list")
                views[entity]["list"](client)
            else:
                views[entity]["edit"](client, record)
        else:
            views[entity][view](client)


DIFFICULTY_LABELS = {"EASY": "Easy", "MEDIUM": "Medium", "HARD": "Hard"}
COVERAGE_SHOW = {"all": ":material/list: All topics", "gaps": ":material/error: Gaps only"}
TYPES_SHOWN = 2


def _topic_gaps(topic: dict[str, Any]) -> list[str]:
    """What a topic is missing. The whole-chapter topic and inactive topics have no gaps."""
    if topic["overall"] or topic["status"] != "ACTIVE":
        return []
    if not topic["total"]:
        return ["No questions"]
    return [
        f"No {label}"
        for level, label in DIFFICULTY_LABELS.items()
        if not topic["by_difficulty"].get(level)
    ]


def _chapter_has_gaps(chapter: dict[str, Any], gaps: dict[int, list[str]]) -> bool:
    return (
        not chapter["sources"]
        or not chapter["total"]
        or any(gaps[topic["topic_id"]] for topic in chapter["topics"])
    )


def _generate_state(chapter: dict[str, Any], topic_id: int | None) -> dict[str, Any]:
    """Session values that open the Question Generator on one chapter and topic."""
    return {
        "gen_subject": chapter["subject_id"],
        "gen_subject_saved": chapter["subject_id"],
        "gen_chapter": chapter["chapter_id"],
        "gen_chapter_saved": chapter["chapter_id"],
        "gen_topic": topic_id,
    }


def _difficulty_chips(by_difficulty: dict[str, int]) -> str:
    chips = []
    for level, label in DIFFICULTY_LABELS.items():
        count = by_difficulty.get(level, 0)
        state = "" if count else " zero"
        chips.append(
            f'<span class="cv-d cv-{level.lower()}{state}" title="{label}: {count}">'
            f"<i></i>{label} <b>{count}</b></span>"
        )
    return f'<div class="cv-diff">{"".join(chips)}</div>'


def _type_summary(by_type: dict[str, int]) -> str:
    ranked = sorted(by_type.items(), key=lambda item: -item[1])
    shown = " · ".join(
        f"{escape(FORMAT_NAMES.get(code, code))} <b>{count}</b>"
        for code, count in ranked[:TYPES_SHOWN]
    )
    more = len(ranked) - TYPES_SHOWN
    if more > 0:
        shown += f" <em>+{more} more</em>"
    return f'<div class="cv-types">{shown or "<em>No questions yet</em>"}</div>'


def _difficulty_bar(chapter: dict[str, Any]) -> str:
    total = chapter["total"]
    if not total:
        return '<span class="cv-bar empty"></span>'
    segments = "".join(
        f'<span class="cv-{level.lower()}" style="width:{count / total * 100:.2f}%"></span>'
        for level in DIFFICULTY_LABELS
        if (count := chapter["by_difficulty"].get(level, 0))
    )
    return f'<span class="cv-bar">{segments}</span>'


def _coverage_topic_row(chapter: dict[str, Any], topic: dict[str, Any], gaps: list[str]) -> None:
    active = topic["status"] == "ACTIVE"
    if topic["overall"]:
        tags = '<span class="cv-tag whole">Whole chapter</span>'
    elif not active:
        tags = '<span class="cv-tag off">Inactive</span>'
    elif gaps:
        tags = "".join(f'<span class="cv-tag gap">{escape(gap)}</span>' for gap in gaps)
    else:
        tags = f'<span class="cv-tag ok">{icon("check")}Covered</span>'
    name = escape(topic["topic_name"])
    with st.container(key=f"covrow_{topic['topic_id']}"):
        name_col, diff_col, type_col, action_col = st.columns(
            [2.5, 2.4, 2.1, 1.1], vertical_alignment="center"
        )
        name_col.markdown(
            f'<div class="cv-name" title="{name}">{name}</div><div class="cv-tags">{tags}</div>',
            unsafe_allow_html=True,
        )
        diff_col.markdown(_difficulty_chips(topic["by_difficulty"]), unsafe_allow_html=True)
        type_col.markdown(_type_summary(topic["by_type"]), unsafe_allow_html=True)
        action_col.button(
            "Generate",
            key=f"cov_gen_{topic['topic_id']}",
            icon=":material/auto_awesome:",
            width="stretch",
            disabled=not active,
            help=(
                f"Open the Question Generator on {topic['topic_name']}"
                if active
                else "This topic is inactive. Activate it in Curriculum to generate for it."
            ),
            on_click=go_to,
            args=(PAGE_GENERATOR,),
            kwargs=_generate_state(chapter, topic["topic_id"]),
        )


def _coverage_chapter(chapter: dict[str, Any], gaps: dict[int, list[str]], gaps_only: bool) -> None:
    topics = chapter["topics"]
    gap_topics = [topic for topic in topics if gaps[topic["topic_id"]]]
    shown = gap_topics if gaps_only else topics
    overall = next((topic["topic_id"] for topic in topics if topic["overall"]), None)
    if chapter["sources"]:
        tags = [
            f'<span class="cv-tag pdf">{icon("picture_as_pdf")}'
            f"{_plural(chapter['sources'], 'PDF')}</span>"
        ]
    else:
        tags = ['<span class="cv-tag warn">No PDF yet</span>']
    if gap_topics:
        tags.append(f'<span class="cv-tag gap">{_plural(len(gap_topics), "gap")}</span>')
    if chapter["status"] != "ACTIVE":
        tags.append('<span class="cv-tag off">Inactive</span>')
    with st.container(key=f"covch_{chapter['chapter_id']}"):
        head_col, action_col = st.columns([5, 1.3], vertical_alignment="center")
        head_col.markdown(
            f'<div class="cv-head">{icon("menu_book")}<div class="cv-title">'
            f"<b>{escape(chapter['chapter_name'])}</b>"
            f"<span>{escape(chapter['subject_label'])}</span></div></div>"
            f'<div class="cv-meta"><span class="cv-total"><b>{chapter["total"]:,}</b> '
            f"questions</span>{_difficulty_bar(chapter)}{''.join(tags)}</div>",
            unsafe_allow_html=True,
        )
        action_col.button(
            "Generate",
            key=f"btn_blue_cov_chapter_{chapter['chapter_id']}",
            icon=":material/auto_awesome:",
            width="stretch",
            help="Open the Question Generator on this chapter"
            + ("" if chapter["sources"] else "; submit its PDF there first"),
            on_click=go_to,
            args=(PAGE_GENERATOR,),
            kwargs=_generate_state(chapter, overall),
        )
        if not topics:
            st.caption("No topics yet. Add them in Curriculum.")
            return
        label = _plural(len(topics), "topic")
        if gap_topics:
            label += f" · {len(gap_topics)} need questions"
        with st.expander(label, expanded=gaps_only):
            if not shown:
                st.caption("Every topic here has Easy, Medium and Hard questions.")
            for topic in shown:
                _coverage_topic_row(chapter, topic, gaps[topic["topic_id"]])
            if chapter["without_topic"]:
                st.caption(
                    f"{_plural(chapter['without_topic'], 'more question')} in this chapter "
                    "have no topic."
                )


def _render_coverage(client: QBankApiClient) -> None:
    page_head(
        "Coverage",
        "How many questions each chapter and topic has. Topics with no questions, or none at "
        "one difficulty, are marked; Generate opens the Question Generator on them.",
        crumbs=["Dashboard", "Source Management", "Coverage"],
    )
    subjects = api_call(client.list_subjects)
    if subjects is None:
        return
    if not subjects:
        st.info("No subjects yet. Start in Curriculum.")
        return
    with st.container(key="cov_bar"):
        subject_col, show_col, stats_col = st.columns([2.3, 2.1, 3.4], vertical_alignment="center")
        with subject_col:
            subject_id = id_select(
                "Subject",
                subjects,
                "cov_subject",
                "All subjects",
                **SUBJECT_FIELDS,
                label_visibility="collapsed",
            )
        if not st.session_state.get("cov_show"):
            st.session_state["cov_show"] = "all"
        show = show_col.segmented_control(
            "Show",
            list(COVERAGE_SHOW),
            key="cov_show",
            required=True,
            label_visibility="collapsed",
            format_func=COVERAGE_SHOW.get,
        )
        payload = api_call(lambda: client.coverage(subject_id))
        if payload is None:
            return
        chapters = payload["chapters"]
        gaps = {
            topic["topic_id"]: _topic_gaps(topic)
            for chapter in chapters
            for topic in chapter["topics"]
        }
        countable = [
            topic
            for chapter in chapters
            for topic in chapter["topics"]
            if not topic["overall"] and topic["status"] == "ACTIVE"
        ]
        covered = sum(1 for topic in countable if topic["total"])
        open_gaps = sum(1 for topic in countable if gaps[topic["topic_id"]])
        no_pdf = sum(1 for chapter in chapters if not chapter["sources"])
        stats_col.markdown(
            f'<div class="src-stats cv-stats"><span><b>{covered}</b>of {len(countable)} topics '
            f'have questions</span><span class="gap"><b>{open_gaps}</b>gaps</span>'
            f'<span class="warn"><b>{no_pdf}</b>without a PDF</span></div>',
            unsafe_allow_html=True,
        )
    if not chapters:
        st.info("No chapters yet. Add them in Curriculum.")
        return
    gaps_only = show == "gaps"
    listed = [chapter for chapter in chapters if not gaps_only or _chapter_has_gaps(chapter, gaps)]
    if not listed:
        banner("No gaps: every topic has Easy, Medium and Hard questions.")
        return
    for chapter in listed:
        _coverage_chapter(chapter, gaps, gaps_only)


def _format_size(size_bytes: int | None) -> str:
    if not size_bytes:
        return ""
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.0f} KB"
    return f"{size_bytes / (1024 * 1024):.1f} MB"


SOURCE_GRID_COLUMNS = 3


def _source_card(client: QBankApiClient, source: dict[str, Any]) -> None:
    pages = source.get("page_count")
    facts = " · ".join(
        part
        for part in (
            f"{pages} pages" if pages else "",
            _format_size(source.get("size_bytes")),
            str(source.get("created_at", ""))[:10],
        )
        if part
    )
    name = escape(source["file_name"])
    with st.container(key=f"srccard_{source['source_id']}"):
        st.markdown(
            f'<div class="src-top">{icon("picture_as_pdf")}'
            f'<div class="src-name" title="{name}">{name}</div></div>'
            f'<div class="src-tags"><span>{escape(source["subject_label"])}</span>'
            f"<span>{escape(source['chapter_name'])}</span></div>"
            f'<div class="src-facts">{escape(facts)}</div>',
            unsafe_allow_html=True,
        )
        generate_col, delete_col = st.columns([3, 1])
        generate_col.button(
            "Generate questions",
            key=f"src_generate_{source['source_id']}",
            icon=":material/auto_awesome:",
            width="stretch",
            on_click=go_to,
            args=(PAGE_GENERATOR,),
            kwargs={
                "gen_subject": source["subject_id"],
                "gen_subject_saved": source["subject_id"],
                "gen_chapter": source["chapter_id"],
                "gen_chapter_saved": source["chapter_id"],
            },
        )
        if delete_col.button(
            ":material/delete:",
            key=f"icon_del_source_{source['source_id']}",
            help=f"Delete {source['file_name']}",
            width="stretch",
        ):
            _confirm_delete(
                "source",
                source["file_name"],
                lambda source_id=source["source_id"]: client.delete_source(source_id),
            )


def _render_sources(client: QBankApiClient) -> None:
    page_head(
        "Source PDFs",
        "Every PDF belongs to one subject and chapter. Questions are generated from these.",
        crumbs=["Dashboard", "Source Management", "Sources"],
    )
    sources = api_call(client.list_sources)
    if sources is None:
        return
    pages = sum(source.get("page_count") or 0 for source in sources)
    size = sum(source.get("size_bytes") or 0 for source in sources)
    chapters = len({source["chapter_id"] for source in sources})
    with st.container(key="sources_bar"):
        stats_col, find_col, upload_col = st.columns([3, 2.6, 1.3], vertical_alignment="center")
        stats_col.markdown(
            f'<div class="src-stats"><span><b>{len(sources)}</b> PDFs</span>'
            f"<span><b>{chapters}</b> chapters</span><span><b>{pages:,}</b> pages</span>"
            f"<span><b>{escape(_format_size(size) or '0 KB')}</b></span></div>",
            unsafe_allow_html=True,
        )
        needle = (
            find_col.text_input(
                "Find a PDF",
                key="sources_find",
                placeholder="Find by file, subject or chapter…",
                label_visibility="collapsed",
            )
            .strip()
            .casefold()
        )
        upload_col.button(
            "Submit a PDF",
            key="btn_blue_sources_upload",
            icon=":material/upload_file:",
            width="stretch",
            on_click=go_to,
            args=(PAGE_GENERATOR,),
        )
    if not sources:
        st.info("No source PDFs yet. Submit one from the Question Generator.")
        return
    shown = [
        source
        for source in sources
        if not needle
        or needle
        in " ".join(
            str(source.get(field, "")) for field in ("file_name", "subject_label", "chapter_name")
        ).casefold()
    ]
    if not shown:
        st.caption("No PDF matches that search.")
        return
    for start in range(0, len(shown), SOURCE_GRID_COLUMNS):
        columns = st.columns(SOURCE_GRID_COLUMNS)
        row = shown[start : start + SOURCE_GRID_COLUMNS]
        for column, source in zip(columns, row, strict=False):
            with column:
                _source_card(client, source)


SECTION_LABELS = {
    SECTION_COVERAGE: ":material/grid_view: Coverage",
    SECTION_CREATE: ":material/account_tree: Curriculum",
    SECTION_SOURCES: ":material/picture_as_pdf: Sources",
}


def render(client: QBankApiClient) -> None:
    show_flash()
    if not st.session_state.get("section_source_management"):
        st.session_state["section_source_management"] = SECTION_COVERAGE
    section = st.segmented_control(
        "Section",
        [SECTION_COVERAGE, SECTION_CREATE, SECTION_SOURCES],
        key="section_source_management",
        required=True,
        label_visibility="collapsed",
        format_func=SECTION_LABELS.get,
    )
    if section == SECTION_CREATE:
        _render_create(client)
    elif section == SECTION_SOURCES:
        _render_sources(client)
    else:
        _render_coverage(client)
