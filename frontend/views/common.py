"""Navigation, API access and the question browser shared across pages."""

import os
from collections.abc import Callable
from html import escape
from typing import Any

import streamlit as st

from frontend.api_client import ApiClientError, QBankApiClient
from frontend.excel_export import XLSX_MIME, file_name, questions_workbook
from frontend.ui import FORMAT_NAMES, icon, md_safe, question_body

PAGE_DASHBOARD = "dashboard"
PAGE_SOURCES = "source-management"
PAGE_BANK = "question-bank"
PAGE_GENERATOR = "question-generator"
SECTION_COVERAGE = "Coverage"
SECTION_CREATE = "Create"
SECTION_SOURCES = "Sources"
PAGE_SIZE = 20
# A bank search exported to Excel is fetched in pages of this size, up to EXPORT_LIMIT rows.
EXPORT_PAGE_SIZE = 200
EXPORT_LIMIT = 5000

DIFFICULTIES = ["EASY", "MEDIUM", "HARD"]
# How a search can be ordered; the keys are the API's sort values.
SORT_OPTIONS = {
    "newest": "Newest first",
    "oldest": "Oldest first",
    "easy_first": "Easy to hard",
    "hard_first": "Hard to easy",
    "marks_low": "Marks: low to high",
    "marks_high": "Marks: high to low",
    "type": "Question type",
    "chapter": "Chapter order",
}
DIFFICULTY_BADGE = {"EASY": "green", "MEDIUM": "orange", "HARD": "red"}
QUESTION_TYPES = list(FORMAT_NAMES)


@st.cache_resource
def _shared_client(base_url: str) -> QBankApiClient:
    return QBankApiClient(base_url)


def get_client() -> QBankApiClient:
    return _shared_client(os.getenv("QBANK_API_URL", "http://127.0.0.1:8000"))


@st.cache_data(max_entries=500, show_spinner=False)
def _image(base_url: str, sha256: str) -> bytes:
    return _shared_client(base_url).image(sha256)


def image_bytes(sha256: str) -> bytes | None:
    """A question figure's PNG, or None if it cannot be fetched. Figures never change, so each
    one is fetched once per server process; a failure is not remembered."""
    try:
        return _image(get_client().base_url, sha256)
    except ApiClientError:
        return None


DEFAULT_USD_TO_INR = 88.0


def rupees(usd: Any, client: QBankApiClient | None = None) -> str:
    """Show a cost in rupees. Costs are stored in US dollars, as Google prices them; the rate
    comes from USD_TO_INR in the backend's .env, fetched once per session."""
    if "usd_to_inr" not in st.session_state:
        rate = DEFAULT_USD_TO_INR
        try:
            rate = float((client or get_client()).generator_status().get("usd_to_inr") or rate)
        except Exception:  # noqa: BLE001 - a display rate must never break a page
            pass
        st.session_state["usd_to_inr"] = rate
    value = float(usd or 0) * st.session_state["usd_to_inr"]
    # Most runs cost under a rupee, so small amounts keep three decimals.
    return f"₹{value:,.2f}" if value >= 1 else f"₹{value:.3f}"


def api_call(loader: Callable[[], Any], spinner: str | None = None) -> Any | None:
    """Run an API call and show any failure in place. Returns None if it failed."""
    try:
        if spinner:
            with st.spinner(spinner):
                return loader()
        return loader()
    except ApiClientError as exc:
        st.error(str(exc))
        return None


def go_to(page: str, **state: Any) -> None:
    """Button callback: switch page, optionally setting session values for the page opened.

    A question opened from another page ("Edit in Question Bank") is opened for that visit
    only: leaving the page forgets it, so coming back later shows every question closed."""
    st.session_state.pop("qb_focus", None)
    st.session_state["page"] = page
    for key, value in state.items():
        st.session_state[key] = value


def open_academic(entity: str, **state: Any) -> None:
    """Button callback: jump straight to Source Management > Create for one academic list."""
    go_to(
        PAGE_SOURCES,
        section_source_management=SECTION_CREATE,
        academic_entity=entity,
        academic_entity_saved=entity,
        **state,
    )


def flash(message: str) -> None:
    st.session_state["flash_message"] = message


def show_flash() -> None:
    message = st.session_state.pop("flash_message", None)
    if message:
        st.toast(message)


