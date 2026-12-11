"""Check, without changing anything, that the database matches what this code expects.

The API never alters the database's structure by itself. Structure changes are made on
purpose, with `alembic -c backend/alembic.ini upgrade head`, after taking a backup.
"""

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from backend.app.core.config import PROJECT_ROOT, Settings

ALEMBIC_INI = PROJECT_ROOT / "backend" / "alembic.ini"
UPGRADE_COMMAND = "alembic -c backend/alembic.ini upgrade head"


class DatabaseNotReady(RuntimeError):
    """The database cannot be reached, or its structure is not the one this code needs."""


def alembic_config() -> Config:
    return Config(str(ALEMBIC_INI))


def current_revision(database_url: str) -> str | None:
    engine = create_engine(database_url)
    try:
        with engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()
    finally:
        engine.dispose()


def check_database_schema(settings: Settings) -> None:
    """Raise DatabaseNotReady, with the fix in the message, unless the database is current."""
    scripts = ScriptDirectory.from_config(alembic_config())
    head = scripts.get_current_head()
    try:
        current = current_revision(settings.database_url)
    except SQLAlchemyError as exc:
        raise DatabaseNotReady(
            "Cannot connect to the database. Check DATABASE_URL in .env and that the database "
            f"server is running. ({exc.__class__.__name__})"
        ) from exc

    if current == head:
        return
    if current is None:
        raise DatabaseNotReady(
            f"The database has no tables yet. Create them with: {UPGRADE_COMMAND}"
        )
    known = {revision.revision for revision in scripts.walk_revisions()}
    if current not in known:
        raise DatabaseNotReady(
            f"The database uses an older layout (revision {current}) that this version cannot "
            "read. Create a new database and copy the data across, as the README's "
            '"Moving to MySQL" section describes.'
        )
    raise DatabaseNotReady(
        f"The database needs an update (it is at {current}, this code expects {head}). "
        f"Back it up, then run: {UPGRADE_COMMAND}"
    )
