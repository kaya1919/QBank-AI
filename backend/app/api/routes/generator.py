"""Question generation: choose a chapter, topic, difficulty and mix, then review and save."""

import logging
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.app.api.routes.curriculum import subject_label
from backend.app.core.config import Settings, get_settings
from backend.app.db.models import (
    Chapter,
    GenerationRun,
    Question,
    QuestionImage,
    Source,
    Subject,
    Topic,
)
from backend.app.db.session import get_db
from backend.app.schemas.generator import (
    ContextSummary,
    GeneratedQuestion,
    GenerationEstimate,
    GenerationRequest,
    GenerationResponse,
    GenerationRunRead,
    GenerationUsage,
    GeneratorStatus,
    RejectedQuestion,
    SaveBatchRequest,
    SaveBatchResponse,
    SubjectFormats,
)
from backend.app.services.generation_logging import write_generation_log
from backend.question_banks_cbse import figures
from backend.question_banks_cbse.engine import (
    EngineConfig,
    GenerationJob,
    estimate_mixed_generation,
    generate_mixed_questions,
)
from backend.question_banks_cbse.formats import formats_for_subject, profile_for
from backend.question_banks_cbse.gemini_client import (
    GeminiClient,
    GeneratorServiceError,
    LLMClient,
    check_gemini_access,
)
from backend.question_banks_cbse.source_text import SourceDocument, SourceTextError, TopicContext
from backend.question_banks_cbse.storage import PDF_STORAGE_DIR

logger = logging.getLogger(__name__)
router = APIRouter()
DbSession = Annotated[Session, Depends(get_db)]


def _engine_config(settings: Settings) -> EngineConfig:
    return EngineConfig(
        context_char_limit=settings.cbse_pdf_context_char_limit,
        max_batch_size=settings.question_bank_max_batch_size,
        max_retries=settings.cbse_generation_max_retries,
        ocr_max_pages=settings.cbse_ocr_max_pages,
        verify_answers=settings.cbse_verify_answers,
        input_usd_per_million=settings.gemini_input_usd_per_million,
        cached_input_usd_per_million=settings.gemini_cached_input_usd_per_million,
        output_usd_per_million=settings.gemini_output_usd_per_million,
    )


def get_llm_client(settings: Annotated[Settings, Depends(get_settings)]) -> LLMClient:
    return GeminiClient(
        api_key=settings.google_api_key or "",
        model=settings.cbse_text_model,
        timeout=settings.cbse_generator_timeout_seconds,
    )


def _build_job(payload: GenerationRequest, db: Session, settings: Settings) -> GenerationJob:
    if payload.number_of_questions > settings.cbse_max_questions_per_run:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Generate at most {settings.cbse_max_questions_per_run} questions in one run.",
        )
    chapter = db.get(Chapter, payload.chapter_id)
    topic = db.get(Topic, payload.topic_id)
    if chapter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    if topic is None or topic.chapter_id != chapter.chapter_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The selected topic does not belong to the selected chapter.",
        )

    sources = list(
        db.scalars(
            select(Source)
            .where(Source.chapter_id == chapter.chapter_id, Source.lifecycle_status == "ACTIVE")
            .order_by(Source.created_at)
        )
    )
    if not sources:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Submit a source PDF to this chapter before generating questions.",
        )
    documents = []
    for source in sources:
        path = PDF_STORAGE_DIR / Path(source.file_name).name
        if path.is_file():
            documents.append(
                SourceDocument(
                    source_id=source.source_id,
                    file_name=source.file_name,
                    sha256=source.sha256,
                    path=path,
                )
            )
    if not documents:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The PDF files for this chapter are missing from storage. Submit them again.",
        )

    existing = db.scalars(
        select(Question.question_text)
        .where(Question.chapter_id == chapter.chapter_id)
        .order_by(Question.created_at)
    ).all()
    if not payload.avoid_saved:
        existing = []
    return GenerationJob(
        class_name=chapter.subject.class_name,
        subject_name=chapter.subject.subject_name,
        chapter_name=chapter.chapter_name,
        topic_name=topic.topic_name,
        difficulty=payload.difficulty,
        counts=payload.question_type_counts,
        documents=documents,
        existing_questions=list(dict.fromkeys([*existing, *payload.avoid_questions])),
        saved_count=len(existing),
        image_counts=dict(payload.image_counts),
    )


def _context_summary(context: TopicContext, source_total_chars: int) -> ContextSummary:
    return ContextSummary(
        scope=context.scope,
        chars=context.chars,
        source_total_chars=source_total_chars,
        pages=context.pages,
        warnings=context.warnings,
    )


