from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Source
from app.db.session import get_db
from app.schemas.source import SourceCreate, SourceRead

router = APIRouter()
DbSession = Annotated[Session, Depends(get_db)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


@router.post("", response_model=SourceRead, status_code=status.HTTP_201_CREATED)
def create_source(payload: SourceCreate, db: DbSession) -> Source:
    source = Source(**payload.model_dump())
    db.add(source)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A source with this SHA-256 hash already exists.",
        ) from exc
    db.refresh(source)
    return source


@router.get("", response_model=list[SourceRead])
def list_sources(
    db: DbSession,
    limit: Limit = 50,
    offset: Offset = 0,
) -> list[Source]:
    statement = select(Source).order_by(Source.created_at.desc()).offset(offset).limit(limit)
    return list(db.scalars(statement))


@router.get("/{source_id}", response_model=SourceRead)
def get_source(source_id: str, db: DbSession) -> Source:
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")
    return source
