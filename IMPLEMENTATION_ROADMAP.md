# CBSE Question Bank Platform — Technical Implementation Roadmap

## Purpose

This document converts the CBSE Question Generation handbook into an implementable, backend-first delivery plan. Each milestone produces a technical artifact or a working capability that can be tested through command-line tools, automated tests, or API clients such as Postman. A Streamlit workspace now sits on top of the API; see the README.

## Status convention

- **Completed:** implemented in the attached repository and covered by source-level checks or tests.
- **Partial:** the listed "Implemented" items work; the listed "Not yet" items do not.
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

- MySQL 8 is the source of truth for workflow state and metadata. (Changed from PostgreSQL on 9 November 2026, by the project owner's decision. SQLite remains usable for tests and quick local trials.)
- Each table's key is a whole number counting up from 1, named after the table (`subject_id`, `chapter_id`, `topic_id`, `source_id`, `generation_run_id`, `question_id`). Name columns say what they name (`subject_name`, `chapter_name`, `topic_name`). (Changed from UUIDs on 9 November 2026.)
- The database is passive: the API checks its structure at startup but never changes it. Structure changes are made deliberately with Alembic, after a backup.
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

**Reworked 2026-11-05:** the hierarchy is now Subject → Chapter → Topic, added in advance under Academic. A source PDF is attached to one subject and chapter, and a chapter can have several sources. Topics are chosen at generation time, because one PDF covers many topics. The `boards`, `classes`, `books` and `source_versions` tables below are not implemented; class is a field on the subject.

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

**Status:** Partial

**Implemented:** one `questions` table for every response format, with answer, marking points, marks, difficulty, chapter, topic and source references. Formats are `MCQ`, `VSA`, `SA_2`, `SA_3`, `LA_5`, plus `AR`, `SA_4`, `LA_6`, `LA_8` and `CASE` from the 2026-27 CBSE sample papers. Case-based sub-questions are held as JSON on the question rather than in `case_groups` tables.

**Not yet:** `question_revisions` (an edit overwrites the question), source page references per question, content hashes, review and publication status.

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

**Status:** Partial

**Implemented:** `generation_runs` records each run's chapter, topic, source, request, status, tokens and cost. Generated questions are linked to their run, topic and source. A failed run records its error and changes no existing question. Runs use `PLANNED`, `GENERATING`, `GENERATED` and `FAILED`.

**Not yet:** `generation_profiles`, stored prompt versions and input/output hashes, the separate `POST /generation-runs/:id/execute` step.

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

**Status:** Partial

**Implemented:** the validation rules below run on every generated item before it can be saved. An independent model check of each answer also runs, which goes beyond structural checks. Rejected items and reasons are returned with the run.

**Not yet:** `qc_runs`, `qc_findings` and `qc_evidence` tables, so these results are not stored as an audit record.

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

The recommended next implementation is **Pathway 8**, teacher review and revision control, together with the remaining part of Pathway 5 (`question_revisions`). Generated questions are currently reviewed once, before saving, and later edits overwrite them. A named review step and revision history are what would make the bank safe to publish from.

## Current implementation statement

> The CBSE Question Bank platform has a FastAPI backend and a Streamlit workspace. Subjects, chapters and topics are managed under Academic. Source PDFs are attached to a subject and chapter. Questions of every CBSE response format are generated at low cost from the text of the selected topic, checked locally and by an independent model pass, reviewed, and saved to a searchable bank. Teacher review, revision history, publishing and school delivery remain later milestones.
