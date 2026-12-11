# ruff: noqa: E501
"""Question Generator: submit a source, generate from it, then review and save."""

import json
from typing import Any

import streamlit as st

from frontend.api_client import QBankApiClient
from frontend.excel_export import XLSX_MIME, file_name, questions_workbook
from frontend.ui import (
    FORMAT_NAMES,
    banner,
    card_title,
    how_it_works,
    page_head,
    question_body,
    stepper,
)
from frontend.views.common import (
    CHAPTER_FIELDS,
    PAGE_BANK,
    SUBJECT_FIELDS,
    TOPIC_FIELDS,
    api_call,
    go_to,
    id_select,
    image_bytes,
    open_academic,
    preset_browser,
    rupees,
    show_flash,
    subject_text,
)

MAX_QUESTIONS = 50
NCERT_SQP_COUNTS = {
    "MCQ": 12,
    "AR": 4,
    "SA_2": 5,
    "SA_3": 7,
    "CASE": 2,
    "LA_5": 3,
}
NCERT_SQP_TOTAL = sum(NCERT_SQP_COUNTS.values())
DIFFICULTY_LABELS = {"easy": "Easy", "medium": "Medium", "hard": "Hard"}
MIX = "mix"
DIFFICULTY_CHOICES = {
    "easy": "All Easy",
    "medium": "All Medium",
    "hard": "All Hard",
    MIX: "Mix of levels",
}
DEFAULT_MIX = {"easy": 30, "medium": 40, "hard": 30}
SCOPE_TEXT = {
    "whole_pdf": "Whole PDF coverage",
    "topic_section": "Topic heading found",
    "keyword_pages": "Topic found by keywords",
    "chapter_sample": "Topic not found",
}


def _use_key(code: str) -> str:
    return f"gen_use_{code}"


def _count_key(code: str) -> str:
    return f"gen_count_{code}"


def _on_subject_change() -> None:
    st.session_state["gen_chapter"] = None
    st.session_state["gen_topic"] = None
    st.session_state["gen_subject_saved"] = st.session_state.get("gen_subject")
    st.session_state["gen_chapter_saved"] = None
    st.session_state["gen_upload_message"] = None


def _on_chapter_change() -> None:
    st.session_state["gen_topic"] = None
    st.session_state["gen_chapter_saved"] = st.session_state.get("gen_chapter")
    st.session_state["gen_upload_message"] = None


def _restore_selection() -> None:
    """Streamlit forgets a dropdown while its page is hidden. Bring the selection back."""
    for name in ("subject", "chapter"):
        key, saved = f"gen_{name}", f"gen_{name}_saved"
        if key not in st.session_state and st.session_state.get(saved):
            st.session_state[key] = st.session_state[saved]


def _split_total(codes: list[str]) -> None:
    """Share the total evenly across the ticked types whenever a type is ticked or unticked, or
    the total changes. 10 over MCQ, SA and LA gives 4, 3 and 3; each count can still be edited.
    Ticking the first type no longer hands it the whole total."""
    ticked = [code for code in codes if st.session_state.get(_use_key(code))]
    if not ticked:
        return
    total = int(st.session_state.get("gen_total") or 0)
    base, extra = divmod(total, len(ticked))
    for index, code in enumerate(ticked):
        st.session_state[_count_key(code)] = max(base + (index < extra), 1)


def _apply_ncert_sqp(codes: list[str]) -> None:
    """Fill the Physics NCERT SQP's 33-question distribution in one click."""
    st.session_state["gen_total"] = NCERT_SQP_TOTAL
    for code in codes:
        count = NCERT_SQP_COUNTS.get(code)
        st.session_state[_use_key(code)] = count is not None
        if count is not None:
            st.session_state[_count_key(code)] = count


