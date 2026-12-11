"""The baseline migration, the passive startup check, and copying an old database across."""

import json
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from backend.app.core.config import Settings, get_settings
from backend.app.db.base import Base
from backend.app.db.copy_from_sqlite import CopyError, copy_database
from backend.app.db.copy_from_sqlite import main as copy_main
from backend.app.db.migrate import DatabaseNotReady, alembic_config, check_database_schema

APP_TABLES = {"subjects", "chapters", "topics", "sources", "generation_runs", "questions"}


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


@pytest.fixture
def database_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty SQLite file that Alembic, via DATABASE_URL, will work on."""
    path = tmp_path / "bank.db"
    monkeypatch.setenv("DATABASE_URL", sqlite_url(path))
    get_settings.cache_clear()
    yield path
    get_settings.cache_clear()


def table_names(path: Path) -> set[str]:
    engine = create_engine(sqlite_url(path))
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


# --- Baseline migration ---------------------------------------------------------------


def test_baseline_creates_exactly_what_the_models_describe(database_file: Path) -> None:
    command.upgrade(alembic_config(), "head")

    engine = create_engine(sqlite_url(database_file))
    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    engine.dispose()
    assert differences == []


def test_keys_and_names_say_what_they_are(database_file: Path) -> None:
    command.upgrade(alembic_config(), "head")
    engine = create_engine(sqlite_url(database_file))
    inspector = inspect(engine)
    keys = {
        table: inspector.get_pk_constraint(table)["constrained_columns"] for table in APP_TABLES
    }
    columns = {
        table: {column["name"] for column in inspector.get_columns(table)} for table in APP_TABLES
    }
    engine.dispose()

    assert keys == {
        "subjects": ["subject_id"],
        "chapters": ["chapter_id"],
        "topics": ["topic_id"],
        "sources": ["source_id"],
        "generation_runs": ["generation_run_id"],
        "questions": ["question_id"],
    }
    assert {"subject_name"} <= columns["subjects"]
    assert {"chapter_name", "subject_id"} <= columns["chapters"]
    assert {"topic_name", "chapter_id"} <= columns["topics"]
    assert not any({"id", "name"} & names for names in columns.values())


def test_numbers_start_at_one_and_count_up(database_file: Path) -> None:
    command.upgrade(alembic_config(), "head")
    connection = sqlite3.connect(database_file)
    for name in ("Physics", "Chemistry", "Biology"):
        connection.execute(
            "INSERT INTO subjects (subject_name, class_name, status, created_at, updated_at) "
            "VALUES (?, '12', 'ACTIVE', '2026-11-09', '2026-11-09')",
            (name,),
        )
    rows = connection.execute(
        "SELECT subject_id, subject_name FROM subjects ORDER BY subject_id"
    ).fetchall()
    connection.close()
    assert rows == [(1, "Physics"), (2, "Chemistry"), (3, "Biology")]


def test_overall_migration_backfills_existing_chapters(database_file: Path) -> None:
    command.upgrade(alembic_config(), "baseline_2026_11")
    connection = sqlite3.connect(database_file)
    connection.execute(
        "INSERT INTO subjects "
        "(subject_name, class_name, status, created_at, updated_at) "
        "VALUES ('Physics', '12', 'ACTIVE', '2026-11-09', '2026-11-09')"
    )
    connection.execute(
        "INSERT INTO chapters "
        "(subject_id, chapter_name, status, created_at, updated_at) "
        "VALUES (1, 'Ray Optics', 'ACTIVE', '2026-11-09', '2026-11-09')"
    )
    connection.commit()
    connection.close()

    command.upgrade(alembic_config(), "head")

    connection = sqlite3.connect(database_file)
    assert connection.execute(
        "SELECT chapter_id, topic_name, code, order_no, status FROM topics"
    ).fetchall() == [(1, "Overall", "__OVERALL__", 0, "ACTIVE")]
    connection.close()


def test_downgrade_removes_every_table(database_file: Path) -> None:
    command.upgrade(alembic_config(), "head")
    command.downgrade(alembic_config(), "base")
    assert not table_names(database_file) & APP_TABLES


# --- Passive startup ------------------------------------------------------------------


def test_check_passes_on_a_current_database(database_file: Path) -> None:
    command.upgrade(alembic_config(), "head")
    check_database_schema(Settings(database_url=sqlite_url(database_file)))


def test_check_explains_an_empty_database(database_file: Path) -> None:
    with pytest.raises(DatabaseNotReady, match="no tables yet.*alembic -c backend/alembic.ini"):
        check_database_schema(Settings(database_url=sqlite_url(database_file)))


def test_check_explains_the_old_layout(database_file: Path) -> None:
    connection = sqlite3.connect(database_file)
    connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)")
    connection.execute("INSERT INTO alembic_version VALUES ('0004')")
    connection.commit()
    connection.close()

    with pytest.raises(DatabaseNotReady, match="older layout.*0004.*Moving to MySQL"):
        check_database_schema(Settings(database_url=sqlite_url(database_file)))


def test_check_explains_an_unreachable_server() -> None:
    settings = Settings(database_url="mysql+pymysql://nobody:wrong@127.0.0.1:1/qbank")
    with pytest.raises(DatabaseNotReady, match="Cannot connect"):
        check_database_schema(settings)


def test_the_api_refuses_to_start_and_changes_nothing(
    database_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from backend.app import main

    monkeypatch.setattr(
        main,
        "settings",
        Settings(database_url=sqlite_url(database_file), check_database_on_startup=True),
    )
    with pytest.raises(DatabaseNotReady), TestClient(main.app):
        pass
    assert not table_names(database_file) & APP_TABLES, "starting the API must not create tables"


# --- Copying an old database ----------------------------------------------------------

OLD_LAYOUT = """
CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY);
CREATE TABLE subjects (id, name, class_name, code, order_no, status, created_at, updated_at);
CREATE TABLE chapters (id, name, code, created_at, updated_at, subject_id, order_no, status);
CREATE TABLE topics (id, chapter_id, name, code, created_at, updated_at, order_no, status);
CREATE TABLE sources (id, file_name, sha256, academic_session, book, language,
    lifecycle_status, created_at, updated_at, subject_id, chapter_id, size_bytes, page_count,
    image_page_count);
