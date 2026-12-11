"""Locate topic sections using PDF typography, retaining their page boundaries."""

import re
from collections import Counter

import pymupdf as fitz


def _normalize_title(text):
    text = re.sub(r"^\s*(?:\d+(?:\.\d+)*[.)]?|[IVXLCDM]+[.)])\s+", "", text)
    words = re.findall(r"\w+", text.casefold())
    # Accept common UI/entry misspellings so a valid PDF section is not
    # incorrectly treated as missing content.
    corrections = {
        "dobernier": "dobereiner",
        "traids": "triads",
    }
    normalized = [corrections.get(word, word) for word in words]
    if normalized[:2] == ["introduction", "of"]:
        normalized = normalized[2:]
    return " ".join(normalized)


_INTRODUCTION_WORDS = {"basics", "basic", "introduction", "fundamentals", "overview"}


def extract_topic_sections(pdf_path, selected_input):
    topics = selected_input if isinstance(selected_input, list) else [selected_input]
    topics = [_normalize_title(str(topic or "")) for topic in topics]
    topics = [topic for topic in topics if topic]
    if not topics:
        return {}, []

    lines = []
    font_weights = Counter()
    with fitz.open(pdf_path) as document:
        for page_index, page in enumerate(document):
            for block in page.get_text("dict", sort=True)["blocks"]:
                for line in block.get("lines", []):
                    spans = [span for span in line["spans"] if span["text"].strip()]
                    text = " ".join(span["text"].strip() for span in spans)
                    if not text:
                        continue
                    x0, y0, x1, y1 = line["bbox"]
                    margin = (
                        y1 < page.rect.height * 0.08
                        or y0 > page.rect.height * 0.85
                        or x0 > page.rect.width * 0.85
                        or x1 < page.rect.width * 0.12
                    )
                    for span in spans:
                        if not margin:
                            font_weights[(round(span["size"], 1), span["font"])] += len(
                                span["text"]
                            )
                    lines.append(
                        {
                            "page": page_index,
                            "text": text,
                            "title": _normalize_title(text),
                            "size": max(span["size"] for span in spans),
                            "font": max(spans, key=lambda span: len(span["text"]))["font"],
                            "bold": all(span["flags"] & 16 for span in spans),
                            "margin": margin,
                        }
                    )

    if not font_weights:
        return {}, []
    body_size, body_font = font_weights.most_common(1)[0][0]
    repeats = {}
    for line in lines:
        if line["margin"]:
            repeats.setdefault(line["title"], set()).add(line["page"])

    def is_running_text(line):
        return line["margin"] and len(repeats.get(line["title"], ())) > 1

    headings = []
    for index, line in enumerate(lines):
        text = line["text"]
        if is_running_text(line) or not re.search(r"[a-zA-Z]", text):
            continue
        if len(text) > 120 or len(text.split()) > 14 or text.rstrip().endswith((".", "!", ";")):
            continue
        if line["size"] >= body_size * 1.2 or (
            line["bold"] and line["font"] != body_font and line["size"] >= body_size
        ):
            headings.append(index)

    matches = set()
    for topic in topics:
        exact = [index for index in headings if lines[index]["title"] == topic]
        # A title named "Words" wins over broader titles such as "Carrier of Words".
        contained = [index for index in headings if f" {topic} " in f" {lines[index]['title']} "]
        # A topic named after a heading plus more words, such as "Distance Formula and Its
        # Applications" for the printed "7.2 Distance Formula", is that heading's section.
        # Only a leading match counts, so "Basics of Coordinate Geometry" does not take the
        # chapter title and with it the whole chapter.
        leading = [
            index
            for index in headings
            if len(lines[index]["title"].split()) >= 2
            and f"{topic} ".startswith(f"{lines[index]['title']} ")
        ]
        # "Basics", "Fundamentals" and "Overview" topics are the book's Introduction.
        introduction = [
            index
            for index in headings
            if lines[index]["title"] == "introduction" and set(topic.split()) & _INTRODUCTION_WORDS
        ]
        matches.update(exact or contained or leading or introduction)

    selected_lines = set()
    sections = []
    for start in sorted(matches):
        heading = lines[start]
        end = next(
            (
                index
                for index in headings
                if index > start and lines[index]["size"] >= heading["size"] - 0.5
            ),
            len(lines),
        )
        indexes = [index for index in range(start, end) if not is_running_text(lines[index])]
        selected_lines.update(indexes)
        sections.append(
            {
                "heading": heading["text"],
                "start_page": heading["page"] + 1,
                "end_page": lines[indexes[-1]]["page"] + 1,
            }
        )

    page_parts = {}
    for index in sorted(selected_lines):
        line = lines[index]
        page_parts.setdefault(line["page"], []).append(line["text"])
    return {page: "\n".join(parts) for page, parts in page_parts.items()}, sections
