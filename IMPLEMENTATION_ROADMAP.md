# CBSE Question Bank Platform — Technical Implementation Roadmap

## Purpose

This document converts the CBSE Question Generation handbook into an implementable, backend-first delivery plan. The initial scope deliberately excludes a frontend. Each milestone produces a technical artifact or a working backend capability that can be tested through command-line tools, automated tests, or API clients such as Postman.

## Status convention

- **Completed:** implemented in the attached repository and covered by source-level checks or tests.
- **Planned:** not implemented yet.
- **Future:** depends on earlier milestones and should not be started before them.

## Overall delivery sequence

```text
Project bootstrap
  -> Backend runtime
  -> Database schema and migrations
  -> Curriculum/source registry
  -> Question-domain APIs
  -> Draft generation runs
  -> Structural QC
  -> Teacher review and revisions
  -> Import/export and release controls
  -> School delivery and analytics
```

---

## Pathway 1 — Repository and service foundation

**Status:** Completed

### Objective

Initialize a maintainable backend codebase for the CBSE Question Bank platform.

### Technical implementation

- Create the Git repository and standard ignore rules.
- Create a Python 3.12+ backend workspace using FastAPI.
- Configure package scripts for local development, build, lint, test, and database migration commands.
- Add environment-variable loading and an `.env.example` template.
- Add a base README containing setup and execution commands.
- Establish module directories for `config`, `modules`, `database`, `common`, and `tests`.

### Expected artifacts

```text
README.md
pyproject.toml
.gitignore
.env.example
app/main.py
app/core/
app/api/
app/db/
tests/
```

### Completion evidence

- Dependencies install successfully.
- The backend build/type-check command exits successfully.
- Configuration can load environment variables without hard-coded secrets.

---

## Pathway 2 — Backend runtime and API foundation

**Status:** Completed

### Objective

Establish a running HTTP backend that provides a stable base for domain modules.

### Technical implementation

- Configure a FastAPI server running through Uvicorn.
- Add a versioned API prefix, for example `/api/v1`.
- Add request parsing, JSON response handling, global error handling, and request logging.
- Add a health endpoint: `GET /api/v1/health`.
- Add a standardized API response and error contract.
- Add validation middleware for future request DTOs.

### Minimum API contract

```json
{
  "status": "ok",
  "service": "cbse-question-bank-api",
  "timestamp": "2026-10-27T10:00:00.000Z"
}
```

### Completion evidence

- The server starts locally on a configured port.
- `GET /api/v1/health` returns HTTP `200`.
- Invalid routes return a structured HTTP `404` response.
- Unhandled errors do not expose stack traces or secrets to API consumers.

---

## Pathway 3 — Database bootstrap and persistence layer

**Status:** Completed

### Objective

Prepare the relational persistence layer required for controlled question-bank data.

### Technical implementation

- Configure PostgreSQL connectivity using Prisma, Drizzle, TypeORM, or an equivalent ORM/migration tool.
- Store the database connection string only in environment configuration.
- Create migration infrastructure and a schema history table.
- Add a database connectivity check during application startup or through a protected diagnostics command.
- Define shared timestamps and UUID primary-key conventions.

### Initial database conventions

- PostgreSQL is the source of truth for workflow state and metadata.
- UUIDs are used for public identifiers.
- Records use `created_at` and `updated_at` timestamps.
- Destructive changes are performed through versioned migrations, never direct production edits.
- Files and assets are referenced by immutable identifiers and hashes rather than local paths.

### Completion evidence

- A clean database can apply all migrations.
- The backend can connect to the configured database.
- Migration history is tracked by the selected migration tool.

---

## Pathway 4 — Curriculum, taxonomy, and source registry

**Status:** Completed

### Objective

Create authoritative curriculum metadata and register source PDFs before any question generation begins.

### Database entities

```text
academic_sessions
boards
classes
subjects
books
chapters
topics
sources
source_versions
source_taxonomy_mappings
```

### Required source metadata

- Source filename and storage key
- SHA-256 checksum
- Class, subject, book, chapter, language, and academic session
- Edition and source lifecycle status
- PDF page references and printed-page references when available
- Source approval / rights status

### API modules

```text
POST   /api/v1/sources
GET    /api/v1/sources
GET    /api/v1/sources/:id
POST   /api/v1/chapters
GET    /api/v1/chapters
POST   /api/v1/topics
GET    /api/v1/topics
```

### Definition of done

- A source can be registered with a SHA-256 hash.
- A chapter and one or more topics can be created.
- A source can be mapped to a chapter and its topics.
- Validation prevents an unregistered source from being used in a generation run.

---

## Pathway 5 — Question-domain schema and versioning

**Status:** Planned

### Objective

Create the data model for draft questions and immutable revisions.

### Database entities

```text
questions
question_revisions
question_options
question_marking_points
question_topic_mappings
question_source_references
case_groups
case_group_children
```

### Required question fields