@router.get("/status", response_model=GeneratorStatus)
def get_generator_status() -> GeneratorStatus:
    settings = get_settings()
    configured, message = check_gemini_access(settings.google_api_key, settings.cbse_text_model)
    return GeneratorStatus(
        configured=configured,
        model=settings.cbse_text_model,
        message=message,
        usd_to_inr=settings.usd_to_inr,
    )


@router.get("/formats", response_model=SubjectFormats)
def get_formats(subject_id: int, db: DbSession) -> SubjectFormats:
    subject = db.get(Subject, subject_id)
    if subject is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found.")
    blueprint = profile_for(subject.subject_name).blueprint
    is_senior_secondary = subject.class_name.strip().upper() in {"12", "XII", "12TH"}
    return SubjectFormats(
        subject_label=subject_label(subject),
        blueprint=blueprint if blueprint and is_senior_secondary else None,
        formats=formats_for_subject(subject.subject_name),
    )


@router.post("/estimate", response_model=GenerationEstimate)
def estimate(payload: GenerationRequest, db: DbSession) -> GenerationEstimate:
    """Report what a run would use, and where the topic was found. Makes no model call."""
    settings = get_settings()
    job = _build_job(payload, db, settings)
    plan = payload.level_plan()
    try:
        result = estimate_mixed_generation(job, plan, _engine_config(settings))
    except SourceTextError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return GenerationEstimate(
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        api_calls=result.api_calls,
        cost_usd=result.cost_usd,
        ocr_pages=result.ocr_pages,
        context=_context_summary(result.context, result.source_total_chars),
        difficulty_plan=plan,
        figures_for_topic=result.figures_for_topic,
    )


@router.post("/generate", response_model=GenerationResponse)
async def generate(
    payload: GenerationRequest,
    db: DbSession,
    llm: Annotated[LLMClient, Depends(get_llm_client)],
) -> GenerationResponse:
    settings = get_settings()
    job = _build_job(payload, db, settings)
    config = _engine_config(settings)
    plan = payload.level_plan()
    run_difficulty = next(iter(plan)).upper() if len(plan) == 1 else "MIXED"
    run = GenerationRun(
        chapter_id=payload.chapter_id,
        topic_id=payload.topic_id,
        difficulty=run_difficulty,
        type_counts=payload.question_type_counts,
        status="GENERATING",
        requested_count=payload.number_of_questions,
        model=llm.model,
    )
    db.add(run)
    db.commit()

    log_context: dict[str, Any] = {
        "generation_run_id": run.generation_run_id,
        "chapter_name": job.chapter_name,
        "topic_name": job.topic_name,
        "difficulty": run_difficulty.lower(),
        "difficulty_plan": plan,
        "requested": job.counts,
        "image_based": job.image_counts,
        "model": llm.model,
    }
    try:
        mixed = await generate_mixed_questions(job, plan, llm, config)
    except (GeneratorServiceError, SourceTextError) as exc:
        run.status = "FAILED"
        run.error = str(exc)
        db.commit()
        write_generation_log(log_context | {"status": "failed", "error": str(exc)})
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc

    outcome = mixed.outcome
    usage = outcome.usage
    cost = usage.cost_usd(config)
    questions = [GeneratedQuestion.model_validate(item) for item in outcome.questions]
    run.status = "GENERATED"
    first_source = next(iter(outcome.context.source_ids), None)
    run.source_id = first_source if isinstance(first_source, int) else None
    run.generated_count = len(questions)
    run.context_scope = outcome.context.scope
    run.context_chars = outcome.context.chars
    run.api_calls = usage.api_calls
    run.input_tokens = usage.input_tokens
    run.cached_tokens = usage.cached_tokens
    run.output_tokens = usage.output_tokens
    run.cost_usd = cost
    db.commit()
    write_generation_log(
        log_context
        | {
            "status": "completed",
            "generated_count": len(questions),
            "shortfall": outcome.shortfall,
            "rejected": outcome.rejected,
            "context_scope": outcome.context.scope,
            "context_chars": outcome.context.chars,
            "token_usage": {
                "input": usage.input_tokens,
                "cached": usage.cached_tokens,
                "output": usage.output_tokens,
            },
            "cost_usd": cost,
        }
    )
    return GenerationResponse(
        generation_run_id=run.generation_run_id,
        requested_count=payload.number_of_questions,
        generated_count=len(questions),
        questions=questions,
        shortfall=outcome.shortfall,
        shortfall_by_difficulty=mixed.shortfall_by_difficulty,
        image_shortfall=outcome.image_shortfall,
        difficulty_plan=plan,
        rejected=[RejectedQuestion(**item) for item in outcome.rejected],
        usage=GenerationUsage(
            input_tokens=usage.input_tokens,
            cached_tokens=usage.cached_tokens,
            output_tokens=usage.output_tokens,
            total_tokens=usage.input_tokens + usage.output_tokens,
            api_calls=usage.api_calls,
            cost_usd=cost,
            model=llm.model,
        ),
        context=_context_summary(outcome.context, outcome.source_total_chars),
        answers_checked=outcome.answers_checked,
        difficulty_checked=outcome.difficulty_checked,
        warnings=outcome.warnings,
    )