def _source_step(client: QBankApiClient) -> tuple[dict[str, Any] | None, int | None, list[dict]]:
    """Step 1: choose a subject and chapter, then submit a PDF to it."""
    with st.container(key="card_gen_source"):
        card_title(
            "1. Submit a source",
            "Choose where this PDF belongs. Subjects and chapters come from Curriculum. "
            "The PDF may cover many topics; you pick one when generating.",
        )
        subjects = api_call(lambda: client.list_subjects(active_only=True))
        if subjects is None:
            return None, None, []
        if not subjects:
            banner("Add a subject and its chapters in Curriculum before submitting a source.", "warn")
            st.button(
                "Go to Curriculum",
                key="btn_blue_gen_to_subjects",
                on_click=open_academic,
                args=("Subjects",),
            )
            return None, None, []

        subject_col, chapter_col = st.columns([1, 1.4])
        with subject_col:
            subject_id = id_select(
                "Subject",
                subjects,
                "gen_subject",
                "Select Subject",
                **SUBJECT_FIELDS,
                on_change=_on_subject_change,
            )
        chapters = (
            api_call(lambda: client.list_chapters(subject_id=subject_id, active_only=True)) or []
            if subject_id
            else []
        )
        with chapter_col:
            chapter_id = id_select(
                "Chapter",
                chapters,
                "gen_chapter",
                "Select Chapter" if subject_id else "Select Subject First",
                **CHAPTER_FIELDS,
                disabled=not subject_id,
                on_change=_on_chapter_change,
            )
        subject = next((item for item in subjects if item["subject_id"] == subject_id), None)

        if subject_id and not chapters:
            banner(
                f"{subject_text(subject or {})} has no chapters yet. Add them in Curriculum.", "warn"
            )
            st.button(
                "Add chapters",
                key="btn_blue_gen_to_chapters",
                on_click=open_academic,
                args=("Chapters",),
                kwargs={"chapter_add_subject": subject_id, "academic_view_Chapters": "add"},
            )
        if not chapter_id:
            return subject, None, []

        uploader_key = f"gen_upload_{st.session_state.get('gen_upload_round', 0)}"
        upload_col, submit_col = st.columns([5, 1], vertical_alignment="bottom")
        uploaded = upload_col.file_uploader(
            "Source PDF",
            type=["pdf"],
            key=uploader_key,
            max_upload_size=50,
        )
        if submit_col.button(
            "Submit Source",
            key="btn_blue_gen_submit",
            width="stretch",
            disabled=uploaded is None,
        ):
            result = api_call(
                lambda: client.upload_source(
                    subject_id, chapter_id, uploaded.name, uploaded.getvalue()
                ),
                "Submitting the PDF...",
            )
            if result:
                st.session_state["gen_upload_message"] = (
                    "note" if result.get("already_submitted") else "ok",
                    str(result.get("message", "")),
                )
                st.session_state["gen_upload_round"] = (
                    st.session_state.get("gen_upload_round", 0) + 1
                )
                st.rerun()

        message = st.session_state.get("gen_upload_message")
        if message:
            banner(message[1], message[0])

        sources = api_call(lambda: client.list_sources(chapter_id=chapter_id)) or []
        if sources:
            names = ", ".join(
                f"{source['file_name']} ({source['page_count']} pages)"
                if source.get("page_count")
                else str(source["file_name"])
                for source in sources
            )
            st.caption(f"Sources for this chapter: {names}")
            scanned = [
                source["file_name"]
                for source in sources
                if (source.get("image_page_count") or 0) > (source.get("page_count") or 0) / 2
            ]
            if scanned:
                banner(
                    f"{', '.join(scanned)} looks scanned. Its pages will be read once by the model "
                    "on the first run, then reused for free.",
                    "note",
                )
            _figure_option(client, chapter_id)
        else:
            st.caption("No source has been submitted to this chapter yet.")
    return subject, chapter_id, sources


FIGURE_GALLERY_COLUMNS = 4