CREATE TABLE generation_runs (id, chapter_id, topic_id, source_id, difficulty, type_counts,
    status, requested_count, generated_count, saved_count, model, context_scope, context_chars,
    api_calls, input_tokens, cached_tokens, output_tokens, cost_usd, error, created_at,
    updated_at);
CREATE TABLE questions (id, question_text, question_type, difficulty, marks, answer,
    explanation, options, chapter_id, topic_id, created_at, updated_at, marking_scheme,
    word_limit, sub_parts, cognitive_level, source_id, generation_run_id);
INSERT INTO alembic_version VALUES ('0004');
"""
T1, T2, T3 = "2026-11-01 09:00:00.000000", "2026-11-02 09:00:00.000000", "2026-11-03 09:00:00"


@pytest.fixture
def old_database(tmp_path: Path) -> Path:
    """A small database in the old layout, with long text ids, as qbank_current.db was."""
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript(OLD_LAYOUT)
    # Rows are inserted newest first, to show the copy numbers them oldest first.
    db.execute(
        "INSERT INTO subjects VALUES ('sub-b', 'History', '12', NULL, NULL, 'ACTIVE', ?, ?)",
        (T2, T2),
    )
    db.execute(
        "INSERT INTO subjects VALUES ('sub-a', 'Physics', '12', 'PH', 1, 'ACTIVE', ?, ?)",
        (T1, T1),
    )
    db.execute(
        "INSERT INTO chapters VALUES ('ch-a', 'Ray Optics', NULL, ?, ?, 'sub-a', 2, 'ACTIVE')",
        (T1, T1),
    )
    db.execute(
        "INSERT INTO topics VALUES ('tp-a', 'ch-a', 'Total Internal Reflection', NULL, ?, ?, "
        "NULL, 'ACTIVE')",
        (T1, T1),
    )
    db.execute(
        "INSERT INTO sources VALUES ('src-a', 'notes.pdf', ?, '2026-27', NULL, 'English', "
        "'ACTIVE', ?, ?, 'sub-a', 'ch-a', 1000, 3, 0)",
        ("a" * 64, T1, T1),
    )
    db.execute(
        "INSERT INTO generation_runs VALUES ('run-a', 'ch-a', 'tp-a', 'src-a', 'EASY', ?, "
        "'GENERATED', 2, 2, 2, 'gemini-2.5-flash-lite', 'topic_section', 900, 2, 1500, 0, 800, "
        "0.00063, NULL, ?, ?)",
        (json.dumps({"MCQ": 1, "LA_5": 1}), T2, T2),
    )
    db.execute(
        "INSERT INTO questions VALUES ('q-later', 'Explain TIR.', 'LA_5', 'HARD', 5, 'Because.', "
        "NULL, NULL, 'ch-a', 'tp-a', ?, ?, ?, 120, NULL, 'understanding', 'src-a', 'run-a')",
        (T3, T3, json.dumps([{"point": "critical angle", "marks": 1}])),
    )
    db.execute(
        "INSERT INTO questions VALUES ('q-first', 'Which is denser?', 'MCQ', 'EASY', 1, 'Glass', "
        "NULL, ?, 'ch-a', 'gone-topic', ?, ?, NULL, NULL, NULL, NULL, NULL, 'run-a')",
        (json.dumps(["Air", "Glass"]), T2, T2),
    )
    db.commit()
    db.close()
    return path


@pytest.fixture
def new_database(database_file: Path) -> Path:
    command.upgrade(alembic_config(), "head")
    return database_file


def test_copy_numbers_rows_and_keeps_every_link(old_database: Path, new_database: Path) -> None:
    report = copy_database(old_database, sqlite_url(new_database), get_settings())

    assert report.copied == {
        "subjects": 2,
        "chapters": 1,
        "topics": 2,
        "sources": 1,
        "generation_runs": 1,
        "questions": 2,
    }
    assert report.unlinked == ["a question's topic"]

    db = sqlite3.connect(new_database)
    assert db.execute(
        "SELECT subject_id, subject_name FROM subjects ORDER BY subject_id"
    ).fetchall() == [
        (1, "Physics"),
        (2, "History"),
    ], "numbered oldest first"
    assert db.execute("SELECT chapter_id, subject_id, chapter_name FROM chapters").fetchall() == [
        (1, 1, "Ray Optics")
    ]
    assert db.execute(
        "SELECT chapter_id, topic_name, code FROM topics ORDER BY topic_id"
    ).fetchall() == [
        (1, "Total Internal Reflection", None),
        (1, "Overall", "__OVERALL__"),
    ]
    questions = db.execute(
        "SELECT question_id, question_type, chapter_id, topic_id, source_id, generation_run_id, "
        "options, marking_scheme FROM questions ORDER BY question_id"
    ).fetchall()
    assert questions[0][:6] == (1, "MCQ", 1, None, None, 1)
    assert json.loads(questions[0][6]) == ["Air", "Glass"]
    assert questions[1][:6] == (2, "LA_5", 1, 1, 1, 1)
    assert json.loads(questions[1][7]) == [{"point": "critical angle", "marks": 1}]
    run = db.execute("SELECT cost_usd, type_counts, source_id FROM generation_runs").fetchone()
    assert (run[0], json.loads(run[1]), run[2]) == (0.00063, {"MCQ": 1, "LA_5": 1}, 1)
    db.close()


def test_copy_leaves_the_old_file_untouched(old_database: Path, new_database: Path) -> None:
    before = old_database.read_bytes()
    copy_database(old_database, sqlite_url(new_database), get_settings())
    assert old_database.read_bytes() == before


def test_copy_refuses_a_target_that_already_has_data(
    old_database: Path, new_database: Path
) -> None:
    copy_database(old_database, sqlite_url(new_database), get_settings())
    with pytest.raises(CopyError, match="already has rows"):
        copy_database(old_database, sqlite_url(new_database), get_settings())


def test_copy_refuses_a_target_without_tables(old_database: Path, database_file: Path) -> None:
    with pytest.raises(CopyError, match="not ready.*no tables yet"):
        copy_database(old_database, sqlite_url(database_file), get_settings())


def test_copy_refuses_a_file_already_in_the_new_layout(new_database: Path, tmp_path: Path) -> None:
    target = tmp_path / "other.db"
    with pytest.raises(CopyError, match="already in the new layout"):
        copy_database(new_database, sqlite_url(target), get_settings())


def test_copy_command_reports_what_it_did(
    old_database: Path, new_database: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert copy_main([str(old_database), "--to", sqlite_url(new_database)]) == 0
    output = capsys.readouterr().out
    assert "questions        2" in output
    assert "1 link(s) pointed at missing rows" in output

    assert copy_main([str(old_database), "--to", sqlite_url(new_database)]) == 1
    assert "Nothing was copied" in capsys.readouterr().err