def id_select(
    label: str,
    records: list[dict[str, Any]],
    key: str,
    placeholder: str,
    *,
    id_field: str,
    text: Callable[[dict[str, Any]], str],
    disabled: bool = False,
    on_change: Callable[[], None] | None = None,
    label_visibility: str = "visible",
) -> int | None:
    """A dropdown whose value is a record's number, such as its subject_id, shown by name."""
    names = {record[id_field]: text(record) for record in records}
    # A stale id, such as one from a parent that has since changed, must not linger.
    if key in st.session_state and st.session_state[key] not in names:
        st.session_state[key] = None
    return st.selectbox(
        label,
        list(names),
        index=None,
        format_func=names.get,
        key=key,
        placeholder=placeholder,
        disabled=disabled,
        on_change=on_change,
        label_visibility=label_visibility,
    )


def subject_text(record: dict[str, Any]) -> str:
    return str(record.get("subject_label") or record.get("subject_name", ""))


def chapter_text(record: dict[str, Any]) -> str:
    return str(record.get("chapter_name", ""))


def topic_text(record: dict[str, Any]) -> str:
    return str(record.get("topic_name", ""))


SUBJECT_FIELDS: dict[str, Any] = {"id_field": "subject_id", "text": subject_text}
CHAPTER_FIELDS: dict[str, Any] = {"id_field": "chapter_id", "text": chapter_text}
TOPIC_FIELDS: dict[str, Any] = {"id_field": "topic_id", "text": topic_text}


def _clear_keys(*keys: str) -> None:
    for key in keys:
        st.session_state[key] = None


def subject_chapter_topic(
    client: QBankApiClient,
    prefix: str,
    *,
    numbered: bool = False,
    active_only: bool = False,
    with_topic: bool = True,
    columns: list[Any] | None = None,
    compact: bool = False,
) -> tuple[int | None, int | None, int | None]:
    """Linked dropdowns: choosing a subject loads its chapters, a chapter loads its topics.

    `compact` hides the labels and uses short placeholders, for a row of filter pills drawn
    into the caller's own `columns`.
    """
    visibility = "collapsed" if compact else "visible"
    subject_key, chapter_key, topic_key = (
        f"{prefix}_subject",
        f"{prefix}_chapter",
        f"{prefix}_topic",
    )
    subjects = api_call(lambda: client.list_subjects(active_only=active_only)) or []

    columns = columns or st.columns([1, 1.45, 1.45] if with_topic else [1, 1.4])
    with columns[0]:
        subject_id = id_select(
            "1. Subject:" if numbered else "Subject",
            subjects,
            subject_key,
            "Subject" if compact else "Select Subject",
            **SUBJECT_FIELDS,
            on_change=lambda: _clear_keys(chapter_key, topic_key),
            label_visibility=visibility,
        )
    chapters = (
        api_call(lambda: client.list_chapters(subject_id=subject_id, active_only=active_only)) or []
        if subject_id
        else []
    )
    with columns[1]:
        chapter_id = id_select(
            "2. Chapter:" if numbered else "Chapter",
            chapters,
            chapter_key,
            "Chapter" if compact else "Select Chapter" if subject_id else "Select Subject First",
            **CHAPTER_FIELDS,
            disabled=not subject_id,
            on_change=lambda: _clear_keys(topic_key),
            label_visibility=visibility,
        )
    topic_id = None
    if with_topic:
        topics = (
            api_call(lambda: client.list_topics(chapter_id=chapter_id, active_only=active_only))
            or []
            if chapter_id
            else []
        )
        with columns[2]:
            topic_id = id_select(
                "3. Topic:" if numbered else "Topic",
                topics,
                topic_key,
                "Topic" if compact else "Select Topic" if chapter_id else "Select Chapter First",
                **TOPIC_FIELDS,
                disabled=not chapter_id,
                label_visibility=visibility,
            )
    return subject_id, chapter_id, topic_id


def clear_browser_state(scope: str) -> None:
    for name in ("subject", "chapter", "topic", "type", "difficulty"):
        st.session_state[f"{scope}_{name}"] = None
    st.session_state[f"{scope}_text"] = ""
    st.session_state[f"{scope}_applied"] = {}
    st.session_state[f"{scope}_offset"] = 0


def _apply_browser_filters(scope: str) -> None:
    st.session_state[f"{scope}_applied"] = {
        "subject_id": st.session_state.get(f"{scope}_subject"),
        "chapter_id": st.session_state.get(f"{scope}_chapter"),
        "topic_id": st.session_state.get(f"{scope}_topic"),
        "question_type": st.session_state.get(f"{scope}_type"),
        "difficulty": st.session_state.get(f"{scope}_difficulty"),
        "search": (st.session_state.get(f"{scope}_text") or "").strip() or None,
    }
    st.session_state[f"{scope}_offset"] = 0


