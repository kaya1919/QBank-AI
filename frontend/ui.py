# ruff: noqa: E501
"""Theme and reusable display pieces. The look follows the reference admin screens."""

import re
from collections.abc import Callable
from html import escape
from typing import Any

import streamlit as st

APP_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Geist:wght@400;450;500;550;600;650;700&family=Geist+Mono:wght@400;500;600&family=Inter:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@500;600;700;800&family=Poppins:wght@400;500;600;700&family=Sora:wght@500;600;700&family=DM+Sans:opsz,wght@9..40,400;9..40,500;9..40,600;9..40,700&display=swap');

:root {
    --ink:#1f2742; --muted:#6b7490; --label:#4a5578;
    --font-body:"Inter", system-ui, -apple-system, "Segoe UI", sans-serif;
    --font-head:"Plus Jakarta Sans", "Inter", system-ui, sans-serif; --line:#e7e9f1; --bg:#f3f5fb; --card:#ffffff; --zebra:#f7f8fc;
    --blue:#6366f1; --blue2:#4f46e5; --cyan:#2ad4e6; --cyan2:#1fc3dc; --amber:#ffc24d; --amber2:#ffac2f;
    --red:#ff6f6f; --red2:#f25555; --green:#20b85c;
    color-scheme:light;
}

html, body, .stApp, .stApp p, .stApp label, .stApp li, .stApp h1, .stApp h2, .stApp h3, .stApp h4,
.stApp input, .stApp textarea, .stApp button,
.stApp [data-testid="stMarkdownContainer"] :where(div, span, b, strong):not([data-testid="stIconMaterial"]):not(.katex, .katex *) { font-family:var(--font-body); }
.stApp { font-feature-settings:"cv11","ss01","ss03"; -webkit-font-smoothing:antialiased; -moz-osx-font-smoothing:grayscale; text-rendering:optimizeLegibility; }
/* The sidebar keeps its own typeface */
[data-testid="stSidebar"] p, [data-testid="stSidebar"] button,
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] :where(div, span):not([data-testid="stIconMaterial"]) { font-family:"Poppins", sans-serif; }

[data-testid="stAppViewContainer"], [data-testid="stHeader"] { background:var(--bg); }
[data-testid="stMainBlockContainer"] { padding:3.1rem 2rem 4rem; max-width:1560px; }
[data-testid="stMain"] [data-testid="stMarkdownContainer"] p { color:var(--ink); }
[data-testid="stMain"] [data-testid="stCaptionContainer"] p { color:var(--muted); }
[data-testid="stMain"] [data-testid="stWidgetLabel"] p { color:var(--label); font-weight:600; font-size:.85rem; }

