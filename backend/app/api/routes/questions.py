from enum import StrEnum
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import ValidationError
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from backend.app.api.routes.curriculum import subject_label
from backend.app.db.models import Chapter, Question, Source, Topic
from backend.app.db.session import get_db
from backend.app.schemas.question import (
    Difficulty,
    QuestionCreate,
    QuestionImageRef,
    QuestionPage,
    QuestionRead,
    QuestionType,
    QuestionUpdate,
)
from backend.question_banks_cbse.formats import valid_marks

router = APIRouter()
DbSession = Annotated[Session, Depends(get_db)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]
Search = Annotated[str | None, Query(min_length=1, max_length=200)]


class QuestionSort(StrEnum):
    """Orders a search can be listed in. Ties fall back to the newest first."""

    NEWEST = "newest"
    OLDEST = "oldest"
    EASY_FIRST = "easy_first"
    HARD_FIRST = "hard_first"
    MARKS_LOW = "marks_low"
    MARKS_HIGH = "marks_high"
    TYPE = "type"
    CHAPTER = "chapter"


_DIFFICULTY_RANK = case(
    {"EASY": 1, "MEDIUM": 2, "HARD": 3}, value=Question.difficulty, else_=4
)
_NEWEST = (Question.updated_at.desc(), Question.question_id.desc())
SORT_ORDER = {
    QuestionSort.NEWEST: _NEWEST,
    QuestionSort.OLDEST: (Question.created_at.asc(), Question.question_id.asc()),
    QuestionSort.EASY_FIRST: (_DIFFICULTY_RANK.asc(), *_NEWEST),
    QuestionSort.HARD_FIRST: (_DIFFICULTY_RANK.desc(), *_NEWEST),
    QuestionSort.MARKS_LOW: (Question.marks.asc(), *_NEWEST),
    QuestionSort.MARKS_HIGH: (Question.marks.desc(), *_NEWEST),
    QuestionSort.TYPE: (Question.question_type.asc(), *_NEWEST),
    QuestionSort.CHAPTER: (
        Chapter.subject_id.asc(),
        Chapter.order_no.is_(None).asc(),  # chapters without a number go last
        Chapter.order_no.asc(),
        Chapter.chapter_name.asc(),
        *_NEWEST,
    ),
}


def question_read(question: Question) -> QuestionRead:
    chapter = question.chapter
    return QuestionRead(
        question_id=question.question_id,
        question_text=question.question_text,
        question_type=question.question_type,
        difficulty=question.difficulty,
        marks=question.marks,
        answer=question.answer,
        explanation=question.explanation,
        options=question.options,
        marking_scheme=question.marking_scheme,
        word_limit=question.word_limit,
        sub_parts=question.sub_parts,
        cognitive_level=question.cognitive_level,
        chapter_id=question.chapter_id,
        chapter_name=chapter.chapter_name,
        subject_id=chapter.subject_id,
        subject_label=subject_label(chapter.subject),
        topic_id=question.topic_id,
        topic_name=question.topic.topic_name if question.topic else None,
        source_id=question.source_id,
        images=[QuestionImageRef.model_validate(image) for image in question.images],
        created_at=question.created_at,
        updated_at=question.updated_at,
    )


def get_question_or_404(question_id: int, db: Session) -> Question:
    question = db.get(Question, question_id)
    if question is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found.")
    return question


def validate_curriculum_references(
    chapter_id: int,
    topic_id: int | None,
    source_id: int | None,
    db: Session,
) -> None:
    if db.get(Chapter, chapter_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    if source_id is not None and db.get(Source, source_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")
    if topic_id is None:
        return
    topic = db.get(Topic, topic_id)
    if topic is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found.")
    if topic.chapter_id != chapter_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The selected topic does not belong to the selected chapter.",
        )


@router.post("", response_model=QuestionRead, status_code=status.HTTP_201_CREATED)
def create_question(payload: QuestionCreate, db: DbSession) -> QuestionRead:
    validate_curriculum_references(payload.chapter_id, payload.topic_id, payload.source_id, db)
    question = Question(**payload.model_dump(mode="json"))
    db.add(question)
    db.commit()
    db.refresh(question)
    return question_read(question)


@router.get("", response_model=QuestionPage)
def list_questions(
    db: DbSession,
    search: Search = None,
    question_type: QuestionType | None = None,
    difficulty: Difficulty | None = None,
    subject_id: int | None = None,
    chapter_id: int | None = None,
    topic_id: int | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
    sort: QuestionSort = QuestionSort.NEWEST,
) -> QuestionPage:
    filters = []
    if search:
        filters.append(
            func.lower(Question.question_text).contains(search.casefold(), autoescape=True)
        )
    if question_type:
        filters.append(Question.question_type == question_type.value)
    if difficulty:
        filters.append(Question.difficulty == difficulty.value)
    if subject_id is not None:
        filters.append(Chapter.subject_id == subject_id)
    if chapter_id is not None:
        filters.append(Question.chapter_id == chapter_id)
    if topic_id is not None:
        filters.append(Question.topic_id == topic_id)

    item_statement = (
        select(Question)
        .join(Chapter, Question.chapter_id == Chapter.chapter_id)
        .options(
            selectinload(Question.chapter).selectinload(Chapter.subject),
            selectinload(Question.topic),
            selectinload(Question.images),
        )
        .where(*filters)
        .order_by(*SORT_ORDER[sort])
        .offset(offset)
        .limit(limit)
    )
    count_statement = (
        select(func.count())
        .select_from(Question)
        .join(Chapter, Question.chapter_id == Chapter.chapter_id)
        .where(*filters)
    )
    items = [question_read(question) for question in db.scalars(item_statement)]
    total = db.scalar(count_statement) or 0
    return QuestionPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/{question_id}", response_model=QuestionRead)
def get_question(question_id: int, db: DbSession) -> QuestionRead:
    return question_read(get_question_or_404(question_id, db))


@router.put("/{question_id}", response_model=QuestionRead)
def update_question(question_id: int, payload: QuestionUpdate, db: DbSession) -> QuestionRead:
    question = get_question_or_404(question_id, db)
    merged = {
        "question_text": question.question_text,
        "question_type": question.question_type,
        "difficulty": question.difficulty,
        "marks": question.marks,
        "answer": question.answer,
        "explanation": question.explanation,
        "options": question.options,
        "marking_scheme": question.marking_scheme,
        "word_limit": question.word_limit,
        "sub_parts": question.sub_parts,
        "cognitive_level": question.cognitive_level,
        "chapter_id": question.chapter_id,
        "topic_id": question.topic_id,
        "source_id": question.source_id,
    } | payload.model_dump(exclude_unset=True)
    # Unless marks were set explicitly, they follow the format. That also repairs older rows.
    if "marks" not in payload.model_fields_set and not valid_marks(
        str(merged["question_type"]), int(merged["marks"])
    ):
        merged["marks"] = None

    try:
        validated = QuestionCreate.model_validate(merged)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="; ".join(error["msg"].removeprefix("Value error, ") for error in exc.errors()),
        ) from exc
    validate_curriculum_references(
        validated.chapter_id, validated.topic_id, validated.source_id, db
    )

    for field, value in validated.model_dump(mode="json").items():
        setattr(question, field, value)
    db.commit()
    db.refresh(question)
    return question_read(question)


@router.delete("/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_question(question_id: int, db: DbSession) -> Response:
    question = get_question_or_404(question_id, db)
    db.delete(question)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