def _restore_browser_widgets(scope: str) -> None:
    """Streamlit forgets a widget's value while its page is hidden. Restore the last search."""
    applied = st.session_state.get(f"{scope}_applied") or {}
    for name, field in {
        "subject": "subject_id",
        "chapter": "chapter_id",
        "topic": "topic_id",
        "type": "question_type",
        "difficulty": "difficulty",
        "text": "search",
    }.items():
        key = f"{scope}_{name}"
        if key not in st.session_state and applied.get(field):
            st.session_state[key] = applied[field]


def preset_browser(scope: str, **filters: Any) -> None:
    """Fill in a browser's filters from another page and run that search on arrival."""
    clear_browser_state(scope)
    field_to_widget = {
        "subject_id": "subject",
        "chapter_id": "chapter",
        "topic_id": "topic",
        "question_type": "type",
        "difficulty": "difficulty",
        "search": "text",
    }
    for field, value in filters.items():
        if value and field in field_to_widget:
            st.session_state[f"{scope}_{field_to_widget[field]}"] = value
    st.session_state[f"{scope}_applied"] = {
        field: value for field, value in filters.items() if value
    }


def _short_type(code: str) -> str:
    """ "SA (3 marks)" becomes "Short answer": the marks have their own badge in the list."""
    names = {"SA": "Short answer", "LA": "Long answer"}
    name = FORMAT_NAMES.get(code, code)
    base = name.split(" (")[0]
    return names.get(base, base)


def _export_details(applied: dict[str, Any], first: dict[str, Any]) -> tuple[str, list[str]]:
    """A title and filter lines for an exported search, named after what was searched."""
    if applied.get("topic_id"):
        title = f"{first.get('chapter_name', '')} › {first.get('topic_name', '')}"
    elif applied.get("chapter_id"):
        title = str(first.get("chapter_name", ""))
    elif applied.get("subject_id"):
        title = str(first.get("subject_label", ""))
    else:
        title = "Question Bank"
    lines = []
    if applied.get("subject_id"):
        lines.append(f"Subject: {first.get('subject_label', '')}")
    if applied.get("chapter_id"):
        lines.append(f"Chapter: {first.get('chapter_name', '')}")
    if applied.get("topic_id"):
        lines.append(f"Topic: {first.get('topic_name', '')}")
    if applied.get("question_type"):
        lines.append(
            f"Type: {FORMAT_NAMES.get(applied['question_type'], applied['question_type'])}"
        )
    if applied.get("difficulty"):
        lines.append(f"Difficulty: {str(applied['difficulty']).title()}")
    if applied.get("search"):
        lines.append(f"Text contains: {applied['search']}")
    return title, lines


def _excel_export(client: QBankApiClient, scope: str, applied: dict[str, Any], total: int) -> None:
    """Export every question matching the applied search, not only the page on screen.

    Fetching can mean many pages, so it happens on request and is kept until the search
    changes.
    """
    signature = repr(sorted(applied.items())) + f"|{total}"
    cache_key = f"{scope}_excel"
    cached = st.session_state.get(cache_key)
    if cached and cached.get("signature") == signature:
        st.download_button(
            "Download Excel",
            data=cached["data"],
            file_name=cached["file_name"],
            mime=XLSX_MIME,
            key=f"btn_blue_{scope}_excel_download",
            icon=":material/download:",
            width="stretch",
        )
        return
    count = min(total, EXPORT_LIMIT)
    if not st.button(
        f"Export {count:,} to Excel",
        key=f"btn_cyan_{scope}_excel",
        icon=":material/table_view:",
        width="stretch",
        help="Every question matching this search, with answers, marking schemes and a "
        "difficulty summary.",
    ):
        return
    items: list[dict[str, Any]] = []
    with st.spinner(f"Collecting {count:,} questions..."):
        while len(items) < count:
            page = api_call(
                lambda: client.search_questions(
                    limit=EXPORT_PAGE_SIZE, offset=len(items), **applied
                )
            )
            if not page or not page.get("items"):
                break
            items.extend(page["items"])
    items = items[:count]
    if not items:
        return
    title, lines = _export_details(applied, items[0])
    if total > EXPORT_LIMIT:
        lines.append(f"First {EXPORT_LIMIT:,} of {total:,} matching questions")
    st.session_state[cache_key] = {
        "signature": signature,
        "data": questions_workbook(items, title=title, details=lines, image_loader=image_bytes),
        "file_name": file_name(title.replace("›", " "), "questions"),
    }
    st.rerun()


