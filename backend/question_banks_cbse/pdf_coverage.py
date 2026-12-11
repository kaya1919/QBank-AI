"""Plan generation batches across the complete PDF without truncating pages."""

import math


def full_pdf_batches(pages, question_count, char_target=30000, batch_size=25):
    if question_count <= 0 or not pages:
        return []
    total_chars = sum(len(page["text"]) for page in pages)
    group_count = min(len(pages), question_count, max(
        math.ceil(len(pages) / 5),
        math.ceil(question_count / max(1, batch_size)),
        math.ceil(total_chars / max(1, char_target)),
    ))
    groups = [pages[i * len(pages) // group_count:(i + 1) * len(pages) // group_count]
              for i in range(group_count)]
    counts = [question_count // group_count + (i < question_count % group_count)
              for i in range(group_count)]
    batches = []
    for group, count in zip(groups, counts):
        labels = [f"{page['file']} page {page['page']}" for page in group]
        context = "\n\n".join(
            f"[PDF source: {page['file']}; PDF page {page['page']}]\n{page['text']}"
            for page in group
        )
        # A single heading section can be only one PDF page.  Split its
        # question count as well; otherwise a 25-question request still
        # produces one overlong model response and can be output-truncated.
        for offset in range(0, count, max(1, batch_size)):
            chunk_count = min(max(1, batch_size), count - offset)
            chunk_context = context + (
                f"\n\nCoverage requirement: Generate exactly {chunk_count} questions from this page group. "
                "Spread them across the beginning, middle and end of the supplied material. "
                "Use every content-bearing page when the question count permits; otherwise choose "
                "distinct ideas distributed across the whole group. Do not concentrate on its first page."
            )
            batches.append({"context": chunk_context, "count": chunk_count, "pages": labels})
    return batches