/* Sidebar: dark navy panel with an indigo accent */
[data-testid="stSidebar"] { background:radial-gradient(120% 60% at 0% 0%, #26306b 0%, transparent 60%), linear-gradient(180deg,#141a3a 0%,#0e1330 100%);
    border-right:0; min-width:270px; max-width:270px; width:270px !important; box-shadow:4px 0 24px rgba(14,19,48,.18); }
[data-testid="stSidebarContent"] { padding-top:.2rem; }
[data-testid="stSidebarHeader"] { height:auto; padding:.5rem .7rem 0; }
[data-testid="stSidebarHeader"] button, [data-testid="stSidebarCollapseButton"] button { color:#8f98c9 !important; }
[data-testid="stSidebarHeader"] button:hover { background:rgba(255,255,255,.07) !important; color:#ffffff !important; }
[data-testid="stSidebarUserContent"] { padding:0 1rem 1.2rem; }
[data-testid="stSidebarUserContent"] > div > [data-testid="stVerticalBlock"] { min-height:calc(100vh - 4.5rem); gap:.3rem; }
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap:.3rem; }
.qbank-brand { display:flex; align-items:center; gap:.75rem; padding:.1rem .35rem 1.1rem; margin-bottom:.9rem; border-bottom:1px solid rgba(255,255,255,.08); }
.qbank-logo { width:42px; height:42px; border-radius:13px; display:grid; place-items:center; color:#fff; font-weight:700; font-size:1.2rem;
    background:linear-gradient(135deg,#6d6bff 0%,#22c3e6 100%); box-shadow:0 8px 22px rgba(109,107,255,.45), inset 0 1px 0 rgba(255,255,255,.35); }
.qbank-brand-name { font-weight:700; font-size:1.12rem; color:#ffffff; line-height:1.2; letter-spacing:.01em; }
.qbank-brand-name span { background:linear-gradient(90deg,#a5b4ff,#5ee0f5); -webkit-background-clip:text; background-clip:text; color:transparent; }
.qbank-brand-copy { color:#8f98c9; font-size:.72rem; }
.qbank-nav-label { color:#6872a8; font-size:.66rem; font-weight:600; letter-spacing:.14em; text-transform:uppercase; padding:0 .55rem .35rem; }
[class*="st-key-nav_"] button { position:relative; width:100%; justify-content:flex-start; border:0; border-radius:11px; background:transparent; color:#b4bbe0; font-weight:500;
    padding:.62rem .85rem; min-height:44px; box-shadow:none; transition:background .18s ease, color .18s ease, transform .18s ease; }
[class*="st-key-nav_"] button > div, [class*="st-key-nav_"] button > div > span { width:100%; justify-content:flex-start; }
[class*="st-key-nav_"] button span[data-testid="stIconMaterial"] { color:#7d87bf; transition:color .18s ease; }
[class*="st-key-nav_"] button:hover { background:rgba(255,255,255,.06); color:#ffffff; transform:translateX(2px); }
[class*="st-key-nav_"] button:hover span[data-testid="stIconMaterial"] { color:#a5b4ff; }
[class*="st-key-nav_"] button:focus:not(:active) { border:0; color:#ffffff; }
[class*="st-key-nav_"] button p { font-size:.88rem; color:inherit !important; white-space:nowrap; }
[class*="st-key-nav_"] button[kind="primary"] { background:linear-gradient(90deg,rgba(109,107,255,.32),rgba(109,107,255,.08)); color:#ffffff; font-weight:600;
    box-shadow:inset 3px 0 0 #8b8cff, 0 6px 18px rgba(0,0,0,.18); }
[class*="st-key-nav_"] button[kind="primary"] span[data-testid="stIconMaterial"] { color:#a5b4ff; }
[class*="st-key-nav_"] button[kind="primary"]:hover { color:#ffffff; transform:none; }
[data-testid="stSidebar"] [data-testid="stLayoutWrapper"]:has(> [class*="st-key-side_status"]), [data-testid="stSidebar"] [data-testid="element-container"]:has(> [class*="st-key-side_status"]), [class*="st-key-side_status"] { margin-top:auto; }
[class*="st-key-side_status"] { padding-top:1rem; }
.qbank-status { background:rgba(255,255,255,.05); border:1px solid rgba(255,255,255,.08); border-radius:12px; padding:.7rem .85rem; }
.qbank-status-row { display:flex; align-items:center; gap:.55rem; color:#e3e6fa; font-size:.8rem; font-weight:500; }
.qbank-status-copy { color:#7a83b6; font-size:.7rem; margin-top:.15rem; padding-left:1.1rem; }
.qbank-dot { width:8px; height:8px; border-radius:50%; flex:none; }
.qbank-dot.on { background:#34d399; box-shadow:0 0 0 4px rgba(52,211,153,.18); }
.qbank-dot.off { background:#f87171; box-shadow:0 0 0 4px rgba(248,113,113,.18); }

/* Page titles and breadcrumbs */
.page-head { display:flex; justify-content:space-between; align-items:flex-end; gap:1rem; margin:0 0 1rem; flex-wrap:wrap; }
.page-title { font-weight:700; font-size:1.55rem; letter-spacing:-.01em; color:var(--ink); line-height:1.25; }
.page-copy { color:var(--muted); font-size:.86rem; margin-top:.2rem; max-width:800px; }
.crumbs { color:var(--ink); font-size:.82rem; white-space:nowrap; }
.crumbs .sep { color:#a9b1c6; margin:0 .4rem; }
.crumbs .now { color:var(--blue); }

/* Cards */
[data-testid="stVerticalBlockBorderWrapper"]:has(> [data-testid="stVerticalBlock"]) { border-radius:10px; }
[class*="st-key-card_"] { background:var(--card); border:1px solid #eceef6 !important; border-radius:14px; padding:1.2rem 1.3rem; box-shadow:0 1px 2px rgba(20,26,58,.04), 0 8px 24px rgba(20,26,58,.05); }
[data-testid="stForm"] { background:transparent; border:0; padding:0; }

/* Coloured action buttons */
.stButton > button, .stFormSubmitButton > button, .stDownloadButton > button { border-radius:8px; font-weight:500; min-height:40px; }
[class*="st-key-btn_"] button { border:0; color:#ffffff; padding:.45rem .7rem; white-space:nowrap; }
[class*="st-key-btn_"] button p { color:#ffffff !important; font-weight:500; font-size:.86rem; white-space:nowrap; }
[class*="st-key-btn_"] button:hover { filter:brightness(1.04); color:#ffffff; border:0; }
[class*="st-key-btn_"] button:disabled { background:#dfe3ec !important; box-shadow:none !important; }
[class*="st-key-btn_"] button:disabled p { color:#8b94aa !important; }
[class*="st-key-btn_blue"] button { background:linear-gradient(180deg,var(--blue),var(--blue2)); box-shadow:0 6px 14px rgba(99,102,241,.32); }
[class*="st-key-btn_cyan"] button { background:linear-gradient(180deg,var(--cyan),var(--cyan2)); box-shadow:0 6px 14px rgba(42,212,230,.32); }
[class*="st-key-btn_amber"] button { background:linear-gradient(180deg,var(--amber),var(--amber2)); box-shadow:0 6px 14px rgba(255,172,47,.32); }
[class*="st-key-btn_red"] button { background:linear-gradient(180deg,var(--red),var(--red2)); box-shadow:0 6px 14px rgba(242,85,85,.3); }
.stFormSubmitButton { width:auto; }

/* Lists in the style of the reference screens */
.th { color:var(--ink); font-size:.74rem; font-weight:500; letter-spacing:.03em; text-transform:uppercase; }
.td { color:#6d7893; font-size:.83rem; overflow-wrap:anywhere; }
.td.strong { color:#55607f; }
.td.active { color:var(--green); font-weight:500; }
.td.inactive { color:var(--red2); font-weight:500; }
[class*="st-key-table_"] [data-testid="stVerticalBlock"] { gap:0; }
[class*="st-key-thead_"] { background:var(--zebra); border-top:1px solid var(--line); border-bottom:1px solid var(--line); padding:.55rem .55rem; }
[class*="st-key-rowa_"], [class*="st-key-rowb_"] { padding:.2rem .55rem; border-bottom:1px solid #f0f1f6; }
[class*="st-key-rowb_"] { background:var(--zebra); }
[class*="st-key-rowa_"] [data-testid="stHorizontalBlock"], [class*="st-key-rowb_"] [data-testid="stHorizontalBlock"], [class*="st-key-thead_"] [data-testid="stHorizontalBlock"] { gap:.75rem; }
[class*="st-key-rowa_"] [data-testid="stMarkdownContainer"], [class*="st-key-rowb_"] [data-testid="stMarkdownContainer"], [class*="st-key-thead_"] [data-testid="stMarkdownContainer"] { margin-bottom:0; }
[class*="st-key-icon_"] button { background:transparent; border:0; min-height:30px; height:30px; width:30px; padding:0; box-shadow:none; }
[class*="st-key-icon_"] button:hover { background:#eef2fb; border:0; }
[class*="st-key-icon_edit"] button, [class*="st-key-icon_edit"] button p, [class*="st-key-icon_edit"] span { color:var(--blue) !important; }
[class*="st-key-icon_del"] button, [class*="st-key-icon_del"] button p, [class*="st-key-icon_del"] span { color:var(--red2) !important; }
[class*="st-key-icon_open"] button, [class*="st-key-icon_open"] button p, [class*="st-key-icon_open"] span { color:var(--cyan2) !important; }
.inline-label { color:var(--label); font-weight:600; font-size:.82rem; letter-spacing:.03em; }
.form-label { color:var(--label); font-size:.88rem; text-align:right; padding-top:.55rem; }

/* Academic menu */
[class*="st-key-academic_menu"] { background:var(--card); border-radius:10px; padding:.7rem; box-shadow:0 2px 10px rgba(43,53,83,.05); }
.academic-head { display:flex; align-items:center; justify-content:space-between; color:#ffffff; font-weight:500; font-size:.92rem; border-radius:9px; padding:.65rem .85rem; margin-bottom:.45rem;
    background:linear-gradient(90deg,var(--blue2),var(--blue)); box-shadow:0 8px 18px rgba(99,102,241,.3); }
[class*="st-key-academic_menu"] [role="radiogroup"] { gap:.15rem; padding-left:.55rem; }
[class*="st-key-academic_menu"] [role="radiogroup"] label { padding:.42rem .3rem; border-radius:7px; width:100%; }
[class*="st-key-academic_menu"] [role="radiogroup"] label:hover { background:#f1f4fb; }
[class*="st-key-academic_menu"] [role="radiogroup"] label p { color:#4c5878; font-size:.87rem; }
[class*="st-key-academic_menu"] [role="radiogroup"] label:has(input:checked) p { color:var(--blue2) !important; font-weight:600; }

/* Section switcher */
[class*="st-key-section_"] { margin-bottom:.35rem; }
[class*="st-key-section_"] button { border-radius:8px; min-height:38px; padding:.3rem 1.2rem; background:#ffffff; border:1px solid var(--line); }
[class*="st-key-section_"] button p { color:var(--label); font-weight:500; font-size:.86rem; }
[class*="st-key-section_"] button[aria-checked="true"], [class*="st-key-section_"] button[kind="segmented_controlActive"] { background:linear-gradient(90deg,var(--blue2),var(--blue)); border-color:var(--blue2); box-shadow:0 6px 14px rgba(99,102,241,.28); }
[class*="st-key-section_"] button[aria-checked="true"] p, [class*="st-key-section_"] button[kind="segmented_controlActive"] p { color:#ffffff !important; }

/* Browse total */
.total-line { text-align:right; color:#99a2bb; font-size:1.02rem; margin-top:.3rem; }
.total-line strong { color:var(--green); font-weight:700; font-size:1.1rem; margin-left:.25rem; }
.total-line .scope { font-size:.74rem; color:#a7afc4; display:block; }

/* Dashboard */
.metric-card { background:var(--card); border:1px solid #eceef6; border-radius:14px; padding:1.05rem 1.15rem; box-shadow:0 2px 10px rgba(43,53,83,.05); display:flex; align-items:center; gap:.95rem; min-height:88px; }
.metric-icon { width:44px; height:44px; border-radius:11px; display:grid; place-items:center; color:#fff; background:var(--accent); font-weight:600; flex:none; box-shadow:0 6px 14px color-mix(in srgb, var(--accent) 35%, transparent); }
.metric-value { font-weight:700; font-size:1.45rem; color:var(--ink); line-height:1.1; }
.metric-label { color:var(--muted); font-size:.76rem; margin-top:.1rem; }
.section-card { background:var(--card); border:1px solid #eceef6; border-radius:14px; padding:1.05rem 1.2rem; box-shadow:0 2px 10px rgba(43,53,83,.05); height:100%; }
.section-title { font-weight:600; font-size:.95rem; color:var(--ink); }
.section-copy { color:var(--muted); font-size:.76rem; margin-bottom:.75rem; }
.bar-row { display:grid; grid-template-columns:minmax(90px,1.25fr) 3fr 36px; gap:.6rem; align-items:center; margin:.55rem 0; }
.bar-label { color:#55607f; font-size:.77rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.bar-track { height:8px; border-radius:99px; background:#eef0f6; overflow:hidden; }
.bar-fill { height:100%; border-radius:99px; background:var(--bar); }
.bar-value { color:var(--ink); font-size:.76rem; font-weight:600; text-align:right; }
.step { display:flex; gap:.7rem; align-items:flex-start; padding:.5rem 0; border-bottom:1px solid #f0f1f6; }
.step:last-child { border-bottom:0; }
.step-dot { width:24px; height:24px; border-radius:50%; flex:none; display:grid; place-items:center; font-size:.72rem; font-weight:600; background:#eef0f6; color:var(--label); }
.step.done .step-dot { background:#def7e7; color:var(--green); }
.step-name { font-size:.84rem; font-weight:500; color:var(--ink); }
.step-text { font-size:.74rem; color:var(--muted); }

/* Generator */
.stepper { display:flex; gap:.5rem; margin:0 0 1rem; flex-wrap:wrap; }
.stepper .item { display:flex; align-items:center; gap:.5rem; background:#fff; border-radius:99px; padding:.34rem .9rem .34rem .4rem; font-size:.8rem; color:var(--muted); box-shadow:0 2px 8px rgba(43,53,83,.05); }
.stepper .num { width:24px; height:24px; border-radius:50%; display:grid; place-items:center; background:#eef0f6; color:var(--label); font-weight:600; font-size:.74rem; }
.stepper .item.on { color:var(--ink); font-weight:500; }
.stepper .item.on .num { background:linear-gradient(135deg,var(--blue2),var(--blue)); color:#fff; }
.stepper .item.done .num { background:#def7e7; color:var(--green); }
.card-title { font-weight:600; color:var(--ink); font-size:1rem; margin-bottom:.1rem; }
.card-copy { color:var(--muted); font-size:.8rem; margin-bottom:.55rem; }
.status-pill { display:inline-flex; align-items:center; gap:.4rem; border-radius:99px; padding:.3rem .75rem; font-size:.75rem; font-weight:500; }
.status-pill.ready { background:#def7e7; color:#128a42; }
.status-pill.pending { background:#fff2d9; color:#a56a07; }
.banner { border-radius:9px; padding:.65rem .9rem; font-size:.84rem; margin:.25rem 0 .55rem; }
.banner.ok { background:#def7e7; color:#116f37; }
.banner.note { background:#eaf1ff; color:#2a53b5; }
.banner.warn { background:#fff2d9; color:#8b5a06; }
.banner.err { background:#ffe6e6; color:#b13030; }
[class*="st-key-fmt_"] { background:#f8f9fd; border:1px solid var(--line); border-radius:9px; padding:.6rem .6rem .5rem; min-height:112px; }
[class*="st-key-fmt_"]:has(input[type="checkbox"]:checked) { background:#eef4ff; border-color:#b9d0ff; }
[class*="st-key-fmt_"] [data-testid="stVerticalBlock"] { gap:.2rem; }
[class*="st-key-fmt_"] label p { font-weight:600; color:var(--ink) !important; font-size:.85rem; }
.fmt-meta { color:var(--muted); font-size:.7rem; margin-top:-.1rem; }
.fmt-star { color:#e59a08; }
.alloc { text-align:right; font-size:.82rem; color:var(--label); margin:.1rem 0 .25rem; }
.alloc strong { border-radius:99px; padding:.18rem .6rem; margin-left:.3rem; font-weight:600; }
.alloc.ok strong { background:#def7e7; color:#128a42; }
.alloc.bad strong { background:#ffe6e6; color:#c23b3b; }
.estimate { display:flex; gap:1.4rem; flex-wrap:wrap; background:#f8f9fd; border:1px dashed #d9deea; border-radius:9px; padding:.55rem .9rem; font-size:.78rem; color:var(--label); margin:.3rem 0 .6rem; }
.estimate b { color:var(--ink); font-weight:600; }

/* Question display */
.chip { display:inline-block; border-radius:6px; padding:.1rem .5rem; font-size:.7rem; font-weight:500; background:#eef0f6; color:var(--label); margin:0 .25rem .25rem 0; }
.chip.type { background:#e6eeff; color:var(--blue2); }
.chip.EASY { background:#def7e7; color:#128a42; }
.chip.MEDIUM { background:#fff2d9; color:#a56a07; }
.chip.HARD { background:#ffe6e6; color:#c23b3b; }
.opt { display:block; background:#f7f8fc; border-radius:7px; padding:.38rem .65rem; color:#55607f; font-size:.84rem; margin:.2rem 0; }
.opt.ok { background:#def7e7; color:#116f37; font-weight:500; }
.qa-label { color:var(--label); font-size:.74rem; font-weight:600; letter-spacing:.03em; text-transform:uppercase; margin:.5rem 0 .1rem; display:block; }
.part-marks { color:var(--muted); font-size:.72rem; }
.scheme-row { display:block; color:#55607f; font-size:.83rem; padding:.12rem 0; }
.scheme-row b { color:var(--blue2); font-weight:600; }
[data-testid="stExpander"] { background:#ffffff; border:1px solid var(--line); border-radius:9px; }
[data-testid="stExpander"] summary p { color:var(--ink); font-size:.86rem; }

[data-testid="stAlert"] { border-radius:9px; }
[data-testid="stMain"] [data-testid="stSelectbox"] [role="group"], [data-testid="stMain"] [data-testid="stNumberInputContainer"],
[data-testid="stMain"] [data-testid="stTextInputRootElement"], [data-testid="stMain"] [data-baseweb="textarea"] { border-color:#e1e4ee; border-radius:8px; }
.stTextInput input, .stTextArea textarea, .stNumberInput input { background:#ffffff !important; }
[data-testid="stNumberInputStepDown"], [data-testid="stNumberInputStepUp"] { background:#f3f5fa; }
[data-testid="stFileUploaderDropzone"] { background:#f8f9fd; border:1px dashed #cfd5e4; border-radius:9px; }

/* Typography inside the pages */
[data-testid="stMain"] :is(.page-title, .section-title, .card-title, .metric-value, .academic-head, h1, h2, h3, h4),
[data-testid="stMain"] [data-testid="stMarkdownContainer"] :is(.page-title, .section-title, .card-title, .metric-value, .academic-head) { font-family:var(--font-head); }
.page-title { font-weight:700; font-size:1.6rem; letter-spacing:-.02em; color:var(--ink); }
.page-copy { font-size:.9rem; line-height:1.55; color:var(--muted); }
.crumbs { font-size:.8rem; font-weight:500; color:var(--muted); }
.section-title, .card-title { font-weight:700; font-size:1rem; letter-spacing:-.01em; color:var(--ink); }
.section-copy, .card-copy { font-size:.8rem; line-height:1.5; }
.metric-value { font-weight:800; font-size:1.6rem; letter-spacing:-.02em; font-variant-numeric:tabular-nums; }
.metric-label { font-size:.8rem; color:var(--muted); }
.metric-card .metric-label { font-size:.72rem; font-weight:500; letter-spacing:.05em; text-transform:uppercase; }
.metric-icon { font-family:var(--font-head); font-weight:700; }
[data-testid="stMain"] [data-testid="stMarkdownContainer"] p { font-size:.92rem; line-height:1.6; }
[data-testid="stMain"] [data-testid="stWidgetLabel"] p { font-size:.8rem; font-weight:600; letter-spacing:.01em; color:var(--label); }
.th { font-size:.7rem; font-weight:600; letter-spacing:.07em; color:#5b6585; }
.td { font-size:.85rem; line-height:1.5; color:#4a5470; font-variant-numeric:tabular-nums; }
.td.strong { color:var(--ink); font-weight:500; }
.bar-label { font-size:.8rem; color:#4a5470; }
.bar-value, .total-line strong, .alloc strong, .estimate b { font-variant-numeric:tabular-nums; }
.inline-label, .qa-label { font-size:.72rem; font-weight:600; letter-spacing:.07em; text-transform:uppercase; color:#5b6585; }
.form-label { font-size:.86rem; font-weight:500; color:var(--label); }
.chip { font-size:.7rem; font-weight:600; letter-spacing:.01em; }
.opt, .scheme-row { font-size:.88rem; line-height:1.55; }
.stButton > button p, .stFormSubmitButton > button p, .stDownloadButton > button p { font-weight:500; }
[class*="st-key-section_"] button p { font-weight:600; }
[data-testid="stMain"] input, [data-testid="stMain"] textarea, [data-testid="stMain"] [data-baseweb="select"] div { font-family:var(--font-body); font-size:.9rem; }
[data-testid="stExpander"] summary p { font-weight:500; }

/* ============================================================================
   2026 refresh: a calmer, sharper look for the pages. Overrides the rules above;
   only appearance changes, every widget and key stays the same.
   ============================================================================ */
:root {
    --font-body:"Geist", "Inter", system-ui, -apple-system, "Segoe UI", sans-serif;
    --font-head:"Geist", "Inter", system-ui, sans-serif;
    --font-mono:"Geist Mono", ui-monospace, "SFMono-Regular", Consolas, monospace;
    --ink:#0f172a; --muted:#64748b; --label:#475569; --line:#e5e7eb; --line2:#eef0f4;
    --bg:#f7f8fa; --card:#ffffff; --zebra:#fafbfc;
    --brand:#4f46e5; --brand-ink:#4338ca; --brand-soft:#eef2ff; --brand-ring:rgba(79,70,229,.18);
}
[data-testid="stAppViewContainer"], [data-testid="stHeader"] {
    background:radial-gradient(1200px 400px at 85% -10%, rgba(79,70,229,.06), transparent 60%), var(--bg); }
[data-testid="stMainBlockContainer"] { padding:2.6rem 2.4rem 4rem; max-width:1440px; }
.stApp { font-feature-settings:"ss01","cv01"; }

/* Page header */
.page-head { align-items:flex-end; margin:.4rem 0 1.25rem; }
.page-title { font-family:var(--font-head); font-weight:650; font-size:2rem; letter-spacing:-.035em; line-height:1.1; color:var(--ink); }
.page-copy { font-size:.92rem; color:var(--muted); margin-top:.45rem; line-height:1.5; }
.crumbs { display:inline-flex; align-items:center; background:var(--card); border:1px solid var(--line); border-radius:999px;
    padding:.32rem .8rem; font-size:.76rem; font-weight:500; color:var(--muted); box-shadow:0 1px 2px rgba(15,23,42,.04); }
.crumbs .sep { color:#cbd5e1; margin:0 .45rem; }
.crumbs .now { color:var(--brand); font-weight:600; }

/* Section tabs: one track, the active tab is a raised white pill */
[class*="st-key-section_"] { margin-bottom:.6rem; }
[class*="st-key-section_"] [data-testid="stButtonGroup"] > div, [class*="st-key-section_"] [role="radiogroup"] {
    display:inline-flex; gap:.2rem; background:#eceef3; border:1px solid var(--line2); border-radius:12px; padding:.25rem; }
[class*="st-key-section_"] button { background:transparent !important; border:0 !important; border-radius:9px !important; min-height:34px;
    padding:.25rem 1.05rem; box-shadow:none !important; transition:background .15s ease, box-shadow .15s ease; }
[class*="st-key-section_"] button p { color:var(--muted) !important; font-weight:550; font-size:.85rem; }
[class*="st-key-section_"] button:hover p { color:var(--ink) !important; }
[class*="st-key-section_"] button[aria-checked="true"], [class*="st-key-section_"] button[kind="segmented_controlActive"] {
    background:#ffffff !important; box-shadow:0 1px 2px rgba(15,23,42,.08), 0 2px 8px rgba(15,23,42,.06) !important; }
[class*="st-key-section_"] button[aria-checked="true"] p, [class*="st-key-section_"] button[kind="segmented_controlActive"] p { color:var(--ink) !important; font-weight:600; }

/* Cards */
[class*="st-key-card_"] { border:1px solid var(--line) !important; border-radius:16px; padding:1.35rem 1.45rem 1.2rem;
    box-shadow:0 1px 2px rgba(15,23,42,.04), 0 12px 32px -18px rgba(15,23,42,.12); }
.card-title { font-family:var(--font-head); font-size:1.05rem; font-weight:650; letter-spacing:-.015em; }
.card-copy { font-size:.84rem; line-height:1.5; }

/* Labels and inputs */
[data-testid="stMain"] [data-testid="stWidgetLabel"] p { font-size:.78rem; font-weight:600; color:var(--label); letter-spacing:0; }
[data-testid="stMain"] [data-testid="stTextInputRootElement"], [data-testid="stMain"] [data-testid="stNumberInputContainer"],
[data-testid="stMain"] [data-testid="stSelectbox"] [role="group"], [data-testid="stMain"] [data-baseweb="textarea"] {
    border:1px solid var(--line) !important; border-radius:10px !important; background:#ffffff !important; min-height:42px;
    transition:border-color .15s ease, box-shadow .15s ease; }
[data-testid="stMain"] [data-testid="stSelectbox"] [role="group"]:hover, [data-testid="stMain"] [data-testid="stTextInputRootElement"]:hover { border-color:#cbd5e1 !important; }
[data-testid="stMain"] [data-testid="stTextInputRootElement"]:focus-within, [data-testid="stMain"] [data-testid="stSelectbox"] [role="group"]:focus-within,
[data-testid="stMain"] [data-baseweb="textarea"]:focus-within { border-color:var(--brand) !important; box-shadow:0 0 0 4px var(--brand-ring) !important; }
[data-testid="stMain"] input::placeholder, [data-testid="stMain"] textarea::placeholder { color:#94a3b8; }
[data-testid="stMain"] [data-testid="stSelectbox"] input { font-size:.9rem; }

/* Buttons: one solid primary, quiet secondaries */
.stButton > button, .stFormSubmitButton > button, .stDownloadButton > button { border-radius:10px; min-height:42px; font-weight:550;
    transition:background .15s ease, box-shadow .15s ease, transform .1s ease, border-color .15s ease; }
.stButton > button:active, .stFormSubmitButton > button:active { transform:translateY(1px); }
[class*="st-key-btn_blue"] button, [class*="st-key-btn_cyan"] button {
    background:var(--brand) !important; border:1px solid var(--brand-ink) !important;
    box-shadow:0 1px 2px rgba(15,23,42,.12), inset 0 1px 0 rgba(255,255,255,.18) !important; }
[class*="st-key-btn_blue"] button:hover, [class*="st-key-btn_cyan"] button:hover { background:var(--brand-ink) !important; filter:none; }
[class*="st-key-btn_amber"] button { background:#ffffff !important; border:1px solid var(--line) !important; box-shadow:0 1px 2px rgba(15,23,42,.05) !important; }
[class*="st-key-btn_amber"] button p { color:var(--ink) !important; }
[class*="st-key-btn_amber"] button:hover { background:#f8fafc !important; border-color:#cbd5e1 !important; filter:none; }
[class*="st-key-btn_red"] button { background:#fff1f2 !important; border:1px solid #fecdd3 !important; box-shadow:none !important; }
[class*="st-key-btn_red"] button p { color:#be123c !important; }
[class*="st-key-btn_red"] button:hover { background:#ffe4e6 !important; filter:none; }
[class*="st-key-btn_"] button:disabled { background:#f1f5f9 !important; border-color:var(--line) !important; box-shadow:none !important; }
[class*="st-key-btn_"] button:disabled p { color:#94a3b8 !important; }
[class*="st-key-btn_"] button p { font-weight:550; font-size:.87rem; letter-spacing:-.005em; }

/* Result count */
.total-line { display:flex; justify-content:flex-end; align-items:baseline; gap:.45rem; margin-top:.6rem; color:var(--muted); font-size:.82rem; }
.total-line strong { font-family:var(--font-mono); color:var(--ink); font-size:1.35rem; font-weight:600; letter-spacing:-.02em; margin:0; }
.total-line .scope { display:inline; font-size:.8rem; color:var(--muted); }

/* Question list: each question is a quiet card row */
[data-testid="stMain"] [data-testid="stExpander"] { background:#ffffff; border:1px solid var(--line); border-radius:12px; margin-bottom:.15rem;
    box-shadow:0 1px 2px rgba(15,23,42,.03); transition:border-color .15s ease, box-shadow .15s ease; overflow:hidden; }
[data-testid="stMain"] [data-testid="stExpander"]:hover { border-color:#c7d2fe; box-shadow:0 4px 14px -6px rgba(79,70,229,.25); }
[data-testid="stMain"] [data-testid="stExpander"] details { border:0 !important; }
[data-testid="stMain"] [data-testid="stExpander"] summary { padding:.7rem 1rem; }
[data-testid="stMain"] [data-testid="stExpander"] summary:hover { background:#fafbff; }
[data-testid="stMain"] [data-testid="stExpander"] summary p { font-size:.9rem; font-weight:450; color:var(--ink); line-height:1.5; }
[data-testid="stMain"] [data-testid="stExpander"] summary p strong { font-family:var(--font-mono); color:#94a3b8; font-weight:500; margin-right:.25rem; }
[data-testid="stMain"] [data-testid="stExpander"] details[open] summary { border-bottom:1px solid var(--line2); }
[data-testid="stMain"] [data-testid="stExpander"] [data-testid="stExpanderDetails"] { padding:1rem 1.15rem 1.1rem; }

/* Question chips */
.chip { border-radius:6px; padding:.14rem .5rem; font-size:.7rem; font-weight:600; border:1px solid transparent; }
.chip { background:#f1f5f9; color:#475569; }
.chip.type { background:var(--brand-soft); color:var(--brand-ink); border-color:#e0e7ff; }
.chip.EASY { background:#ecfdf5; color:#047857; border-color:#d1fae5; }
.chip.MEDIUM { background:#fffbeb; color:#b45309; border-color:#fef3c7; }
.chip.HARD { background:#fff1f2; color:#be123c; border-color:#ffe4e6; }
.opt { border:1px solid var(--line2); background:#fafbfc; border-radius:9px; padding:.45rem .75rem; }
.opt.ok { background:#ecfdf5; border-color:#a7f3d0; color:#065f46; }
.qa-label { color:var(--muted); }

/* Generator */
.stepper { gap:0; margin:.2rem 0 1.25rem; background:#ffffff; border:1px solid var(--line); border-radius:14px; padding:.35rem; display:inline-flex;
    box-shadow:0 1px 2px rgba(15,23,42,.04); }
.stepper .item { background:transparent; box-shadow:none; border-radius:10px; padding:.45rem 1rem .45rem .5rem; font-size:.83rem; color:var(--muted); position:relative; }
.stepper .item + .item::before { content:""; position:absolute; left:-1px; top:50%; width:1px; height:16px; margin-top:-8px; background:var(--line); }
.stepper .num { width:24px; height:24px; background:#f1f5f9; color:#64748b; font-family:var(--font-mono); font-size:.72rem; }
.stepper .item.on { background:var(--brand-soft); color:var(--brand-ink); font-weight:600; }
.stepper .item.on::before, .stepper .item.on + .item::before { opacity:0; }
.stepper .item.on .num { background:var(--brand); color:#ffffff; box-shadow:0 0 0 3px rgba(79,70,229,.15); }
.stepper .item.done { color:var(--ink); }
.stepper .item.done .num { background:#ecfdf5; color:#047857; }
.banner { border-radius:10px; border:1px solid transparent; font-size:.84rem; }
.banner.ok { background:#ecfdf5; color:#065f46; border-color:#d1fae5; }
.banner.note { background:var(--brand-soft); color:var(--brand-ink); border-color:#e0e7ff; }
.banner.warn { background:#fffbeb; color:#92400e; border-color:#fef3c7; }
.banner.err { background:#fff1f2; color:#9f1239; border-color:#ffe4e6; }
.estimate { background:#fafbfc; border:1px solid var(--line); border-radius:12px; }
[class*="st-key-fmt_"] { background:#ffffff; border:1px solid var(--line); border-radius:12px; transition:border-color .15s ease, background .15s ease; }
[class*="st-key-fmt_"]:has(input[type="checkbox"]:checked) { background:#f5f7ff; border-color:#a5b4fc; box-shadow:0 0 0 3px rgba(79,70,229,.08); }
[data-testid="stFileUploaderDropzone"] { background:#fafbff; border:1.5px dashed #c7d2fe; border-radius:14px; }

/* Lists and tables */
[class*="st-key-thead_"] { background:#f8fafc; border-top:0; border-bottom:1px solid var(--line); border-radius:10px 10px 0 0; }
.th { font-size:.7rem; font-weight:600; letter-spacing:.06em; color:#64748b; }
[class*="st-key-rowb_"] { background:#ffffff; }
[class*="st-key-rowa_"]:hover, [class*="st-key-rowb_"]:hover { background:#fafbff; }

/* Academic menu */
[class*="st-key-academic_menu"] { border:1px solid var(--line); border-radius:14px; box-shadow:0 1px 2px rgba(15,23,42,.04); }
.academic-head { background:var(--ink); box-shadow:none; border-radius:10px; font-weight:600; }
[class*="st-key-academic_menu"] [role="radiogroup"] label:has(input:checked) { background:var(--brand-soft); }
[class*="st-key-academic_menu"] [role="radiogroup"] label:has(input:checked) p { color:var(--brand-ink) !important; }

/* ============================================================================
   Question finder: a search bar with filter pills, a results bar, one list.
   ============================================================================ */
[class*="st-key-finder_"] { gap:.7rem; margin:.2rem 0 1.4rem; }

/* The search bar: one large field with the button inside the same rounded shell */
[class*="st-key-searchbar_"] { background:#ffffff; border:1px solid var(--line); border-radius:18px; padding:.4rem .4rem .4rem .6rem;
    box-shadow:0 1px 2px rgba(15,23,42,.04), 0 16px 40px -24px rgba(15,23,42,.25); transition:border-color .15s ease, box-shadow .15s ease; }
[class*="st-key-searchbar_"]:focus-within { border-color:#a5b4fc; box-shadow:0 0 0 5px var(--brand-ring), 0 16px 40px -24px rgba(79,70,229,.35); }
[class*="st-key-searchbar_"] [data-testid="stHorizontalBlock"] { gap:.4rem; }
[class*="st-key-searchbar_"] [data-testid="stTextInputRootElement"] { border:0 !important; box-shadow:none !important; background:transparent !important; min-height:48px;
    padding-left:2rem; background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='18' height='18' viewBox='0 0 24 24' fill='none' stroke='%2394a3b8' stroke-width='2.2' stroke-linecap='round'%3E%3Ccircle cx='11' cy='11' r='7'/%3E%3Cpath d='m20 20-3.5-3.5'/%3E%3C/svg%3E") !important;
    background-repeat:no-repeat !important; background-position:.35rem 50% !important; }
[class*="st-key-searchbar_"] [data-testid="stTextInputRootElement"]:focus-within { box-shadow:none !important; }
[class*="st-key-searchbar_"] input { font-size:1rem !important; color:var(--ink); background:transparent !important; }
[class*="st-key-searchbar_"] [class*="st-key-btn_"] button { min-height:46px; border-radius:13px; }

/* Filter pills: compact rounded dropdowns, no form labels */
[class*="st-key-pills_"] [data-testid="stHorizontalBlock"] { gap:.5rem; align-items:center; }
[class*="st-key-pills_"] [data-testid="stSelectbox"] [role="group"] { min-height:36px !important; border-radius:999px !important; background:#ffffff !important;
    border:1px solid var(--line) !important; padding-left:.35rem; box-shadow:0 1px 1px rgba(15,23,42,.03); }
[class*="st-key-pills_"] [data-testid="stSelectbox"] [role="group"]:hover { border-color:#c7d2fe !important; background:#fafbff !important; }
[class*="st-key-pills_"] [data-testid="stSelectbox"] input { font-size:.84rem !important; }
[class*="st-key-pills_"] [data-baseweb="select"] [aria-disabled="true"], [class*="st-key-pills_"] [data-testid="stSelectbox"] [role="group"][aria-disabled="true"] { background:#f8fafc !important; opacity:.7; }
/* A pill that holds a value turns indigo, so active filters stand out */
[class*="st-key-pills_"] [data-testid="stSelectbox"] [role="group"]:has(input:not([value=""])) {
    background:var(--brand-soft) !important; border-color:#a5b4fc !important; }
[class*="st-key-pills_"] [data-testid="stSelectbox"] [role="group"]:has(input:not([value=""])) input { color:var(--brand-ink) !important; font-weight:600; }
[class*="st-key-pills_"] [data-testid="stSelectbox"] [role="group"]:has(input:disabled) { background:#f8fafc !important; opacity:.65; }

/* "Clear" is a quiet text link, not a big button */
[class*="st-key-link_"] button { background:transparent !important; border:0 !important; box-shadow:none !important; min-height:36px !important;
    padding:.2rem .5rem !important; border-radius:8px !important; }
[class*="st-key-link_"] button p, [class*="st-key-link_"] button span { color:var(--muted) !important; font-size:.84rem !important; font-weight:550; }
[class*="st-key-link_"] button:hover { background:#f1f5f9 !important; }
[class*="st-key-link_"] button:hover p, [class*="st-key-link_"] button:hover span { color:var(--ink) !important; }

/* Results bar */
.results-bar { display:flex; justify-content:space-between; align-items:baseline; padding:0 .25rem .55rem; border-bottom:1px solid var(--line); margin-bottom:.1rem; }
.results-bar .total-line { display:flex; align-items:baseline; gap:.45rem; margin:0; justify-content:flex-start; }
.results-bar .total-line strong { font-family:var(--font-mono); font-size:1.45rem; font-weight:600; color:var(--ink); letter-spacing:-.03em; }
.results-bar .total-line .scope { font-size:.86rem; color:var(--muted); }
.results-range { font-size:.8rem; color:var(--muted); font-family:var(--font-mono); }

/* One continuous list: rows are divided by hairlines inside a single surface */
[class*="st-key-qlist_"] { background:#ffffff; border:1px solid var(--line); border-radius:16px; overflow:hidden; gap:0 !important;
    box-shadow:0 1px 2px rgba(15,23,42,.04), 0 20px 48px -32px rgba(15,23,42,.18); margin-top:.6rem; }
[class*="st-key-qlist_"] [data-testid="stExpander"] { border:0 !important; border-radius:0 !important; margin:0 !important; box-shadow:none !important;
    border-bottom:1px solid var(--line2) !important; background:transparent !important; }
[class*="st-key-qlist_"] [data-testid="stElementContainer"]:last-child [data-testid="stExpander"],
[class*="st-key-qlist_"] > div:last-child [data-testid="stExpander"] { border-bottom:0 !important; }
[class*="st-key-qlist_"] [data-testid="stExpander"]:hover { box-shadow:none !important; }
[class*="st-key-qlist_"] [data-testid="stExpander"] summary { padding:.95rem 1.25rem; position:relative; }
[class*="st-key-qlist_"] [data-testid="stExpander"] summary:hover { background:#fafbff; }
[class*="st-key-qlist_"] [data-testid="stExpander"] summary::before { content:""; position:absolute; left:0; top:22%; bottom:22%; width:3px; border-radius:0 3px 3px 0;
    background:var(--brand); opacity:0; transition:opacity .15s ease; }
[class*="st-key-qlist_"] [data-testid="stExpander"] summary:hover::before, [class*="st-key-qlist_"] [data-testid="stExpander"] details[open] summary::before { opacity:1; }
[class*="st-key-qlist_"] [data-testid="stExpander"] summary p { font-size:.93rem; font-weight:500; color:var(--ink); }
[class*="st-key-qlist_"] [data-testid="stExpander"] summary p strong { color:#cbd5e1; font-weight:500; font-size:.82rem; }
[class*="st-key-qlist_"] [data-testid="stExpander"] summary span[class*="badge"], [class*="st-key-qlist_"] [data-testid="stExpander"] summary p span { font-size:.72rem; }
[class*="st-key-qlist_"] [data-testid="stExpander"] details[open] { background:#fcfcfe; }
[class*="st-key-qlist_"] [data-testid="stExpander"] details[open] summary { border-bottom:1px dashed var(--line); }
[class*="st-key-qlist_"] [data-testid="stExpanderDetails"] { padding:1.1rem 1.4rem 1.25rem 1.55rem !important; }

/* ============================================================================
   Nov 2026 refresh: icons, a dashboard welcome panel, ring and stacked charts,
   crumbs above the title, and a gentle entrance animation.
   ============================================================================ */
.stApp .msym, .msym { font-family:"Material Symbols Rounded" !important; font-weight:normal; font-style:normal; font-size:22px; line-height:1;
    letter-spacing:normal; text-transform:none; white-space:nowrap; direction:ltr; -webkit-font-smoothing:antialiased;
    font-variation-settings:"FILL" 1, "wght" 500; display:inline-block; }
@keyframes qb-rise { from { opacity:0; transform:translateY(6px); } to { opacity:1; transform:none; } }
.metric-card, .section-card, [class*="st-key-card_"], [class*="st-key-hero_"], .howto-card { animation:qb-rise .35s ease both; }

/* Page header: crumbs sit above the title */
.page-head { display:block; margin:.2rem 0 1.3rem; }
.page-head .crumbs { display:flex; background:none; border:0; box-shadow:none; padding:0; margin-bottom:.55rem; font-size:.74rem;
    letter-spacing:.02em; color:#94a3b8; }
.page-head .crumbs .sep { color:#cbd5e1; }
.page-head .crumbs .now { color:var(--brand); }

/* Metric cards: a tinted icon tile, the number, and a hover lift */
.metric-card { border:1px solid var(--line); border-radius:16px; padding:1rem 1.1rem; min-height:92px; gap:.9rem; position:relative; overflow:hidden;
    box-shadow:0 1px 2px rgba(15,23,42,.04); transition:transform .18s ease, box-shadow .18s ease, border-color .18s ease; }
.metric-card::after { content:""; position:absolute; right:-28px; top:-28px; width:90px; height:90px; border-radius:50%;
    background:color-mix(in srgb, var(--accent) 9%, transparent); }
.metric-card:hover { transform:translateY(-2px); border-color:color-mix(in srgb, var(--accent) 35%, var(--line));
    box-shadow:0 14px 30px -18px color-mix(in srgb, var(--accent) 60%, transparent); }
.metric-icon { width:46px; height:46px; border-radius:13px; background:color-mix(in srgb, var(--accent) 13%, #ffffff);
    color:var(--accent); box-shadow:none; }
.metric-icon .msym { font-size:24px; }
.metric-value { font-family:var(--font-head); font-size:1.65rem; font-weight:700; letter-spacing:-.03em; }
.metric-card .metric-label { font-size:.7rem; letter-spacing:.07em; }

/* Dashboard welcome panel */
[class*="st-key-hero_"] { position:relative; overflow:hidden; border-radius:20px; padding:1.6rem 1.8rem 1.4rem; margin-bottom:.4rem;
    background:radial-gradient(500px 220px at 100% 0%, rgba(34,211,238,.35), transparent 65%),
               radial-gradient(420px 260px at 0% 100%, rgba(167,139,250,.35), transparent 60%),
               linear-gradient(120deg,#312e81 0%,#4f46e5 55%,#6366f1 100%);
    box-shadow:0 24px 50px -28px rgba(79,70,229,.7); }
[class*="st-key-hero_"]::after { content:""; position:absolute; inset:0; pointer-events:none;
    background-image:radial-gradient(rgba(255,255,255,.13) 1px, transparent 1px); background-size:18px 18px;
    mask-image:linear-gradient(90deg, transparent 35%, #000 100%); -webkit-mask-image:linear-gradient(90deg, transparent 35%, #000 100%); }
.hero-kicker { color:#c7d2fe; font-size:.74rem; font-weight:600; letter-spacing:.14em; text-transform:uppercase; }
.hero-title { font-family:var(--font-head); color:#ffffff; font-size:1.85rem; font-weight:700; letter-spacing:-.035em; line-height:1.15; margin-top:.35rem; }
.hero-copy { color:#e0e7ff; font-size:.95rem; margin-top:.4rem; max-width:620px; line-height:1.5; }
[class*="st-key-hero_"] [data-testid="stHorizontalBlock"] { margin-top:.9rem; position:relative; z-index:1; }
[class*="st-key-hero_"] .stButton > button { background:rgba(255,255,255,.12) !important; border:1px solid rgba(255,255,255,.22) !important;
    color:#ffffff !important; backdrop-filter:blur(6px); box-shadow:none !important; }
[class*="st-key-hero_"] .stButton > button p, [class*="st-key-hero_"] .stButton > button span { color:#ffffff !important; }
[class*="st-key-hero_"] .stButton > button:hover { background:rgba(255,255,255,.22) !important; }
[class*="st-key-hero_"] [class*="st-key-btn_blue"] button { background:#ffffff !important; border-color:#ffffff !important;
    box-shadow:0 8px 20px -10px rgba(15,23,42,.5) !important; }
[class*="st-key-hero_"] [class*="st-key-btn_blue"] button p, [class*="st-key-hero_"] [class*="st-key-btn_blue"] button span { color:var(--brand-ink) !important; }
[class*="st-key-hero_"] [class*="st-key-btn_blue"] button:hover { background:#eef2ff !important; }

/* Section cards */
.section-card { border:1px solid var(--line); border-radius:16px; padding:1.15rem 1.3rem; box-shadow:0 1px 2px rgba(15,23,42,.04); }
.section-head { display:flex; align-items:center; gap:.6rem; margin-bottom:.15rem; }
.section-head .msym { font-size:19px; color:var(--brand); background:var(--brand-soft); border-radius:8px; padding:.3rem; }
.bar-row { grid-template-columns:minmax(110px,1.4fr) 3fr 40px; }
.bar-track { height:9px; background:#f1f5f9; }
.bar-fill { background:linear-gradient(90deg, color-mix(in srgb, var(--bar) 70%, #ffffff), var(--bar)); }

/* Difficulty: one stacked bar with a legend */
.stack { display:flex; height:14px; border-radius:99px; overflow:hidden; background:#f1f5f9; margin:.9rem 0 1rem; gap:2px; }
.stack span { display:block; height:100%; }
.legend { display:grid; gap:.55rem; }
.legend-row { display:flex; align-items:center; gap:.6rem; font-size:.84rem; color:#475569; }
.legend-row i { width:10px; height:10px; border-radius:3px; flex:none; }
.legend-row b { margin-left:auto; color:var(--ink); font-weight:600; font-variant-numeric:tabular-nums; }
.legend-row em { font-style:normal; color:#94a3b8; font-size:.76rem; width:3.2rem; text-align:right; font-variant-numeric:tabular-nums; }

/* Coverage ring */
.ring-wrap { display:flex; align-items:center; gap:1.1rem; margin:.8rem 0 1rem; }
.ring { --p:0; width:92px; height:92px; border-radius:50%; flex:none; display:grid; place-items:center;
    background:conic-gradient(var(--brand) calc(var(--p) * 1%), #eef2ff 0); }
.ring > div { width:70px; height:70px; border-radius:50%; background:#ffffff; display:grid; place-items:center;
    font-family:var(--font-head); font-weight:700; font-size:1.1rem; color:var(--ink); letter-spacing:-.02em; }
.ring-copy b { display:block; font-family:var(--font-head); font-size:1.3rem; color:var(--ink); letter-spacing:-.02em; }
.ring-copy span { color:var(--muted); font-size:.8rem; }
.spend { display:flex; align-items:center; gap:.8rem; border-top:1px dashed var(--line); padding-top:.9rem; }
.spend .msym { color:#059669; background:#ecfdf5; border-radius:10px; padding:.45rem; font-size:20px; }
.spend b { display:block; font-family:var(--font-head); font-size:1.25rem; color:var(--ink); letter-spacing:-.02em; }
.spend span { color:var(--muted); font-size:.78rem; }

/* Table headers never break inside a word */
.th { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }

/* How it works, under the generator's first step */
.howto-card { display:grid; grid-template-columns:repeat(3, 1fr); gap:1rem; margin-top:1rem; }
.howto-step { background:#ffffff; border:1px solid var(--line); border-radius:16px; padding:1.1rem 1.2rem; position:relative; }
.howto-step .msym { color:var(--brand); background:var(--brand-soft); border-radius:12px; padding:.5rem; font-size:22px; }
.howto-step .n { position:absolute; top:1rem; right:1.1rem; font-family:var(--font-mono); color:#cbd5e1; font-size:.8rem; }
.howto-step b { display:block; margin-top:.75rem; color:var(--ink); font-family:var(--font-head); font-size:.98rem; letter-spacing:-.01em; }
.howto-step span { display:block; color:var(--muted); font-size:.83rem; line-height:1.5; margin-top:.25rem; }

/* Source Management section tabs carry icons */
[class*="st-key-section_"] button p { display:inline-flex; align-items:center; gap:.35rem; }
[class*="st-key-section_"] button span[data-testid="stIconMaterial"] { font-size:18px; }

/* Curriculum: Subjects, Chapters and Topics as three selectable tiles */
[class*="st-key-curriculum_tiles"] .stElementContainer, [class*="st-key-curriculum_tiles"] .stRadio { width:100% !important; }
[class*="st-key-curriculum_tiles"] [role="radiogroup"] { display:grid !important; grid-template-columns:repeat(3, 1fr); gap:.8rem; margin:.2rem 0 1.1rem; width:100%; }
[class*="st-key-curriculum_tiles"] [role="radiogroup"] > div { margin:0 !important; background:#ffffff; border:1px solid var(--line); border-radius:16px;
    box-shadow:0 1px 2px rgba(15,23,42,.04); transition:border-color .15s ease, box-shadow .15s ease, transform .15s ease; }
[class*="st-key-curriculum_tiles"] [role="radiogroup"] > div:hover { border-color:#c7d2fe; transform:translateY(-1px); box-shadow:0 10px 24px -16px rgba(79,70,229,.45); }
[class*="st-key-curriculum_tiles"] [data-testid="stRadioOption"] { width:100%; padding:1rem 1.15rem; margin:0; cursor:pointer; }
[class*="st-key-curriculum_tiles"] [data-testid="stRadioOption"] > div > div:first-child { display:none; }  /* the radio dot */
[class*="st-key-curriculum_tiles"] [data-testid="stRadioOption"] p { color:var(--muted) !important; font-size:.8rem !important; line-height:1.6; margin:0; }
[class*="st-key-curriculum_tiles"] [data-testid="stRadioOption"] p strong { color:var(--ink); font-size:1.02rem; font-weight:650; letter-spacing:-.01em; }
[class*="st-key-curriculum_tiles"] [data-testid="stRadioOption"] span[role="img"] { color:var(--brand); background:var(--brand-soft);
    border-radius:10px; padding:.35rem; font-size:20px !important; margin-right:.45rem; vertical-align:middle !important; }
[class*="st-key-curriculum_tiles"] [role="radiogroup"] > div[data-selected="true"] { border-color:var(--brand);
    background:linear-gradient(180deg,#f5f7ff,#ffffff); box-shadow:0 0 0 4px var(--brand-ring); }
[class*="st-key-curriculum_tiles"] [role="radiogroup"] > div[data-selected="true"] span[role="img"] { background:var(--brand); color:#ffffff; }

/* Status cells read as small pills */
.td.active, .td.inactive { display:inline-flex; align-items:center; gap:.35rem; border-radius:99px; padding:.12rem .6rem; font-size:.74rem; font-weight:600; }
.td.active { background:#ecfdf5; color:#047857; }
.td.inactive { background:#fff1f2; color:#be123c; }
.td.active::before, .td.inactive::before { content:""; width:6px; height:6px; border-radius:50%; background:currentColor; }

/* Source PDFs: a summary bar and a grid of cards */
[class*="st-key-sources_bar"] { background:#ffffff; border:1px solid var(--line); border-radius:16px; padding:.55rem .7rem .55rem 1.1rem; margin-bottom:.9rem;
    box-shadow:0 1px 2px rgba(15,23,42,.04); }
.src-stats { display:flex; gap:1.3rem; flex-wrap:wrap; color:var(--muted); font-size:.84rem; }
.src-stats b { color:var(--ink); font-family:var(--font-head); font-size:1.05rem; font-weight:650; margin-right:.2rem; font-variant-numeric:tabular-nums; }
[class*="st-key-srccard_"] { background:#ffffff; border:1px solid var(--line); border-radius:16px; padding:1rem 1rem .85rem; gap:.55rem;
    box-shadow:0 1px 2px rgba(15,23,42,.04); transition:border-color .15s ease, box-shadow .15s ease, transform .15s ease; animation:qb-rise .35s ease both; }
[class*="st-key-srccard_"]:hover { border-color:#c7d2fe; transform:translateY(-2px); box-shadow:0 16px 32px -22px rgba(79,70,229,.55); }
.src-top { display:flex; align-items:center; gap:.7rem; }
.src-top .msym { color:#e11d48; background:#fff1f2; border-radius:11px; padding:.5rem; font-size:22px; flex:none; }
.src-name { color:var(--ink); font-weight:600; font-size:.92rem; line-height:1.35; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.src-tags { display:flex; flex-wrap:nowrap; gap:.35rem; margin-top:.65rem; min-width:0; }
.src-tags span { background:#f1f5f9; color:#475569; border-radius:7px; padding:.15rem .5rem; font-size:.72rem; font-weight:500; min-width:0;
    flex:0 1 auto; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.src-tags span:first-child { flex:none; }
.src-tags span:first-child { background:var(--brand-soft); color:var(--brand-ink); }
.src-facts { color:#94a3b8; font-size:.76rem; margin:.55rem 0 .5rem; line-height:1.4; font-variant-numeric:tabular-nums; }
[class*="st-key-srccard_"] [data-testid="stMarkdownContainer"] { margin-bottom:0 !important; }
[class*="st-key-srccard_"] [data-testid="stElementContainer"]:has(.src-top) { margin-bottom:.2rem; }
[class*="st-key-srccard_"] .stButton > button { min-height:36px; border-radius:10px; }
[class*="st-key-srccard_"] [class*="st-key-src_generate_"] button { background:var(--brand-soft); border:1px solid #e0e7ff; }
[class*="st-key-srccard_"] [class*="st-key-src_generate_"] button p, [class*="st-key-srccard_"] [class*="st-key-src_generate_"] button span { color:var(--brand-ink) !important; }
[class*="st-key-srccard_"] [class*="st-key-src_generate_"] button:hover { background:var(--brand); }
[class*="st-key-srccard_"] [class*="st-key-src_generate_"] button:hover p, [class*="st-key-srccard_"] [class*="st-key-src_generate_"] button:hover span { color:#ffffff !important; }
[class*="st-key-srccard_"] [class*="st-key-icon_del"] button { width:100%; height:36px; border:1px solid var(--line); border-radius:10px; }
[class*="st-key-srccard_"] [class*="st-key-icon_del"] button:hover { background:#fff1f2; border-color:#fecdd3; }

/* Question Generator: its own typefaces, Sora for headings and DM Sans for text */
.stApp:has(.gen-scope) [data-testid="stMain"] :where(p, span, div, label, li, b, strong, input, textarea, button, small):where(:not(.msym, [data-testid="stIconMaterial"], [role="img"], .katex, .katex *)) {
    font-family:"DM Sans", system-ui, sans-serif !important; }
.stApp:has(.gen-scope) [data-testid="stMain"] :is(.page-title, .card-title, .section-title, .howto-step b, .stepper .item, .alloc strong, .estimate b),
.stApp:has(.gen-scope) [data-testid="stMain"] :is(.page-title, .card-title, .section-title, .howto-step b) * {
    font-family:"Sora", "DM Sans", system-ui, sans-serif !important; }
.stApp:has(.gen-scope) .page-title { font-weight:700; letter-spacing:-.04em; }
.stApp:has(.gen-scope) .card-title { font-weight:600; letter-spacing:-.02em; }
.stApp:has(.gen-scope) .stepper .num { font-family:"Sora", sans-serif !important; }

/* Question cards: Question Bank and Browse */
/* Layout switch: the chosen layout is a dark tile */
[class*="st-key-layout_"] [data-testid="stButtonGroup"] > div { display:inline-flex; gap:.2rem; background:#eef0f4; border:1px solid var(--line); border-radius:11px; padding:.2rem; }
[class*="st-key-layout_"] button { background:transparent !important; border:0 !important; min-height:32px !important; border-radius:8px !important;
    padding:.15rem .6rem !important; box-shadow:none !important; }
[class*="st-key-layout_"] button span[data-testid="stIconMaterial"] { color:#64748b; font-size:19px; }
[class*="st-key-layout_"] button:hover span[data-testid="stIconMaterial"] { color:var(--ink); }
[class*="st-key-layout_"] button[kind="segmented_controlActive"], [class*="st-key-layout_"] button[aria-checked="true"] {
    background:var(--ink) !important; box-shadow:0 2px 6px rgba(15,23,42,.25) !important; }
[class*="st-key-layout_"] button[kind="segmented_controlActive"] span[data-testid="stIconMaterial"],
[class*="st-key-layout_"] button[aria-checked="true"] span[data-testid="stIconMaterial"] { color:#ffffff !important; }

/* Sort: a rounded pill with a sort icon */
[class*="st-key-sort_"] [data-testid="stSelectbox"] [role="group"] { min-height:38px !important; border-radius:999px !important; padding-left:1.7rem;
    background:#ffffff url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%234f46e5' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M7 4v16M3 16l4 4 4-4M17 20V4M13 8l4-4 4 4'/%3E%3C/svg%3E") no-repeat .7rem 50% !important; }
[class*="st-key-sort_"] [data-testid="stSelectbox"] [role="group"]:hover { border-color:#a5b4fc !important; }
[class*="st-key-sort_"] [data-testid="stSelectbox"] input { font-size:.84rem !important; font-weight:550; color:var(--ink) !important; }
[class*="st-key-qgrid_"] { margin-top:.9rem; gap:.85rem; }
[class*="st-key-qcard_"] { background:#ffffff; border:1px solid var(--line); border-radius:14px; padding:.85rem 1rem .7rem 1.15rem; gap:.45rem; position:relative;
    overflow:hidden; box-shadow:0 1px 2px rgba(15,23,42,.04); transition:border-color .15s ease, box-shadow .15s ease; animation:qb-rise .3s ease both; }
[class*="st-key-qcard_"]::before { content:""; position:absolute; left:0; top:0; bottom:0; width:3px; background:var(--qc, #cbd5e1); }
[class*="st-key-qcard_easy"] { --qc:#10b981; }
[class*="st-key-qcard_medium"] { --qc:#f59e0b; }
[class*="st-key-qcard_hard"] { --qc:#f43f5e; }
[class*="st-key-qcard_"]:hover { border-color:#c7d2fe; box-shadow:0 12px 28px -22px rgba(79,70,229,.55); }
.qc-head { display:flex; align-items:center; flex-wrap:wrap; gap:.35rem; padding-bottom:.3rem; }
.qc-num { font-family:var(--font-mono); color:#94a3b8; font-size:.75rem; font-weight:500; margin-right:.1rem; }
.qc-pill { display:inline-flex; align-items:center; gap:.3rem; border-radius:99px; padding:.1rem .55rem; font-size:.7rem; font-weight:600;
    background:#f1f5f9; color:#475569; line-height:1.45; }
.qc-pill i { width:6px; height:6px; border-radius:50%; background:currentColor; }
.qc-easy { background:#ecfdf5; color:#047857; }
.qc-medium { background:#fffbeb; color:#b45309; }
.qc-hard { background:#fff1f2; color:#be123c; }
.qc-type { background:var(--brand-soft); color:var(--brand-ink); }
.qc-fig { background:#ecfeff; color:#0e7490; }
.qc-fig .msym { font-size:13px; }
.qc-level { margin-left:auto; color:#94a3b8; font-size:.72rem; font-weight:500; }
/* The text: three lines at most; the pop-up has the rest */
[class*="st-key-qtext_"] { flex:1 1 0; min-width:0; }
[class*="st-key-qtext_"] [data-testid="stMarkdownContainer"] { display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical; overflow:hidden; margin:0 !important; }
[class*="st-key-qtext_"] [data-testid="stMarkdownContainer"] p { color:var(--ink); font-size:.92rem !important; line-height:1.55; margin:0 !important; }
[class*="st-key-qbody_"] [data-testid="stImage"] img { width:110px !important; height:72px; object-fit:contain; border-radius:8px; border:1px solid var(--line2);
    background:#ffffff; }
/* Footer: where it is from, then the buttons */
[class*="st-key-qfoot_"] { border-top:1px solid var(--line2); padding-top:.55rem; margin-top:auto; }
[class*="st-key-qfoot_"] [data-testid="stElementContainer"]:has(.qc-where) { flex:1 1 0; min-width:0; }
.qc-where { display:flex; align-items:center; gap:.35rem; color:#94a3b8; font-size:.74rem; min-width:0; white-space:nowrap; }
.qc-where span { flex:none; color:#64748b; font-weight:500; }
.qc-where b { font-weight:400; overflow:hidden; text-overflow:ellipsis; }
.qc-where .msym { font-size:15px; flex:none; }
[class*="st-key-qfoot_"] .stButton > button { min-height:32px !important; height:32px; padding:0 .7rem !important; border-radius:9px !important; white-space:nowrap; }
[class*="st-key-qfoot_"] .stButton > button p { font-size:.8rem !important; }
[class*="st-key-qfoot_"] .stButton > button span[data-testid="stIconMaterial"] { font-size:16px; }
[class*="st-key-qfoot_"] [class*="st-key-view_"] button { background:#ffffff; border:1px solid var(--line); }
[class*="st-key-qfoot_"] [class*="st-key-view_"] button:hover { border-color:#a5b4fc; background:var(--brand-soft); }
[class*="st-key-qfoot_"] [class*="st-key-btn_blue_edit"] button span[data-testid="stIconMaterial"] { color:#ffffff !important; }
[class*="st-key-qfoot_"] [class*="st-key-btn_red_delete"] button span[data-testid="stIconMaterial"] { color:#be123c !important; }
/* Cards in a row share its height, so the footers line up */
[class*="st-key-qgrid_"] [data-testid="stColumn"] > [data-testid="stVerticalBlock"],
[class*="st-key-qgrid_"] [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] { height:100%; }
[class*="st-key-qgrid_"] [class*="st-key-qcard_"] { height:100%; }

/* Coverage map (Source Management) */
[class*="st-key-cov_bar"] { background:#ffffff; border:1px solid var(--line); border-radius:16px; padding:.55rem .8rem; margin-bottom:.9rem; }
.cv-stats span.gap b { color:var(--ink); }
.cv-stats span.warn b { color:var(--ink); }
[class*="st-key-covch_"] { background:#ffffff; border:1px solid var(--line); border-radius:14px; padding:.8rem 1rem .5rem 1.1rem; margin-bottom:.15rem; gap:.35rem; }
[class*="st-key-covch_"]:hover { border-color:#c7d2fe; }
.cv-head { display:flex; align-items:center; gap:.55rem; }
.cv-head > .msym { font-size:20px; color:var(--brand); background:var(--brand-soft); border-radius:9px; padding:.3rem; }
.cv-title { display:flex; flex-direction:column; min-width:0; }
.cv-title b { font-family:var(--font-head); font-weight:650; font-size:1rem; color:var(--ink); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.cv-title span { color:var(--muted); font-size:.75rem; }
[data-testid="stMarkdownContainer"]:has(> .cv-meta) { margin-bottom:0 !important; }
.cv-meta { display:flex; align-items:center; flex-wrap:wrap; gap:.45rem .6rem; margin-top:.5rem; }
.cv-total { color:var(--muted); font-size:.78rem; }
.cv-total b { color:var(--ink); font-family:var(--font-head); font-size:.95rem; font-variant-numeric:tabular-nums; }
.cv-bar { display:inline-flex; width:140px; height:7px; border-radius:99px; overflow:hidden; background:#eef0f6; }
.cv-bar > span { height:100%; }
.cv-bar .cv-easy, .cv-d.cv-easy i { background:#10b981; }
.cv-bar .cv-medium, .cv-d.cv-medium i { background:#f59e0b; }
.cv-bar .cv-hard, .cv-d.cv-hard i { background:#f43f5e; }
.cv-tag { display:inline-flex; align-items:center; gap:.25rem; border-radius:99px; padding:.08rem .5rem; font-size:.69rem; font-weight:600; white-space:nowrap; }
.cv-tag .msym { font-size:13px; }
.cv-tag.gap { background:#f8fafc; color:#94a3b8; border:1px dashed #e2e8f0; font-weight:500; }
.cv-tag.warn { background:#f8fafc; color:#94a3b8; border:1px dashed #e2e8f0; font-weight:500; }
.cv-tag.ok { background:#ecfdf5; color:#047857; }
.cv-tag.pdf { background:#f1f5f9; color:#475569; }
.cv-tag.whole { background:var(--brand-soft); color:var(--brand-ink); }
.cv-tag.off { background:#f1f5f9; color:#94a3b8; }
[class*="st-key-covch_"] [data-testid="stExpander"] details { border:none; border-top:1px solid var(--line); border-radius:0; }
[class*="st-key-covch_"] [data-testid="stExpander"] summary { padding:.45rem 0; color:var(--label); font-size:.8rem; }
[class*="st-key-covrow_"] { border-top:1px dashed var(--line); padding:.4rem 0; }
[class*="st-key-covrow_"]:first-child { border-top:none; }
.cv-name { font-weight:600; font-size:.85rem; color:var(--ink); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.cv-tags { display:flex; flex-wrap:wrap; gap:.25rem; margin-top:.2rem; }
.cv-diff { display:flex; flex-wrap:wrap; gap:.3rem; }
.cv-d { display:inline-flex; align-items:center; gap:.3rem; border:1px solid var(--line); border-radius:8px; padding:.12rem .45rem; font-size:.72rem; color:var(--muted); background:#fff; }
.cv-d i { width:6px; height:6px; border-radius:50%; }
.cv-d b { color:var(--ink); font-variant-numeric:tabular-nums; }
.cv-d.zero { border-style:dashed; background:transparent; color:#b6bfcd; }
.cv-d.zero i { opacity:.35; }
.cv-d.zero b { color:#b6bfcd; font-weight:500; }
.cv-types { color:var(--muted); font-size:.74rem; line-height:1.45; }
.cv-types b { color:var(--ink); font-weight:600; }
.cv-types em { color:#94a3b8; font-style:normal; }
[class*="st-key-cov_gen_"] button { min-height:32px; padding:.15rem .6rem; background:var(--brand-soft); border:1px solid #e0e7ff; }
[class*="st-key-cov_gen_"] button p, [class*="st-key-cov_gen_"] button span { color:var(--brand-ink) !important; font-size:.78rem; }

/* Curriculum lists: grouped cards and rows instead of one wide table */
[class*="st-key-card_subjects_list"], [class*="st-key-card_chapters_list"], [class*="st-key-card_topics_list"] {
    background:transparent !important; border:none !important; box-shadow:none !important; padding:0 !important; gap:.7rem; }
[data-testid="stMarkdownContainer"]:has(> .cu-group) { margin-bottom:0 !important; }
.cu-group { display:flex; align-items:center; gap:.5rem; margin:.55rem 0 .15rem; }
.cu-group .msym { font-size:18px; color:var(--brand); background:var(--brand-soft); border-radius:8px; padding:.25rem; }
.cu-group b { font-family:var(--font-head); font-weight:650; font-size:.98rem; color:var(--ink); }
.cu-group span { color:var(--muted); font-size:.76rem; }
[class*="st-key-cugroup_"] { background:#ffffff; border:1px solid var(--line); border-radius:14px; padding:.5rem 1rem .4rem; gap:0; }
[class*="st-key-cugroup_"] .cu-group { margin:.15rem 0 .45rem; }
[class*="st-key-cugroup_topics"] { padding:0; }
[class*="st-key-cugroup_topics"] [data-testid="stExpander"] details { border:none; }
[class*="st-key-cugroup_topics"] [data-testid="stExpander"] summary { padding:.7rem 1rem; }
[class*="st-key-cugroup_topics"] [data-testid="stExpander"] summary p { font-size:.86rem; color:var(--muted) !important; }
[class*="st-key-cugroup_topics"] [data-testid="stExpander"] summary strong { font-family:var(--font-head) !important; font-weight:650 !important; font-size:.95rem; color:var(--ink) !important; }
[class*="st-key-cugroup_topics"] [data-testid="stExpander"] summary [data-testid="stIconMaterial"] { color:var(--brand); }
[class*="st-key-curow_"] { border-top:1px solid #f1f3f8; padding:.3rem 0; }
[class*="st-key-curow_"]:hover { background:#fafbff; }
[class*="st-key-curow_"] [data-testid="stMarkdownContainer"], [class*="st-key-cusubj_"] [data-testid="stMarkdownContainer"] { margin-bottom:0 !important; }
.cu-name { display:flex; align-items:center; gap:.5rem; min-width:0; }
.cu-name b { font-weight:550; font-size:.88rem; color:var(--ink); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.cu-order { flex:none; min-width:22px; height:22px; display:inline-flex; align-items:center; justify-content:center; border-radius:7px;
    background:#f1f5f9; color:#64748b; font-family:var(--font-mono); font-size:.7rem; font-weight:600; }
.cu-code { flex:none; font-family:var(--font-mono); font-size:.68rem; color:#64748b; background:#f8fafc; border:1px solid var(--line); border-radius:6px; padding:0 .35rem; }
.cu-tag { flex:none; border-radius:99px; padding:.05rem .5rem; font-size:.68rem; font-weight:600; white-space:nowrap; }
.cu-tag.off { background:#f1f5f9; color:#94a3b8; }
.cu-tag.whole { background:var(--brand-soft); color:var(--brand-ink); }
.cu-counts { color:var(--muted); font-size:.78rem; white-space:nowrap; }
.cu-counts b { color:var(--ink); font-weight:600; font-variant-numeric:tabular-nums; }
.cu-default { display:flex; align-items:center; justify-content:flex-end; gap:.2rem; color:#94a3b8; font-size:.74rem; }
.cu-default .msym { font-size:14px; }
[class*="st-key-cuact_"] { justify-content:flex-end; }
[class*="st-key-cuact_"] button { min-height:30px; width:30px; padding:0; border:1px solid transparent; background:transparent; border-radius:8px; }
[class*="st-key-cuact_"] button:hover { background:#f1f5f9; border-color:var(--line); }
[class*="st-key-cusubj_"] { background:#ffffff; border:1px solid var(--line); border-radius:14px; padding:.85rem .9rem .55rem; gap:.5rem; height:100%; }
[class*="st-key-cusubj_"]:hover { border-color:#c7d2fe; box-shadow:0 12px 28px -22px rgba(79,70,229,.55); }
.cu-subj { display:flex; align-items:center; gap:.65rem; min-width:0; }
.cu-subj > div { min-width:0; }
.cu-subj b { display:block; font-weight:600; font-size:.92rem; color:var(--ink); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.cu-avatar { flex:none; width:38px; height:38px; border-radius:11px; display:inline-flex; align-items:center; justify-content:center;
    background:color-mix(in srgb, var(--av) 12%, #fff); color:var(--av); font-family:var(--font-head); font-weight:700; font-size:.85rem; }
.cu-subj-tags { display:flex; gap:.3rem; margin-top:.15rem; min-height:4px; }
.cu-subj-nums { display:flex; gap:1rem; margin-top:.6rem; padding-top:.55rem; border-top:1px dashed var(--line); }
.cu-subj-nums span { display:flex; flex-direction:column; color:var(--muted); font-size:.72rem; }
.cu-subj-nums b { color:var(--ink); font-family:var(--font-head); font-size:1.05rem; font-weight:650; font-variant-numeric:tabular-nums; }
[class*="st-key-cusubj_"] [class*="st-key-cuact_"] { margin-top:-2.3rem; }

/* Sidebar polish */
.qbank-logo { border-radius:12px; background:conic-gradient(from 210deg, #6366f1, #22d3ee, #a78bfa, #6366f1); }
[class*="st-key-nav_"] button[kind="primary"] { background:linear-gradient(90deg,rgba(129,140,248,.28),rgba(129,140,248,.06)); }

@media (max-width: 900px) {
    [data-testid="stMainBlockContainer"] { padding:1rem .8rem 3rem; }
    .form-label { text-align:left; padding-top:0; }
    .howto-card { grid-template-columns:1fr; }
}
</style>
"""

FORMAT_NAMES = {
    "MCQ": "MCQ",
    "AR": "Assertion-Reason",
    "VSA": "VSA",
    "SA_2": "SA (2 marks)",
    "SA_3": "SA (3 marks)",
    "SA_4": "SA (4 marks)",
    "LA_5": "LA (5 marks)",
    "LA_6": "LA (6 marks)",
    "LA_8": "LA (8 marks)",
    "CASE": "Case / Source",
}

_MATH_SEGMENT = re.compile(r"(\$[^$\n]+\$)")
_MARKDOWN_SPECIAL = re.compile(r"([\\`*_~\[\]#|])")


def inject_theme() -> None:
    st.markdown(APP_CSS, unsafe_allow_html=True)


def md_safe(text: Any) -> str:
    """Show model-written text literally, keeping only $...$ math and line breaks active."""
    pieces = _MATH_SEGMENT.split(str(text or ""))
    rendered = [
        piece if index % 2 else _MARKDOWN_SPECIAL.sub(r"\\\1", escape(piece, quote=False))
        for index, piece in enumerate(pieces)
    ]
    return "".join(rendered).replace("\n", "  \n")


def plain_preview(text: Any, length: int = 110) -> str:
    collapsed = " ".join(str(text or "").split())
    return collapsed if len(collapsed) <= length else f"{collapsed[: length - 1]}…"


def icon(name: str) -> str:
    """A Material Symbols icon, by its name ("school", "quiz"), for use inside HTML."""
    return f'<span class="msym" aria-hidden="true">{escape(name)}</span>'


def page_head(title: str, copy: str = "", crumbs: list[str] | None = None) -> None:
    crumb_html = ""
    if crumbs and len(crumbs) > 1:
        parts = [escape(item) for item in crumbs[:-1]] + [f'<span class="now">{escape(crumbs[-1])}</span>']
        crumb_html = f'<div class="crumbs">{"<span class=sep>/</span>".join(parts)}</div>'
    copy_html = f'<div class="page-copy">{escape(copy)}</div>' if copy else ""
    st.markdown(
        f'<div class="page-head">{crumb_html}<div class="page-title">{escape(title)}</div>{copy_html}</div>',
        unsafe_allow_html=True,
    )


def section_head(title: str, copy: str = "", symbol: str = "") -> str:
    """The HTML title of a dashboard card, with an optional icon."""
    mark = icon(symbol) if symbol else ""
    copy_html = f'<div class="section-copy">{escape(copy)}</div>' if copy else ""
    return f'<div class="section-head">{mark}<div class="section-title">{escape(title)}</div></div>{copy_html}'


def stacked_card(title: str, copy: str, values: dict[str, int], colors: list[str], symbol: str = "") -> None:
    """One stacked bar with a legend: for parts of a whole, such as difficulty."""
    total = sum(values.values())
    segments, rows = [], []
    for (label, value), color in zip(values.items(), colors, strict=False):
        share = value / total * 100 if total else 0
        if value:
            segments.append(f'<span style="width:{share:.2f}%;background:{escape(color)}"></span>')
        rows.append(
            f'<div class="legend-row"><i style="background:{escape(color)}"></i>{escape(label)}'
            f"<b>{value:,}</b><em>{share:.0f}%</em></div>"
        )
    empty = '<div class="section-copy">No data yet.</div>' if not total else ""
    st.markdown(
        f'<div class="section-card">{section_head(title, copy, symbol)}{empty}'
        f'<div class="stack">{"".join(segments)}</div><div class="legend">{"".join(rows)}</div></div>',
        unsafe_allow_html=True,
    )


def coverage_card(covered: int, total: int, spend: str, spend_note: str) -> None:
    """A ring for topic coverage, and what generation has cost."""
    share = round(covered / total * 100) if total else 0
    st.markdown(
        f'<div class="section-card">{section_head("Coverage and spend", "Topics with questions, and what generation has cost", "donut_large")}'
        f'<div class="ring-wrap"><div class="ring" style="--p:{share}"><div>{share}%</div></div>'
        f'<div class="ring-copy"><b>{covered} of {total}</b><span>topics have at least one question</span></div></div>'
        f'<div class="spend">{icon("payments")}<div><b>{escape(spend)}</b><span>{escape(spend_note)}</span></div></div></div>',
        unsafe_allow_html=True,
    )


def how_it_works(steps: list[tuple[str, str, str]]) -> None:
    """Three short cards that explain a flow: (icon, title, text)."""
    cards = "".join(
        f'<div class="howto-step"><span class="n">0{number}</span>{icon(symbol)}'
        f"<b>{escape(title)}</b><span>{escape(text)}</span></div>"
        for number, (symbol, title, text) in enumerate(steps, start=1)
    )
    st.markdown(f'<div class="howto-card">{cards}</div>', unsafe_allow_html=True)


def card_title(title: str, copy: str = "") -> None:
    copy_html = f'<div class="card-copy">{escape(copy)}</div>' if copy else ""
    st.markdown(f'<div class="card-title">{escape(title)}</div>{copy_html}', unsafe_allow_html=True)


def banner(text: str, kind: str = "ok") -> None:
    st.markdown(f'<div class="banner {escape(kind)}">{escape(text)}</div>', unsafe_allow_html=True)


def _icon_or_text(mark: str) -> str:
    """A Material icon name ("school") becomes the icon; a short mark ("Q") stays text."""
    return icon(mark) if len(mark) > 2 else escape(mark)


def metric_card(label: str, value: Any, icon: str, color: str) -> None:
    st.markdown(
        f'<div class="metric-card" style="--accent:{escape(color)}">'
        f'<div class="metric-icon">{_icon_or_text(icon)}</div>'
        f'<div><div class="metric-value">{escape(str(value))}</div>'
        f'<div class="metric-label">{escape(label)}</div></div></div>',
        unsafe_allow_html=True,
    )


def distribution_card(title: str, copy: str, values: dict[str, int], color: str, symbol: str = "") -> None:
    maximum = max(values.values(), default=1)
    rows = []
    for label, value in values.items():
        width = 0 if maximum == 0 else max(4, round(value / maximum * 100))
        rows.append(
            f'<div class="bar-row"><div class="bar-label" title="{escape(str(label))}">{escape(str(label))}</div>'
            f'<div class="bar-track"><div class="bar-fill" style="--bar:{escape(color)};width:{width}%"></div></div>'
            f'<div class="bar-value">{value}</div></div>'
        )
    empty = '<div class="section-copy">No data yet.</div>' if not values else ""
    st.markdown(
        f'<div class="section-card">{section_head(title, copy, symbol)}{empty}{"".join(rows)}</div>',
        unsafe_allow_html=True,
    )


def stepper(steps: list[str], current: int, finished: int) -> None:
    items = []
    for index, name in enumerate(steps, start=1):
        state = "done" if index <= finished else "on" if index == current else ""
        mark = "✓" if index <= finished else str(index)
        items.append(f'<div class="item {state}"><span class="num">{mark}</span>{escape(name)}</div>')
    st.markdown(f'<div class="stepper">{"".join(items)}</div>', unsafe_allow_html=True)


def table_header(labels: list[str], widths: list[float], key: str) -> None:
    with st.container(key=f"thead_{key}"):
        columns = st.columns(widths, vertical_alignment="center")
        for column, label in zip(columns, labels, strict=True):
            column.markdown(f'<div class="th">{escape(label)}</div>', unsafe_allow_html=True)


def table_cell(column: Any, value: Any, css: str = "") -> None:
    text = "" if value is None else str(value)
    column.markdown(f'<div class="td {css}">{escape(text)}</div>', unsafe_allow_html=True)


def format_marks(value: Any) -> str:
    return f"{float(value):g}" if isinstance(value, (int, float)) else ""


def question_chips(question: dict[str, Any]) -> None:
    code = str(question.get("question_type", ""))
    marks = question.get("marks")
    difficulty = str(question.get("difficulty", "")).upper()
    chips = [
        f'<span class="chip type">{escape(FORMAT_NAMES.get(code, code))}</span>',
        f'<span class="chip">{marks} mark{"" if marks == 1 else "s"}</span>',
    ]
    if difficulty:
        chips.append(f'<span class="chip {escape(difficulty)}">{escape(difficulty.title())}</span>')
    if question.get("cognitive_level"):
        # Stored as the Bloom term "analyzing"; shown in the Indian English CBSE uses.
        level = str(question["cognitive_level"]).title().replace("Analyzing", "Analysing")
        chips.append(f'<span class="chip">{escape(level)}</span>')
    if question.get("word_limit"):
        chips.append(f'<span class="chip">Up to {question["word_limit"]} words</span>')
    if question.get("images"):
        chips.append('<span class="chip type">With figure</span>')
    st.markdown("".join(chips), unsafe_allow_html=True)


def _options(options: list[str], answer: Any) -> None:
    for index, option in enumerate(options):
        css = "opt ok" if option == answer else "opt"
        st.markdown(
            f'<span class="{css}"><b>{chr(65 + index)}.</b> {md_safe(option)}</span>',
            unsafe_allow_html=True,
        )


FIGURE_DISPLAY_WIDTH = 460


def question_figures(
    question: dict[str, Any], image_loader: Callable[[str], bytes | None] | None
) -> None:
    """The figures printed with an image-based question, with where each came from."""
    for image in question.get("images") or []:
        data = image_loader(image["sha256"]) if image_loader else None
        source = " · ".join(
            part
            for part in (
                image.get("figure_label"),
                f"p. {image['page_no']}" if image.get("page_no") else "",
            )
            if part
        )
        if data is None:
            st.caption(f"Figure not available ({source or image['sha256'][:12]})")
            continue
        st.image(
            data,
            width=min(int(image.get("width") or FIGURE_DISPLAY_WIDTH), FIGURE_DISPLAY_WIDTH),
            caption=f"From the book's {source}" if source else None,
        )


def question_body(
    question: dict[str, Any],
    chips: bool = True,
    image_loader: Callable[[str], bytes | None] | None = None,
    show_text: bool = True,
) -> None:
    """Show any question format. Generated and stored questions have the same shape.
    `image_loader` fetches a figure's PNG by its SHA-256, for image-based questions."""
    if chips:
        question_chips(question)
    question_figures(question, image_loader)
    if show_text:
        st.markdown(md_safe(question.get("question_text")))

    parts = question.get("sub_parts") or []
    if parts:
        for part in parts:
            marks = format_marks(part.get("marks"))
            suffix = f' <span class="part-marks">({marks} mark{"" if marks == "1" else "s"})</span>' if marks else ""
            st.markdown(f'**{escape(str(part.get("label", "")))}** {md_safe(part.get("text"))}{suffix}', unsafe_allow_html=True)
            if part.get("options"):
                _options(part["options"], part.get("answer"))
            else:
                st.markdown(f'<span class="scheme-row"><b>Answer:</b> {md_safe(part.get("answer"))}</span>', unsafe_allow_html=True)
        return

    if question.get("options"):
        _options(question["options"], question.get("answer"))
    else:
        st.markdown('<span class="qa-label">Model answer</span>', unsafe_allow_html=True)
        st.markdown(md_safe(question.get("answer")))

    scheme = question.get("marking_scheme") or []
    if scheme:
        st.markdown('<span class="qa-label">Marking scheme</span>', unsafe_allow_html=True)
        for point in scheme:
            marks = format_marks(point.get("marks"))
            prefix = f"<b>{marks}</b> &nbsp;" if marks else "• "
            st.markdown(f'<span class="scheme-row">{prefix}{md_safe(point.get("point"))}</span>', unsafe_allow_html=True)
    if question.get("explanation"):
        st.markdown('<span class="qa-label">Explanation</span>', unsafe_allow_html=True)
        st.markdown(md_safe(question["explanation"]))