@st.dialog("Question", width="large")
def view_question(question: dict[str, Any]) -> None:
    """The whole question, its figure and its answer, in a pop-up over the list."""
    where = " › ".join(
        str(part)
        for part in (
            question.get("subject_label"),
            question.get("chapter_name"),
            question.get("topic_name") or "No topic",
        )
        if part
    )
    st.caption(where)
    question_body(question, image_loader=image_bytes)


def _question_card(
    question: dict[str, Any],
    number: int,
    scope: str,
    actions: Callable[[dict[str, Any]], None],
) -> None:
    """One question as a compact card: what kind it is, the start of its text, a thumbnail of
    its figure, where it is from, and buttons. The whole question opens in a pop-up."""
    code = str(question.get("question_type", ""))
    difficulty = str(question.get("difficulty", "")).upper() or "NONE"
    marks = question.get("marks")
    question_id = question.get("question_id")
    pills = [
        f'<span class="qc-num">#{number:02d}</span>',
        f'<span class="qc-pill qc-{difficulty.lower()}"><i></i>{escape(difficulty.title())}</span>',
        f'<span class="qc-pill qc-type">{escape(_short_type(code))}</span>',
        f'<span class="qc-pill">{escape(str(marks))} mark{"" if marks == 1 else "s"}</span>',
    ]
    if question.get("images"):
        pills.append(f'<span class="qc-pill qc-fig">{icon("image")}Figure</span>')
    level = question.get("cognitive_level")
    if level:
        level_text = str(level).title().replace("Analyzing", "Analysing")
        pills.append(f'<span class="qc-level">{escape(level_text)}</span>')
    where = " › ".join(
        escape(str(part))
        for part in (
            question.get("chapter_name"),
            question.get("topic_name") or "No topic",
        )
        if part
    )
    subject = escape(str(question.get("subject_label") or ""))
    with st.container(key=f"qcard_{difficulty.lower()}_{scope}_{question_id}"):
        st.markdown(f'<div class="qc-head">{"".join(pills)}</div>', unsafe_allow_html=True)
        with st.container(horizontal=True, gap="medium", key=f"qbody_{scope}_{question_id}"):
            with st.container(key=f"qtext_{scope}_{question_id}"):
                st.markdown(md_safe(question.get("question_text")))
            images = question.get("images") or []
            thumbnail = image_bytes(images[0]["sha256"]) if images else None
            if thumbnail:
                st.image(thumbnail, width=110)
        with st.container(
            horizontal=True,
            vertical_alignment="center",
            gap="small",
            key=f"qfoot_{scope}_{question_id}",
        ):
            st.markdown(
                f'<div class="qc-where" title="{subject} › {where}">{icon("folder")}'
                f"<span>{subject}</span><b>{where}</b></div>",
                unsafe_allow_html=True,
                width="stretch",
            )
            if st.button(
                "View",
                key=f"view_{scope}_{question_id}",
                icon=":material/visibility:",
                width="content",
            ):
                view_question(question)
            actions(question)


