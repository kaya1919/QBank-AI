# CBSE Question Bank Platform

Initial backend foundation for a CBSE/NCERT question-bank platform.

This repository deliberately provides only the first slice:

- a FastAPI application with a health endpoint;
- environment-based configuration;
- SQLAlchemy database models and an initial Alembic migration;
- local SQLite support and a PostgreSQL Docker service for shared environments.

Question generation, CSV import, asset upload, QC, teacher/SME review, publication,
school access, and analytics are **not implemented yet**. The database model is prepared
to support those workflows without treating a generated draft as published content.

## Quick start

1. Create and activate a Python 3.13 (or 3.12) virtual environment.
2. Install dependencies:

   ```powershell
   pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` and keep the default SQLite URL for local work.
4. Apply the schema:

   ```powershell
   alembic upgrade head
   ```

5. Start the API:

   ```powershell
   uvicorn app.main:app --reload
   ```

Open `http://127.0.0.1:8000/docs` and call `GET /health`.

## Database principles

The initial schema keeps these concepts separate:

- curriculum version, subject, unit, and topic taxonomy;
- source documents and their content hashes;
- stable question identity versus immutable question revisions;
- governed assets with a hash and accessible equivalent text;
- review records and publication records.

The application does not create tables at runtime. Use Alembic migrations for every
schema change.