@router.post("/save-to-question-bank", response_model=SaveBatchResponse)
def save_generated_questions(payload: SaveBatchRequest, db: DbSession) -> SaveBatchResponse:
    chapter = db.get(Chapter, payload.chapter_id)
    topic = db.get(Topic, payload.topic_id)
    if chapter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    if topic is None or topic.chapter_id != chapter.chapter_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The selected topic does not belong to the selected chapter.",
        )
    run = (
        db.get(GenerationRun, payload.generation_run_id)
        if payload.generation_run_id is not None
        else None
    )

    already_saved = {
        text.strip().casefold()
        for text in db.scalars(
            select(Question.question_text).where(Question.topic_id == topic.topic_id)
        )
    }
    rows: list[Question] = []
    by_type: dict[str, int] = {}
    skipped = 0
    for generated in payload.questions:
        missing = [
            image.sha256
            for image in generated.images or []
            if not (figures.image_path(image.sha256) or Path()).is_file()
        ]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="A question's figure is missing from the image store. Generate it again.",
            )
    source_ids = {source.source_id for source in chapter.sources}
    for generated in payload.questions:
        key = generated.question_text.strip().casefold()
        if key in already_saved:
            skipped += 1
            continue
        already_saved.add(key)
        code = generated.question_type.value
        images = [
            QuestionImage(
                sha256=image.sha256,
                width=image.width,
                height=image.height,
                figure_label=image.figure_label,
                caption=image.caption,
                source_id=image.source_id if image.source_id in source_ids else None,
                page_no=image.page_no,
                order_no=position,
            )
            for position, image in enumerate(generated.images or [])
        ]
        rows.append(
            Question(
                images=images,
                question_text=generated.question_text.strip(),
                question_type=code,
                difficulty=generated.difficulty.upper(),
                marks=generated.marks,
                answer=generated.answer.strip(),
                explanation=generated.explanation,
                options=generated.options,
                marking_scheme=(
                    [point.model_dump() for point in generated.marking_scheme]
                    if generated.marking_scheme
                    else None
                ),
                word_limit=generated.word_limit,
                sub_parts=(
                    [part.model_dump() for part in generated.sub_parts]
                    if generated.sub_parts
                    else None
                ),
                cognitive_level=generated.cognitive_level,
                chapter_id=chapter.chapter_id,
                topic_id=topic.topic_id,
                source_id=run.source_id if run else None,
                generation_run_id=run.generation_run_id if run else None,
            )
        )
        by_type[code] = by_type.get(code, 0) + 1

    db.add_all(rows)
    if run:
        run.saved_count += len(rows)
    db.flush()
    question_ids = [row.question_id for row in rows]
    db.commit()
    return SaveBatchResponse(
        saved_count=len(rows),
        skipped_duplicates=skipped,
        question_ids=question_ids,
        by_type=by_type,
    )


@router.get("/runs", response_model=list[GenerationRunRead])
def list_generation_runs(
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> list[GenerationRunRead]:
    runs = list(
        db.scalars(
            select(GenerationRun)
            .order_by(GenerationRun.created_at.desc(), GenerationRun.generation_run_id.desc())
            .limit(limit)
        )
    )
    topic_ids = [run.topic_id for run in runs if run.topic_id is not None]
    chapter_ids = [run.chapter_id for run in runs if run.chapter_id is not None]
    topics = {
        topic.topic_id: topic
        for topic in db.scalars(select(Topic).where(Topic.topic_id.in_(topic_ids)))
    }
    chapters = {
        chapter.chapter_id: chapter
        for chapter in db.scalars(
            select(Chapter)
            .options(selectinload(Chapter.subject))
            .where(Chapter.chapter_id.in_(chapter_ids))
        )
    }
    results = []
    for run in runs:
        chapter = chapters.get(run.chapter_id) if run.chapter_id is not None else None
        topic = topics.get(run.topic_id) if run.topic_id is not None else None
        results.append(
            GenerationRunRead.model_validate(run).model_copy(
                update={
                    "chapter_name": chapter.chapter_name if chapter else None,
                    "topic_name": topic.topic_name if topic else None,
                    "subject_label": subject_label(chapter.subject) if chapter else None,
                }
            )
        )
    return results