def _figure_option(client: QBankApiClient, chapter_id: int) -> None:
    """The tick for image-based questions. It appears only when the chapter's PDFs have
    captioned figures; without it, questions are written from the text alone, as before."""
    payload = api_call(lambda: client.chapter_figures(chapter_id))
    if payload is None:
        return
    figures = payload.get("figures") or []
    st.session_state["gen_figure_count"] = len(figures)
    if not figures:
        st.session_state["gen_use_figures"] = False
        if payload.get("searching"):
            text_col, check_col = st.columns([5, 1], vertical_alignment="center")
            text_col.caption(
                "Looking for figures in this chapter's PDF, for image-based questions. "
                "This takes a few seconds, or about a minute for a very large PDF."
            )
            check_col.button("Check again", key="btn_cyan_gen_figures_check", width="stretch")
        else:
            st.caption(
                "No captioned figures (such as \"Figure 11.2\") were found in this chapter's "
                "PDFs, so questions are written from the text only."
            )
        return
    st.checkbox(
        f"Make image-based questions: {len(figures)} figures were found in this chapter's PDFs",
        key="gen_use_figures",
        help="Image-based questions print a figure cut from the PDF above the question, and "
        "are written and checked by looking at it. Choose below which question types use one.",
    )
    if payload.get("searching"):
        st.caption("Another PDF of this chapter is still being searched for figures.")
    with st.expander(f"See the {len(figures)} figures"):
        columns = st.columns(FIGURE_GALLERY_COLUMNS)
        for position, figure in enumerate(figures):
            data = image_bytes(figure["sha256"])
            if data:
                columns[position % FIGURE_GALLERY_COLUMNS].image(
                    data, caption=f"{figure['label']} · p. {figure['page']}", width="stretch"
                )


def _image_key(code: str) -> str:
    return f"gen_img_use_{code}"


def _image_count_key(code: str) -> str:
    return f"gen_img_count_{code}"


def _image_choice(code: str, label: str, count: int) -> int:
    """Under a ticked type: whether its questions carry a figure, and how many of them."""
    if not st.checkbox("With image", key=_image_key(code), help=f"Print a figure with {label} questions."):
        return 0
    key = _image_count_key(code)
    # Keep the number within the type's count: a box above its maximum stops the page.
    st.session_state[key] = min(int(st.session_state.get(key) or count), count)
    return int(
        st.number_input(
            f"{label} with image",
            min_value=1,
            max_value=max(count, 1),
            key=key,
            help=f"How many of the {count} {label} questions have a figure.",
        )
        or 0
    )


def _type_picker(
    formats: list[dict[str, Any]], total: int, with_images: bool = False
) -> tuple[dict[str, int], dict[str, int]]:
    """Horizontal choice of question types. Several can be ticked, each with its own count.
    With image-based questions on, each ticked type also says how many carry a figure.
    Returns the counts and the image-based counts."""
    st.markdown(
        '<div class="form-label" style="text-align:left">Question types and how many of each</div>',
        unsafe_allow_html=True,
    )
    codes = [item["code"] for item in formats]
    counts: dict[str, int] = {}
    image_counts: dict[str, int] = {}
    columns = st.columns(len(formats))
    for column, item in zip(columns, formats, strict=True):
        code = item["code"]
        with column, st.container(key=f"fmt_{code}"):
            ticked = st.checkbox(
                item["short_label"],
                key=_use_key(code),
                on_change=_split_total,
                args=(codes,),
            )
            star = (
                ' <span class="fmt-star" title="In the CBSE paper for this subject">★</span>'
                if item.get("recommended")
                else ""
            )
            word_range = item.get("word_range")
            words = f" · {word_range[0]}-{word_range[1]} words" if word_range else ""
            st.markdown(
                f'<div class="fmt-meta">{item["marks"]} mark{"" if item["marks"] == 1 else "s"}{words}{star}</div>',
                unsafe_allow_html=True,
            )
            if ticked:
                counts[code] = int(
                    st.number_input(
                        f"How many {item['short_label']}",
                        min_value=1,
                        max_value=max(total, 1),
                        key=_count_key(code),
                        label_visibility="collapsed",
                    )
                    or 0
                )
                if with_images:
                    images = _image_choice(code, item["short_label"], counts[code])
                    if images:
                        image_counts[code] = images
    return counts, image_counts


def _estimate_banner(client: QBankApiClient, request: dict[str, Any]) -> None:
    estimate = api_call(lambda: client.estimate_generation(request))
    if not estimate:
        return
    context = estimate["context"]
    scope = SCOPE_TEXT.get(context["scope"], "")
    pages = "; ".join(context.get("pages") or [])
    share = ""
    if context.get("source_total_chars"):
        share = f"{context['chars']:,} of {context['source_total_chars']:,} characters"
    pieces = [
        f"<span>Estimated cost <b>about {rupees(estimate['cost_usd'], client)}</b></span>",
        f"<span><b>{estimate['input_tokens']:,}</b> in + <b>{estimate['output_tokens']:,}</b> out tokens</span>",
        f"<span><b>{estimate['api_calls']}</b> model call{'' if estimate['api_calls'] == 1 else 's'}</span>",
    ]
    if scope:
        pieces.append(f"<span><b>{scope}</b>: {pages}</span>")
    if share:
        pieces.append(f"<span>Sending {share}</span>")
    image_total = sum((request.get("image_counts") or {}).values())
    if image_total and estimate.get("figures_for_topic"):
        figures = estimate["figures_for_topic"]
        pieces.append(
            f"<span><b>{image_total}</b> image-based, using the <b>{figures}</b> "
            f"figure{'' if figures == 1 else 's'} on these pages</span>"
        )
    st.markdown(f'<div class="estimate">{"".join(pieces)}</div>', unsafe_allow_html=True)
    for warning in context.get("warnings") or []:
        banner(warning, "warn")
    return estimate


