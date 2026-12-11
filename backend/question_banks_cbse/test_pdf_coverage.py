import unittest

from backend.question_banks_cbse.pdf_coverage import full_pdf_batches
from backend.question_banks_cbse.pdf_sections import extract_topic_sections
from pathlib import Path


class FullPdfCoverageTests(unittest.TestCase):
    def pages(self, count, chars=100):
        return [{"file": "chapter.pdf", "page": index + 1,
                 "text": f"PAGE_START_{index + 1} " + "x" * chars + f" PAGE_END_{index + 1}"}
                for index in range(count)]

    def assert_coverage(self, pages, question_count):
        batches = full_pdf_batches(pages, question_count)
        self.assertEqual(sum(batch["count"] for batch in batches), question_count)
        self.assertTrue(all(batch["count"] > 0 for batch in batches))
        labels = [label for batch in batches for label in batch["pages"]]
        expected_labels = [f"{page['file']} page {page['page']}" for page in pages]
        self.assertEqual(list(dict.fromkeys(labels)), expected_labels)
        combined = "\n".join(batch["context"] for batch in batches)
        for page in pages:
            self.assertIn(page["text"], combined)
        return batches

    def test_hundred_questions_cover_entire_document(self):
        self.assertGreater(len(self.assert_coverage(self.pages(28), 100)), 1)

    def test_split_calls_each_cover_entire_document(self):
        self.assert_coverage(self.pages(28), 25)

    def test_long_pdf_has_no_character_cutoff(self):
        self.assert_coverage(self.pages(60, chars=4000), 100)

    def test_more_pages_than_questions_preserves_all_content(self):
        self.assert_coverage(self.pages(120), 5)

    def test_oversized_page_is_not_truncated(self):
        self.assert_coverage(self.pages(1, chars=60000), 10)

    def test_single_page_question_count_is_chunked(self):
        batches = full_pdf_batches(self.pages(1), 25, batch_size=10)
        self.assertEqual([batch["count"] for batch in batches], [10, 10, 5])

    def test_multiple_pdfs_are_covered(self):
        pages = self.pages(3)
        pages.append({"file": "second.pdf", "page": 1, "text": "Last file content"})
        self.assert_coverage(pages, 20)

    def test_no_questions_or_content(self):
        self.assertEqual(full_pdf_batches(self.pages(2), 0), [])
        self.assertEqual(full_pdf_batches([], 10), [])

    def test_common_dobereiner_topic_misspellings_match_pdf_heading(self):
        pdf_path = Path(__file__).parent / "pdfs" / "27_dobereiner_triads.pdf"
        page_texts, sections = extract_topic_sections(
            str(pdf_path), "INTRODUCTION OF DOBERNIER TRAIDS"
        )
        self.assertTrue(page_texts)
        self.assertTrue(sections)


if __name__ == "__main__":
    unittest.main()
