from io import BytesIO

from openpyxl import load_workbook

from backend.question_banks_cbse.engine import split_by_difficulty
from frontend.excel_export import file_name, plain_text, questions_workbook

MCQ = {
    "question_text": "How many ways can 3 players be chosen from 7?",
    "question_type": "MCQ",
    "difficulty": "EASY",
    "marks": 1,
    "options": ["21", "210", "42", "35"],
    "answer": "35",
    "explanation": "$^7C_3 = \\frac{7 \\times 6 \\times 5}{3 \\times 2 \\times 1} = 35$",
    "cognitive_level": "applying",
}
LONG = {
    "question_text": "Find a point on the x-axis 5 units from A(3, 4).",
    "question_type": "SA_3",
    "difficulty": "HARD",
    "marks": 3,
    "answer": "P = (6, 0) or (0, 0)",
    "marking_scheme": [{"point": "Sets up the distance equation", "marks": 1}],
    "cognitive_level": "analyzing",
    "subject_label": "Class 10 · Maths",
    "chapter_name": "Coordinate Geometry",
    "topic_name": "Distance Formula",
}
CASE = {
    "question_text": "Read the passage.",
    "question_type": "CASE",
    "difficulty": "MEDIUM",
    "marks": 4,
    "answer": "See parts",
    "sub_parts": [
        {"label": "(i)", "text": "Pick one", "marks": 1, "options": ["x", "y"], "answer": "y"},
        {"label": "(ii)", "text": "Explain", "marks": 3, "answer": "Because"},
    ],
}


def _open(data: bytes):
    return load_workbook(BytesIO(data))


def test_every_question_is_one_row_with_its_answer_and_scheme() -> None:
    book = _open(
        questions_workbook(
            [MCQ, LONG, CASE],
            title="Coordinate Geometry",
            defaults={"subject_label": "Class 10 · Maths", "chapter_name": "Default chapter"},
        )
    )
    sheet = book["Questions"]
    headers = [cell.value for cell in sheet[1]]
    rows = [dict(zip(headers, (cell.value for cell in row), strict=True)) for row in sheet[2:4]]

    assert rows[0]["Answer"] == "D. 35"
    assert rows[0]["Options"].splitlines() == ["A. 21", "B. 210", "C. 42", "D. 35"]
    assert rows[0]["Chapter"] == "Default chapter", "generated questions take the defaults"
    assert rows[0]["Bloom level"] == "Applying"
    assert rows[1]["Chapter"] == "Coordinate Geometry", "bank questions keep their own"
    assert rows[1]["Marking scheme"] == "[1] Sets up the distance equation"
    assert rows[1]["Bloom level"] == "Analysing"
    assert rows[1]["Difficulty"] == "Hard"
    assert "(i) Pick one [1 mark]" in rows[2]["Question"]
    assert rows[2]["Answer"].splitlines() == ["(i) B. y", "(ii) Because"]


def test_the_summary_splits_the_questions_by_difficulty_and_type() -> None:
    sheet = _open(questions_workbook([MCQ, MCQ, LONG, CASE], title="Set"))["Summary"]
    values = [[cell.value for cell in row] for row in sheet.iter_rows()]
    by_label = {row[0]: row[1:] for row in values if row[0]}

    assert by_label["Questions"][0] == 4
    assert by_label["Total marks"][0] == 9
    assert by_label["MCQ"][:5] == (2, 0, 0, 2, 2) or list(by_label["MCQ"][:5]) == [2, 0, 0, 2, 2]
    assert list(by_label["Total"][:4]) == [2, 1, 1, 4]
    assert list(by_label["Share"][:3]) == ["50%", "25%", "25%"]


def test_latex_is_turned_into_readable_text() -> None:
    assert plain_text(MCQ["explanation"]) == "^7C_3 = (7 × 6 × 5)/(3 × 2 × 1) = 35"
    assert plain_text("$\\sqrt{x^{2} + 16} = 5$") == "√(x^2 + 16) = 5"
    assert plain_text("**Bold** text\x0b") == "Bold text"


def test_an_empty_export_still_opens() -> None:
    book = _open(questions_workbook([], title="Nothing"))
    assert book["Questions"].max_row == 1


def test_file_names_are_safe() -> None:
    assert file_name("Coordinate Geometry › Basics", "questions") == (
        "coordinate-geometry-basics-questions.xlsx"
    )
    assert file_name("", None) == "questions.xlsx"


def test_a_mix_follows_the_percentages_and_spreads_each_type() -> None:
    plan = split_by_difficulty(
        {"MCQ": 4, "SA_3": 3, "LA_5": 3}, {"easy": 30, "medium": 20, "hard": 50}
    )

    assert {level: sum(counts.values()) for level, counts in plan.items()} == {
        "easy": 3,
        "medium": 2,
        "hard": 5,
    }
    for code, count in {"MCQ": 4, "SA_3": 3, "LA_5": 3}.items():
        assert sum(counts.get(code, 0) for counts in plan.values()) == count
    assert plan["hard"]["MCQ"] >= 1 and plan["easy"]["MCQ"] >= 1, "MCQs are spread out"


def test_a_mix_leans_short_questions_easy_and_long_ones_hard() -> None:
    plan = split_by_difficulty(
        {"MCQ": 1, "SA_2": 1, "SA_3": 1, "LA_5": 2}, {"easy": 30, "medium": 20, "hard": 50}
    )

    assert plan["easy"] == {"MCQ": 1}
    assert "LA_5" in plan["hard"]


def test_a_full_level_mix_is_one_level() -> None:
    assert split_by_difficulty({"MCQ": 7, "LA_5": 1}, {"hard": 100}) == {
        "hard": {"MCQ": 7, "LA_5": 1}
    }
    assert split_by_difficulty({"MCQ": 33}, {"easy": 30, "medium": 20, "hard": 50}) == {
        "easy": {"MCQ": 10},
        "medium": {"MCQ": 7},
        "hard": {"MCQ": 16},
    }