def _plan_text(plan: dict[str, dict[str, int]]) -> str:
    """ "3 Easy (2 MCQ, 1 SA (3 marks)) · 2 Medium (...)" for a per-level split."""
    pieces = []
    for level in DIFFICULTY_LABELS:
        counts = {code: count for code, count in (plan.get(level) or {}).items() if count}
        if counts:
            types = ", ".join(
                f"{count} {FORMAT_NAMES.get(code, code)}" for code, count in counts.items()
            )
            pieces.append(f"<b>{sum(counts.values())} {DIFFICULTY_LABELS[level]}</b> ({types})")
    return " · ".join(pieces)


def _difficulty_mix_inputs() -> tuple[dict[str, int], bool]:
    """Three percentage boxes for a mixed set. Returns the mix and whether it adds to 100."""
    for level, value in DEFAULT_MIX.items():
        st.session_state.setdefault(f"gen_mix_{level}", value)
    columns = st.columns([1, 1, 1, 2.2], vertical_alignment="bottom")
    mix = {
        level: int(
            column.number_input(
                f"{label} %",
                min_value=0,
                max_value=100,
                step=5,
                key=f"gen_mix_{level}",
            )
        )
        for column, (level, label) in zip(columns, DIFFICULTY_LABELS.items(), strict=False)
    }
    share = sum(mix.values())
    columns[3].markdown(
        f'<div class="alloc {"ok" if share == 100 else "bad"}">Difficulty mix'
        f"<strong>{share}% of 100%</strong></div>",
        unsafe_allow_html=True,
    )
    return mix, share == 100


