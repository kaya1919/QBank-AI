"""Copy a QBank database in the old layout (long text ids) into a new, empty database.

The old file is only read. Every row gets a new numbered id, oldest first, and every link
between rows (a question's chapter, a chapter's subject and so on) is carried across.

    python -m backend.app.db.copy_from_sqlite qbank_current.db

The target is DATABASE_URL from .env, unless --to gives another URL. It must already have
its tables (alembic -c backend/alembic.ini upgrade head) and must be empty.
"""

import argparse
import json
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from backend.app.core.config import Settings, get_settings
from backend.app.db.migrate import DatabaseNotReady, check_database_schema
from backend.app.db.models import Chapter, GenerationRun, Question, Source, Subject, Topic
from backend.question_banks_cbse.scope import OVERALL_TOPIC_CODE, OVERALL_TOPIC_NAME

# The old layout's tables, in an order where every row's parent is copied before it.
TABLES = ("subjects", "chapters", "topics", "sources", "generation_runs", "questions")


class CopyError(RuntimeError):
    pass


@dataclass
class CopyReport:
    copied: dict[str, int] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    unlinked: list[str] = field(default_factory=list)


def _when(value: Any) -> datetime:
    if isinstance(value, datetime):
        moment = value
    else:
        moment = datetime.fromisoformat(str(value))
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _json(value: Any) -> Any:
    if value is None or isinstance(value, (list, dict)):
        return value
    return json.loads(value)


def _read_old(path: Path) -> dict[str, list[dict[str, Any]]]:
    if not path.is_file():
        raise CopyError(f"{path} does not exist.")
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        missing = [table for table in TABLES if table not in tables]
        if missing:
            raise CopyError(f"{path} is not an old QBank database: no {', '.join(missing)} table.")
        columns = {row[1] for row in connection.execute("PRAGMA table_info(subjects)")}
        if "id" not in columns or "name" not in columns:
            raise CopyError(f"{path} is already in the new layout, so there is nothing to convert.")
        return {
            table: [
                dict(row)
                for row in connection.execute(f"SELECT * FROM {table} ORDER BY created_at, id")  # noqa: S608
            ]
            for table in TABLES
        }
    finally:
        connection.close()


def _same_file(path: Path, target_url: str) -> bool:
    url = make_url(target_url)
    if not url.drivername.startswith("sqlite") or not url.database:
        return False
    return Path(url.database).resolve() == path.resolve()


def _ensure_empty(session: Session) -> None:
    for model in (Subject, Chapter, Topic, Source, GenerationRun, Question):
        if session.scalar(select(func.count()).select_from(model)):
            raise CopyError(
                f"The target database already has rows in {model.__tablename__}. "
                "Copy into an empty database so that nothing is mixed or duplicated."
            )


def _copy_rows(
    session: Session,
    rows: list[dict[str, Any]],
    build: Callable[[dict[str, Any]], Any | None],
    key: str,
) -> dict[str, int]:
    """Insert each built row and return the old text id -> new number mapping."""
    built = [(row["id"], build(row)) for row in rows]
    objects = [obj for _, obj in built if obj is not None]
    session.add_all(objects)
    session.flush()
    return {old_id: getattr(obj, key) for old_id, obj in built if obj is not None}


