from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Chapter, Source, Topic
from app.db.session import get_db
from app.schemas.curriculum import ChapterCreate, ChapterRead, TopicCreate, TopicRead

router = APIRouter()
DbSession = Annotated[Session, Depends(get_db)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


@router.post("/chapters", response_model=ChapterRead, status_code=status.HTTP_201_CREATED)
def create_chapter(payload: ChapterCreate, db: DbSession) -> Chapter:
    if db.get(Source, payload.source_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")
    chapter = Chapter(**payload.model_dump())
    db.add(chapter)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This chapter already exists for the selected source.",
        ) from exc
    db.refresh(chapter)
    return chapter


@router.get("/chapters", response_model=list[ChapterRead])
def list_chapters(
    db: DbSession,
    source_id: str | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> list[Chapter]:
    statement = select(Chapter).order_by(Chapter.created_at.desc())
    if source_id:
        statement = statement.where(Chapter.source_id == source_id)
    return list(db.scalars(statement.offset(offset).limit(limit)))


@router.post("/topics", response_model=TopicRead, status_code=status.HTTP_201_CREATED)
def create_topic(payload: TopicCreate, db: DbSession) -> Topic:
    if db.get(Chapter, payload.chapter_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    topic = Topic(**payload.model_dump())
    db.add(topic)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This topic already exists for the selected chapter.",
        ) from exc
    db.refresh(topic)
    return topic


@router.get("/topics", response_model=list[TopicRead])
def list_topics(
    db: DbSession,
    chapter_id: str | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> list[Topic]:
    statement = select(Topic).order_by(Topic.created_at.desc())
    if chapter_id:
        statement = statement.where(Topic.chapter_id == chapter_id)
    return list(db.scalars(statement.offset(offset).limit(limit)))