def question_browser(
    client: QBankApiClient,
    scope: str,
    actions: Callable[[dict[str, Any]], None],
    open_focused: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    """Search the bank. Filters apply on Search Questions, and Total reflects what is applied.

    `actions` adds a card's buttons; they sit in one row, so it must not use columns.
    A question sent here from another page ("Edit in Question Bank") is opened once with
    `open_focused`, or else shown in the question pop-up."""
    _restore_browser_widgets(scope)
    # A search bar with filter pills under it. The labels stay for screen readers and tests
    # but are hidden; each pill's placeholder names what it filters.
    with st.container(key=f"finder_{scope}"):
        with st.container(key=f"searchbar_{scope}"):
            text_col, search_col = st.columns([5, 1.05], vertical_alignment="center", gap="small")
            text_col.text_input(
                "Question text contains:",
                key=f"{scope}_text",
                placeholder="Search questions by their text…",
                label_visibility="collapsed",
            )
            search_col.button(
                "Search Questions",
                key=f"btn_cyan_{scope}_search",
                icon=":material/search:",
                width="stretch",
                on_click=_apply_browser_filters,
                args=(scope,),
            )
        with st.container(key=f"pills_{scope}"):
            columns = st.columns(
                [1.35, 1.75, 1.15, 1, 1, 0.6], vertical_alignment="center", gap="small"
            )
            subject_chapter_topic(client, scope, numbered=True, columns=columns[:3], compact=True)
            columns[3].selectbox(
                "Type:",
                QUESTION_TYPES,
                index=None,
                format_func=FORMAT_NAMES.get,
                key=f"{scope}_type",
                placeholder="Type",
                label_visibility="collapsed",
            )
            columns[4].selectbox(
                "Difficulty:",
                DIFFICULTIES,
                index=None,
                format_func=str.title,
                key=f"{scope}_difficulty",
                placeholder="Difficulty",
                label_visibility="collapsed",
            )
            columns[5].button(
                "Clear",
                key=f"link_{scope}_clear",
                icon=":material/close:",
                on_click=clear_browser_state,
                args=(scope,),
            )

    applied = st.session_state.get(f"{scope}_applied") or {}
    sort_key = f"{scope}_sort"
    if st.session_state.get(sort_key) not in SORT_OPTIONS:
        st.session_state[sort_key] = "newest"
    # The search plus its order: both the page and the Excel export follow it.
    query = applied | {"sort": st.session_state[sort_key]}
    offset = int(st.session_state.get(f"{scope}_offset") or 0)
    page = api_call(lambda: client.search_questions(limit=PAGE_SIZE, offset=offset, **query))
    if page is None:
        return
    total = int(page.get("total", 0))
    scope_text = "matching your search" if any(applied.values()) else "in the bank"
    showing = f"Showing {offset + 1}–{min(offset + PAGE_SIZE, total)}" if total > PAGE_SIZE else ""
    bar_col, sort_col, layout_col, export_col = st.columns(
        [3.2, 1.55, 0.95, 1.3], vertical_alignment="center", gap="small"
    )
    with sort_col, st.container(key=f"sort_{scope}"):
        st.selectbox(
            "Sort by",
            list(SORT_OPTIONS),
            key=sort_key,
            format_func=SORT_OPTIONS.get,
            label_visibility="collapsed",
            # A new order starts again from the first page.
            on_change=lambda: st.session_state.update({f"{scope}_offset": 0}),
        )
    bar_col.markdown(
        f'<div class="results-bar"><div class="total-line"><strong>{total:,}</strong>'
        f'<span class="scope">question{"" if total == 1 else "s"} {scope_text}</span></div>'
        f'<div class="results-range">{showing}</div></div>',
        unsafe_allow_html=True,
    )
    layout_key = f"{scope}_layout"
    if not st.session_state.get(layout_key):
        st.session_state[layout_key] = "Grid"
    with layout_col, st.container(key=f"layout_{scope}"):
        layout = st.segmented_control(
            "Layout",
            ["Grid", "List"],
            key=layout_key,
            required=True,
            label_visibility="collapsed",
            format_func=lambda name: (
                ":material/grid_view:" if name == "Grid" else ":material/view_agenda:"
            ),
        )
    if total:
        with export_col:
            _excel_export(client, scope, query, total)

    items = page.get("items", [])
    if not items:
        st.info(
            "No questions match this search. Press Clear to see the whole bank."
            if any(applied.values())
            else "The bank is empty. Generate questions in the Question Generator to fill it."
        )
        return

    # Opened once, then forgotten: a later rerun must not open it again.
    focus_id = st.session_state.pop(f"{scope}_focus", None)
    focused = next((item for item in items if item.get("question_id") == focus_id), None)
    if focused is not None:
        (open_focused or view_question)(focused)
    per_row = 2 if layout == "Grid" else 1
    with st.container(key=f"qgrid_{scope}"):
        for start in range(0, len(items), per_row):
            row = items[start : start + per_row]
            columns = st.columns(per_row, gap="medium")
            for position, (column, question) in enumerate(zip(columns, row, strict=False)):
                with column:
                    _question_card(question, offset + start + position + 1, scope, actions)

    if total > PAGE_SIZE:
        previous_col, status_col, next_col = st.columns([1, 2, 1], vertical_alignment="center")
        previous_col.button(
            "‹ Previous",
            key=f"{scope}_previous",
            disabled=offset == 0,
            on_click=lambda: st.session_state.update(
                {f"{scope}_offset": max(offset - PAGE_SIZE, 0)}
            ),
        )
        status_col.markdown(
            f'<div class="alloc" style="text-align:center">'
            f"Showing {offset + 1}–{min(offset + PAGE_SIZE, total)} of {total:,}</div>",
            unsafe_allow_html=True,
        )
        with next_col:
            st.button(
                "Next ›",
                key=f"{scope}_next",
                disabled=offset + PAGE_SIZE >= total,
                on_click=lambda: st.session_state.update({f"{scope}_offset": offset + PAGE_SIZE}),
            )