- Stable question ID and revision ID
- Question text
- Response format: `MCQ`, `VSA`, `SA_2`, `SA_3`, `LA_5`
- Marks and difficulty
- Answer and solution
- Marking points for constructed-response questions
- Chapter/topic references
- Source page references
- Review status and publication status
- Content hash

### Definition of done

- A question can be created through an API request.
- Updating content creates a new revision rather than overwriting accepted history.
- Each revision remains linked to its source and topic.

---

## Pathway 6 — Controlled draft-generation run

**Status:** Planned

### Objective

Implement a small, traceable generation flow for one chapter. Start with 5–10 questions, not 500.

### Technical implementation

- Create `generation_profiles` and `generation_runs` tables.
- Add a generation-run status machine.
- Bind every run to one source version, chapter, taxonomy version, and profile.
- Generate structured draft questions through templates or an AI-provider adapter.
- Persist the prompt/template version, generator version, and input/output hashes.

### Run states

```text
PLANNED
-> GENERATING
-> GENERATED
-> VALIDATING
-> VALIDATED
-> TEACHER_REVIEW
-> FAILED
```

### API modules

```text
POST /api/v1/generation-profiles
POST /api/v1/generation-runs
POST /api/v1/generation-runs/:id/execute
GET  /api/v1/generation-runs/:id
```

### Definition of done

- A run can create 5–10 draft questions for one chapter.
- Every generated question is traceable to a run, topic, and source.
- A failed run records the error without corrupting existing questions.

---

## Pathway 7 — Structural quality control

**Status:** Planned

### Objective

Validate whether generated question data is structurally complete before academic review.

### Initial validation rules

- Required fields are present.
- Question and revision IDs are unique.
- Question marks are valid for the selected response format.
- MCQs contain valid options and one correct answer.
- Subjective questions contain an answer, solution, and marking points.
- Questions map to valid chapter/topic/source records.
- Question counts match the selected generation profile.
- No question is automatically marked as published.

### Database entities

```text
qc_runs
qc_findings
qc_evidence
```

### Definition of done

- A run produces a machine-readable validation report.
- Failed validation blocks movement to teacher review.
- Validation evidence records the run ID and content hash of reviewed inputs.

---

## Pathway 8 — Teacher review and revision control

**Status:** Planned

### Objective

Enable a human reviewer to review individual question revisions and create an auditable revision trail.

### Review outcomes

```text
PENDING
PASS
NEEDS_REVISION
FAIL
```

### Technical implementation

- Create reviewer, review-assignment, and review-feedback records.
- Store reviewer identity, timestamp, review outcome, and comments.
- Make feedback append-only.
- Create a new question revision when content is corrected.
- Require re-validation after a revision.

### API modules

```text
POST /api/v1/questions/:id/reviews
POST /api/v1/questions/:id/revisions
GET  /api/v1/questions/:id/history
```

### Definition of done

- A reviewer can pass, reject, or request a revision.
- A revision does not overwrite the earlier question version.
- The audit trail shows who made each decision.

---

## Pathway 9 — Bundle export and controlled import

**Status:** Future

### Objective

Export and import question bundles safely without using row numbers as question identity.

### Scope

- CSV/JSON export of questions, taxonomy, assets, case groups, and manifests.
- File-level content hashes.
- Import staging and dry-run validation.
- Idempotent replay based on generation code, external ID, revision ID, and content hash.
- Explicit conflict reporting when identities match but content differs.

### Definition of done

- A valid export can be imported without duplicating records.
- An invalid import returns row-level errors.
- Accepted question revisions cannot be silently overwritten.

---

## Pathway 10 — Acceptance, release, school delivery, and analytics

**Status:** Future

### Objective

Add the downstream platform after the content-production workflow is stable.

### Scope

- Named SME acceptance.
- Source and asset-rights approval.
- Immutable publication snapshots.
- School/tenant access grants.
- Teacher paper builder.
- Student attempts and subjective evaluation.
- Question, topic, and learner-performance analytics.

### Important business rule

Generated, structurally validated, teacher-reviewed, SME-accepted, published, and school-visible are separate states. No earlier state automatically grants the next one.

---

## Next implementation target

The recommended next implementation is **Pathway 4**, followed by **Pathway 5**. This provides real domain functionality without requiring a frontend or AI generation.

### Next deliverable statement

> Implement the curriculum and source registry API with PostgreSQL migrations. The backend must support creation and retrieval of sources, chapters, and topics, and must preserve source SHA-256 metadata and chapter/topic mappings.

## Current implementation statement

Use this statement only while the first three pathways remain the confirmed scope:

> The CBSE Question Bank platform has completed its initial Python backend foundation. The FastAPI runtime, environment configuration, SQLAlchemy persistence layer, Alembic migrations, PostgreSQL-ready deployment configuration, and curriculum/source registry APIs have been implemented. Question generation, quality control, teacher review, and release management are planned as subsequent implementation milestones.