def _generate_step(
    client: QBankApiClient,
    subject: dict[str, Any],
    chapter_id: int,
    configured: bool,
) -> None:
    """Step 2: total, topic, difficulty, then the question types."""
    with st.container(key="card_gen_setup"):
        card_title("2. Generate questions")
        payload = api_call(lambda: client.subject_formats(subject["subject_id"]))
        if not payload:
            return
        topics = api_call(lambda: client.list_topics(chapter_id=chapter_id, active_only=True)) or []
        if not topics:
            banner(
                "This chapter has no topics yet. Add them in Curriculum to generate questions.",
                "warn",
            )
            st.button(
                "Add topics",
                key="btn_blue_gen_to_topics",
                on_click=open_academic,
                args=("Topics",),
                kwargs={
                    "topic_add_subject": subject["subject_id"],
                    "topic_add_chapter": chapter_id,
                    "academic_view_Topics": "add",
                },
            )
            return
        overall = next(
            (
                topic
                for topic in topics
                if topic.get("code") == "__OVERALL__"
                or str(topic.get("topic_name", "")).strip().casefold() == "overall"
            ),
            None,
        )
        if overall and not st.session_state.get("gen_topic"):
            st.session_state["gen_topic"] = overall["topic_id"]
        if payload.get("blueprint"):
            st.caption(f"CBSE 2026-27 paper pattern for this subject: {payload['blueprint']}")

        total_col, topic_col, overall_col, difficulty_col = st.columns([1, 2.1, 1.25, 1])
        total = int(
            total_col.number_input(
                "How many questions in total?",
                min_value=1,
                max_value=MAX_QUESTIONS,
                value=10,
                key="gen_total",
                on_change=_split_total,
                args=([item["code"] for item in payload["formats"]],),
            )
        )
        total_col.button(
            "NCERT SQP · 33",
            key="btn_cyan_gen_ncert_sqp",
            width="stretch",
            help=(
                "Set 12 MCQ, 4 Assertion-Reason, 5 two-mark, 7 three-mark, "
                "2 case-based and 3 five-mark questions."
            ),
            on_click=_apply_ncert_sqp,
            args=([item["code"] for item in payload["formats"]],),
        )
        with topic_col:
            topic_id = id_select("Topic", topics, "gen_topic", "Select Topic", **TOPIC_FIELDS)
        if overall_col.button(
            "Overall · whole PDF",
            key="btn_cyan_gen_overall",
            width="stretch",
            disabled=overall is None or topic_id == (overall or {}).get("topic_id"),
            help="Use the complete chapter PDF instead of one topic.",
        ):
            st.session_state["gen_topic"] = overall["topic_id"]
            st.rerun()
        difficulty = difficulty_col.selectbox(
            "Difficulty",
            list(DIFFICULTY_CHOICES),
            index=1,
            format_func=DIFFICULTY_CHOICES.get,
            key="gen_difficulty",
            help="One level for every question, or a mix: the questions are split by the "
            "percentages you set, and each question type is spread across the levels.",
        )
        mix, mix_ok = ({}, True)
        if difficulty == MIX:
            mix, mix_ok = _difficulty_mix_inputs()

        with_images = bool(
            st.session_state.get("gen_use_figures") and st.session_state.get("gen_figure_count")
        )
        counts, image_counts = _type_picker(payload["formats"], total, with_images)
        allocated = sum(counts.values())
        balanced = allocated == total
        image_note = (
            f" · {sum(image_counts.values())} with image" if image_counts else ""
        )
        st.markdown(
            f'<div class="alloc {"ok" if balanced else "bad"}">Allocated'
            f"<strong>{allocated} of {total}{image_note}</strong></div>",
            unsafe_allow_html=True,
        )
        if with_images and counts and not image_counts:
            st.caption(
                'Image-based questions are on: tick "With image" under the question types '
                "that should carry a figure."
            )

        avoid_saved = st.checkbox(
            "Avoid questions already saved in this chapter",
            value=True,
            key="gen_avoid_saved",
            help="Untick for a fresh sample set: repeats within the new set are still removed, "
            "but it may ask about the same ideas as questions saved earlier. Keep it ticked to "
            "add only new questions to the bank.",
        )

        ready = bool(topic_id and counts and balanced and mix_ok)
        if overall and topic_id == overall["topic_id"]:
            st.caption("Overall is selected: questions will cover the whole chapter PDF.")
        request = {
            "chapter_id": chapter_id,
            "topic_id": topic_id,
            "difficulty": "medium" if difficulty == MIX else difficulty,
            "number_of_questions": total,
            "question_type_counts": counts,
            "avoid_saved": avoid_saved,
        }
        if image_counts:
            request["image_counts"] = image_counts
        if difficulty == MIX:
            request["difficulty_mix"] = mix
        if ready:
            estimate = _estimate_banner(client, request)
            plan = (estimate or {}).get("difficulty_plan") or {}
            if difficulty == MIX and plan:
                st.markdown(
                    f'<div class="estimate"><span>Split by difficulty: {_plan_text(plan)}</span></div>',
                    unsafe_allow_html=True,
                )
        elif not mix_ok:
            st.caption("The Easy, Medium and Hard percentages need to add up to 100.")
        elif not topic_id:
            st.caption("Choose a topic to continue.")
        elif not counts:
            st.caption("Tick at least one question type.")
        else:
            st.caption(f"The counts need to add up to {total}.")

        if not configured:
            banner("Generation is unavailable until the Gemini problem above is fixed.", "warn")
        if st.button(
            "Generate Questions",
            key="btn_blue_gen_run",
            disabled=not (ready and configured),
        ):
            result = api_call(
                lambda: client.generate_questions(request),
                "Generating questions. This usually takes under a minute...",
            )
            if result:
                _tag_question_runs(result)
                topic = next(item for item in topics if item["topic_id"] == topic_id)
                st.session_state["gen_result"] = result
                st.session_state["gen_result_context"] = {
                    "subject_id": subject["subject_id"],
                    "chapter_id": chapter_id,
                    "topic_id": topic_id,
                    "topic_name": topic["topic_name"],
                    "chapter_name": topic["chapter_name"],
                    "subject_label": topic["subject_label"],
                    "request": request,
                }
                st.session_state["gen_saved"] = None
                st.rerun()


