from langchain_google_genai import ChatGoogleGenerativeAI
from backend.question_banks_cbse.question_bank_helpers import (
    format_json,
    parse_json,
    format_results,
    calculate_total_tokens,
    clean_json_data,
    mcq_contains_rendering_syntax,
    recover_complete_json_objects,
)
import json, time, asyncio, os, re, hashlib, traceback
import concurrent.futures
from langchain_openai import ChatOpenAI
from dotenv import load_dotenv
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage
from PyPDF2 import PdfReader
from backend.question_banks_cbse.pdf_sections import extract_topic_sections
from backend.question_banks_cbse.pdf_coverage import full_pdf_batches
import fitz
import base64
import constants
from backend.question_banks_cbse import prompts
from backend.question_banks_cbse.db import (
    add_mcq_data,
    fetch_existing_mcq_signatures,
    mcq_signature_from_entry,
    question_signature_from_entry,
)
from backend.question_banks_cbse.classes import bulk_question_bank_request
from backend.question_banks_cbse.quality import (
    filter_near_duplicate_questions,
    mcqs_same_concept,
    semantic_question_signature,
    validate_mcq,
)

load_dotenv()


os.environ["ANTHROPIC_API_KEY"] = os.getenv("ANTHROPIC_API_KEY")
os.environ["OPENAI_API_KEY"] = os.getenv("OpenAI_API_KEY")
os.environ["GOOGLE_API_KEY"] = os.getenv("GOOGLE_API_KEY")

QUESTION_BANK_TRACE_DIR = os.path.join(os.path.dirname(__file__), "logs")
QUESTION_BANK_TRACE_FILE = os.path.join(QUESTION_BANK_TRACE_DIR, "question_bank_cost_trace.jsonl")
QUESTION_BANK_QC_CACHE_DIR = os.path.join(QUESTION_BANK_TRACE_DIR, "qc_cache")
QUESTION_BANK_PARSE_FAILURE_DIR = os.path.join(QUESTION_BANK_TRACE_DIR, "parse_failures")
CBSE_PDF_DIR = os.path.join(os.path.dirname(__file__), "pdfs")
CBSE_PDF_CONTEXT_CHAR_LIMIT = int(os.getenv("CBSE_PDF_CONTEXT_CHAR_LIMIT", "30000"))
# Reversible source modes:
#   full_pdf  = prose/chapter PDF; use every content-bearing page
#   poem_page = one poem per page; detect the requested title and use one page
CBSE_PDF_SCOPE = os.getenv("CBSE_PDF_SCOPE", "full_pdf").strip().lower()
CBSE_TEXT_MODEL = os.getenv("CBSE_TEXT_MODEL", "gemini-2.5-flash-lite")
CBSE_IMAGE_MODEL = os.getenv("CBSE_IMAGE_MODEL", CBSE_TEXT_MODEL)
CBSE_PDF_VISION_MODEL = os.getenv("CBSE_PDF_VISION_MODEL", "gemini-2.5-flash-lite")
CBSE_PDF_VISION_MAX_PAGES = int(os.getenv("CBSE_PDF_VISION_MAX_PAGES", "8"))
CBSE_PDF_TEXT_MAX_PAGES = int(os.getenv("CBSE_PDF_TEXT_MAX_PAGES", "18"))
CBSE_TEXT_HEAVY_MIN_CHARS_PER_PAGE = int(os.getenv("CBSE_TEXT_HEAVY_MIN_CHARS_PER_PAGE", "650"))
MAX_TOPUP_RETRIES = 2
QUESTION_BANK_MODEL = os.getenv("QUESTION_BANK_MODEL", CBSE_TEXT_MODEL)
CBSE_SEMANTIC_REVIEW_MODEL = os.getenv("CBSE_SEMANTIC_REVIEW_MODEL", "gemini-2.5-flash-lite")
QUESTION_BANK_MAX_BATCH_SIZE = int(os.getenv("QUESTION_BANK_MAX_BATCH_SIZE", "10"))
# A 25-question request with explanations can exceed Gemini's output limit and
# leave an incomplete JSON array. Keep each model call small enough to finish.
QUESTION_BANK_BATCH_SIZE = max(
    1,
    min(int(os.getenv("QUESTION_BANK_BATCH_SIZE", "10")), QUESTION_BANK_MAX_BATCH_SIZE),
)
# The full-PDF pipeline assigns a different page group to every lane, so these
# calls do not all begin from the same narrow context.  Bounded parallelism
# reduces a 70/100-question request from many serial LLM/QC cycles to a small
# number of concurrent batches.
QUESTION_BANK_PARALLEL_BATCHES = max(
    1,
    int(os.getenv("QUESTION_BANK_PARALLEL_BATCHES", "6")),
)
QUESTION_BANK_FAST_MAX_CONCURRENCY = max(
    1,
    int(os.getenv("QUESTION_BANK_FAST_MAX_CONCURRENCY", str(QUESTION_BANK_PARALLEL_BATCHES))),
)
QUESTION_BANK_FILL_MAX_ATTEMPTS = max(
    1,
    int(os.getenv("QUESTION_BANK_FILL_MAX_ATTEMPTS", "2")),
)
QUESTION_BANK_FILL_OVERSAMPLE = max(
    1.0,
    float(os.getenv("QUESTION_BANK_FILL_OVERSAMPLE", "1.25")),
)
QUESTION_BANK_FORCE_HARD_DIFFICULTY = os.getenv(
    "QUESTION_BANK_FORCE_HARD_DIFFICULTY", "false"
).strip().lower() not in {"0", "false", "no", "off"}
CBSE_FULL_PDF_VISION = os.getenv("CBSE_FULL_PDF_VISION", "false").strip().lower() in {
    "1", "true", "yes", "on",
}
QUESTION_BANK_MAX_SPLIT_WAVES = max(
    1,
    int(os.getenv("QUESTION_BANK_MAX_SPLIT_WAVES", "30")),
)
QUESTION_BANK_MAX_SPLIT_NO_PROGRESS_WAVES = max(
    2,
    int(os.getenv("QUESTION_BANK_MAX_SPLIT_NO_PROGRESS_WAVES", "4")),
)
QUESTION_BANK_REQUEST_BUDGET_SECONDS = max(
    30,
    int(os.getenv("QUESTION_BANK_REQUEST_BUDGET_SECONDS", "210")),
)
QUESTION_BANK_FINALIZATION_RESERVE_SECONDS = min(15, QUESTION_BANK_REQUEST_BUDGET_SECONDS // 4)
CBSE_MAX_OUTPUT_TOKENS = int(os.getenv("CBSE_MAX_OUTPUT_TOKENS", "8000"))
QUESTION_BANK_DB_WRITE_LOCK = asyncio.Lock()


def _mcq_array_schema(expected_count, include_question_id=False, include_source_evidence=False):
    properties = {
        "question": {"type_": "STRING"},
        "options": {
            "type_": "ARRAY",
            "items": {"type_": "STRING"},
            "min_items": 4,
            "max_items": 4,
        },
        "correct_answer": {"type_": "STRING"},
        "explanation": {"type_": "STRING"},
        "cognitive_level": {"type_": "STRING"},
        "question_type": {"type_": "STRING"},
        "estimated_time": {"type_": "NUMBER"},
        "concepts": {"type_": "ARRAY", "items": {"type_": "STRING"}},
    }
    required = list(properties)
    if include_question_id:
        properties["question_id"] = {"type_": "INTEGER"}
        required.insert(0, "question_id")
    if include_source_evidence:
        properties["source_evidence"] = {"type_": "STRING"}
        required.append("source_evidence")
    return {
        "type_": "ARRAY",
        "items": {
            "type_": "OBJECT",
            "properties": properties,
            "required": required,
        },
        "min_items": expected_count,
        "max_items": expected_count,
    }


def _qc_array_schema(expected_count):
    return {
        "type_": "ARRAY",
        "items": {
            "type_": "OBJECT",
            "properties": {
                "question_id": {"type_": "INTEGER"},
                "QC": {"type_": "STRING", "enum": ["pass", "fail"]},
                "violations": {"type_": "ARRAY", "items": {"type_": "STRING"}},
                "failed_component": {"type_": "STRING", "nullable": True},
                "repair_action": {"type_": "STRING", "nullable": True},
                "reason": {"type_": "STRING"},
            },
            "required": [
                "question_id", "QC", "violations", "failed_component",
                "repair_action", "reason",
            ],
        },
        "min_items": expected_count,
        "max_items": expected_count,
    }


def _frontend_plain_text(value):
    """Remove Markdown noise while preserving LaTeX-ready inline mathematics."""
    if value is None:
        return value
    text = str(value)
    text = text.replace("$", "").replace("`", "")
    text = text.replace("**", "").replace("__", "")
    # Normalize LaTeX-escaped or excessively long model-generated blanks.
    text = re.sub(r"(?:\\_){3,}", "___", text)
    text = re.sub(r"_{3,}", "___", text)
    text = re.sub(r"^\s*#+\s*", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _sanitize_mcqs(items):
    """Normalize every learner-facing MCQ field before QC/storage."""
    sanitized = []
    text_fields = {
        "question", "correct_answer", "explanation", "cognitive_level",
        "question_type", "concepts", "source_evidence",
    }
    for raw_item in items or []:
        if not isinstance(raw_item, dict):
            continue
        item = dict(raw_item)
        for field in text_fields:
            if field in item:
                item[field] = _frontend_plain_text(item[field])
        item["options"] = [
            _frontend_plain_text(option)
            for option in (item.get("options") or [])
        ]
        sanitized.append(item)
    return sanitized


def _normalize_generated_schema(items):
    """Accept equivalent A/B/C/D model output while storing one canonical schema."""
    normalized = []
    option_keys = ("A", "B", "C", "D")
    for raw_item in items or []:
        if not isinstance(raw_item, dict):
            continue
        item = dict(raw_item)
        options = item.get("options")
        if isinstance(options, dict):
            options = [options.get(key) for key in option_keys]
        if not isinstance(options, list) or len(options) != 4:
            keyed_options = [item.get(key) for key in option_keys]
            if all(option is not None for option in keyed_options):
                options = keyed_options
        if isinstance(options, list):
            item["options"] = options
            keyed_answer = str(item.get("correct_answer") or "").strip().upper()
            if keyed_answer in option_keys:
                item["correct_answer"] = options[option_keys.index(keyed_answer)]
        for key in option_keys:
            item.pop(key, None)
        normalized.append(item)
    return normalized


def _usage_details(response):
    usage = getattr(response, "usage_metadata", {}) or {}
    return {
        "input_tokens": int(usage.get("input_tokens", 0) or 0),
        "output_tokens": int(usage.get("output_tokens", 0) or 0),
        "total_tokens": int(usage.get("total_tokens", 0) or 0),
        "inferred_thinking_tokens": int(
            (usage.get("total_tokens", 0) or 0)
            - (usage.get("input_tokens", 0) or 0)
            - (usage.get("output_tokens", 0) or 0)
        ),
        "raw_usage_metadata": usage,
    }


def _write_question_bank_trace(stage, **payload):
    try:
        os.makedirs(QUESTION_BANK_TRACE_DIR, exist_ok=True)
        entry = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "stage": stage,
            **payload,
        }
        with open(QUESTION_BANK_TRACE_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=True, default=str) + "\n")
    except Exception:
        pass


async def _ainvoke_json(llm, prompt, response_schema=None):
    """Invoke Gemini with an API-level JSON response contract.

    Prompt-only JSON instructions are not reliable enough for large MCQ batches:
    a single unescaped LaTeX backslash or a prose preface makes every otherwise
    valid question disappear during parsing. Gemini's JSON MIME mode prevents
    that failure before the response reaches the parser.
    """
    generation_config = {"response_mime_type": "application/json"}
    if response_schema is not None:
        generation_config["response_schema"] = response_schema
    return await llm.ainvoke(prompt, generation_config=generation_config)


