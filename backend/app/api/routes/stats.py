"""Whole-bank numbers for the dashboard, computed in SQL rather than from a capped list."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.api.routes.curriculum import subject_label
from backend.app.db.models import Chapter, GenerationRun, Question, Source, Subject, Topic
from backend.app.db.session import get_db

router = APIRouter()
DbSession = Annotated[Session, Depends(get_db)]


@router.get("/stats")
def bank_stats(db: DbSession) -> dict[str, Any]:
    def count(model: Any) -> int:
        return db.scalar(select(func.count()).select_from(model)) or 0

    by_subject = db.execute(
        select(Subject.class_name, Subject.subject_name, func.count(Question.question_id))
        .join(Chapter, Chapter.subject_id == Subject.subject_id)
        .join(Question, Question.chapter_id == Chapter.chapter_id)
        .group_by(Subject.subject_id, Subject.class_name, Subject.subject_name)
        .order_by(func.count(Question.question_id).desc())
    ).all()
    generation = db.execute(
        select(
            func.count(GenerationRun.generation_run_id),
            func.coalesce(func.sum(GenerationRun.input_tokens), 0),
            func.coalesce(func.sum(GenerationRun.output_tokens), 0),
            func.coalesce(func.sum(GenerationRun.cost_usd), 0.0),
            func.coalesce(func.sum(GenerationRun.generated_count), 0),
        )
    ).one()
    return {
        "subjects": count(Subject),
        "chapters": count(Chapter),
        "topics": count(Topic),
        "sources": count(Source),
        "questions": count(Question),
        "by_type": dict(
            db.execute(
                select(Question.question_type, func.count()).group_by(Question.question_type)
            ).all()
        ),
        "by_difficulty": dict(
            db.execute(
                select(Question.difficulty, func.count()).group_by(Question.difficulty)
            ).all()
        ),
        "by_subject": {f"Class {row[0]} · {row[1]}": row[2] for row in by_subject},
        "topics_covered": db.scalar(select(func.count(func.distinct(Question.topic_id)))) or 0,
        # MySQL returns SUM() as a decimal, which would reach the client as text.
        "generation": {
            "runs": int(generation[0]),
            "input_tokens": int(generation[1]),
            "output_tokens": int(generation[2]),
            "cost_usd": float(generation[3]),
            "questions_generated": int(generation[4]),
        },
    }


OVERALL_TOPIC_CODE = "__OVERALL__"
DIFFICULTY_LEVELS = ("EASY", "MEDIUM", "HARD")


def _empty_counts() -> dict[str, Any]:
    return {"total": 0, "by_difficulty": dict.fromkeys(DIFFICULTY_LEVELS, 0), "by_type": {}}


def _add(counts: dict[str, Any], difficulty: str, question_type: str, number: int) -> None:
    counts["total"] += number
    counts["by_difficulty"][difficulty] = counts["by_difficulty"].get(difficulty, 0) + number
    counts["by_type"][question_type] = counts["by_type"].get(question_type, 0) + number


@router.get("/coverage")
def coverage(db: DbSession, subject_id: int | None = None) -> dict[str, Any]:
    """How many questions each chapter and topic has, by difficulty and type, so gaps show.

    Every chapter and topic is listed, including those with no questions yet."""
    chapter_query = select(Chapter, Subject).join(Subject, Subject.subject_id == Chapter.subject_id)
    if subject_id is not None:
        chapter_query = chapter_query.where(Chapter.subject_id == subject_id)
    chapter_rows = db.execute(
        chapter_query.order_by(
            Subject.class_name,
            Subject.subject_name,
            Chapter.order_no.is_(None).asc(),
            Chapter.order_no.asc(),
            Chapter.chapter_name.asc(),
        )
    ).all()
    chapter_ids = [chapter.chapter_id for chapter, _ in chapter_rows]
    if not chapter_ids:
        return {"chapters": []}

    topics_by_chapter: dict[int, list[Topic]] = {}
    for topic in db.scalars(
        select(Topic)
        .where(Topic.chapter_id.in_(chapter_ids))
        .order_by(Topic.order_no.is_(None).asc(), Topic.order_no.asc(), Topic.topic_name.asc())
    ):
        topics_by_chapter.setdefault(topic.chapter_id, []).append(topic)
    sources = dict(
        db.execute(
            select(Source.chapter_id, func.count())
            .where(Source.chapter_id.in_(chapter_ids))
            .group_by(Source.chapter_id)
        ).all()
    )
    counts = db.execute(
        select(
            Question.chapter_id,
            Question.topic_id,
            Question.difficulty,
            Question.question_type,
            func.count(),
        )
        .where(Question.chapter_id.in_(chapter_ids))
        .group_by(
            Question.chapter_id, Question.topic_id, Question.difficulty, Question.question_type
        )
    ).all()

    chapter_counts = {chapter_id: _empty_counts() for chapter_id in chapter_ids}
    topic_counts: dict[int, dict[str, Any]] = {}
    for chapter_id, topic_id, difficulty, question_type, number in counts:
        _add(chapter_counts[chapter_id], difficulty, question_type, number)
        if topic_id is not None:
            topic_total = topic_counts.setdefault(topic_id, _empty_counts())
            _add(topic_total, difficulty, question_type, number)

    chapters = []
    for chapter, subject in chapter_rows:
        topics = [
            {
                "topic_id": topic.topic_id,
                "topic_name": topic.topic_name,
                "overall": topic.code == OVERALL_TOPIC_CODE,
                "status": topic.status,
                **topic_counts.get(topic.topic_id, _empty_counts()),
            }
            for topic in topics_by_chapter.get(chapter.chapter_id, [])
        ]
        in_topics = sum(topic["total"] for topic in topics)
        chapters.append(
            {
                "chapter_id": chapter.chapter_id,
                "chapter_name": chapter.chapter_name,
                "subject_id": subject.subject_id,
                "subject_label": subject_label(subject),
                "status": chapter.status,
                "sources": int(sources.get(chapter.chapter_id, 0)),
                **chapter_counts[chapter.chapter_id],
                # Questions whose topic was removed or never set still count for the chapter.
                "without_topic": chapter_counts[chapter.chapter_id]["total"] - in_topics,
                "topics": topics,
            }
        )
    return {"chapters": chapters}