def _result_summary(result: dict[str, Any]) -> None:
    usage = result.get("usage") or {}
    checked = ""
    if result.get("answers_checked") and result.get("difficulty_checked"):
        checked = "Answers and difficulty independently checked"
    elif result.get("answers_checked"):
        checked = "Answers independently checked"
    requested = result.get("requested_count", 0)
    generated = result.get("generated_count", 0)
    if generated == requested:
        banner(f"Generated all {generated} questions. Review them, then save the ones you want.")
    else:
        banner(
            f"Generated {generated} of {requested} questions. You can generate the rest again.",
            "warn",
        )
    st.markdown(
        '<div class="estimate">'
        f"<span>This run cost <b>{rupees(usage.get('cost_usd', 0))}</b></span>"
        f"<span><b>{usage.get('input_tokens', 0):,}</b> in + <b>{usage.get('output_tokens', 0):,}</b> out tokens</span>"
        f"<span><b>{usage.get('api_calls', 0)}</b> model call{'' if usage.get('api_calls') == 1 else 's'}</span>"
        f"<span>Model <b>{usage.get('model', '')}</b></span>"
        f"<span>{checked}</span></div>",
        unsafe_allow_html=True,
    )
    levels = [str(item.get("difficulty", "")).lower() for item in result.get("questions") or []]
    if levels:
        split = " · ".join(
            f"<b>{levels.count(level)}</b> {label}"
            for level, label in DIFFICULTY_LABELS.items()
            if levels.count(level)
        )
        st.markdown(
            f'<div class="estimate"><span>By difficulty: {split}</span></div>',
            unsafe_allow_html=True,
        )
    for warning in result.get("warnings") or []:
        banner(warning, "warn")
    rejected = result.get("rejected") or []
    if rejected:
        label = "1 item was" if len(rejected) == 1 else f"{len(rejected)} items were"
        with st.expander(f"{label} filtered out by the quality checks"):
            for item in rejected:
                st.write(f"{FORMAT_NAMES.get(item['type'], item['type'])}: {item['reason']}.")


def _tag_question_runs(result: dict[str, Any]) -> dict[str, Any]:
    run_id = result.get("generation_run_id")
    for question in result.get("questions") or []:
        question.setdefault("_generation_run_id", run_id)
    return result


def _question_for_api(question: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in question.items() if not key.startswith("_")}


def _avoid_texts(questions: list[dict[str, Any]]) -> list[str]:
    """The questions a retry must not repeat, including each case question's parts."""
    texts = []
    for question in questions:
        parts = [question.get("question_text") or ""]
        parts += [part.get("text") or "" for part in question.get("sub_parts") or []]
        text = " ".join(part for part in parts if part).strip()
        if text:
            texts.append(text[:4000])
    return texts[:200]


def _shortfall_text(shortfall: dict[str, int]) -> str:
    return ", ".join(
        f"{count} {FORMAT_NAMES.get(code, code)}" for code, count in shortfall.items() if count
    )


def _merge_retry_result(result: dict[str, Any], retry: dict[str, Any]) -> None:
    _tag_question_runs(result)
    _tag_question_runs(retry)
    result.setdefault("questions", []).extend(retry.get("questions") or [])
    result["generated_count"] = len(result["questions"])
    result["shortfall"] = retry.get("shortfall") or {}
    result["shortfall_by_difficulty"] = retry.get("shortfall_by_difficulty") or {}
    result["image_shortfall"] = retry.get("image_shortfall") or {}
    result.setdefault("rejected", []).extend(retry.get("rejected") or [])
    result["warnings"] = list(
        dict.fromkeys((result.get("warnings") or []) + (retry.get("warnings") or []))
    )
    for key in (
        "input_tokens",
        "cached_tokens",
        "output_tokens",
        "total_tokens",
        "api_calls",
        "cost_usd",
    ):
        result.setdefault("usage", {})[key] = result.get("usage", {}).get(key, 0) + retry.get(
            "usage", {}
        ).get(key, 0)
    result["answers_checked"] = bool(result.get("answers_checked") and retry.get("answers_checked"))
    result["difficulty_checked"] = bool(
        result.get("difficulty_checked") and retry.get("difficulty_checked")
    )


