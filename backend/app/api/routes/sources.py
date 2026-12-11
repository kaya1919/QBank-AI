"""Source PDFs. Each one is submitted to a chapter that already exists in Academic."""

import logging
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from backend.app.api.routes.curriculum import subject_label
from backend.app.db.models import Chapter, GenerationRun, Question, QuestionImage, Source
from backend.app.db.session import get_db
from backend.app.schemas.generator import ChapterFigures, FigureRead
from backend.app.schemas.source import SourceCreate, SourceRead, SourceUploadResponse
from backend.question_banks_cbse.figures import (
    cached_figures,
    remove_cached_figures,
    search_in_background,
)
from backend.question_banks_cbse.source_text import (
    SourceDocument,
    SourceTextError,
    read_pdf_pages,
    remove_cached_pages,
)
from backend.question_banks_cbse.storage import (
    MAX_PDF_BYTES,
    PDF_STORAGE_DIR,
    PdfStorageError,
    store_uploaded_pdf,
)

logger = logging.getLogger(__name__)
router = APIRouter()
DbSession = Annotated[Session, Depends(get_db)]
Limit = Annotated[int, Query(ge=1, le=1000)]
Offset = Annotated[int, Query(ge=0)]


def source_read(source: Source) -> SourceRead:
    return SourceRead(
        source_id=source.source_id,
        file_name=source.file_name,
        sha256=source.sha256,
        subject_id=source.subject_id,
        subject_label=subject_label(source.subject),
        chapter_id=source.chapter_id,
        chapter_name=source.chapter.chapter_name,
        academic_session=source.academic_session,
        book=source.book,
        language=source.language,
        lifecycle_status=source.lifecycle_status,
        size_bytes=source.size_bytes,
        page_count=source.page_count,
        image_page_count=source.image_page_count,
        created_at=source.created_at,
        updated_at=source.updated_at,
    )


def _get_chapter(db: Session, chapter_id: int) -> Chapter:
    chapter = db.get(Chapter, chapter_id)
    if chapter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    return chapter


def _submitted_message(source: Source) -> str:
    return (
        f"Source submitted to {subject_label(source.subject)} › {source.chapter.chapter_name}: "
        f"{source.file_name}"
    )


@router.post("/upload", response_model=SourceUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_source(
    file: Annotated[UploadFile, File()],
    subject_id: Annotated[int, Form()],
    chapter_id: Annotated[int, Form()],
    db: DbSession,
) -> SourceUploadResponse:
    """Store a PDF against a chapter. Re-submitting the same file to it changes nothing."""
    chapter = _get_chapter(db, chapter_id)
    if chapter.subject_id != subject_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The selected chapter does not belong to the selected subject.",
        )

    content = await file.read(MAX_PDF_BYTES + 1)
    try:
        stored = store_uploaded_pdf(file.filename or "uploaded_source.pdf", content)
    except (PdfStorageError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    existing = db.scalar(
        select(Source).where(
            Source.chapter_id == chapter.chapter_id, Source.sha256 == stored.sha256
        )
    )
    if existing is not None:
        return SourceUploadResponse(
            source=source_read(existing),
            already_submitted=True,
            message=(
                f"This file was already submitted to {chapter.chapter_name}: "
                f"{existing.file_name}"
            ),
        )

    # Reading the text now is free, confirms the PDF opens, and fills the cache for later.
    document = SourceDocument(
        source_id=stored.sha256,
        file_name=stored.path.name,
        sha256=stored.sha256,
        path=stored.path,
    )
    try:
        pages = read_pdf_pages(document)
    except SourceTextError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    # Figures take seconds to a minute to cut out, so the upload does not wait for them.
    search_in_background(document)

    source = Source(
        file_name=stored.path.name,
        sha256=stored.sha256,
        subject_id=chapter.subject_id,
        chapter_id=chapter.chapter_id,
        size_bytes=stored.size_bytes,
        page_count=pages.page_count,
        image_page_count=len(pages.image_pages),
    )
    db.add(source)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This file was just submitted to the chapter. Refresh and try again.",
        ) from exc
    db.refresh(source)
    return SourceUploadResponse(
        source=source_read(source),
        already_submitted=False,
        message=_submitted_message(source),
    )


