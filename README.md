# QBank AI Backend

Backend-first foundation for the CBSE Question Bank platform. The service is implemented in Python using FastAPI, SQLAlchemy, Alembic, Pydantic, and PostgreSQL.

## Implemented

- Versioned FastAPI application under `/api/v1`
- Health and database readiness endpoints
- Environment-based configuration
- SQLAlchemy persistence layer
- Alembic migration infrastructure
- PostgreSQL production configuration with SQLite local fallback
- Source, chapter, and topic registry APIs
- Request validation and conflict/not-found responses
- Pytest API tests
- Docker and Docker Compose development configuration

Question generation, academic validation, teacher review, publishing, school delivery, and analytics are later milestones described in [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md).

## Local setup

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
alembic upgrade head
uvicorn app.main:app --reload
```

API documentation is available at `http://127.0.0.1:8000/docs`.

For a zero-configuration local database, set:

```text
DATABASE_URL=sqlite:///./qbank.db
```

## Tests

```powershell
pytest
```

## Docker

```powershell
docker compose up --build
```

## Initial endpoints

```text
GET    /api/v1/health
GET    /api/v1/health/ready
POST   /api/v1/sources
GET    /api/v1/sources
GET    /api/v1/sources/{source_id}
POST   /api/v1/chapters
GET    /api/v1/chapters
POST   /api/v1/topics
GET    /api/v1/topics
```