def _excel_download(
    column: Any, questions: list[dict[str, Any]], context: dict[str, Any], key: str
) -> None:
    """The ticked questions as a spreadsheet, with a difficulty summary sheet."""
    request = context.get("request") or {}
    mix = request.get("difficulty_mix")
    level_text = (
        " / ".join(f"{value}% {level.title()}" for level, value in mix.items() if value)
        if mix
        else DIFFICULTY_LABELS.get(request.get("difficulty", ""), "")
    )
    column.download_button(
        "Download Excel",
        data=questions_workbook(
            [_question_for_api(question) for question in questions],
            title=f"{context['chapter_name']}: generated questions",
            details=[
                f"{context['subject_label']} › {context['chapter_name']} › {context['topic_name']}",
                f"Difficulty asked for: {level_text}" if level_text else "",
            ],
            defaults={
                "subject_label": context["subject_label"],
                "chapter_name": context["chapter_name"],
                "topic_name": context["topic_name"],
            },
            image_loader=image_bytes,
        ),
        file_name=file_name(context["chapter_name"], context["topic_name"], "questions"),
        mime=XLSX_MIME,
        key=key,
        icon=":material/table_view:",
        width="stretch",
        disabled=not questions,
    )


def _review_step(client: QBankApiClient, result: dict[str, Any], context: dict[str, Any]) -> None:
    """Step 3: tick the questions to keep and save them."""
    with st.container(key="card_gen_review"):
        card_title(
            "3. Review and save",
            f"{context['subject_label']} › {context['chapter_name']} › {context['topic_name']}",
        )
        _result_summary(result)
        shortfall = {code: int(count) for code, count in (result.get("shortfall") or {}).items()}
        if shortfall:
            missing = _shortfall_text(shortfall)
            image_missing = sum((result.get("image_shortfall") or {}).values())
            if image_missing:
                missing += f" ({image_missing} with image)"
            banner(f"Still missing: {missing}. Only these formats will be requested again.", "warn")
            if st.button(
                f"Regenerate missed · {missing}",
                key="btn_cyan_gen_retry_missed",
                width="stretch",
            ):
                original = context.get("request") or {}
                by_level = result.get("shortfall_by_difficulty") or {}
                retry_request = original | {
                    "number_of_questions": sum(shortfall.values()),
                    "question_type_counts": shortfall,
                    # The missing questions at the levels they were missing from.
                    "difficulty_plan": by_level or None,
                    "difficulty_mix": None,
                    # The missing image-based questions stay image-based.
                    "image_counts": {
                        code: count
                        for code, count in (result.get("image_shortfall") or {}).items()
                        if count
                    },
                    # Not saved yet, so the backend cannot see them: name them to avoid repeats.
                    "avoid_questions": _avoid_texts(result.get("questions") or []),
                }
                retry = api_call(
                    lambda: client.generate_questions(retry_request),
                    f"Regenerating only {missing}...",
                )
                if retry:
                    _merge_retry_result(result, retry)
                    st.session_state["gen_result"] = result
                    st.rerun()
        questions = result.get("questions") or []
        saved = st.session_state.get("gen_saved")

        chosen: list[dict[str, Any]] = []
        for number, question in enumerate(questions, start=1):
            with st.container(border=True):
                keep = st.checkbox(
                    f"Keep question {number}",
                    value=True,
                    key=f"gen_keep_{result['generation_run_id']}_{number}",
                    disabled=bool(saved),
                )
                question_body(question, image_loader=image_bytes)
            if keep:
                chosen.append(question)

        if saved:
            skipped = saved.get("skipped_duplicates", 0)
            note = f" {skipped} were already in the bank and were skipped." if skipped else ""
            banner(f"Saved {saved.get('saved_count', 0)} questions to the Question Bank.{note}")

            def open_in_bank() -> None:
                preset_browser(
                    "qb",
                    subject_id=context["subject_id"],
                    chapter_id=context["chapter_id"],
                    topic_id=context["topic_id"],
                )
                go_to(PAGE_BANK)

            def start_over() -> None:
                st.session_state["gen_result"] = None
                st.session_state["gen_saved"] = None

            open_col, again_col, excel_col, _ = st.columns([1.3, 1.4, 1.3, 3.7])
            _excel_download(excel_col, chosen, context, "gen_excel_saved")
            open_col.button(
                "View in Question Bank",
                key="btn_blue_gen_open_bank",
                width="stretch",
                on_click=open_in_bank,
            )
            again_col.button(
                "Generate more", key="btn_cyan_gen_again", width="stretch", on_click=start_over
            )
            return

        save_col, excel_col, download_col, discard_col, _ = st.columns([1.6, 1.1, 1.1, 0.9, 2.3])
        _excel_download(excel_col, chosen, context, "gen_excel")
        if save_col.button(
            f"Save {len(chosen)} to Question Bank",
            key="btn_blue_gen_save",
            width="stretch",
            disabled=not chosen,
        ):
            by_run: dict[int, list[dict[str, Any]]] = {}
            for question in chosen:
                run_id = int(question.get("_generation_run_id") or result["generation_run_id"])
                by_run.setdefault(run_id, []).append(_question_for_api(question))
            responses = []
            for run_id, run_questions in by_run.items():
                response = api_call(
                    lambda run_id=run_id, run_questions=run_questions: (
                        client.save_generated_questions(
                            {
                                "generation_run_id": run_id,
                                "chapter_id": context["chapter_id"],
                                "topic_id": context["topic_id"],
                                "questions": run_questions,
                            }
                        )
                    ),
                    "Saving questions...",
                )
                if response:
                    responses.append(response)
            if len(responses) == len(by_run):
                combined = {
                    "saved_count": sum(item["saved_count"] for item in responses),
                    "skipped_duplicates": sum(item["skipped_duplicates"] for item in responses),
                    "question_ids": [
                        question_id for item in responses for question_id in item["question_ids"]
                    ],
                    "by_type": {},
                }
                for item in responses:
                    for code, count in item["by_type"].items():
                        combined["by_type"][code] = combined["by_type"].get(code, 0) + count
                st.session_state["gen_saved"] = combined
                st.rerun()
        download_col.download_button(
            "Download JSON",
            data=json.dumps(
                [_question_for_api(question) for question in questions],
                indent=2,
                ensure_ascii=False,
            ),
            file_name="generated_questions.json",
            mime="application/json",
            width="stretch",
        )

        def discard() -> None:
            st.session_state["gen_result"] = None

        discard_col.button("Discard", key="btn_red_gen_discard", width="stretch", on_click=discard)