@router.post("", response_model=SourceRead, status_code=status.HTTP_201_CREATED)
def create_source(payload: SourceCreate, db: DbSession) -> SourceRead:
    chapter = _get_chapter(db, payload.chapter_id)
    source = Source(**payload.model_dump(), subject_id=chapter.subject_id)
    db.add(source)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A source with this SHA-256 hash already exists for this chapter.",
        ) from exc
    db.refresh(source)
    return source_read(source)


@router.get("", response_model=list[SourceRead])
def list_sources(
    db: DbSession,
    subject_id: int | None = None,
    chapter_id: int | None = None,
    limit: Limit = 500,
    offset: Offset = 0,
) -> list[SourceRead]:
    statement = (
        select(Source)
        .options(selectinload(Source.subject), selectinload(Source.chapter))
        .order_by(Source.created_at.desc())
    )
    if subject_id is not None:
        statement = statement.where(Source.subject_id == subject_id)
    if chapter_id is not None:
        statement = statement.where(Source.chapter_id == chapter_id)
    return [source_read(source) for source in db.scalars(statement.offset(offset).limit(limit))]


def chapter_documents(db: Session, chapter_id: int) -> list[tuple[Source, SourceDocument]]:
    """The chapter's active sources whose PDF is still in storage."""
    sources = db.scalars(
        select(Source)
        .where(Source.chapter_id == chapter_id, Source.lifecycle_status == "ACTIVE")
        .order_by(Source.created_at)
    )
    found = []
    for source in sources:
        path = PDF_STORAGE_DIR / Path(source.file_name).name
        if path.is_file():
            found.append(
                (
                    source,
                    SourceDocument(
                        source_id=source.source_id,
                        file_name=source.file_name,
                        sha256=source.sha256,
                        path=path,
                    ),
                )
            )
    return found


@router.get("/figures", response_model=ChapterFigures)
def list_chapter_figures(chapter_id: int, db: DbSession) -> ChapterFigures:
    """The captioned figures in a chapter's PDFs, for image-based questions. A PDF not searched
    yet is searched in the background, and `searching` says to ask again shortly."""
    _get_chapter(db, chapter_id)
    figures: list[FigureRead] = []
    searching = False
    for source, document in chapter_documents(db, chapter_id):
        found = cached_figures(document)
        if found is None:
            search_in_background(document)
            searching = True
            continue
        figures.extend(
            FigureRead(
                source_id=source.source_id,
                file_name=source.file_name,
                page=figure.page,
                label=figure.label,
                caption=figure.caption,
                sha256=figure.sha256,
                width=figure.width,
                height=figure.height,
            )
            for figure in found
        )
    return ChapterFigures(searching=searching, figures=figures)


@router.get("/{source_id}", response_model=SourceRead)
def get_source(source_id: int, db: DbSession) -> SourceRead:
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")
    return source_read(source)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: int, db: DbSession) -> Response:
    """Remove a source. Questions made from it stay in the bank, unlinked from the file."""
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found.")
    sha256, file_name = source.sha256, source.file_name

    key = source.source_id
    db.execute(update(Question).where(Question.source_id == key).values(source_id=None))
    db.execute(update(GenerationRun).where(GenerationRun.source_id == key).values(source_id=None))
    db.execute(
        update(QuestionImage).where(QuestionImage.source_id == key).values(source_id=None)
    )
    db.delete(source)
    db.commit()

    # The same file can back several chapters, so only the last reference removes it.
    # Its figures' PNGs stay: saved questions still show them.
    still_used = db.scalar(select(func.count()).where(Source.sha256 == sha256)) or 0
    if not still_used:
        remove_cached_pages(sha256)
        remove_cached_figures(sha256)
        try:
            (PDF_STORAGE_DIR / file_name).unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not delete stored PDF %s", file_name, exc_info=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
