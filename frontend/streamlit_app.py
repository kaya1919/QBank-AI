import sys
from pathlib import Path

# `streamlit run frontend/streamlit_app.py` only adds frontend/ to the import path.
PROJECT_ROOT = str(Path(__file__).resolve().parents[1])
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from typing import Any  # noqa: E402

import streamlit as st  # noqa: E402

from frontend.api_client import ApiClientError  # noqa: E402
from frontend.ui import inject_theme  # noqa: E402
from frontend.views import dashboard, generator, question_bank, source_management  # noqa: E402
from frontend.views.common import (  # noqa: E402
    PAGE_BANK,
    PAGE_DASHBOARD,
    PAGE_GENERATOR,
    PAGE_SOURCES,
    get_client,
    go_to,
)

st.set_page_config(
    page_title="QBank AI",
    page_icon="Q",
    layout="wide",
    initial_sidebar_state="expanded",
)

PAGES = {
    PAGE_DASHBOARD: ("Dashboard", ":material/dashboard:", dashboard.render),
    PAGE_SOURCES: ("Source Management", ":material/folder_open:", source_management.render),
    PAGE_BANK: ("Question Bank", ":material/quiz:", question_bank.render),
    PAGE_GENERATOR: ("Question Generator", ":material/auto_awesome:", generator.render),
}


def _current_page() -> str:
    """Keep the page in the URL, so a browser refresh stays where it was."""
    if "page" not in st.session_state:
        st.session_state["page"] = st.query_params.get("page", PAGE_DASHBOARD)
    if st.session_state["page"] not in PAGES:
        st.session_state["page"] = PAGE_DASHBOARD
    st.query_params["page"] = st.session_state["page"]
    return st.session_state["page"]


def _render_sidebar(current: str) -> None:
    with st.sidebar:
        st.markdown(
            '<div class="qbank-brand"><div class="qbank-logo">Q</div><div>'
            '<div class="qbank-brand-name">QBank <span>AI</span></div>'
            '<div class="qbank-brand-copy">CBSE content workspace</div></div></div>'
            '<div class="qbank-nav-label">Workspace</div>',
            unsafe_allow_html=True,
        )
        for page, (label, icon, _) in PAGES.items():
            st.button(
                label,
                icon=icon,
                key=f"nav_{page}",
                type="primary" if page == current else "secondary",
                width="stretch",
                on_click=go_to,
                args=(page,),
            )


def main() -> None:
    inject_theme()
    current = _current_page()
    client = get_client()
    try:
        client.health()
        problem = None
    except ApiClientError as exc:
        problem = exc
    _render_sidebar(current)
    if problem is not None:
        st.error(str(problem))
        st.info("Start the FastAPI backend, then reload this page.")
        return
    with _page_area(current):
        PAGES[current][2](client)


def _page_area(current: str) -> Any:
    """The container a page draws in.

    While a page loads, Streamlit reuses what sits at the same place on screen, so a newly
    opened page showed faded pieces of the last one until it finished. There are two slots;
    each page change moves to the other one, so the old page's slot is emptied at once and
    the new page starts from a blank one. Reruns on the same page keep their slot, so they
    do not flicker."""
    slot = st.session_state.get("_page_slot", 0)
    if st.session_state.get("_drawn_page") != current:
        slot = 1 - slot
        st.session_state["_page_slot"] = slot
        st.session_state["_drawn_page"] = current
    slots = [st.empty(), st.empty()]
    return slots[slot].container()


if __name__ == "__main__":
    main()