def render(client: QBankApiClient) -> None:
    show_flash()
    _restore_selection()
    page_head(
        "Question Generator",
        "Submit a PDF to a chapter, choose a topic and a question mix, then review before saving.",
        crumbs=["Dashboard", "Question Generator"],
    )
    status = api_call(client.generator_status) or {}
    configured = bool(status.get("configured"))
    # Only a problem is worth showing; a working model needs no notice.
    if not configured:
        banner(status.get("message", "Generator status is unavailable."), "warn")
    # Marks this page, so the stylesheet can give it its own typefaces.
    st.markdown('<span class="gen-scope"></span>', unsafe_allow_html=True)

    result = st.session_state.get("gen_result")
    context = st.session_state.get("gen_result_context")
    has_chapter = bool(st.session_state.get("gen_chapter"))
    saved = bool(st.session_state.get("gen_saved"))
    current = 3 if result else 2 if has_chapter else 1
    finished = 3 if saved else 2 if result else 0
    stepper(["Submit a source", "Generate", "Review and save"], current, finished)

    if result and context:
        _review_step(client, result, context)
        return

    subject, chapter_id, sources = _source_step(client)
    if subject and chapter_id and sources:
        _generate_step(client, subject, chapter_id, configured)
    elif not chapter_id:
        how_it_works(
            [
                (
                    "upload_file",
                    "Submit a chapter PDF",
                    "Pick the subject and chapter, then upload the PDF. Its text and figures are "
                    "read once, on your computer, for free.",
                ),
                (
                    "tune",
                    "Choose the mix",
                    "Set a topic, difficulty and how many of each question type, with or without "
                    "figures. You see the cost before anything is spent.",
                ),
                (
                    "fact_check",
                    "Review, then save",
                    "Every question is checked for correctness first. Untick anything you do not "
                    "want, then save the rest to the bank.",
                ),
            ]
        )
