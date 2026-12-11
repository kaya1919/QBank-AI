# ruff: noqa: E501
"""Dashboard: what is in the bank, what to do next, and what generation has cost."""

from datetime import datetime
from html import escape
from typing import Any

import streamlit as st

from frontend.api_client import QBankApiClient
from frontend.ui import (
    FORMAT_NAMES,
    coverage_card,
    distribution_card,
    metric_card,
    page_head,
    section_head,
    stacked_card,
    table_cell,
    table_header,
)
from frontend.views.common import (
    PAGE_BANK,
    PAGE_GENERATOR,
    PAGE_SOURCES,
    SECTION_COVERAGE,
    SECTION_SOURCES,
    api_call,
    go_to,
    open_academic,
    rupees,
)


def _setup_steps(stats: dict[str, Any]) -> list[tuple[str, str, bool]]:
    return [
        ("Add subjects", "Source Management › Create › Subjects", stats["subjects"] > 0),
        ("Add chapters and topics", "Under each subject, in Curriculum", stats["topics"] > 0),
        (
            "Submit a source PDF",
            "Question Generator, to a subject and chapter",
            stats["sources"] > 0,
        ),
        (
            "Generate and save questions",
            "Pick a topic, difficulty and question mix",
            stats["questions"] > 0,
        ),
    ]


def _render_getting_started(stats: dict[str, Any]) -> None:
    rows = []
    for index, (name, text, done) in enumerate(_setup_steps(stats), start=1):
        mark = "✓" if done else index
        rows.append(
            f'<div class="step {"done" if done else ""}"><div class="step-dot">{mark}</div>'
            f'<div><div class="step-name">{escape(name)}</div>'
            f'<div class="step-text">{escape(text)}</div></div></div>'
        )
    st.markdown(
        f'<div class="section-card">{section_head("Getting started", "The order that keeps everything connected", "flag")}'
        f'{"".join(rows)}</div>',
        unsafe_allow_html=True,
    )


def _next_action(stats: dict[str, Any]) -> None:
    """Offer the one button that moves the setup forward."""
    if stats["subjects"] == 0:
        st.button(
            "Add a subject",
            key="btn_blue_dash_subject",
            on_click=open_academic,
            args=("Subjects",),
        )
    elif stats["chapters"] == 0:
        st.button(
            "Add chapters", key="btn_blue_dash_chapter", on_click=open_academic, args=("Chapters",)
        )
    elif stats["topics"] == 0:
        st.button("Add topics", key="btn_blue_dash_topic", on_click=open_academic, args=("Topics",))
    else:
        st.button(
            "Generate questions",
            key="btn_blue_dash_generate",
            icon=":material/auto_awesome:",
            on_click=go_to,
            args=(PAGE_GENERATOR,),
        )


def _render_recent_runs(client: QBankApiClient) -> None:
    runs = api_call(lambda: client.generation_runs(limit=8)) or []
    with st.container(key="card_dash_runs"):
        st.markdown(
            section_head(
                "Recent generation runs", "What each run produced and what it cost", "history"
            ),
            unsafe_allow_html=True,
        )
        if not runs:
            st.caption("No generation runs yet.")
            return
        widths = [2.4, 2.8, 1, 1.1, 1.1, 1.2, 0.9]
        with st.container(key="table_runs"):
            table_header(
                ["Subject", "Topic", "Level", "Made", "Saved", "Tokens", "Cost"],
                widths,
                "runs",
            )
            for number, run in enumerate(runs, start=1):
                band = "rowb" if number % 2 == 0 else "rowa"
                with st.container(key=f"{band}_run_{run['generation_run_id']}"):
                    columns = st.columns(widths, vertical_alignment="center")
                    table_cell(columns[0], run.get("subject_label") or "—")
                    table_cell(columns[1], run.get("topic_name") or "—", "strong")
                    table_cell(columns[2], str(run.get("difficulty", "")).title())
                    if run.get("status") == "FAILED":
                        table_cell(columns[3], "Failed", "inactive")
                    else:
                        table_cell(
                            columns[3], f"{run['generated_count']} of {run['requested_count']}"
                        )
                    table_cell(columns[4], run.get("saved_count", 0))
                    table_cell(columns[5], f"{run['input_tokens'] + run['output_tokens']:,}")
                    table_cell(columns[6], rupees(run["cost_usd"], client))


