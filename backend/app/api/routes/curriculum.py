"""Academic hierarchy: subjects, chapters and topics."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from backend.app.db.models import Chapter, GenerationRun, Question, Source, Subject, Topic
from backend.app.db.session import get_db
from backend.app.schemas.curriculum import (
    ChapterCreate,
    ChapterRead,
    ChapterUpdate,
    SubjectCreate,
    SubjectRead,
    SubjectUpdate,
    TopicCreate,
    TopicRead,
    TopicUpdate,
)
from backend.question_banks_cbse.scope import (
    OVERALL_TOPIC_CODE,
    OVERALL_TOPIC_NAME,
    is_overall_topic,
)

router = APIRouter()
DbSession = Annotated[Session, Depends(get_db)]
# Curriculum lists feed dropdowns, so a low cap would silently hide entries from them.
Limit = Annotated[int, Query(ge=1, le=2000)]
Offset = Annotated[int, Query(ge=0)]


def subject_label(subject: Subject) -> str:
    return f"Class {subject.class_name} · {subject.subject_name}"


def _class_sort_key(subject: Subject) -> tuple[int, str]:
    digits = "".join(character for character in subject.class_name if character.isdigit())
    return (int(digits) if digits else 99, subject.class_name)


def _name_in_use(
    db: Session, name_column: Any, key_column: Any, name: str, *scope: Any, exclude_id: int | None
) -> bool:
    statement = select(key_column).where(func.lower(name_column) == name.casefold(), *scope)
    if exclude_id is not None:
        statement = statement.where(key_column != exclude_id)
    return db.scalar(statement) is not None


def _commit_or_conflict(db: Session, detail: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail) from exc


def _counts_by(db: Session, column: Any) -> dict[int, int]:
    return dict(db.execute(select(column, func.count()).group_by(column)).all())


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _blocked_by(what: str, dependents: list[tuple[int, str]]) -> None:
    """Refuse a delete that would orphan content, and say exactly what is in the way."""
    in_use = [_plural(count, noun) for count, noun in dependents if count]
    if in_use:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This {what} still has {', '.join(in_use)}. "
                "Remove those first, or mark it Inactive to hide it from new work."
            ),
        )


# --- Subjects -------------------------------------------------------------------------


def _subject_read(
    subject: Subject,
    chapters: dict[int, int],
    sources: dict[int, int],
    questions: dict[int, int],
) -> SubjectRead:
    return SubjectRead(
        subject_id=subject.subject_id,
        subject_name=subject.subject_name,
        class_name=subject.class_name,
        subject_label=subject_label(subject),
        code=subject.code,
        order_no=subject.order_no,
        status=subject.status,
        chapter_count=chapters.get(subject.subject_id, 0),
        source_count=sources.get(subject.subject_id, 0),
        question_count=questions.get(subject.subject_id, 0),
        created_at=subject.created_at,
        updated_at=subject.updated_at,
    )


def _subject_counts(db: Session) -> tuple[dict[int, int], dict[int, int], dict[int, int]]:
    questions = dict(
        db.execute(
            select(Chapter.subject_id, func.count())
            .select_from(Question)
            .join(Chapter, Question.chapter_id == Chapter.chapter_id)
            .group_by(Chapter.subject_id)
        ).all()
    )
    return _counts_by(db, Chapter.subject_id), _counts_by(db, Source.subject_id), questions


def _get_subject(db: Session, subject_id: int) -> Subject:
    subject = db.get(Subject, subject_id)
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found.")
    return subject


@router.post("/subjects", response_model=SubjectRead, status_code=status.HTTP_201_CREATED)
def create_subject(payload: SubjectCreate, db: DbSession) -> SubjectRead:
    if _name_in_use(
        db,
        Subject.subject_name,
        Subject.subject_id,
        payload.subject_name,
        Subject.class_name == payload.class_name,
        exclude_id=None,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{payload.subject_name} already exists for Class {payload.class_name}.",
        )
    subject = Subject(**payload.model_dump())
    db.add(subject)
    _commit_or_conflict(db, "This subject already exists for the selected class.")
    db.refresh(subject)
    return _subject_read(subject, {}, {}, {})


@router.get("/subjects", response_model=list[SubjectRead])
def list_subjects(
    db: DbSession,
    active_only: bool = False,
    limit: Limit = 1000,
    offset: Offset = 0,
) -> list[SubjectRead]:
    statement = select(Subject)
    if active_only:
        statement = statement.where(Subject.status == "ACTIVE")
    subjects = sorted(
        db.scalars(statement),
        key=lambda item: (
            _class_sort_key(item),
            item.order_no is None,
            item.order_no or 0,
            item.subject_name.casefold(),
        ),
    )
    chapters, sources, questions = _subject_counts(db)
    return [
        _subject_read(subject, chapters, sources, questions)
        for subject in subjects[offset : offset + limit]
    ]


@router.put("/subjects/{subject_id}", response_model=SubjectRead)
def update_subject(subject_id: int, payload: SubjectUpdate, db: DbSession) -> SubjectRead:
    subject = _get_subject(db, subject_id)
    updates = payload.model_dump(exclude_unset=True)
    subject_name = updates.get("subject_name") or subject.subject_name
    class_name = updates.get("class_name") or subject.class_name
    if _name_in_use(
        db,
        Subject.subject_name,
        Subject.subject_id,
        subject_name,
        Subject.class_name == class_name,
        exclude_id=subject.subject_id,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{subject_name} already exists for Class {class_name}.",
        )
    for field, value in updates.items():
        setattr(subject, field, value)
    _commit_or_conflict(db, "This subject already exists for the selected class.")
    db.refresh(subject)
    return _subject_read(subject, *_subject_counts(db))


@router.delete("/subjects/{subject_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_subject(subject_id: int, db: DbSession) -> Response:
    subject = _get_subject(db, subject_id)
    chapters = db.scalar(select(func.count()).where(Chapter.subject_id == subject.subject_id)) or 0
    sources = db.scalar(select(func.count()).where(Source.subject_id == subject.subject_id)) or 0
    _blocked_by("subject", [(chapters, "chapter"), (sources, "source")])
    db.delete(subject)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Chapters -------------------------------------------------------------------------


def _chapter_read(
    chapter: Chapter,
    topics: dict[int, int],
    sources: dict[int, int],
    questions: dict[int, int],
) -> ChapterRead:
    return ChapterRead(
        chapter_id=chapter.chapter_id,
        chapter_name=chapter.chapter_name,
        subject_id=chapter.subject_id,
        subject_name=chapter.subject.subject_name,
        subject_label=subject_label(chapter.subject),
        code=chapter.code,
        order_no=chapter.order_no,
        status=chapter.status,
        topic_count=topics.get(chapter.chapter_id, 0),
        source_count=sources.get(chapter.chapter_id, 0),
        question_count=questions.get(chapter.chapter_id, 0),
        created_at=chapter.created_at,
        updated_at=chapter.updated_at,
    )


def _chapter_counts(db: Session) -> tuple[dict[int, int], dict[int, int], dict[int, int]]:
    return (
        _counts_by(db, Topic.chapter_id),
        _counts_by(db, Source.chapter_id),
        _counts_by(db, Question.chapter_id),
    )


def _get_chapter(db: Session, chapter_id: int) -> Chapter:
    chapter = db.get(Chapter, chapter_id)
    if chapter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    return chapter


@router.post("/chapters", response_model=ChapterRead, status_code=status.HTTP_201_CREATED)
def create_chapter(payload: ChapterCreate, db: DbSession) -> ChapterRead:
    subject = _get_subject(db, payload.subject_id)
    if _name_in_use(
        db,
        Chapter.chapter_name,
        Chapter.chapter_id,
        payload.chapter_name,
        Chapter.subject_id == subject.subject_id,
        exclude_id=None,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{payload.chapter_name} already exists in {subject_label(subject)}.",
        )
    chapter = Chapter(**payload.model_dump())
    db.add(chapter)
    chapter.topics.append(
        Topic(
            topic_name=OVERALL_TOPIC_NAME,
            code=OVERALL_TOPIC_CODE,
            order_no=0,
            status="ACTIVE",
        )
    )
    _commit_or_conflict(db, "This chapter already exists for the selected subject.")
    db.refresh(chapter)
    return _chapter_read(chapter, {chapter.chapter_id: 1}, {}, {})


@router.get("/chapters", response_model=list[ChapterRead])
def list_chapters(
    db: DbSession,
    subject_id: int | None = None,
    active_only: bool = False,
    limit: Limit = 1000,
    offset: Offset = 0,
) -> list[ChapterRead]:
    statement = (
        select(Chapter)
        .options(selectinload(Chapter.subject))
        .order_by(
            Chapter.subject_id,
            Chapter.order_no.is_(None),
            Chapter.order_no,
            Chapter.chapter_name,
        )
    )
    if subject_id is not None:
        statement = statement.where(Chapter.subject_id == subject_id)
    if active_only:
        statement = statement.where(Chapter.status == "ACTIVE")
    chapters = list(db.scalars(statement.offset(offset).limit(limit)))
    counts = _chapter_counts(db)
    return [_chapter_read(chapter, *counts) for chapter in chapters]


@router.put("/chapters/{chapter_id}", response_model=ChapterRead)
def update_chapter(chapter_id: int, payload: ChapterUpdate, db: DbSession) -> ChapterRead:
    chapter = _get_chapter(db, chapter_id)
    updates = payload.model_dump(exclude_unset=True)
    subject = _get_subject(db, updates.get("subject_id") or chapter.subject_id)
    chapter_name = updates.get("chapter_name") or chapter.chapter_name
    if _name_in_use(
        db,
        Chapter.chapter_name,
        Chapter.chapter_id,
        chapter_name,
        Chapter.subject_id == subject.subject_id,
        exclude_id=chapter.chapter_id,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{chapter_name} already exists in {subject_label(subject)}.",
        )
    for field, value in updates.items():
        setattr(chapter, field, value)
    if subject.subject_id != chapter.subject_id or "subject_id" in updates:
        # The chapter's sources move with it, so they cannot point at the old subject.
        db.execute(
            update(Source)
            .where(Source.chapter_id == chapter.chapter_id)
            .values(subject_id=subject.subject_id)
        )
    _commit_or_conflict(db, "This chapter already exists for the selected subject.")
    db.refresh(chapter)
    return _chapter_read(chapter, *_chapter_counts(db))


@router.delete("/chapters/{chapter_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_chapter(chapter_id: int, db: DbSession) -> Response:
    chapter = _get_chapter(db, chapter_id)
    key = chapter.chapter_id
    topics = list(db.scalars(select(Topic).where(Topic.chapter_id == key)))
    regular_topics = [
        topic for topic in topics if not is_overall_topic(topic.topic_name, topic.code)
    ]
    sources = db.scalar(select(func.count()).where(Source.chapter_id == key)) or 0
    questions = db.scalar(select(func.count()).where(Question.chapter_id == key)) or 0
    _blocked_by(
        "chapter", [(len(regular_topics), "topic"), (sources, "source"), (questions, "question")]
    )
    for topic in topics:
        if is_overall_topic(topic.topic_name, topic.code):
            db.execute(
                update(GenerationRun)
                .where(GenerationRun.topic_id == topic.topic_id)
                .values(topic_id=None)
            )
            db.delete(topic)
    db.execute(update(GenerationRun).where(GenerationRun.chapter_id == key).values(chapter_id=None))
    db.delete(chapter)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Topics ---------------------------------------------------------------------------


def _topic_read(topic: Topic, questions: dict[int, int]) -> TopicRead:
    chapter = topic.chapter
    return TopicRead(
        topic_id=topic.topic_id,
        topic_name=topic.topic_name,
        chapter_id=topic.chapter_id,
        chapter_name=chapter.chapter_name,
        subject_id=chapter.subject_id,
        subject_name=chapter.subject.subject_name,
        subject_label=subject_label(chapter.subject),
        code=topic.code,
        order_no=topic.order_no,
        status=topic.status,
        question_count=questions.get(topic.topic_id, 0),
        created_at=topic.created_at,
        updated_at=topic.updated_at,
    )


def _get_topic(db: Session, topic_id: int) -> Topic:
    topic = db.get(Topic, topic_id)
    if topic is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found.")
    return topic


@router.post("/topics", response_model=TopicRead, status_code=status.HTTP_201_CREATED)
def create_topic(payload: TopicCreate, db: DbSession) -> TopicRead:
    chapter = _get_chapter(db, payload.chapter_id)
    if _name_in_use(
        db,
        Topic.topic_name,
        Topic.topic_id,
        payload.topic_name,
        Topic.chapter_id == chapter.chapter_id,
        exclude_id=None,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{payload.topic_name} already exists in {chapter.chapter_name}.",
        )
    topic = Topic(**payload.model_dump())
    db.add(topic)
    _commit_or_conflict(db, "This topic already exists for the selected chapter.")
    db.refresh(topic)
    return _topic_read(topic, {})


@router.get("/topics", response_model=list[TopicRead])
def list_topics(
    db: DbSession,
    chapter_id: int | None = None,
    subject_id: int | None = None,
    active_only: bool = False,
    limit: Limit = 2000,
    offset: Offset = 0,
) -> list[TopicRead]:
    statement = (
        select(Topic)
        .join(Chapter, Topic.chapter_id == Chapter.chapter_id)
        .options(selectinload(Topic.chapter).selectinload(Chapter.subject))
        .order_by(
            Chapter.subject_id,
            Chapter.order_no.is_(None),
            Chapter.order_no,
            Chapter.chapter_name,
            Topic.order_no.is_(None),
            Topic.order_no,
            Topic.topic_name,
        )
    )
    if chapter_id is not None:
        statement = statement.where(Topic.chapter_id == chapter_id)
    if subject_id is not None:
        statement = statement.where(Chapter.subject_id == subject_id)
    if active_only:
        statement = statement.where(Topic.status == "ACTIVE")
    topics = list(db.scalars(statement.offset(offset).limit(limit)))
    counts = _counts_by(db, Question.topic_id)
    return [_topic_read(topic, counts) for topic in topics]


@router.put("/topics/{topic_id}", response_model=TopicRead)
def update_topic(topic_id: int, payload: TopicUpdate, db: DbSession) -> TopicRead:
    topic = _get_topic(db, topic_id)
    updates = payload.model_dump(exclude_unset=True)
    if is_overall_topic(topic.topic_name, topic.code) and updates:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Overall is created automatically for every chapter and cannot be edited.",
        )
    chapter = _get_chapter(db, updates.get("chapter_id") or topic.chapter_id)
    topic_name = updates.get("topic_name") or topic.topic_name
    if _name_in_use(
        db,
        Topic.topic_name,
        Topic.topic_id,
        topic_name,
        Topic.chapter_id == chapter.chapter_id,
        exclude_id=topic.topic_id,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{topic_name} already exists in {chapter.chapter_name}.",
        )
    questions = db.scalar(select(func.count()).where(Question.topic_id == topic.topic_id)) or 0
    if chapter.chapter_id != topic.chapter_id and questions:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This topic has {_plural(questions, 'question')} in "
                f"{topic.chapter.chapter_name}, so it cannot move to another chapter."
            ),
        )
    for field, value in updates.items():
        setattr(topic, field, value)
    _commit_or_conflict(db, "This topic already exists for the selected chapter.")
    db.refresh(topic)
    return _topic_read(topic, _counts_by(db, Question.topic_id))


@router.delete("/topics/{topic_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_topic(topic_id: int, db: DbSession) -> Response:
    topic = _get_topic(db, topic_id)
    if is_overall_topic(topic.topic_name, topic.code):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Overall is required for every chapter and cannot be deleted.",
        )
    key = topic.topic_id
    questions = db.scalar(select(func.count()).where(Question.topic_id == key)) or 0
    _blocked_by("topic", [(questions, "question")])
    db.execute(update(GenerationRun).where(GenerationRun.topic_id == key).values(topic_id=None))
    db.delete(topic)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