def _save_parse_failure(raw_response, stage, **metadata):
    """Persist malformed model output for diagnosis without losing the cause."""
    try:
        os.makedirs(QUESTION_BANK_PARSE_FAILURE_DIR, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        digest = hashlib.sha256(str(raw_response or "").encode("utf-8")).hexdigest()[:12]
        filename = f"{stage}_{stamp}_{digest}.txt"
        path = os.path.join(QUESTION_BANK_PARSE_FAILURE_DIR, filename)
        with open(path, "w", encoding="utf-8") as file:
            file.write(str(raw_response or ""))
        _write_question_bank_trace(
            "model_response_saved_for_parse_failure",
            stage_name=stage,
            response_file=path,
            **metadata,
        )
        return path
    except Exception as exc:
        _write_question_bank_trace(
            "model_response_save_error",
            stage_name=stage,
            error=str(exc),
            **metadata,
        )
        return None


def _qc_cache_path(model, thinking_budget, qc_template, generated_text):
    cache_key = hashlib.sha256(
        f"{model}\nthinking_budget={thinking_budget}\n{qc_template}\n{generated_text}".encode("utf-8")
    ).hexdigest()
    return os.path.join(QUESTION_BANK_QC_CACHE_DIR, f"{cache_key}.json")


def _read_qc_cache(cache_path):
    try:
        if not os.path.exists(cache_path):
            return None
        with open(cache_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write_qc_cache(cache_path, payload):
    try:
        os.makedirs(QUESTION_BANK_QC_CACHE_DIR, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=True, default=str)
    except Exception:
        pass


def _empty_usage():
    return {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}


def _empty_bulk_usage():
    return {"total_input_tokens": 0, "total_output_tokens": 0, "total_tokens": 0}


def _add_usage(total_usage, usage):
    if not usage:
        return
    # Per-call generators use input_tokens/output_tokens, while the bulk
    # orchestration response exposes total_input_tokens/total_output_tokens.
    # Support both shapes so a post-generation gate cannot discard completed
    # questions merely while recording its own token usage.
    input_key = "input_tokens" if "input_tokens" in total_usage else "total_input_tokens"
    output_key = "output_tokens" if "output_tokens" in total_usage else "total_output_tokens"
    total_usage[input_key] += int(usage.get("input_tokens", 0) or 0)
    total_usage[output_key] += int(usage.get("output_tokens", 0) or 0)
    total_usage["total_tokens"] += int(usage.get("total_tokens", 0) or 0)


def _json_array_text(raw_text):
    if isinstance(raw_text, list):
        # Gemini may return content blocks instead of a plain string. Retain
        # their text rather than failing with ``list has no attribute strip``.
        raw_text = "".join(
            part if isinstance(part, str) else str(part.get("text", ""))
            for part in raw_text
            if isinstance(part, (str, dict))
        )
    text = str(raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("[")
    end = text.rfind("]")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


def _parse_model_json(raw_text):
    raw_json = _json_array_text(raw_text)
    try:
        parsed = parse_json(raw_json)
    except (ValueError, json.JSONDecodeError):
        # If an output limit interrupts an array, retain only complete objects
        # rather than throwing away the entire generation response.
        return recover_complete_json_objects(raw_json)
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        # Models sometimes wrap the array in a named property.  Unwrap it so
        # slicing/validation never fails with ``slice(None, n, None)``.
        for key in ("questions", "mcqs", "items", "data", "results"):
            value = parsed.get(key)
            if isinstance(value, list):
                return value
        return [parsed]
    return []


def _safe_pdf_paths(request):
    pdf_name = str(getattr(request, "pdf_name", "") or "").strip()
    if pdf_name:
        safe_pdf_name = os.path.basename(pdf_name)
        if not safe_pdf_name.lower().endswith(".pdf"):
            safe_pdf_name += ".pdf"
        pdf_path = os.path.join(CBSE_PDF_DIR, safe_pdf_name)
        if not os.path.isfile(pdf_path):
            # Windows adds " (2)", " (3)", etc. when a file is copied into a
            # folder that already contains the same PDF.  Accept that copy
            # suffix only when it identifies one unambiguous PDF.
            requested_stem = re.sub(r"\s*\(\d+\)$", "", os.path.splitext(safe_pdf_name)[0]).lower()
            matching_paths = []
            if os.path.isdir(CBSE_PDF_DIR):
                for file_name in os.listdir(CBSE_PDF_DIR):
                    if not file_name.lower().endswith(".pdf"):
                        continue
                    candidate_stem = re.sub(r"\s*\(\d+\)$", "", os.path.splitext(file_name)[0]).lower()
                    if candidate_stem == requested_stem:
                        matching_paths.append(os.path.join(CBSE_PDF_DIR, file_name))
            if len(matching_paths) == 1:
                pdf_path = matching_paths[0]
            else:
                raise ValueError(f"PDF '{safe_pdf_name}' was not found in {CBSE_PDF_DIR}.")
        return [pdf_path]

    paths = list(getattr(request, "pdf_paths", None) or [])
    if not paths and CBSE_PDF_SCOPE == "full_pdf":
        raise ValueError("Specify pdf_name or pdf_paths for whole-PDF generation.")
    if not paths and os.path.isdir(CBSE_PDF_DIR):
        paths = [
            os.path.join(CBSE_PDF_DIR, file_name)
            for file_name in os.listdir(CBSE_PDF_DIR)
            if file_name.lower().endswith(".pdf")
        ]
    return paths


def _topic_terms(value):
    text = " ".join(value) if isinstance(value, list) else str(value or "")
    return [
        term
        for term in re.findall(r"[a-zA-Z]{3,}", text.lower())
        if term not in {
            "the", "and", "for", "with", "from", "lesson", "chapter", "introduction",
            "conclusion", "section", "topic", "unit", "into", "onto", "this", "that",
            "what", "which", "where", "when", "why", "how",
        }
    ]


def _page_texts(pdf_path):
    reader = PdfReader(pdf_path)
    texts = []
    for page in reader.pages:
        text = page.extract_text() or ""
        texts.append(re.sub(r"\s+", " ", text).strip())
    return texts


def _score_page_for_terms(text, topic_terms, chapter_terms):
    lower_text = text.lower()
    score = 0
    for term in topic_terms:
        occurrences = len(re.findall(rf"\b{re.escape(term)}\b", lower_text))
        if occurrences:
            score += 10 + min(occurrences, 5)
    for phrase in _candidate_phrases(topic_terms):
        if phrase in lower_text:
            score += 25
    for term in chapter_terms:
        if term in lower_text:
            score += 2
    return score


def _candidate_phrases(terms):
    phrases = []
    for size in range(min(4, len(terms)), 1, -1):
        for index in range(0, len(terms) - size + 1):
            phrases.append(" ".join(terms[index : index + size]))
    return phrases


def _select_relevant_pages(page_texts, selected_input, selected_chapter=None):
    topic_terms = _topic_terms(selected_input)
    chapter_terms = _topic_terms(selected_chapter)
    if not page_texts:
        return []

    scored_pages = []
    for index, text in enumerate(page_texts):
        if not _score_page_for_terms(text, topic_terms, []):
            continue
        score = _score_page_for_terms(text, topic_terms, chapter_terms)
        if score:
            scored_pages.append((score, index))

    selected = [
        index
        for _, index in sorted(scored_pages, reverse=True)[:CBSE_PDF_TEXT_MAX_PAGES]
    ]

    return sorted(selected)


def _source_pack_topic_pages(page_texts, selected_input):
    """Exclude the source-pack cover and topic-labelled footers from page matching.

    This particular compiled PDF mixes unrelated textbook pages under the same
    footer. Only pages with actual biogeochemical-cycle content are usable.
    """
    if not page_texts or "VERIFIED TOPIC SOURCE PACK" not in page_texts[0].upper():
        return None
    if re.sub(r"\W+", " ", selected_input or "").strip().lower() != "biogeochemical cycles":
        return None
    return [
        index
        for index, text in enumerate(page_texts[1:], start=1)
        if (
            "nutrients" in text.lower()
            and "minerals are recycled" in text.lower()
        ) or (
            "photosynthesis" in text.lower()
            and "carbon dioxide" in text.lower()
            and "water" in text.lower()
        )
    ]


def _is_text_heavy(page_texts, selected_pages):
    if not selected_pages:
        return False
    total_chars = sum(len(page_texts[index]) for index in selected_pages if index < len(page_texts))
    return (total_chars / max(len(selected_pages), 1)) >= CBSE_TEXT_HEAVY_MIN_CHARS_PER_PAGE


def _render_pdf_page_data_uri(pdf_path, page_index):
    document = fitz.open(pdf_path)
    try:
        page = document.load_page(page_index)
        pixmap = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
        encoded = base64.b64encode(pixmap.tobytes("png")).decode("ascii")
        return f"data:image/png;base64,{encoded}"
    finally:
        document.close()


async def _extract_visual_pdf_context(pdf_path, page_indexes, selected_input, sections=None, full_pdf=False):
    if not page_indexes:
        return ""
    last_error = None
    try:
        llm = ChatGoogleGenerativeAI(
            model=CBSE_PDF_VISION_MODEL,
            thinking_budget=0,
            max_tokens=CBSE_MAX_OUTPUT_TOKENS,
        )
        content = [
            {
                "type": "text",
                    "text": (
                        "Create detailed factual study notes about all educational content on these pages, "
                        "including paragraphs, poems, definitions, examples, tables, captions and diagrams. "
                        "Preserve the order and include names, actions, events, relationships, numbers and "
                        "cause-and-effect details. Do not filter by topic or section. Do not reproduce the "
                        "text verbatim; paraphrase it in your own words while preserving its meaning. "
                        "Do not invent unreadable content. If a part cannot be read, explicitly write "
                        "UNREADABLE rather than returning an empty response."
                    if full_pdf else
                    (
                        f"Extract only content belonging to these matched topic sections: {sections}. "
                        "Respect their heading boundaries and ignore unrelated sections on the same page. "
                        "Include detailed paraphrased facts from relevant text, captions and diagrams. "
                        f"Requested topic: {selected_input}"
                    ) if sections else (
                    "Extract only the lesson/story content from these CBSE/NCERT textbook pages. "
                    "Focus on the section titled 'Let us read' for the requested topic. "
                    "If the lesson is in comic panels, read the panel sequence, speech bubbles, captions, "
                    "characters, actions, and visual story context. Ignore exercises, activities, "
                    "'Let us discuss', 'Let us think and reflect', 'Let us learn', 'Let us listen', "
                    "'Let us speak', 'Let us write', and questions already printed in the book. "
                    f"Requested topic: {selected_input}"
                    )
                ),
            }
        ]
        for page_index in page_indexes:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": _render_pdf_page_data_uri(pdf_path, page_index)},
                }
            )
        for attempt in range(2):
            try:
                response = await llm.ainvoke([HumanMessage(content=content)])
                raw_content = response.content or ""
                if isinstance(raw_content, list):
                    raw_content = "\n".join(
                        part.get("text", "") if isinstance(part, dict) else str(part)
                        for part in raw_content
                    )
                extracted = str(raw_content).strip()
                if extracted:
                    return extracted
                metadata = getattr(response, "response_metadata", {}) or {}
                last_error = (
                    "Vision model returned an empty response; "
                    f"finish_reason={metadata.get('finish_reason')}, "
                    f"prompt_feedback={metadata.get('prompt_feedback')}, "
                    f"safety_ratings={metadata.get('safety_ratings')}"
                )
            except Exception as exc:
                last_error = str(exc)
                if attempt == 0:
                    await asyncio.sleep(0.2)
    except Exception as exc:
        last_error = str(exc)
    finally:
        if last_error:
            _write_question_bank_trace(
                "pdf_visual_context_extract_error",
                pdf_path=pdf_path,
                page_indexes=page_indexes,
                model=CBSE_PDF_VISION_MODEL,
                error=last_error,
            )
    return ""


async def _extract_full_pdf_context(pdf_paths, selected_input):
    pages = []
    sources = []
    needs_vision = False
    for pdf_path in pdf_paths:
        texts = _page_texts(pdf_path)
        selected_pages = []
        blank_pages = []
        extraction_errors = []
        with fitz.open(pdf_path) as document:
            for index, text in enumerate(texts):
                page = document[index]
                # Keep every content-bearing page.  Calling vision for every
                # textbook page that merely contains an illustration turns a
                # fast batch into dozens of serial model calls.  Text is the
                # primary all-page source; vision is required for a page with
                # no usable text, or can be explicitly enabled for richer
                # diagram extraction.
                has_visuals = bool(page.get_images() or page.get_drawings())
                if not text.strip() and not has_visuals:
                    blank_pages.append(index + 1)
                    continue
                needs_visual_context = (
                    not text.strip()
                    or (CBSE_FULL_PDF_VISION and has_visuals)
                )
                if needs_visual_context:
                    visual = await _extract_visual_pdf_context(
                        pdf_path, [index], selected_input, full_pdf=True,
                    )
                    if not visual:
                        extraction_errors.append({
                            "page": index + 1,
                            "error": "Vision extraction returned no content; see pdf_visual_context_extract_error trace.",
                        })
                        continue
                    text = (text + "\nVisual extraction:\n" + visual).strip()
                    needs_vision = True
                pages.append({"file": os.path.basename(pdf_path), "page": index + 1, "text": text})
                selected_pages.append(index + 1)
        sources.append({
            "file": os.path.basename(pdf_path), "path": pdf_path,
            "selected_pages": selected_pages, "blank_pages": blank_pages,
            "selection_basis": "full_pdf", "total_pages": len(texts),
            "extraction_mode": "text_and_vision" if needs_vision else "text",
            "context_chars": sum(len(page["text"]) for page in pages if page["file"] == os.path.basename(pdf_path)),
            "extraction_errors": extraction_errors,
        })
    model = CBSE_IMAGE_MODEL if needs_vision else QUESTION_BANK_MODEL
    return ({"mode": "full_pdf", "pages": pages} if pages else ""), model, {
        "used_pdf": bool(pages), "scope": "full_pdf", "sources": sources, "model_name": model,
    }


async def _extract_poem_page_context(pdf_paths, selected_input):
    """Detect a poem title across pages and return only its page as source."""
    pages = []
    sources = []
    topic_terms = _topic_terms(selected_input)
    requested_title = re.sub(r"\W+", " ", str(selected_input or "")).strip().lower()

    for pdf_path in pdf_paths:
        page_texts = _page_texts(pdf_path)
        candidates = []
        with fitz.open(pdf_path) as document:
            for index in range(len(document)):
                visual = await _extract_visual_pdf_context(
                    pdf_path, [index], selected_input, full_pdf=True,
                )
                if not visual:
                    continue
                normalized_visual = re.sub(r"\W+", " ", visual).strip().lower()
                score = _score_page_for_terms(visual, topic_terms, [])
                if requested_title and requested_title in normalized_visual:
                    score += 1000
                candidates.append((score, index, visual))

        if not candidates:
            continue
        score, page_index, visual = max(candidates, key=lambda item: (item[0], -item[1]))
        if score <= 0:
            continue
        pages.append({"file": os.path.basename(pdf_path), "page": page_index + 1, "text": visual})
        sources.append({
            "file": os.path.basename(pdf_path), "path": pdf_path,
            "selected_pages": [page_index + 1],
            "selection_basis": "poem_title_detection",
            "detected_title": selected_input,
            "title_match_score": score,
            "total_pages": len(page_texts),
            "extraction_mode": "vision_page_only",
            "context_chars": len(visual),
        })
        break

    model = CBSE_IMAGE_MODEL
    return ({"mode": "poem_page", "pages": pages} if pages else ""), model, {
        "used_pdf": bool(pages), "scope": "poem_page", "sources": sources,
        "model_name": model,
    }


async def _extract_pdf_context(pdf_paths, selected_input, selected_chapter=None):
    if pdf_paths and CBSE_PDF_SCOPE == "poem_page":
        return await _extract_poem_page_context(pdf_paths, selected_input)
    if pdf_paths and CBSE_PDF_SCOPE == "full_pdf":
        return await _extract_full_pdf_context(pdf_paths, selected_input)
    context_pages = []
    sources = []
    needs_vision = False
    for pdf_path in pdf_paths:
        try:
            page_texts = _page_texts(pdf_path)
            section_texts, sections = {}, []
            source_pack_pages = _source_pack_topic_pages(page_texts, selected_input)
            if source_pack_pages is not None:
                selection_basis = "source_pack_content_evidence"
                selected_pages = source_pack_pages
            else:
                try:
                    section_texts, sections = extract_topic_sections(pdf_path, selected_input)
                except Exception as exc:
                    _write_question_bank_trace("pdf_heading_search_error", pdf_path=pdf_path, error=str(exc))
                selection_basis = "heading_section_pdf_search" if sections else "topic_only_pdf_search"
                selected_pages = (
                    sorted(section_texts) if sections
                    else _select_relevant_pages(page_texts, selected_input, selected_chapter)
                )
                # Scanned lessons have no extractable text, so a text matcher
                # cannot find their topic heading. Send their pages through the
                # existing topic-scoped vision extractor instead of treating a
                # readable PDF as empty. The vision prompt explicitly excludes
                # unrelated sections and does not add outside knowledge.
                if not selected_pages and not any(text.strip() for text in page_texts):
                    selected_pages = list(range(len(page_texts)))
                    selection_basis = "scanned_pdf_topic_vision"
            if not selected_pages:
                source_info = {
                    "file": os.path.basename(pdf_path),
                    "path": pdf_path,
                    "selected_pages": [],
                    "selection_basis": selection_basis,
                    "extraction_mode": "none",
                    "context_chars": 0,
                    "topic_found": False,
                }
                sources.append(source_info)
                _write_question_bank_trace(
                    "pdf_topic_not_found",
                    pdf_path=pdf_path,
                    topic=selected_input,
                    chapter=selected_chapter,
                )
                continue
            file_pages = []
            file_needs_vision = False
            for index in selected_pages:
                text = section_texts.get(index, page_texts[index])
                if len(text) < CBSE_TEXT_HEAVY_MIN_CHARS_PER_PAGE:
                    file_needs_vision = True
                    visual_context = await _extract_visual_pdf_context(
                        pdf_path, [index], selected_input, sections=sections,
                    )
                    if visual_context:
                        text += "\n\nVisual extraction:\n" + visual_context
                file_pages.append({"file": os.path.basename(pdf_path), "page": index + 1, "text": text})
            needs_vision = needs_vision or file_needs_vision
            if file_pages:
                source_info = {
                    "file": os.path.basename(pdf_path),
                    "path": pdf_path,
                    "selected_pages": [page + 1 for page in selected_pages],
                    "selection_basis": selection_basis,
                    "matched_sections": sections,
                    "extraction_mode": "vision" if file_needs_vision else "text",
                    "context_chars": sum(len(page["text"]) for page in file_pages),
                    "topic_found": True,
                }
                sources.append(source_info)
                context_pages.extend(file_pages)
        except Exception as exc:
            _write_question_bank_trace(
                "pdf_context_extract_error",
                pdf_path=pdf_path,
                error=str(exc),
            )
    model_name = CBSE_IMAGE_MODEL if needs_vision else QUESTION_BANK_MODEL
    pdf_source_info = {
        "used_pdf": bool(context_pages),
        "scope": "topic",
        "auto_pdf_folder": CBSE_PDF_DIR,
        "sources": sources,
        "model_name": model_name,
    }
    context = {"mode": "topic", "pages": context_pages} if context_pages else ""
    return context, model_name, pdf_source_info


def _compact_qc_payload(items, selected_subject, selected_input, difficulty):
    return json.dumps(
        {
            "subject": selected_subject,
            "topic": selected_input,
            "difficulty": difficulty,
            "mcqs": [
                {
                    "question_id": idx + 1,
                    "question": item.get("question"),
                    "correct_answer": item.get("correct_answer"),
                    "options": item.get("options"),
                    "explanation": item.get("explanation"),
                    "source_evidence": item.get("source_evidence"),
                }
                for idx, item in enumerate(items)
            ],
        },
        ensure_ascii=True,
    )


def _merge_qc_results(items, qc_results):
    by_id = {
        int(result.get("question_id")): result
        for result in qc_results
        if isinstance(result, dict) and result.get("question_id") is not None
    }

    merged = []
    for idx, item in enumerate(items, start=1):
        item = dict(item)
        qc = by_id.get(idx, {})
        item["QC"] = qc.get("QC", "fail")
        item["scores"] = qc.get("scores", item.get("scores", {}))
        item["categoryScores"] = qc.get("categoryScores", item.get("categoryScores", {}))
        item["violations"] = qc.get("violations", item.get("violations", []))
        item["recommendations"] = qc.get("recommendations", item.get("recommendations", []))
        item["failed_component"] = qc.get("failed_component")
        item["repair_action"] = qc.get("repair_action")
        merged.append(item)
    return merged


def _matchable_text(value):
    return re.sub(r"\s+", " ", re.sub(r"[^a-zA-Z0-9]+", " ", str(value or "").lower())).strip()


def _normalize_options_for_db(items):
    normalized = []
    for item in items:
        item = dict(item)
        item["question_type"] = "single_correct_answer"
        options = list(item.get("options") or [])
        options = options[:4]
        correct_answer = item.get("correct_answer")
        if correct_answer not in options:
            correct_norm = _matchable_text(correct_answer)
            matches = [option for option in options if _matchable_text(option) == correct_norm]
            if len(matches) == 1:
                item["correct_answer"] = matches[0]

        item["options"] = options
        normalized.append(item)
    return normalized


def _filter_unique_mcqs(items, seen_signatures, prior_items=()):
    unique_items = []
    skipped_items = []
    seen = set(seen_signatures or set())

    structurally_unique = []
    for item in items:
        options = [str(option or "").strip() for option in (item.get("options") or [])[:4]]
        normalized_options = [option.lower() for option in options]
        invalid_options = {"", "#", "none", "null", "nan"}
        if (
            len(options) != 4
            or any(option.lower() in invalid_options for option in options)
            or len(set(normalized_options)) < 4
        ):
            skipped_items.append(item)
            continue
        signature = mcq_signature_from_entry(item)
        question_signature = question_signature_from_entry(item)
        semantic_signature = semantic_question_signature(item.get("question"))
        if signature in seen:
            skipped_items.append(item)
            continue
        if question_signature in seen:
            skipped_items.append(item)
            continue
        if semantic_signature in seen:
            skipped_items.append(item)
            continue
        seen.add(signature)
        seen.add(question_signature)
        seen.add(semantic_signature)
        structurally_unique.append(item)

    unique_items, near_duplicate_items = filter_near_duplicate_questions(structurally_unique)
    if prior_items:
        fresh_items = []
        for item in unique_items:
            if any(
                mcqs_same_concept(item, prior)
                for prior in prior_items
            ):
                near_duplicate_items.append(item)
            else:
                fresh_items.append(item)
        unique_items = fresh_items
    skipped_items.extend(near_duplicate_items)

    return unique_items, skipped_items, seen


def _effective_generation_difficulty(requested_difficulty):
    """Honor an explicit difficulty; use hard only when none was supplied."""
    requested = str(requested_difficulty or "").strip().lower()
    if requested in {"easy", "medium", "intermediate", "hard", "difficult"}:
        return "medium" if requested == "intermediate" else (
            "hard" if requested == "difficult" else requested
        )
    return "hard" if QUESTION_BANK_FORCE_HARD_DIFFICULTY else "hard"


def _question_counts(total, batch_size=None):
    """Split a target into safe JSON-sized model calls."""
    remaining = max(0, int(total or 0))
    limit = max(1, int(batch_size or QUESTION_BANK_BATCH_SIZE))
    counts = []
    while remaining:
        count = min(limit, remaining)
        counts.append(count)
        remaining -= count
    return counts


def _difficulty_mix_counts(total):
    """Return Easy/Medium/Hard targets in a 2:5:3 ratio.

    Largest-remainder allocation preserves the exact requested total for every
    size. Ties favor Medium, then Hard, because these are the core assessment
    levels for very small requests.
    """
    total = max(0, int(total or 0))
    weights = {"easy": 2, "medium": 5, "hard": 3}
    exact = {level: total * weight / 10 for level, weight in weights.items()}
    counts = {level: int(value) for level, value in exact.items()}
    remaining = total - sum(counts.values())
    priority = {"medium": 2, "hard": 1, "easy": 0}
    ranked = sorted(
        weights,
        key=lambda level: (exact[level] - counts[level], priority[level]),
        reverse=True,
    )
    for level in ranked[:remaining]:
        counts[level] += 1
    return counts["easy"], counts["medium"], counts["hard"]


def _assign_cognitive_levels(items, difficulty):
    """Persist cognitive levels that match the generated difficulty lane."""
    difficulty = str(difficulty or "").strip().lower()
    levels_by_difficulty = {
        "easy": ("remembering", "understanding"),
        "medium": ("understanding", "applying"),
        "hard": ("analyzing", "evaluating"),
    }
    levels = levels_by_difficulty.get(difficulty, ("understanding",))
    for index, item in enumerate(items or []):
        item["cognitive_level"] = levels[index % len(levels)]
    return items


def _existing_exact_question_stems(signatures):
    """Keep only exact DB stems, not broad semantic signatures.

    The legacy lookup returns both kinds of signatures.  Treating a broad
    semantic signature as a duplicate prevents legitimate hard variants from
    ever filling a large requested bank.
    """
    stems = set()
    for signature in signatures or ():
        if (
            isinstance(signature, tuple)
            and len(signature) >= 2
            and signature[0] == "question"
        ):
            stems.add(str(signature[1]))
    return stems


def _completion_mcq_key(item):
    options = tuple(_matchable_text(option) for option in (item.get("options") or [])[:4])
    return (
        _matchable_text(item.get("question")),
        options,
        _matchable_text(item.get("correct_answer")),
    )


def _filter_completion_mcqs(items, seen_question_stems=(), seen_keys=()):
    """Reject malformed or exact-repeat questions without blocking variants.

    Full-count mode deliberately permits distinct difficult applications of a
    shared concept.  It still removes identical stems/options/answers, which
    is the duplication users actually see in a generated bank.
    """
    accepted = []
    rejected = []
    stems = set(seen_question_stems or ())
    keys = set(seen_keys or ())

    for raw_item in items or ():
        if not isinstance(raw_item, dict):
            rejected.append(raw_item)
            continue
        item = dict(raw_item)
        options = [str(option or "").strip() for option in (item.get("options") or [])[:4]]
        stem = _matchable_text(item.get("question"))
        key = _completion_mcq_key(item)
        if (
            not stem
            or len(options) != 4
            or any(not option for option in options)
            or len({_matchable_text(option) for option in options}) != 4
            or stem in stems
            or key in keys
        ):
            rejected.append(item)
            continue
        stems.add(stem)
        keys.add(key)
        accepted.append(item)
    return accepted, rejected, stems, keys


async def _run_bounded(coroutines, concurrency=None):
    """Await LLM work with a bounded number of in-flight provider calls."""
    semaphore = asyncio.Semaphore(max(1, int(concurrency or QUESTION_BANK_FAST_MAX_CONCURRENCY)))

    async def run(coroutine):
        async with semaphore:
            return await coroutine

    return await asyncio.gather(*(run(coroutine) for coroutine in coroutines), return_exceptions=True)


def _semantic_uniqueness_schema(expected_count):
    # Do not set min_items/max_items here. Gemini rejects a large fixed-length
    # nested array schema once cross-batch review reaches dozens of questions.
    # _filter_semantically_unique_mcqs independently verifies every expected
    # question ID, so omitting those API-level bounds does not weaken the gate.
    return {
        "type_": "ARRAY",
        "items": {
            "type_": "OBJECT",
            "properties": {
                "question_id": {"type_": "INTEGER"},
                "QC": {"type_": "STRING", "enum": ["pass", "fail"]},
                "duplicate_of_question_id": {"type_": "INTEGER", "nullable": True},
                "reason": {"type_": "STRING"},
            },
            "required": ["question_id", "QC", "duplicate_of_question_id", "reason"],
        },
    }


async def _filter_semantically_unique_mcqs(
    items, model_name, selected_subject, selected_input, total_usage=None,
    prior_items=(),
):
    """Review only new candidates; earlier accepted questions are immutable."""
    if not items or (len(items) == 1 and not prior_items):
        return items, []

    prior_count = len(prior_items)
    review_payload = json.dumps(
        [
            {
                "question_id": prior_count + index,
                "question": item.get("question"),
                "correct_answer": item.get("correct_answer"),
                "concepts": item.get("concepts", []),
            }
            for index, item in enumerate(items, start=1)
        ],
        ensure_ascii=True,
    )
    prior_payload = json.dumps(
        [
            {
                "question_id": index,
                "question": item.get("question"),
                "correct_answer": item.get("correct_answer"),
            }
            for index, item in enumerate(prior_items, start=1)
        ],
        ensure_ascii=True,
    )
    prompt = prompts.semantic_uniqueness_template.format(
        existing_mcqs=prior_payload, mcqs=review_payload,
    )
    llm = ChatGoogleGenerativeAI(
        model=CBSE_SEMANTIC_REVIEW_MODEL,
        thinking_budget=0,
        max_tokens=CBSE_MAX_OUTPUT_TOKENS,
    )
    expected_ids = set(range(prior_count + 1, prior_count + len(items) + 1))
    reviews = None
    for attempt in range(2):
        try:
            review_prompt = prompt
            if attempt:
                review_prompt += (
                    "\nYour previous response was incomplete. Return exactly one review for "
                    f"each candidate ID {sorted(expected_ids)}, with no other IDs."
                )
            response = await _ainvoke_json(
                llm, review_prompt, _semantic_uniqueness_schema(len(items))
            )
            if isinstance(total_usage, dict):
                _add_usage(total_usage, response.usage_metadata)
            parsed = _parse_model_json(response.content)
            if not isinstance(parsed, list) or len(parsed) != len(items):
                raise ValueError("wrong number of semantic review results")
            reviewed_ids = [int(review["question_id"]) for review in parsed]
            if set(reviewed_ids) != expected_ids or len(set(reviewed_ids)) != len(parsed):
                raise ValueError("semantic review IDs were missing or repeated")
            reviews = parsed
            break
        except Exception as exc:
            _write_question_bank_trace(
                "semantic_uniqueness_review_invalid",
                topic=selected_input,
                attempt=attempt + 1,
                candidate_count=len(items),
                error=str(exc),
            )
    if reviews is None:
        # The semantic gate is required: reject this wave, not earlier accepted
        # questions or the entire request, when the model fails twice.
        return [], list(items)
    failed_ids = set()
    for review in reviews:
        if not isinstance(review, dict) or str(review.get("QC", "")).lower() != "fail":
            continue
        question_id = review.get("question_id")
        try:
            question_id = int(question_id)
        except (TypeError, ValueError):
            continue
        failed_ids.add(question_id)
    kept = []
    duplicates = []
    for index, item in enumerate(items, start=prior_count + 1):
        if index in failed_ids:
            duplicates.append(item)
        else:
            kept.append(item)
    if duplicates:
        _write_question_bank_trace(
            "semantic_duplicates_filtered",
            subject=selected_subject,
            topic=selected_input,
            duplicate_count=len(duplicates),
            retained_count=len(kept),
            reviews=reviews,
        )
    return kept, duplicates


async def _audit_full_bank_semantics(
    items, model_name, selected_subject, selected_input, total_usage=None,
    prior_items=(),
):
    """Independently review the complete bank in small, bounded model calls."""
    if not items:
        return [], []
    chunk_size = QUESTION_BANK_BATCH_SIZE
    tasks = [
        _filter_semantically_unique_mcqs(
            items[start:start + chunk_size], model_name, selected_subject,
            selected_input, total_usage,
            prior_items=list(prior_items) + items[:start],
        )
        for start in range(0, len(items), chunk_size)
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    if any(isinstance(result, Exception) for result in results):
        _write_question_bank_trace(
            "final_semantic_audit_failed",
            topic=selected_input,
            errors=[str(result) for result in results if isinstance(result, Exception)],
        )
        return [], list(items)
    kept = []
    duplicates = []
    for accepted, rejected in results:
        kept.extend(accepted)
        duplicates.extend(rejected)
    return kept, duplicates


def _repair_payload(items, qc_results):
    by_id = {
        int(result.get("question_id")): result
        for result in qc_results
        if isinstance(result, dict) and result.get("question_id") is not None
    }
    repair_items = []
    for idx, item in enumerate(items, start=1):
        qc = by_id.get(idx, {})
        if str(qc.get("QC", "")).lower() != "fail":
            continue
        repair_items.append(
            {
                "question_id": idx,
                "failed_component": qc.get("failed_component", "question"),
                "repair_action": qc.get("repair_action", "regenerate_question"),
                "reason": qc.get("reason", ""),
                "violations": qc.get("violations", []),
                "question": item.get("question"),
                "correct_answer": item.get("correct_answer"),
                "options": item.get("options"),
                "explanation": item.get("explanation"),
                "cognitive_level": item.get("cognitive_level"),
                "question_type": item.get("question_type"),
                "estimated_time": item.get("estimated_time"),
                "concepts": item.get("concepts"),
            }
        )
    return repair_items


def _apply_repairs(items, repairs):
    by_id = {
        int(repair.get("question_id")): repair
        for repair in repairs
        if isinstance(repair, dict) and repair.get("question_id") is not None
    }
    repaired = []
    repaired_ids = []
    for idx, item in enumerate(items, start=1):
        item = dict(item)
        repair = by_id.get(idx)
        if repair:
            for key in [
                "question",
                "correct_answer",
                "options",
                "explanation",
                "cognitive_level",
                "question_type",
                "estimated_time",
                "concepts",
            ]:
                if repair.get(key) is not None:
                    item[key] = repair[key]
            repaired_ids.append(idx)
        repaired.append(item)
    return repaired, repaired_ids


async def _invoke_compact_qc(
    llmm,
    model_name,
    qc_template,
    selected_subject,
    selected_input,
    difficulty,
    items,
    total_usage,
    stage_prefix="qc",
    source_material="",
):
    qc_payload = _compact_qc_payload(items, selected_subject, selected_input, difficulty)
    qc_cache_path = _qc_cache_path(
        model_name, 0, qc_template, qc_payload + "\n<SOURCE>\n" + (source_material or "")
    )
    cached_qc = _read_qc_cache(qc_cache_path)
    if cached_qc:
        _write_question_bank_trace(
            f"{stage_prefix}_cache_hit",
            model=model_name,
            thinking_budget=0,
            subject=selected_subject,
            topic=selected_input,
            difficulty=difficulty,
            requested_questions=len(items),
            response_chars=len(cached_qc.get("qc_content", "") or ""),
            cache_file=os.path.basename(qc_cache_path),
        )
        return cached_qc.get("qc_results", []), _empty_usage()

    qc_prompt = qc_template.format(mcq=qc_payload, source_material=source_material or "Not supplied.")
    _write_question_bank_trace(
        f"{stage_prefix}_call_start",
        model=model_name,
        thinking_budget=0,
        subject=selected_subject,
        topic=selected_input,
        difficulty=difficulty,
        requested_questions=len(items),
        prompt_chars=len(qc_prompt),
        compact_mcq_chars=len(qc_payload),
        cache_file=os.path.basename(qc_cache_path),
    )
    qc_response = await _ainvoke_json(llmm, qc_prompt, _qc_array_schema(len(items)))
    qc_usage_metadata = qc_response.usage_metadata
    _add_usage(total_usage, qc_usage_metadata)
    qc_results = _parse_model_json(qc_response.content)
    _write_question_bank_trace(
        f"{stage_prefix}_call_end",
        model=model_name,
        thinking_budget=0,
        subject=selected_subject,
        topic=selected_input,
        difficulty=difficulty,
        requested_questions=len(items),
        response_chars=len(qc_response.content or ""),
        usage=_usage_details(qc_response),
        cache_file=os.path.basename(qc_cache_path),
    )
    _write_qc_cache(
        qc_cache_path,
        {
            "model": model_name,
            "subject": selected_subject,
            "topic": selected_input,
            "difficulty": difficulty,
            "requested_questions": len(items),
            "qc_content": qc_response.content,
            "qc_results": qc_results,
            "qc_usage_metadata": qc_usage_metadata,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        },
    )
    return qc_results, qc_usage_metadata


async def question_bank_generator(
    selected_subject,
    selected_input,
    difficulty,
    No,
    pdf_context=None,
    model_name=None,
    selected_chapter=None,
    existing_question_examples=None,
    full_pdf_scope=False,
    generation_mode="strict",
    coverage_note=None,
    generation_origin=None,
):
    total_usage = _empty_usage()
    if isinstance(pdf_context, dict) and pdf_context.get("mode") in {"full_pdf", "topic", "poem_page"}:
        all_items = []
        batches = full_pdf_batches(
            pdf_context["pages"], No, CBSE_PDF_CONTEXT_CHAR_LIMIT, QUESTION_BANK_BATCH_SIZE,
        )
        for batch in batches:
            _write_question_bank_trace("pdf_coverage_batch", scope=pdf_context["mode"], pages=batch["pages"], requested_questions=batch["count"])
            items, usage, _ = await question_bank_generator(
                selected_subject, selected_input, difficulty, batch["count"],
                batch["context"], model_name, selected_chapter,
                (existing_question_examples or []) + [item.get("question", "") for item in all_items],
                full_pdf_scope=pdf_context["mode"] == "full_pdf",
                generation_mode=generation_mode,
                coverage_note=coverage_note,
                generation_origin=generation_origin,
            )
            all_items.extend(items)
            _add_usage(total_usage, usage)
        return all_items, total_usage, len(all_items)
    try:
        if generation_mode == "full_pdf_hard":
            generation_template = prompts.full_pdf_hard_generation_template
            qc_template = prompts.hard_qc_template
        else:
            generation_template = prompts.normal_generation_template
            qc_template = prompts.normal_qc_template
        repair_template = prompts.partial_repair_template

        model_name = model_name or QUESTION_BANK_MODEL
        llmm = ChatGoogleGenerativeAI(
            model=model_name,
            thinking_budget=0,
            max_tokens=CBSE_MAX_OUTPUT_TOKENS,
        )
        generation_prompt = generation_template.format(
            topic=("All educational content in the supplied PDF page group" if full_pdf_scope else selected_input),
            difficulty=difficulty, No=No
        )
        if coverage_note:
            generation_prompt += f"\n\nPDF coverage assignment: {coverage_note}"
        if generation_mode == "full_pdf_hard":
            generation_prompt += (
                "\nUse every concept in the assigned PDF pages. The topic and chapter are indexing labels; "
                "they must not cause you to omit content present in those pages."
            )
        elif full_pdf_scope:
            generation_prompt += (
                "\nThe entire uploaded PDF belongs to the requested topic. Cover all supplied sections, "
                "examples and concepts. Topic/chapter names are labels and must not narrow the PDF content. "
                "Follow the page coverage requirement in the supplied source material."
            )
        else:
            generation_prompt += (
            f"\n\nChapter context: {selected_chapter or 'Not provided'}"
            f"\nTopic context: {selected_input}"
            "\nRelevance requirements:"
            "\n- Every question must directly test this exact topic."
            "\n- Every question must also fit the provided chapter context."
            "\n- Do not drift to nearby chapters, general science facts, or unrelated examples."
            "\n- Avoid repeating the same concept framing, same stem, same calculation setup, or same option pattern."
            )
        if pdf_context:
            generation_prompt += (
                "\n\nUse the following CBSE/NCERT PDF source material as the primary content source. "
                "Generate questions only from this material. Do not use content from any PDF page or section "
                "that is not present in this source material.\n"
                "Each question must be traceable to ideas, definitions, examples, explanations, or relationships present in this PDF context.\n"
                "Create fresh questions that are different from any exercises, activities, examples, "
                "or questions printed in the textbook. Do not copy textbook questions verbatim.\n"
                "<pdf_source_material>\n"
                f"{pdf_context}\n"
                "</pdf_source_material>"
            )
        if existing_question_examples:
            examples_text = "\n".join(
                f"- {question}" for question in existing_question_examples[:120]
            )
            if generation_mode == "full_pdf_hard":
                generation_prompt += (
                    "\n\nDo not copy or closely paraphrase any excluded question below. "
                    "A genuinely different difficult scenario may revisit a broad subject "
                    "principle, but it must use different conditions, reasoning, wording, "
                    "and options:\n"
                    "<excluded_question_stems>\n"
                    f"{examples_text}\n"
                    "</excluded_question_stems>"
                )
            else:
                generation_prompt += (
                    "\n\nDo NOT generate duplicates or close rewrites of these existing DB questions "
                    "for the same chapter/topic. Before writing each new item, compare its "
                    "learning objective, scenario, correct answer, and reasoning with every "
                    "item below. If it tests the same fact, relationship, process, or answer, "
                    "discard it and write a different concept. Do this comparison during "
                    "generation, not after returning the JSON. The final array must contain "
                    "exactly the requested number of mutually distinct concepts:\n"
                    "<existing_db_questions>\n"
                    f"{examples_text}\n"
                    "</existing_db_questions>"
                )
        _write_question_bank_trace(
            "generation_call_start",
            model=model_name,
            thinking_budget=0,
            subject=selected_subject,
            topic=selected_input,
            difficulty=difficulty,
            requested_questions=No,
            configured_batch_size=QUESTION_BANK_BATCH_SIZE,
            generation_mode=generation_mode,
            prompt_chars=len(generation_prompt),
        )

        generation_response = await _ainvoke_json(
            llmm,
            generation_prompt,
            _mcq_array_schema(No, include_source_evidence=generation_mode == "full_pdf_hard"),
        )
        _add_usage(total_usage, generation_response.usage_metadata)
        _write_question_bank_trace(
            "generation_call_end",
            model=model_name,
            thinking_budget=0,
            subject=selected_subject,
            topic=selected_input,
            difficulty=difficulty,
            requested_questions=No,
            configured_batch_size=QUESTION_BANK_BATCH_SIZE,
            generation_mode=generation_mode,
            response_chars=len(generation_response.content or ""),
            usage=_usage_details(generation_response),
        )
        agent_reply = generation_response.content

        data = _sanitize_mcqs(_normalize_generated_schema(_parse_model_json(agent_reply)[:No]))
        if not data:
            failure_file = _save_parse_failure(
                agent_reply,
                "generation",
                model=model_name,
                subject=selected_subject,
                topic=selected_input,
                difficulty=difficulty,
                requested_questions=No,
            )
            _write_question_bank_trace(
                "generation_parse_failed",
                model=model_name,
                subject=selected_subject,
                topic=selected_input,
                difficulty=difficulty,
                requested_questions=No,
                response_chars=len(agent_reply or ""),
                output_token_limit=CBSE_MAX_OUTPUT_TOKENS,
                response_ended_cleanly=_json_array_text(agent_reply).rstrip().endswith("]"),
                parse_failure_file=failure_file,
            )
            return [], total_usage, 0
        qc_results, _ = await _invoke_compact_qc(
            llmm,
            model_name,
            qc_template,
            selected_subject,
            selected_input,
            difficulty,
            data,
            total_usage,
            "qc",
            pdf_context if generation_mode == "full_pdf_hard" else "",
        )
        data = _merge_qc_results(data, qc_results)

        repair_items = _repair_payload(data, qc_results)
        if repair_items:
            repair_prompt = repair_template.format(
                items=json.dumps(repair_items, ensure_ascii=True),
                topic=selected_input,
                difficulty=difficulty,
            )
            _write_question_bank_trace(
                "partial_repair_call_start",
                model=model_name,
                thinking_budget=0,
                subject=selected_subject,
                topic=selected_input,
                difficulty=difficulty,
                repair_items=len(repair_items),
                prompt_chars=len(repair_prompt),
            )
            repair_response = await _ainvoke_json(
                llmm,
                repair_prompt,
                _mcq_array_schema(len(repair_items), include_question_id=True),
            )
            _add_usage(total_usage, repair_response.usage_metadata)
            repairs = _parse_model_json(repair_response.content)
            data, repaired_ids = _apply_repairs(data, _normalize_generated_schema(repairs))
            data = _sanitize_mcqs(_normalize_generated_schema(data))
            _write_question_bank_trace(
                "partial_repair_call_end",
                model=model_name,
                thinking_budget=0,
                subject=selected_subject,
                topic=selected_input,
                difficulty=difficulty,
                repair_items=len(repair_items),
                repaired_question_ids=repaired_ids,
                response_chars=len(repair_response.content or ""),
                usage=_usage_details(repair_response),
            )
            repaired_items = [data[i - 1] for i in repaired_ids if 0 < i <= len(data)]
            if repaired_items:
                repaired_qc_results, _ = await _invoke_compact_qc(
                    llmm,
                    model_name,
                    qc_template,
                    selected_subject,
                    selected_input,
                    difficulty,
                    repaired_items,
                    total_usage,
                    "repair_qc",
                    pdf_context if generation_mode == "full_pdf_hard" else "",
                )
                repaired_merged = _merge_qc_results(repaired_items, repaired_qc_results)
                for item_id, repaired_item in zip(repaired_ids, repaired_merged):
                    if 0 < item_id <= len(data):
                        data[item_id - 1] = repaired_item

        tokens = total_usage
        data = _sanitize_mcqs(_normalize_options_for_db(data))

        deterministic_failures = []
        for item in data:
            errors = list(validate_mcq(item, expected_difficulty=difficulty) or [])
            if generation_mode == "full_pdf_hard" and not str(item.get("source_evidence") or "").strip():
                errors.append("Missing PDF source_evidence.")
            if errors:
                item["QC"] = "fail"
                item["violations"] = list(item.get("violations") or []) + errors
                deterministic_failures.append({"question": item.get("question"), "errors": errors})
        if deterministic_failures:
            _write_question_bank_trace(
                "deterministic_validation_failed",
                subject=selected_subject,
                topic=selected_input,
                difficulty=difficulty,
                failures=deterministic_failures,
            )
        passed_items = [item for item in data if str(item.get("QC", "")).lower() == "pass"]
        failed_items = [item for item in data if item["QC"] == "fail"]

        print(
            f"Validated batch: requested={No}, passed={len(passed_items)}, "
            f"failed={len(failed_items)}"
        )

        if generation_origin:
            for item in passed_items:
                item["generation_origin"] = generation_origin
        _assign_cognitive_levels(passed_items, difficulty)
        return passed_items, tokens, len(passed_items)

    except Exception as e:
        print(f"Error occurred: {e}")
        _write_question_bank_trace(
            "question_bank_generator_error",
            subject=selected_subject,
            topic=selected_input,
            difficulty=difficulty,
            requested_questions=No,
            error=str(e),
            token_totals=total_usage,
        )
        try:
            print(f"Output: {output}")
        except Exception:
            pass
        return [], total_usage, 0


async def bulk_question_bank_generator(
    request: bulk_question_bank_request,
    No: int,
    topic_override=None,
    pdf_bundle=None,
    store=True,
    additional_existing_questions=None,
    defer_uniqueness_to_split=False,
):
    try:
        No = int(No)
        max_questions_per_call = QUESTION_BANK_BATCH_SIZE
        calls = (No + max_questions_per_call - 1) // max_questions_per_call

        total_tokens = {
            "total_input_tokens": 0,
            "total_output_tokens": 0,
            "total_tokens": 0,
        }

        all_data = []
        total_questions = 0
        failed_tasks = []

        topic_value = topic_override or (
            request.topic_name[0] if isinstance(request.topic_name, list) else request.topic_name
        )
        chapter_id = getattr(request, "vr_chapter_id", None) or getattr(request, "c_id", None)
        topic_id = getattr(request, "vr_topic_id", None) or getattr(request, "t_id", None)
        existing_signatures, existing_question_examples = fetch_existing_mcq_signatures(chapter_id, topic_id)
        if additional_existing_questions:
            existing_question_examples = (
                list(additional_existing_questions) + list(existing_question_examples)
            )[:120]
        pdf_paths = _safe_pdf_paths(request)
        pdf_context, selected_model_name, pdf_source_info = pdf_bundle or await _extract_pdf_context(
            pdf_paths,
            topic_value,
            request.chapter_name,
        )
        pdf_source_info["candidate_pdf_paths"] = pdf_paths
        _write_question_bank_trace(
            "pdf_source_selection",
            topic=topic_value,
            used_pdf=pdf_source_info.get("used_pdf"),
            candidate_pdf_paths=pdf_paths,
            sources=pdf_source_info.get("sources"),
            model_name=selected_model_name,
        )
        if pdf_paths and not pdf_context:
            _write_question_bank_trace(
                "generation_skipped_topic_not_found_in_pdf",
                topic=topic_value,
                chapter=request.chapter_name,
                requested_questions=No,
                candidate_pdf_paths=pdf_paths,
                statement="0 questions generated because the requested topic was not found in the supplied PDF content",
            )
            return [], total_tokens, 0, pdf_source_info

        tasks = [
            question_bank_generator(
                request.subject_name,
                topic_value,
                request.difficulty,
                min(max_questions_per_call, No - i * max_questions_per_call),
                pdf_context,
                selected_model_name,
                request.chapter_name,
                existing_question_examples,
            )
            for i in range(calls)
        ]

        results = await asyncio.gather(*tasks, return_exceptions=True)

        for i, result in enumerate(results):
            if isinstance(result, Exception):
                print(f"Task {i + 1} failed.")
                failed_tasks.append(i)
            elif result is None:
                print(f"Task {i + 1} returned None.")
                failed_tasks.append(i)
            else:
                passed_items, tokens, question_count = result
                all_data.extend(passed_items)

                if tokens:
                    total_tokens["total_input_tokens"] += tokens.get("input_tokens", 0)
                    total_tokens["total_output_tokens"] += tokens.get("output_tokens", 0)
                    total_tokens["total_tokens"] += tokens.get("total_tokens", 0)

                total_questions += question_count

        if failed_tasks:
            print(f"Retrying {len(failed_tasks)} failed tasks...")

            retry_tasks = [
                question_bank_generator(
                    request.subject_name,
                    topic_value,
                    request.difficulty,
                    min(max_questions_per_call, No - i * max_questions_per_call),
                    pdf_context,
                    selected_model_name,
                    request.chapter_name,
                    existing_question_examples,
                )
                for i in failed_tasks
            ]

            retry_results = await asyncio.gather(*retry_tasks, return_exceptions=True)

            for result in retry_results:
                if isinstance(result, Exception):
                    print("Retry failed.")
                elif result is None:
                    print("Retry returned None.")
                else:
                    passed_items, tokens, question_count = result
                    all_data.extend(passed_items)

                    if tokens:
                        total_tokens["total_input_tokens"] += tokens.get("input_tokens", 0)
                        total_tokens["total_output_tokens"] += tokens.get("output_tokens", 0)
                        total_tokens["total_tokens"] += tokens.get("total_tokens", 0)

                    total_questions += question_count

        if all_data:
            all_data, duplicate_items, current_seen_signatures = _filter_unique_mcqs(
                all_data,
                existing_signatures,
            )
            if not defer_uniqueness_to_split:
                all_data, semantic_duplicate_items = await _filter_semantically_unique_mcqs(
                    all_data,
                    selected_model_name,
                    request.subject_name,
                    topic_value,
                    total_tokens,
                )
                duplicate_items.extend(semantic_duplicate_items)
            total_questions = len(all_data)
            if duplicate_items:
                _write_question_bank_trace(
                    "duplicate_mcqs_filtered_before_topup",
                    topic=topic_value,
                    chapter=request.chapter_name,
                    duplicate_count=len(duplicate_items),
                    remaining_questions=total_questions,
                )
        else:
            current_seen_signatures = set(existing_signatures)

        topup_attempts = 0
        while (
            total_questions < No
            and topup_attempts < MAX_TOPUP_RETRIES
            and not defer_uniqueness_to_split
        ):
            topup_attempts += 1
            questions_before_topup = total_questions
            accepted_before_topup = list(all_data)
            remaining_questions = No - total_questions
            print(f"Fetching {remaining_questions} more questions...")
            _write_question_bank_trace(
                "bulk_topup_attempt_start",
                topic=topic_value,
                difficulty=request.difficulty,
                target_questions=No,
                current_questions=total_questions,
                remaining_questions=remaining_questions,
                attempt=topup_attempts,
                max_attempts=MAX_TOPUP_RETRIES,
            )

            more_data, more_tokens, more_questions = await fetch_remaining_questions(
                request.subject_name,
                topic_value,
                request.difficulty,
                remaining_questions,
                all_data,
                total_tokens,
                total_questions,
                No,
                pdf_context,
                selected_model_name,
                request.chapter_name,
                (existing_question_examples + [item.get("question", "") for item in all_data])[:40],
            )

            new_candidates = more_data[len(accepted_before_topup):]
            accepted_signatures = set(existing_signatures)
            for accepted in accepted_before_topup:
                accepted_signatures.add(mcq_signature_from_entry(accepted))
                accepted_signatures.add(question_signature_from_entry(accepted))
                accepted_signatures.add(semantic_question_signature(accepted.get("question")))
            new_candidates, duplicate_items, current_seen_signatures = _filter_unique_mcqs(
                new_candidates, accepted_signatures, prior_items=accepted_before_topup,
            )
            total_tokens["total_input_tokens"] = more_tokens.get(
                "total_input_tokens", total_tokens["total_input_tokens"]
            )
            total_tokens["total_output_tokens"] = more_tokens.get(
                "total_output_tokens", total_tokens["total_output_tokens"]
            )
            total_tokens["total_tokens"] = more_tokens.get(
                "total_tokens", total_tokens["total_tokens"]
            )
            new_candidates, semantic_duplicate_items = await _filter_semantically_unique_mcqs(
                new_candidates,
                selected_model_name,
                request.subject_name,
                topic_value,
                total_tokens,
                prior_items=accepted_before_topup,
            )
            duplicate_items.extend(semantic_duplicate_items)
            all_data = accepted_before_topup + new_candidates
            total_questions = len(all_data)
            _write_question_bank_trace(
                "bulk_topup_attempt_end",
                topic=topic_value,
                difficulty=request.difficulty,
                target_questions=No,
                previous_questions=questions_before_topup,
                current_questions=total_questions,
                added_questions=total_questions - questions_before_topup,
                duplicate_count=len(duplicate_items),
                attempt=topup_attempts,
                max_attempts=MAX_TOPUP_RETRIES,
                token_totals=total_tokens,
            )
            if total_questions <= questions_before_topup:
                _write_question_bank_trace(
                    "bulk_topup_no_progress",
                    topic=topic_value,
                    difficulty=request.difficulty,
                    target_questions=No,
                    current_questions=total_questions,
                    attempt=topup_attempts,
                    max_attempts=MAX_TOPUP_RETRIES,
                )

        if total_questions < No and not defer_uniqueness_to_split:
            _write_question_bank_trace(
                "bulk_topup_retry_cap_reached",
                topic=topic_value,
                difficulty=request.difficulty,
                target_questions=No,
                current_questions=total_questions,
                max_attempts=MAX_TOPUP_RETRIES,
                statement="retried and failed and terminated after 2 tries",
            )

        payload = {
            "stream": request.stream,
            "vr_streams": getattr(request, "vr_streams", None),
            "subject_name": request.subject_name,
            "vr_subject_id": getattr(request, "vr_subject_id", None),
            "s_id": request.s_id,
            "chapter_name": request.chapter_name,
            "vr_chapter_id": getattr(request, "vr_chapter_id", None),
            "c_id": request.c_id,
            "topic_name": request.topic_name,
            "vr_topic_id": getattr(request, "vr_topic_id", None),
            "t_id": request.t_id,
            "difficulty": request.difficulty,
            "cognitive_level": request.cognitive_level,
            "use_item_cognitive_level": True,
            "number_of_questions": No,
            "year": getattr(request, "year", None),
            "vr_ques_id_start": getattr(request, "vr_ques_id_start", 513865),
        }

        if all_data and store:
            # Parallel generation lanes share one write lock. Each lane refreshes
            # DB signatures only after earlier lanes have committed, preventing a
            # race that could otherwise save semantic duplicates.
            async with QUESTION_BANK_DB_WRITE_LOCK:
                latest_signatures, _ = fetch_existing_mcq_signatures(chapter_id, topic_id)
                all_data, duplicate_items, final_seen_signatures = _filter_unique_mcqs(
                    all_data, set(existing_signatures) | set(latest_signatures)
                )
                if duplicate_items:
                    _write_question_bank_trace(
                        "duplicate_mcqs_filtered_before_db_insert",
                        topic=topic_value,
                        chapter=request.chapter_name,
                        duplicate_count=len(duplicate_items),
                        remaining_questions=len(all_data),
                    )

                if all_data:
                    stored_count = add_mcq_data(all_data, payload)
                    if stored_count != len(all_data):
                        all_data = all_data[:stored_count]
                    total_questions = stored_count
                    _write_question_bank_trace(
                        "questions_generated_and_stored_in_db",
                        topic=topic_value,
                        difficulty=request.difficulty,
                        requested_questions=No,
                        stored_questions=stored_count,
                        generated_questions=len(all_data),
                        total_questions=total_questions,
                        pdf_source_info=pdf_source_info,
                        statement=f"{stored_count} questions generated and stored in db",
                    )
        elif not all_data:
            _write_question_bank_trace(
                "questions_not_stored_in_db",
                topic=topic_value,
                difficulty=request.difficulty,
                requested_questions=No,
                stored_questions=0,
                total_questions=total_questions,
                pdf_source_info=pdf_source_info,
                statement="0 questions generated; db insert skipped",
            )
        else:
            total_questions = len(all_data)
            _write_question_bank_trace(
                "questions_ready_for_deferred_exact_insert",
                topic=topic_value,
                difficulty=request.difficulty,
                requested_questions=No,
                validated_questions=total_questions,
            )
        return all_data, total_tokens, total_questions, pdf_source_info

    except Exception as e:
        print(f"Error occurred: {e}")
        _write_question_bank_trace(
            "bulk_question_bank_generator_error",
            topic=topic_value if "topic_value" in locals() else topic_override,
            difficulty=getattr(request, "difficulty", None),
            requested_questions=No if "No" in locals() else None,
            error=str(e),
            token_totals=total_tokens if "total_tokens" in locals() else {},
        )
        return [], total_tokens if "total_tokens" in locals() else {}, 0, {}


async def fetch_remaining_questions(
    selected_subject,
    selected_input,
    difficulty,
    remaining,
    all_data,
    total_tokens,
    total_questions,
    target_total,
    pdf_context=None,
    model_name=None,
    selected_chapter=None,
    existing_question_examples=None,
):
    try:
        print(f"Top-up: topic={selected_input}, difficulty={difficulty}, requested={remaining}")

        additional_result = await question_bank_generator(
            selected_subject,
            selected_input,
            difficulty,
            remaining,
            pdf_context,
            model_name,
            selected_chapter,
            existing_question_examples,
        )
        if isinstance(additional_result, tuple):
            if len(additional_result) == 3:
                additional_data, additional_tokens, additional_count = additional_result

                questions_to_add = min(additional_count, target_total - total_questions)

                if isinstance(additional_data, list):
                    all_data.extend(additional_data[:questions_to_add])
                else:
                    print(f"Warning: additional_data is not a list. It is: {type(additional_data)}")

                total_questions += questions_to_add

                if isinstance(additional_tokens, dict):
                    total_tokens["total_input_tokens"] += additional_tokens.get("input_tokens", 0)
                    total_tokens["total_output_tokens"] += additional_tokens.get("output_tokens", 0)
                    total_tokens["total_tokens"] += additional_tokens.get("total_tokens", 0)
                else:
                    print(
                        f"Warning: additional_tokens is not a dictionary. "
                        f"It is: {type(additional_tokens)}"
                    )

                return all_data, total_tokens, total_questions

            print(f"Error: Tuple length is not 3, received length: {len(additional_result)}")
            return all_data, total_tokens, total_questions

        print(
            f"Error: Received invalid result format from process_mcq_call. "
            f"Expected tuple, got {type(additional_result)}"
        )
        return all_data, total_tokens, total_questions

    except Exception as e:
        print(f"Error occurred while fetching remaining questions: {e}")
        return all_data, total_tokens, total_questions


class question_bank:
    def __init__(self):
        self.max_questions_per_call = QUESTION_BANK_BATCH_SIZE

    async def k_question_bank_generator(self, request: bulk_question_bank_request):
        """Generate MCQs with minimal token cost and avoid duplication by fixing task execution order and top-up logic."""
        try:
            total_need = int(request.number_of_questions)
            topics = list(request.topic_name)
            n_topics = len(topics)

            if total_need <= 0 or n_topics == 0:
                return [], {}, 0, []

            if len(request.topic_name) == 1:
                return await self.k_split_and_generate_questions(request, request.number_of_questions)

            per_topic = [total_need // n_topics] * n_topics
            for i in range(total_need % n_topics):
                per_topic[i] += 1

            batches = []
            current = []
            current_q = 0

            for idx, topic in enumerate(topics):
                q_needed = per_topic[idx]

                if current_q + q_needed > self.max_questions_per_call and current:
                    batches.append(current)
                    current = []
                    current_q = 0

                current.append((idx, topic))
                current_q += q_needed

            if current:
                batches.append(current)

            base = request.model_dump()
            base.pop("topic_name", None)
            base.pop("number_of_questions", None)

            tasks = []
            for batch in batches:
                idxs, batch_topics = zip(*batch)
                q_in_batch = sum(per_topic[i] for i in idxs)

                topic_req = request.__class__(
                    **base,
                    topic_name=list(batch_topics),
                    number_of_questions=request.number_of_questions,
                )

                tasks.append(
                    (
                        topic_req,
                        lambda rq=topic_req, cnt=q_in_batch: bulk_question_bank_generator(
                            rq,
                            cnt,
                            rq.topic_name[0] if isinstance(rq.topic_name, list) else rq.topic_name,
                        ),
                    )
                )

            results = await asyncio.gather(*[t[1]() for t in tasks], return_exceptions=True)

            all_data = []
            token_totals = {
                "total_input_tokens": 0,
                "total_output_tokens": 0,
                "total_tokens": 0,
            }
            returned = 0
            retry_tasks = []
            pdf_source_reports = []

            for i, res in enumerate(results):
                if isinstance(res, Exception) or res is None:
                    retry_tasks.append(tasks[i][0])
                    continue

                batch_items, batch_tokens, batch_cnt, batch_pdf_info = (
                    res if len(res) == 4 else (*res, {})
                )
                all_data.extend(batch_items)
                pdf_source_reports.append(batch_pdf_info)

                if batch_tokens:
                    token_totals["total_input_tokens"] += batch_tokens.get("total_input_tokens", 0)
                    token_totals["total_output_tokens"] += batch_tokens.get("total_output_tokens", 0)
                    token_totals["total_tokens"] += batch_tokens.get("total_tokens", 0)

                returned += batch_cnt

            if retry_tasks:
                retry_results = await asyncio.gather(
                    *[
                        bulk_question_bank_generator(
                            rq,
                            rq.number_of_questions,
                            rq.topic_name[0] if isinstance(rq.topic_name, list) else rq.topic_name,
                        )
                        for rq in retry_tasks
                    ],
                    return_exceptions=True,
                )

                for res in retry_results:
                    if isinstance(res, Exception) or res is None:
                        continue
  
                    batch_items, batch_tokens, batch_cnt, batch_pdf_info = (
                        res if len(res) == 4 else (*res, {})
                    )
                    all_data.extend(batch_items)
                    pdf_source_reports.append(batch_pdf_info)

                    if batch_tokens:
                        token_totals["total_input_tokens"] += batch_tokens.get("total_input_tokens", 0)
                        token_totals["total_output_tokens"] += batch_tokens.get("total_output_tokens", 0)
                        token_totals["total_tokens"] += batch_tokens.get("total_tokens", 0)

                    returned += batch_cnt

            result_report = []
            result_report.append(
                {
                    "status": "pdf_source_info",
                    "used_pdf": any(report.get("used_pdf") for report in pdf_source_reports),
                    "sources": pdf_source_reports,
                }
            )

            if len(all_data) < total_need:
                result_report.append(
                    {
                        "status": "retried_failed_terminated",
                        "statement": "retried and failed and terminated after 2 tries",
                        "requested_questions": total_need,
                        "generated_questions": len(all_data),
                    }
                )
                _write_question_bank_trace(
                    "question_generation_incomplete_returned_to_api",
                    requested_questions=total_need,
                    generated_questions=len(all_data),
                    statement="retried and failed and terminated after 2 tries",
                )

            print("✅ Final Question Count:", len(all_data))
            return all_data, token_totals, len(all_data), result_report

        except Exception as e:
            print(f"[k_question_bank_generator] error: {e}")
            error_text = str(e)
            _write_question_bank_trace(
                "question_bank_request_error",
                error=error_text,
                traceback=traceback.format_exc(),
            )
            return [], {
                "total_input_tokens": 0,
                "total_output_tokens": 0,
                "total_tokens": 0,
            }, 0, [{
                "status": "generation_error",
                "statement": "Generation stopped because the request wrapper raised an internal exception.",
                "error": error_text,
            }]

    async def k_split_and_generate_questions(self, request: bulk_question_bank_request, No: int):
        """Generate every request with a 2:5:3 Easy/Medium/Hard mix."""
        pdf_paths = _safe_pdf_paths(request)
        easy_target, medium_target, hard_target = _difficulty_mix_counts(No)
        targets = [
            ("easy", easy_target),
            ("medium", medium_target),
            ("hard", hard_target),
        ]
        lanes = [
            (difficulty, count, request.model_copy(update={
                "difficulty": difficulty,
                "number_of_questions": count,
            }))
            for difficulty, count in targets if count > 0
        ]
        if not lanes:
            return [], _empty_bulk_usage(), 0, []

        if pdf_paths:
            shared_context, shared_model, shared_source_info = await _extract_pdf_context(
                pdf_paths,
                request.topic_name[0] if isinstance(request.topic_name, list) else request.topic_name,
                request.chapter_name,
            )
            results = await asyncio.gather(*[
                self._generate_full_pdf_exact_bank(
                    lane_request, target, pdf_paths,
                    pdf_context_override=shared_context,
                    model_name_override=shared_model,
                    source_info_override=shared_source_info,
                )
                for _, target, lane_request in lanes
            ])
        else:
            results = await asyncio.gather(*[
                self._legacy_split_and_generate_questions(lane_request, target)
                for _, target, lane_request in lanes
            ])

        all_items = []
        combined_tokens = _empty_bulk_usage()
        stored_count = 0
        reports = []
        for (difficulty, target, _), result in zip(lanes, results):
            items, tokens, lane_stored_count, lane_report = result
            all_items.extend(items)
            stored_count += lane_stored_count
            _add_usage(combined_tokens, tokens)
            reports.append({
                "difficulty": difficulty,
                "requested_questions": target,
                "report": lane_report,
            })
        return all_items, combined_tokens, stored_count, reports

    async def _generate_full_pdf_exact_bank(
        self,
        request: bulk_question_bank_request,
        requested_count: int,
        pdf_paths,
        pdf_context_override=None,
        model_name_override=None,
        source_info_override=None,
    ):
        """Cover topic-relevant PDF pages and store only supported questions.

        The method only stores a result when it contains the exact requested
        count.  It avoids the old per-wave semantic gate because that gate
        rejected valid applications of a shared topic concept and made a large
        bank terminate early.
        """
        topic = request.topic_name[0] if isinstance(request.topic_name, list) else request.topic_name
        requested_count = max(0, int(requested_count))
        if requested_count <= 0:
            return [], _empty_bulk_usage(), 0, [{
                "status": "exact_batch_stored",
                "requested_questions": 0,
                "stored_questions": 0,
            }]

        total_tokens = _empty_bulk_usage()
        effective_difficulty = _effective_generation_difficulty(request.difficulty)
        deadline = time.monotonic() + QUESTION_BANK_REQUEST_BUDGET_SECONDS
        source_items = []
        refill_items = []
        source_info = {
            "used_pdf": False,
            "scope": "topic",
            "sources": [],
        }

        try:
            if pdf_paths:
                if pdf_context_override is not None:
                    pdf_context = pdf_context_override
                    model_name = model_name_override or QUESTION_BANK_MODEL
                    source_info = dict(source_info_override or {})
                else:
                    pdf_context, model_name, source_info = await _extract_pdf_context(
                        pdf_paths, topic, request.chapter_name
                    )
                source_info["candidate_pdf_paths"] = list(pdf_paths)
                source_info["generation_profile"] = "topic_pdf_only_exact_count"
                if not pdf_context or not pdf_context.get("pages"):
                    raise ValueError("No content-bearing pages could be extracted from the supplied PDF.")

                # Generate a PDF-only candidate surplus up front. Semantic
                # validation may reject close variants, so requesting only the
                # final count is the main reason valid requests previously
                # ended at (for example) 5/7 and stored nothing.
                source_candidate_count = max(
                    requested_count,
                    int((requested_count * QUESTION_BANK_FILL_OVERSAMPLE) + 0.999),
                )
                # Assign each source batch a different page group.
                page_batches = full_pdf_batches(
                    pdf_context["pages"],
                    source_candidate_count,
                    CBSE_PDF_CONTEXT_CHAR_LIMIT,
                    QUESTION_BANK_BATCH_SIZE,
                )
            else:
                raise ValueError("A PDF is required for PDF-only question generation.")
            _write_question_bank_trace(
                "full_pdf_generation_plan",
                topic=topic,
                requested_questions=requested_count,
                effective_difficulty=effective_difficulty,
                batch_count=len(page_batches),
                all_pages=[page for batch in page_batches for page in batch["pages"]],
                concurrency=QUESTION_BANK_FAST_MAX_CONCURRENCY,
            )

            source_tasks = [
                question_bank_generator(
                    request.subject_name,
                    topic,
                    effective_difficulty,
                    batch["count"],
                    batch["context"],
                    model_name,
                    request.chapter_name,
                    generation_mode="full_pdf_hard",
                    coverage_note=(
                        f"Generate {batch['count']} {effective_difficulty} questions from "
                        + ", ".join(batch["pages"])
                    ),
                    generation_origin="pdf",
                )
                for batch in page_batches
            ]
            source_results = await _run_bounded(
                source_tasks, QUESTION_BANK_FAST_MAX_CONCURRENCY
            )
            for index, result in enumerate(source_results, start=1):
                if isinstance(result, Exception) or result is None:
                    _write_question_bank_trace(
                        "full_pdf_generation_batch_error",
                        topic=topic,
                        batch_num=index,
                        error=str(result),
                    )
                    continue
                items, usage, _ = result
                source_items.extend(items or [])
                _add_usage(total_tokens, usage)

            chapter_id = getattr(request, "vr_chapter_id", None) or getattr(request, "c_id", None)
            topic_id = getattr(request, "vr_topic_id", None) or getattr(request, "t_id", None)
            existing_signatures, existing_examples = fetch_existing_mcq_signatures(
                chapter_id, topic_id
            )
            accepted, source_duplicates, seen_stems, seen_keys = _filter_completion_mcqs(
                source_items,
                _existing_exact_question_stems(existing_signatures),
            )
            if source_duplicates:
                _write_question_bank_trace(
                    "full_pdf_exact_duplicates_filtered",
                    topic=topic,
                    source="pdf",
                    duplicate_count=len(source_duplicates),
                    retained_count=len(accepted),
                )

            # Apply semantic validation before deciding whether more PDF-only
            # candidates are needed. Previously it ran after the refill loop,
            # leaving no chance to replace items filtered as semantic repeats.
            accepted, semantic_duplicates = await _audit_full_bank_semantics(
                accepted,
                model_name,
                request.subject_name,
                topic,
                total_tokens,
                prior_items=[{"question": q} for q in existing_examples],
            )
            if semantic_duplicates:
                _write_question_bank_trace(
                    "full_pdf_semantic_duplicates_filtered",
                    topic=topic,
                    duplicate_count=len(semantic_duplicates),
                    retained_count=len(accepted),
                )

            # Refill only from the same topic-relevant PDF pages. Rebalanced
            # passes improve the chance of reaching the requested total without
            # admitting outside knowledge or irrelevant PDF content.
            fill_attempt = 0
            while (
                len(accepted) < requested_count
                and fill_attempt < QUESTION_BANK_FILL_MAX_ATTEMPTS
                and time.monotonic() < deadline - QUESTION_BANK_FINALIZATION_RESERVE_SECONDS
            ):
                fill_attempt += 1
                remaining = requested_count - len(accepted)
                candidate_target = max(
                    remaining,
                    int((remaining * QUESTION_BANK_FILL_OVERSAMPLE) + 0.999),
                )
                candidate_target = min(
                    candidate_target,
                    max(
                        QUESTION_BANK_BATCH_SIZE,
                        int((requested_count * QUESTION_BANK_FILL_OVERSAMPLE) + 0.999),
                    ),
                )
                excluded_stems = (
                    list(existing_examples[:40])
                    + [item.get("question", "") for item in accepted[-80:]]
                )[-120:]
                _write_question_bank_trace(
                    "pdf_refill_attempt_start",
                    topic=topic,
                    requested_questions=requested_count,
                    current_questions=len(accepted),
                    candidate_target=candidate_target,
                    fill_attempt=fill_attempt,
                    max_attempts=QUESTION_BANK_FILL_MAX_ATTEMPTS,
                    parallel_lanes=min(
                        len(_question_counts(candidate_target)), QUESTION_BANK_FAST_MAX_CONCURRENCY
                    ),
                )
                refill_batches = full_pdf_batches(
                    pdf_context["pages"], candidate_target,
                    CBSE_PDF_CONTEXT_CHAR_LIMIT, QUESTION_BANK_BATCH_SIZE,
                )
                fill_tasks = [
                    question_bank_generator(
                        request.subject_name,
                        topic,
                        effective_difficulty,
                        batch["count"],
                        batch["context"],
                        model_name,
                        request.chapter_name,
                        excluded_stems,
                        generation_mode="full_pdf_hard",
                        coverage_note=(
                            f"PDF-only completion pass {fill_attempt}; generate new supported "
                            "questions not semantically duplicated by excluded stems."
                        ),
                        generation_origin="pdf",
                    )
                    for batch in refill_batches
                ]
                fill_results = await _run_bounded(
                    fill_tasks, QUESTION_BANK_FAST_MAX_CONCURRENCY
                )
                candidates = []
                for result in fill_results:
                    if isinstance(result, Exception) or result is None:
                        _write_question_bank_trace(
                            "pdf_refill_batch_error",
                            topic=topic,
                            fill_attempt=fill_attempt,
                            error=str(result),
                        )
                        continue
                    items, usage, _ = result
                    candidates.extend(items or [])
                    refill_items.extend(items or [])
                    _add_usage(total_tokens, usage)

                newly_accepted, fill_duplicates, seen_stems, seen_keys = _filter_completion_mcqs(
                    candidates, seen_stems, seen_keys
                )
                newly_accepted, semantic_duplicates = await _audit_full_bank_semantics(
                    newly_accepted,
                    model_name,
                    request.subject_name,
                    topic,
                    total_tokens,
                    prior_items=[{"question": q} for q in existing_examples] + accepted,
                )
                accepted.extend(newly_accepted)
                _write_question_bank_trace(
                    "pdf_refill_attempt_end",
                    topic=topic,
                    requested_questions=requested_count,
                    fill_attempt=fill_attempt,
                    candidate_count=len(candidates),
                    duplicate_count=len(fill_duplicates),
                    added_questions=len(newly_accepted),
                    current_questions=len(accepted),
                )

            accepted = accepted[:requested_count]
            if len(accepted) != requested_count:
                _write_question_bank_trace(
                    "exact_count_generation_failed",
                    topic=topic,
                    requested_questions=requested_count,
                    generated_questions=len(accepted),
                    source_questions=len(source_items),
                    refill_questions=len(refill_items),
                    fill_attempts=fill_attempt,
                    budget_seconds=QUESTION_BANK_REQUEST_BUDGET_SECONDS,
                )
                # Preserve validated work when the PDF cannot produce the
                # final one or two unique items inside the fast budget. The
                # prior all-or-nothing behavior discarded every valid item.
                partial_items = []
                partial_stored_count = 0
                if accepted:
                    async with QUESTION_BANK_DB_WRITE_LOCK:
                        latest_signatures, _ = fetch_existing_mcq_signatures(chapter_id, topic_id)
                        partial_items, _, _, _ = _filter_completion_mcqs(
                            accepted,
                            _existing_exact_question_stems(latest_signatures),
                        )
                        if partial_items:
                            partial_payload = {
                                "stream": request.stream,
                                "vr_streams": getattr(request, "vr_streams", None),
                                "subject_name": request.subject_name,
                                "vr_subject_id": getattr(request, "vr_subject_id", None),
                                "s_id": request.s_id,
                                "chapter_name": request.chapter_name,
                                "vr_chapter_id": getattr(request, "vr_chapter_id", None),
                                "c_id": request.c_id,
                                "topic_name": request.topic_name,
                                "vr_topic_id": getattr(request, "vr_topic_id", None),
                                "t_id": request.t_id,
                                "difficulty": effective_difficulty,
                                "cognitive_level": request.cognitive_level,
                                "use_item_cognitive_level": True,
                                "number_of_questions": len(partial_items),
                                "year": getattr(request, "year", None),
                                "vr_ques_id_start": getattr(request, "vr_ques_id_start", 513865),
                                "require_exact_count": False,
                                "allow_concept_variants": False,
                            }
                            partial_stored_count = add_mcq_data(partial_items, partial_payload)
                if partial_stored_count:
                    return partial_items, total_tokens, partial_stored_count, [
                        {"status": "pdf_source_info", **source_info},
                        {
                            "status": "partial_batch_stored",
                            "requested_questions": requested_count,
                            "validated_questions": len(partial_items),
                            "stored_questions": partial_stored_count,
                            "missing_questions": max(0, requested_count - partial_stored_count),
                            "difficulty": effective_difficulty,
                            "generation_profile": "topic_pdf_only_fast_partial",
                        },
                    ]
                return [], total_tokens, 0, [
                    {"status": "pdf_source_info", **source_info},
                    {
                        "status": "exact_count_unavailable",
                        "statement": "No partial batch was stored; the exact requested count could not be validated before the retry budget expired.",
                        "requested_questions": requested_count,
                        "validated_questions": len(accepted),
                        "stored_questions": 0,
                    },
                ]

            # Recheck immediately before write.  This protects a concurrent
            # request from inserting an identical stem, but intentionally does
            # not reject a valid hard variant of a broad concept.
            async with QUESTION_BANK_DB_WRITE_LOCK:
                latest_signatures, _ = fetch_existing_mcq_signatures(chapter_id, topic_id)
                final_items, final_duplicates, _, _ = _filter_completion_mcqs(
                    accepted,
                    _existing_exact_question_stems(latest_signatures),
                )
                if len(final_items) != requested_count:
                    _write_question_bank_trace(
                        "exact_count_final_db_duplicate_conflict",
                        topic=topic,
                        requested_questions=requested_count,
                        retained_questions=len(final_items),
                        duplicate_count=len(final_duplicates),
                    )
                    return [], total_tokens, 0, [
                        {"status": "pdf_source_info", **source_info},
                        {
                            "status": "exact_count_unavailable",
                            "statement": "A concurrent write introduced an exact duplicate before storage; no partial batch was stored.",
                            "requested_questions": requested_count,
                            "validated_questions": len(final_items),
                            "stored_questions": 0,
                        },
                    ]

                payload = {
                    "stream": request.stream,
                    "vr_streams": getattr(request, "vr_streams", None),
                    "subject_name": request.subject_name,
                    "vr_subject_id": getattr(request, "vr_subject_id", None),
                    "s_id": request.s_id,
                    "chapter_name": request.chapter_name,
                    "vr_chapter_id": getattr(request, "vr_chapter_id", None),
                    "c_id": request.c_id,
                    "topic_name": request.topic_name,
                    "vr_topic_id": getattr(request, "vr_topic_id", None),
                    "t_id": request.t_id,
                    "difficulty": effective_difficulty,
                    "cognitive_level": request.cognitive_level,
                    "use_item_cognitive_level": True,
                    "number_of_questions": requested_count,
                    "year": getattr(request, "year", None),
                    "vr_ques_id_start": getattr(request, "vr_ques_id_start", 513865),
                    "require_exact_count": True,
                    "allow_concept_variants": False,
                }
                stored_count = add_mcq_data(final_items, payload)
                if stored_count != requested_count:
                    raise ValueError(
                        f"Exact-count insert returned {stored_count}; expected {requested_count}."
                    )

            pdf_question_count = sum(
                1 for item in final_items if item.get("generation_origin") == "pdf"
            )
            refill_question_count = sum(
                1 for item in final_items if item in refill_items
            )
            _write_question_bank_trace(
                "full_pdf_exact_batch_stored",
                topic=topic,
                requested_questions=requested_count,
                stored_questions=stored_count,
                pdf_questions=pdf_question_count,
                pdf_refill_questions=refill_question_count,
                effective_difficulty=effective_difficulty,
                token_totals=total_tokens,
            )
            return final_items, total_tokens, stored_count, [
                {"status": "pdf_source_info", **source_info},
                {
                    "status": "exact_batch_stored",
                    "requested_questions": requested_count,
                    "validated_questions": requested_count,
                    "stored_questions": stored_count,
                    "difficulty": effective_difficulty,
                    "pdf_questions": pdf_question_count,
                    "pdf_refill_questions": refill_question_count,
                    "generation_profile": "topic_pdf_only_exact_count",
                },
            ]
        except Exception as exc:
            _write_question_bank_trace(
                "full_pdf_exact_generation_error",
                topic=topic,
                requested_questions=requested_count,
                error=str(exc),
                token_totals=total_tokens,
            )
            return [], total_tokens, 0, [
                {"status": "pdf_source_info", **source_info},
                {
                    "status": "exact_count_unavailable",
                    "statement": "No partial batch was stored because the exact-count workflow failed.",
                    "requested_questions": requested_count,
                    "validated_questions": 0,
                    "stored_questions": 0,
                    "error": str(exc),
                },
            ]

    async def _legacy_split_and_generate_questions(self, request: bulk_question_bank_request, No: int):
        try:
            print(f"Splitting task: Total {No} questions for topic {request.topic_name[0]}")

            batch_size = self.max_questions_per_call
            total_passed = []

            if total_passed != []:
                if request.already_gen_mcqs is None:
                    questions_only = [item["question"] for item in total_passed]
                else:
                    questions_only = []
                    gen_questions = [item["question"] for item in total_passed]
                    questions_only.extend(request.already_gen_mcqs)
                    questions_only.extend(gen_questions)

                new_request = request.__class__(
                    subject_name=request.subject_name,
                    chapter_name=request.chapter_name,
                    topic_name=request.topic_name,
                    difficulty=request.difficulty,
                    number_of_questions=request.number_of_questions,
                    cognitive_level=request.cognitive_level,
                    already_gen_mcqs=questions_only,
                    stream=request.stream,
                    vr_streams=getattr(request, "vr_streams", None),
                    s_id=request.s_id,
                    vr_subject_id=getattr(request, "vr_subject_id", None),
                    c_id=request.c_id,
                    vr_chapter_id=getattr(request, "vr_chapter_id", None),
                    t_id=request.t_id,
                    vr_topic_id=getattr(request, "vr_topic_id", None),
                    year=getattr(request, "year", None),
                    pdf_name=getattr(request, "pdf_name", None),
                    pdf_paths=getattr(request, "pdf_paths", None),
                    vr_ques_id_start=getattr(request, "vr_ques_id_start", 513865),
                )
            else:
                new_request = request

            total_tokens = {
                "total_input_tokens": 0,
                "total_output_tokens": 0,
                "total_tokens": 0,
            }
            total_required = No
            batch_num = 1
            pdf_source_reports = []
            request_deadline = time.monotonic() + QUESTION_BANK_REQUEST_BUDGET_SECONDS
            generation_deadline = request_deadline - QUESTION_BANK_FINALIZATION_RESERVE_SECONDS
            time_budget_reached = False
            final_audit_failed = False
            chapter_id = getattr(new_request, "vr_chapter_id", None) or getattr(new_request, "c_id", None)
            topic_id = getattr(new_request, "vr_topic_id", None) or getattr(new_request, "t_id", None)
            existing_signatures, existing_question_examples = fetch_existing_mcq_signatures(
                chapter_id, topic_id
            )
            existing_mcq_items = [
                {"question": question} for question in existing_question_examples
            ]

            split_no_progress_retries = 0
            split_wave_count = 0
            pdf_bundle = None
            if CBSE_PDF_SCOPE in {"full_pdf", "topic"}:
                pdf_bundle = await _extract_pdf_context(
                    _safe_pdf_paths(new_request), new_request.topic_name[0], new_request.chapter_name,
                )
            while (
                len(total_passed) < total_required
                and split_no_progress_retries < QUESTION_BANK_MAX_SPLIT_NO_PROGRESS_WAVES
                and split_wave_count < QUESTION_BANK_MAX_SPLIT_WAVES
                and time.monotonic() < generation_deadline
            ):
                split_wave_count += 1
                questions_before_wave = len(total_passed)
                remaining_needed = total_required - len(total_passed)
                wave_counts = []
                remaining_for_wave = remaining_needed
                for _ in range(QUESTION_BANK_PARALLEL_BATCHES):
                    if remaining_for_wave <= 0:
                        break
                    current_batch = min(batch_size, remaining_for_wave)
                    wave_counts.append(current_batch)
                    remaining_for_wave -= current_batch

                print(
                    f"Starting batches {batch_num}-{batch_num + len(wave_counts) - 1}: "
                    f"Need {remaining_needed}, asking for {wave_counts} in parallel"
                )
                for offset, current_batch in enumerate(wave_counts):
                    _write_question_bank_trace(
                        "split_batch_attempt_start",
                        topic=new_request.topic_name[0],
                        difficulty=new_request.difficulty,
                        target_questions=total_required,
                        current_questions=questions_before_wave,
                        requested_batch=current_batch,
                        configured_batch_size=batch_size,
                        parallel_lanes=len(wave_counts),
                        batch_num=batch_num + offset,
                        no_progress_retries=split_no_progress_retries,
                        max_attempts=QUESTION_BANK_MAX_SPLIT_NO_PROGRESS_WAVES,
                    )

                wave_tasks = [
                    asyncio.create_task(
                        bulk_question_bank_generator(
                            new_request,
                            current_batch,
                            new_request.topic_name[0],
                            pdf_bundle=pdf_bundle,
                            store=False,
                            additional_existing_questions=[
                                item.get("question", "") for item in total_passed
                            ],
                            defer_uniqueness_to_split=True,
                        )
                    )
                    for current_batch in wave_counts
                ]
                remaining_seconds = max(0.0, generation_deadline - time.monotonic())
                done_tasks, pending_tasks = await asyncio.wait(
                    wave_tasks,
                    timeout=remaining_seconds,
                )
                if pending_tasks:
                    time_budget_reached = True
                    for task in pending_tasks:
                        task.cancel()
                    await asyncio.gather(*pending_tasks, return_exceptions=True)

                wave_results = []
                for task in wave_tasks:
                    if task.cancelled() or task in pending_tasks:
                        wave_results.append(
                            TimeoutError(
                                f"Question generation exceeded the "
                                f"{QUESTION_BANK_REQUEST_BUDGET_SECONDS}-second request budget."
                            )
                        )
                        continue
                    try:
                        wave_results.append(task.result())
                    except Exception as exc:
                        wave_results.append(exc)

                wave_candidates = []
                for offset, (current_batch, batch_result) in enumerate(zip(wave_counts, wave_results)):
                    if isinstance(batch_result, Exception) or batch_result is None:
                        passed_items, tokens, count, pdf_source_info = [], {}, 0, {}
                        _write_question_bank_trace(
                            "split_parallel_batch_error",
                            topic=new_request.topic_name[0],
                            batch_num=batch_num + offset,
                            error=str(batch_result),
                        )
                    else:
                        passed_items, tokens, count, pdf_source_info = (
                            batch_result if len(batch_result) == 4 else (*batch_result, {})
                        )
                    pdf_source_reports.append(pdf_source_info)
                    wave_candidates.extend(passed_items)

                    if tokens:
                        total_tokens["total_input_tokens"] += tokens.get("total_input_tokens", 0)
                        total_tokens["total_output_tokens"] += tokens.get("total_output_tokens", 0)
                        total_tokens["total_tokens"] += tokens.get("total_tokens", 0)

                    print(
                        f"Batch {batch_num + offset} generated {count} QC-passed questions."
                    )

                latest_signatures, latest_question_examples = fetch_existing_mcq_signatures(
                    chapter_id, topic_id
                )
                existing_signatures = set(existing_signatures) | set(latest_signatures)
                existing_mcq_items = [
                    {"question": question} for question in latest_question_examples
                ]
                accepted_signatures = set(existing_signatures)
                for accepted in total_passed:
                    accepted_signatures.add(mcq_signature_from_entry(accepted))
                    accepted_signatures.add(question_signature_from_entry(accepted))
                wave_candidates, wave_duplicates, _ = _filter_unique_mcqs(
                    wave_candidates,
                    accepted_signatures,
                    prior_items=existing_mcq_items + total_passed,
                )
                try:
                    wave_candidates, cross_batch_duplicates = await asyncio.wait_for(
                        _filter_semantically_unique_mcqs(
                            wave_candidates,
                            pdf_bundle[1] if pdf_bundle else None,
                            new_request.subject_name,
                            new_request.topic_name[0],
                            total_tokens,
                            prior_items=existing_mcq_items + total_passed,
                        ),
                        timeout=max(0.001, generation_deadline - time.monotonic()),
                    )
                except asyncio.TimeoutError:
                    cross_batch_duplicates = wave_candidates
                    wave_candidates = []
                    time_budget_reached = True
                wave_duplicates.extend(cross_batch_duplicates)
                total_passed.extend(wave_candidates[:remaining_needed])
                if len(total_passed) > total_required:
                    total_passed = total_passed[:total_required]
                if len(total_passed) == total_required:
                    try:
                        audited_items, audit_duplicates = await asyncio.wait_for(
                            _audit_full_bank_semantics(
                                total_passed,
                                pdf_bundle[1] if pdf_bundle else None,
                                new_request.subject_name,
                                new_request.topic_name[0],
                                total_tokens,
                                prior_items=existing_mcq_items,
                            ),
                            timeout=max(0.001, generation_deadline - time.monotonic()),
                        )
                        total_passed = audited_items
                        wave_duplicates.extend(audit_duplicates)
                    except asyncio.TimeoutError:
                        time_budget_reached = True
                        final_audit_failed = True
                        _write_question_bank_trace(
                            "final_semantic_audit_timed_out",
                            topic=new_request.topic_name[0],
                            requested_questions=total_required,
                        )
                print(
                    f"Batch {batch_num} accepted {len(wave_candidates)} new unique questions. "
                    f"Total accepted: {len(total_passed)}"
                )
                _write_question_bank_trace(
                    "split_batch_attempt_end",
                    topic=new_request.topic_name[0],
                    difficulty=new_request.difficulty,
                    target_questions=total_required,
                    previous_questions=questions_before_wave,
                    current_questions=len(total_passed),
                    added_questions=len(total_passed) - questions_before_wave,
                    requested_batch=sum(wave_counts),
                    batch_num=batch_num,
                    duplicate_count=len(wave_duplicates),
                    token_totals=total_tokens,
                )
                if wave_duplicates:
                    _write_question_bank_trace(
                        "split_wave_duplicates_filtered",
                        topic=new_request.topic_name[0],
                        duplicate_count=len(wave_duplicates),
                        remaining_questions=len(total_passed),
                    )

                if len(total_passed) <= questions_before_wave:
                    split_no_progress_retries += 1
                    _write_question_bank_trace(
                        "split_parallel_wave_no_progress",
                        topic=new_request.topic_name[0],
                        difficulty=new_request.difficulty,
                        target_questions=total_required,
                        current_questions=len(total_passed),
                        batch_num=batch_num,
                        parallel_lanes=len(wave_counts),
                        no_progress_retries=split_no_progress_retries,
                        max_attempts=QUESTION_BANK_MAX_SPLIT_NO_PROGRESS_WAVES,
                    )
                    batch_num += len(wave_counts)
                    continue

                split_no_progress_retries = 0
                batch_num += len(wave_counts)
                if time_budget_reached:
                    break

            if len(total_passed) < total_required:
                if time_budget_reached or time.monotonic() >= generation_deadline:
                    time_budget_reached = True
                    _write_question_bank_trace(
                        "split_request_time_budget_reached",
                        topic=new_request.topic_name[0],
                        difficulty=new_request.difficulty,
                        target_questions=total_required,
                        current_questions=len(total_passed),
                        budget_seconds=QUESTION_BANK_REQUEST_BUDGET_SECONDS,
                    )
                elif split_wave_count >= QUESTION_BANK_MAX_SPLIT_WAVES:
                    _write_question_bank_trace(
                        "split_wave_limit_reached",
                        topic=new_request.topic_name[0],
                        difficulty=new_request.difficulty,
                        target_questions=total_required,
                        current_questions=len(total_passed),
                        max_waves=QUESTION_BANK_MAX_SPLIT_WAVES,
                        statement="generation stopped after the configured uniqueness refill limit",
                    )
                else:
                    _write_question_bank_trace(
                        "split_batch_retry_cap_reached",
                        topic=new_request.topic_name[0],
                        difficulty=new_request.difficulty,
                        target_questions=total_required,
                        current_questions=len(total_passed),
                        max_attempts=QUESTION_BANK_MAX_SPLIT_NO_PROGRESS_WAVES,
                        statement="generation stopped after consecutive waves without new unique questions",
                    )

            validated_count = len(total_passed)
            exact_insert_succeeded = False
            exact_insert_error = None

            # Persist every validated question gathered before generation stops.
            # The generation budget controls model work; the short DB write must
            # not discard an otherwise valid partial batch.
            if validated_count:
                payload = {
                    "stream": new_request.stream,
                    "vr_streams": getattr(new_request, "vr_streams", None),
                    "subject_name": new_request.subject_name,
                    "vr_subject_id": getattr(new_request, "vr_subject_id", None),
                    "s_id": new_request.s_id,
                    "chapter_name": new_request.chapter_name,
                    "vr_chapter_id": getattr(new_request, "vr_chapter_id", None),
                    "c_id": new_request.c_id,
                    "topic_name": new_request.topic_name,
                    "vr_topic_id": getattr(new_request, "vr_topic_id", None),
                    "t_id": new_request.t_id,
                    "difficulty": new_request.difficulty,
                    "cognitive_level": new_request.cognitive_level,
                    "use_item_cognitive_level": True,
                    "number_of_questions": validated_count,
                    "year": getattr(new_request, "year", None),
                    "vr_ques_id_start": getattr(new_request, "vr_ques_id_start", 513865),
                    "require_exact_count": True,
                }
                try:
                    await asyncio.wait_for(
                        QUESTION_BANK_DB_WRITE_LOCK.acquire(),
                        timeout=max(0.001, request_deadline - time.monotonic()),
                    )
                    try:
                        latest_signatures, _ = fetch_existing_mcq_signatures(chapter_id, topic_id)
                        exact_items, final_duplicates, _ = _filter_unique_mcqs(
                            total_passed,
                            set(existing_signatures) | set(latest_signatures),
                        )
                        exact_items = exact_items[:validated_count]
                        validated_count = len(exact_items)
                        if not validated_count:
                            raise ValueError(
                                "Final duplicate check left no questions to store."
                            )
                        payload["number_of_questions"] = validated_count
                        stored_count = add_mcq_data(exact_items, payload)
                        if stored_count != validated_count:
                            raise ValueError(
                                f"Exact-count insert returned {stored_count}; "
                                f"expected {validated_count}."
                            )
                        total_passed = exact_items
                        exact_insert_succeeded = True
                        _write_question_bank_trace(
                            "question_batch_stored",
                            topic=new_request.topic_name[0],
                            difficulty=new_request.difficulty,
                            requested_questions=total_required,
                            stored_questions=stored_count,
                            elapsed_seconds=round(
                                QUESTION_BANK_REQUEST_BUDGET_SECONDS
                                - max(0.0, request_deadline - time.monotonic()),
                                3,
                            ),
                        )
                    finally:
                        QUESTION_BANK_DB_WRITE_LOCK.release()
                except Exception as exc:
                    exact_insert_error = str(exc)
            elif validated_count:
                exact_insert_error = "Request deadline expired before the database insert."

            if not exact_insert_succeeded:
                total_passed = []
                _write_question_bank_trace(
                    "question_batch_not_stored",
                    topic=new_request.topic_name[0],
                    difficulty=new_request.difficulty,
                    requested_questions=total_required,
                    validated_questions=validated_count,
                    time_budget_reached=time_budget_reached,
                    error=exact_insert_error,
                )

            print(
                f"All batches done. Validated={validated_count}, "
                f"stored={len(total_passed) if exact_insert_succeeded else 0}"
            )

            result_report = []
            result_report.append(
                {
                    "status": "pdf_source_info",
                    "used_pdf": any(report.get("used_pdf") for report in pdf_source_reports),
                    "sources": pdf_source_reports,
                }
            )
            if exact_insert_succeeded and validated_count == total_required:
                result_report.append(
                    {
                        "status": "exact_batch_stored",
                        "requested_questions": total_required,
                        "validated_questions": total_required,
                        "stored_questions": total_required,
                    }
                )
            elif exact_insert_succeeded:
                result_report.append(
                    {
                        "status": "partial_unique_batch_stored",
                        "statement": "Validated unique questions were stored; generation stopped before the requested count.",
                        "requested_questions": total_required,
                        "validated_questions": validated_count,
                        "stored_questions": len(total_passed),
                    }
                )
            if not exact_insert_succeeded and not exact_insert_error:
                if time_budget_reached:
                    stop_reason = "request_time_budget_reached"
                elif split_wave_count >= QUESTION_BANK_MAX_SPLIT_WAVES:
                    stop_reason = "unique_refill_wave_limit_reached"
                elif split_no_progress_retries >= QUESTION_BANK_MAX_SPLIT_NO_PROGRESS_WAVES:
                    stop_reason = "consecutive_waves_without_new_unique_questions"
                else:
                    stop_reason = "insufficient_unique_source_grounded_questions"
                result_report.append(
                    {
                        "status": "partial_unique_batch_unavailable",
                        "statement": "No validated questions were available to store.",
                        "stop_reason": stop_reason,
                        "requested_questions": total_required,
                        "validated_questions": validated_count,
                        "stored_questions": 0,
                    }
                )
            elif exact_insert_error:
                result_report.append(
                    {
                        "status": "question_batch_not_stored",
                        "statement": "Validated questions were not saved because the batch could not be inserted atomically.",
                        "requested_questions": total_required,
                        "validated_questions": validated_count,
                        "stored_questions": 0,
                        "error": exact_insert_error,
                    }
                )
            return total_passed, total_tokens, (len(total_passed) if exact_insert_succeeded else 0), result_report

        except Exception as e:
            print(f"Error in k_split_and_generate_questions: {e}")
            error_text = str(e)
            error_trace = traceback.format_exc()
            _write_question_bank_trace(
                "question_bank_top_level_error",
                error=error_text,
                traceback=error_trace,
            )
            return [], locals().get("total_tokens", {}), 0, [
                {
                    "status": "generation_error",
                    "statement": "Generation stopped because an internal exception occurred.",
                    "error": error_text,
                }
            ]


k_question_banks_cbse = question_bank()