def _greeting() -> str:
    hour = datetime.now().hour
    return "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"


def _render_hero(stats: dict[str, Any]) -> None:
    """A welcome panel with the bank's size in a sentence, and the main actions."""
    if stats["questions"]:
        copy = (
            f"{stats['questions']:,} questions across {stats['subjects']} subjects and "
            f"{stats['chapters']} chapters, from {stats['sources']} source PDFs."
        )
    else:
        copy = "Set up subjects and chapters, submit a PDF, and generate your first questions."
    with st.container(key="hero_dash"):
        st.markdown(
            f'<div class="hero-kicker">{datetime.now():%A, %d %B}</div>'
            f'<div class="hero-title">{_greeting()} 👋</div>'
            f'<div class="hero-copy">{escape(copy)}</div>',
            unsafe_allow_html=True,
        )
        link_a, link_b, link_c, link_d, _ = st.columns([1.2, 1.35, 1.2, 1.1, 1.6])
        with link_a:
            _next_action(stats)
        link_b.button(
            "Coverage map",
            key="dash_coverage",
            icon=":material/grid_view:",
            width="stretch",
            on_click=go_to,
            args=(PAGE_SOURCES,),
            kwargs={"section_source_management": SECTION_COVERAGE},
        )
        link_c.button(
            "Question Bank",
            key="dash_bank",
            icon=":material/quiz:",
            width="stretch",
            on_click=go_to,
            args=(PAGE_BANK,),
        )
        link_d.button(
            "Source PDFs",
            key="dash_sources",
            icon=":material/picture_as_pdf:",
            width="stretch",
            on_click=go_to,
            args=(PAGE_SOURCES,),
            kwargs={"section_source_management": SECTION_SOURCES},
        )


def render(client: QBankApiClient) -> None:
    stats = api_call(client.stats)
    if stats is None:
        page_head("Dashboard", "Your question bank at a glance.")
        return
    _render_hero(stats)

    columns = st.columns(5)
    cards = [
        ("Subjects", stats["subjects"], "school", "#4f46e5"),
        ("Chapters", stats["chapters"], "menu_book", "#7c3aed"),
        ("Topics", stats["topics"], "topic", "#059669"),
        ("Source PDFs", stats["sources"], "picture_as_pdf", "#ea580c"),
        ("Questions", f"{stats['questions']:,}", "quiz", "#0891b2"),
    ]
    for column, card in zip(columns, cards, strict=True):
        with column:
            metric_card(*card)
    st.write("")

    left, middle, right = st.columns(3)
    with left:
        distribution_card(
            "Questions by type",
            "Current composition of the bank",
            {
                FORMAT_NAMES.get(code, code): count
                for code, count in sorted(stats["by_type"].items(), key=lambda item: -item[1])
            },
            "#4f46e5",
            symbol="category",
        )
    with middle:
        order = ["EASY", "MEDIUM", "HARD"]
        stacked_card(
            "Difficulty balance",
            "Share of easy, medium and hard questions",
            {level.title(): stats["by_difficulty"].get(level, 0) for level in order},
            ["#10b981", "#f59e0b", "#f43f5e"],
            symbol="speed",
        )
    with right:
        if stats["questions"] and stats["sources"] and stats["topics"]:
            generation = stats["generation"]
            coverage_card(
                stats["topics_covered"],
                stats["topics"],
                rupees(generation["cost_usd"], client),
                f"spent across {generation['runs']} run(s), "
                f"{generation['questions_generated']:,} questions generated",
            )
        else:
            _render_getting_started(stats)

    st.write("")
    left, right = st.columns([1, 2.2])
    with left:
        distribution_card(
            "Questions by subject",
            "Where the bank is strongest",
            stats["by_subject"],
            "#7c3aed",
            symbol="leaderboard",
        )
    with right:
        _render_recent_runs(client)