def copy_database(old_path: Path, target_url: str, settings: Settings) -> CopyReport:
    if _same_file(old_path, target_url):
        raise CopyError("The old file and the target are the same database.")
    old = _read_old(old_path)
    try:
        check_database_schema(settings.model_copy(update={"database_url": target_url}))
    except DatabaseNotReady as exc:
        raise CopyError(f"The target database is not ready: {exc}") from exc

    report = CopyReport()
    engine = create_engine(target_url)
    try:
        with Session(engine) as session, session.begin():
            _ensure_empty(session)

            def stamps(row: dict[str, Any]) -> dict[str, datetime]:
                return {
                    "created_at": _when(row["created_at"]),
                    "updated_at": _when(row["updated_at"]),
                }

            subjects = _copy_rows(
                session,
                old["subjects"],
                lambda row: Subject(
                    subject_name=row["name"],
                    class_name=row["class_name"],
                    code=row["code"],
                    order_no=row["order_no"],
                    status=row["status"],
                    **stamps(row),
                ),
                "subject_id",
            )

            def chapter(row: dict[str, Any]) -> Chapter | None:
                if row["subject_id"] not in subjects:
                    report.skipped.append(f"chapter {row['name']!r}: its subject is missing")
                    return None
                return Chapter(
                    subject_id=subjects[row["subject_id"]],
                    chapter_name=row["name"],
                    code=row["code"],
                    order_no=row["order_no"],
                    status=row["status"],
                    **stamps(row),
                )

            chapters = _copy_rows(session, old["chapters"], chapter, "chapter_id")

            def topic(row: dict[str, Any]) -> Topic | None:
                if row["chapter_id"] not in chapters:
                    report.skipped.append(f"topic {row['name']!r}: its chapter is missing")
                    return None
                is_overall = str(row["name"]).strip().casefold() == "overall"
                return Topic(
                    chapter_id=chapters[row["chapter_id"]],
                    topic_name=OVERALL_TOPIC_NAME if is_overall else row["name"],
                    code=OVERALL_TOPIC_CODE if is_overall else row["code"],
                    order_no=0 if is_overall else row["order_no"],
                    status="ACTIVE" if is_overall else row["status"],
                    **stamps(row),
                )

            topics = _copy_rows(session, old["topics"], topic, "topic_id")
            chapters_with_overall = {
                row["chapter_id"]
                for row in old["topics"]
                if str(row["name"]).strip().casefold() == "overall"
            }
            overall_topics = [
                Topic(
                    chapter_id=chapter_id,
                    topic_name=OVERALL_TOPIC_NAME,
                    code=OVERALL_TOPIC_CODE,
                    order_no=0,
                    status="ACTIVE",
                )
                for old_chapter_id, chapter_id in chapters.items()
                if old_chapter_id not in chapters_with_overall
            ]
            session.add_all(overall_topics)
            session.flush()

            def source(row: dict[str, Any]) -> Source | None:
                if row["chapter_id"] not in chapters or row["subject_id"] not in subjects:
                    report.skipped.append(f"source {row['file_name']!r}: its chapter is missing")
                    return None
                return Source(
                    file_name=row["file_name"],
                    sha256=row["sha256"],
                    subject_id=subjects[row["subject_id"]],
                    chapter_id=chapters[row["chapter_id"]],
                    academic_session=row["academic_session"],
                    book=row["book"],
                    language=row["language"],
                    lifecycle_status=row["lifecycle_status"],
                    size_bytes=row["size_bytes"],
                    page_count=row["page_count"],
                    image_page_count=row["image_page_count"],
                    **stamps(row),
                )

            sources = _copy_rows(session, old["sources"], source, "source_id")

            def link(mapping: dict[str, int], old_id: str | None, what: str) -> int | None:
                """A link that points at a missing row is dropped, and reported."""
                if old_id is None:
                    return None
                if old_id not in mapping:
                    report.unlinked.append(what)
                    return None
                return mapping[old_id]

            runs = _copy_rows(
                session,
                old["generation_runs"],
                lambda row: GenerationRun(
                    chapter_id=link(chapters, row["chapter_id"], "a run's chapter"),
                    topic_id=link(topics, row["topic_id"], "a run's topic"),
                    source_id=link(sources, row["source_id"], "a run's source"),
                    difficulty=row["difficulty"],
                    type_counts=_json(row["type_counts"]),
                    status=row["status"],
                    requested_count=row["requested_count"],
                    generated_count=row["generated_count"],
                    saved_count=row["saved_count"],
                    model=row["model"],
                    context_scope=row["context_scope"],
                    context_chars=row["context_chars"],
                    api_calls=row["api_calls"],
                    input_tokens=row["input_tokens"],
                    cached_tokens=row["cached_tokens"],
                    output_tokens=row["output_tokens"],
                    cost_usd=row["cost_usd"],
                    error=row["error"],
                    **stamps(row),
                ),
                "generation_run_id",
            )

            def question(row: dict[str, Any]) -> Question | None:
                if row["chapter_id"] not in chapters:
                    report.skipped.append(
                        f"question {str(row['question_text'])[:40]!r}: its chapter is missing"
                    )
                    return None
                return Question(
                    question_text=row["question_text"],
                    question_type=row["question_type"],
                    difficulty=row["difficulty"],
                    marks=row["marks"],
                    answer=row["answer"],
                    explanation=row["explanation"],
                    options=_json(row["options"]),
                    marking_scheme=_json(row["marking_scheme"]),
                    word_limit=row["word_limit"],
                    sub_parts=_json(row["sub_parts"]),
                    cognitive_level=row["cognitive_level"],
                    chapter_id=chapters[row["chapter_id"]],
                    topic_id=link(topics, row["topic_id"], "a question's topic"),
                    source_id=link(sources, row["source_id"], "a question's source"),
                    generation_run_id=link(runs, row["generation_run_id"], "a question's run"),
                    **stamps(row),
                )

            questions = _copy_rows(session, old["questions"], question, "question_id")

            report.copied = {
                "subjects": len(subjects),
                "chapters": len(chapters),
                "topics": len(topics) + len(overall_topics),
                "sources": len(sources),
                "generation_runs": len(runs),
                "questions": len(questions),
            }
    finally:
        engine.dispose()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "old_database", type=Path, help="the old SQLite file, e.g. qbank_current.db"
    )
    parser.add_argument("--to", dest="target", help="target database URL (default: DATABASE_URL)")
    args = parser.parse_args(argv)

    settings = get_settings()
    target = args.target or settings.database_url
    try:
        report = copy_database(args.old_database, target, settings)
    except CopyError as exc:
        print(f"Nothing was copied. {exc}", file=sys.stderr)
        return 1

    print(f"Copied into {make_url(target).render_as_string(hide_password=True)}:")
    for table, count in report.copied.items():
        print(f"  {table:<16} {count}")
    for note in report.skipped:
        print(f"  skipped {note}")
    if report.unlinked:
        print(f"  {len(report.unlinked)} link(s) pointed at missing rows and were left empty")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
