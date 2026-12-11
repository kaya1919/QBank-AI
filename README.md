# QBank AI

A CBSE question bank platform with a FastAPI backend and a Streamlit workspace. Streamlit talks to the backend over HTTP and never touches the database directly. See [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md) for what is built and what comes next.

## How the app is organised

| Page | What it does |
| --- | --- |
| **Dashboard** | Totals, what to do next, spread by type and difficulty, recent runs and what they cost |
| **Source Management** | **Coverage** shows how many questions each chapter and topic has, marks the gaps, and opens the generator on one. **Curriculum** holds Subjects, Chapters and Topics. **Sources** lists the submitted PDFs |
| **Question Bank** | Find a question, then edit or delete it, or add one by hand |
| **Question Generator** | Submit a PDF, generate, review, save |

### The flow

1. **Curriculum:** add subjects, then chapters, then topics, under Source Management › Curriculum.
2. **Submit a source:** in the Question Generator, choose a subject and chapter and upload the PDF. One PDF can cover many topics.
3. **Generate:** set how many questions in total, the topic, the difficulty, and the question types with a count for each. The cost estimate appears before anything is spent.
4. **Review and save:** untick anything you do not want, then save to the bank.
5. **Check coverage:** Source Management › Coverage lists every chapter and topic with its questions by difficulty. Topics with no questions, or no Easy, Medium or Hard ones, are marked; **Generate** opens the generator on that topic.
6. **Find questions:** in the Question Bank, choose filters and press **Search Questions**. **Total Questions** shows the whole bank until a search is applied, then the matches. **Clear** resets it.

## Local setup

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,frontend]"
Copy-Item .env.example .env
```

Put your Gemini key in `.env` as `GOOGLE_API_KEY`, and set up the database as described next.

## Database (MySQL)

QBank stores everything in MySQL 8. Every table's key is a number counting up from 1, named after its table: `subject_id`, `chapter_id`, `topic_id`, `source_id`, `generation_run_id` and `question_id`. Name columns say what they name: `subject_name`, `chapter_name` and `topic_name`. A column that points at another table uses that table's key name, so `chapters.subject_id` joins `subjects.subject_id`.

The database is **passive**. When the API starts, it only checks that the tables are the version this code expects. If they are not, it refuses to start and says what to run. It never creates or changes tables by itself.

### First-time setup

1. **Create the database and its user.** Open [create_mysql_database.sql](backend/sql/create_mysql_database.sql) in MySQL Workbench, replace `CHANGE_THIS_PASSWORD` with a password of your own, and run it as root.
2. **Point the app at it.** In `.env`, set:
   ```text
   DATABASE_URL=mysql+pymysql://qbank_app:YOUR_PASSWORD@localhost:3306/qbank?charset=utf8mb4
   ```
   If the password contains `@ : / %`, write them as `%40 %3A %2F %25`.
3. **Create the tables.**
   ```powershell
   alembic -c backend/alembic.ini upgrade head
   ```

### Moving to MySQL

The earlier SQLite file, `qbank_current.db`, used long text ids and is not upgraded in place. Copy its data into the new, empty MySQL database once, after step 3:

```powershell
python -m backend.app.db.copy_from_sqlite qbank_current.db
```

It only reads the old file, numbers every row oldest first, keeps every link between rows, and prints what it copied. It refuses to copy into a database that already has data.

### Backups and structure changes

Back up before any structure change:

```powershell
mysqldump --user=qbank_app -p --single-transaction --no-tablespaces qbank > backups\qbank-YYYYMMDD.sql
```

Structure changes are Alembic migrations in `backend/alembic/versions/`. Alembic records which ones a database has had, in its `alembic_version` table, and `upgrade head` applies only the missing ones, in order. To change a table: edit [models.py](backend/app/db/models.py), then generate a migration with `alembic -c backend/alembic.ini revision --autogenerate -m "what changed"`, read it, back up, and run `upgrade head`. Never edit a migration that a database has already had.

## Run

Start the backend in one terminal:

```powershell
.venv\Scripts\Activate.ps1
uvicorn backend.app.main:app --reload
```

Start the app in a second terminal:

```powershell
.venv\Scripts\Activate.ps1
streamlit run frontend/streamlit_app.py
```

The app is at `http://localhost:8501` and the API docs at `http://127.0.0.1:8000/docs`. After changing Python files under `frontend/`, restart Streamlit: it keeps imported modules in memory.

## Question types

| Code | Type | Marks | Notes |
| --- | --- | --- | --- |
| `MCQ` | Multiple choice | 1 | |
| `AR` | Assertion-Reason | 1 | Uses the standard four options |
| `VSA` | Very short answer | 1 | |
| `SA_2` | Short answer | 2 | Called VSA in the Chemistry and Maths papers |
| `SA_3` | Short answer | 3 | |
| `SA_4` | Short answer | 4 | Economics, English |
| `LA_5` | Long answer | 5 | |
| `LA_6` | Long answer | 6 | Economics |
| `LA_8` | Long answer | 8 | History |
| `CASE` | Case or source based | 3 to 6 | Sub-questions; marks follow the subject |

Each subject's marks, word limits and style come from its CBSE 2026-27 Class XII Sample Question Paper. They are set in [formats.py](backend/question_banks_cbse/formats.py). The style examples in [exemplars.json](backend/question_banks_cbse/data/exemplars.json) are original questions written in the manner of those papers, and can be edited without touching code.

## Image-based questions

When a chapter's PDF has captioned figures ("Figure 11.2", "Fig. 7.1"), the Generator shows a tick, **Make image-based questions**, under the list of sources. With it ticked, each question type gets a **With image** choice and a count. Those questions go through their own pipeline:

1. **Figures are cut out once, when the PDF is submitted**, in the background: a few seconds for a chapter, about a minute for a very large PDF. Each figure is found from its caption, and the page background, watermark, caption and nearby body text are left out of the picture. Symbol tables are read too: in a table such as "Table 11.1 Symbols of some commonly used components", each numbered row's drawing becomes its own figure, with the row's name kept out of the picture and given only to the model. Such a table may run on to the next page. Figures without a caption are skipped. The PNGs are stored in `backend/question_banks_cbse/images/`, named by their SHA-256.
2. **Only the figures on the topic's pages are used** (all of them for Overall). Each call sends up to 6, and the questions are spread across them.
3. **The model writes with the figures in front of it**, using the figure kinds and question patterns in [image_question_patterns.json](backend/question_banks_cbse/data/image_question_patterns.json): physics, chemistry and biology from the CBSE sample-paper analysis, plus maths.
4. **The answer check sees the figures too.** It rejects a question that contradicts its figure, misreads a value from it, names a figure number, or can be answered without it.
5. Saved questions keep their figure in the `question_images` table. The Question Bank and both Excel exports show it.

Measured on real Class 10 chapters (electricity, chemical reactions, coordinate geometry): 4 image questions cost $0.008 to $0.015, about four times as much as text questions, because each call also carries the figures and the answer check looks at them again. Most crops are clean, but some include part of a neighbouring box or only part (c) of a figure; review each question with its picture before saving. Map questions and questions with several pictures (choose the correct diagram from four) are not generated.

This needs migration `0003_question_images`: back up, then run `alembic -c backend/alembic.ini upgrade head`.

## What generation costs

Using `gemini-2.5-flash-lite` at the published Standard rate of $0.10 per 1M input tokens and $0.40 per 1M output tokens:

| Measured on real runs | Result |
| --- | --- |
| Mixed questions, including the answer check | about **$0.00025 per question** |
| Input tokens compared with sending the whole PDF | **2.9 to 9.3 times fewer** |
| A scanned 9-page PDF, first run | $0.0038, including its one-time transcription |
| The same scanned PDF, later runs | $0.0007 |

How that is kept low:

- **PDF text is read locally for free** and cached by file hash, instead of sending the PDF on every request.
- **Only the selected topic's text is sent**, found by its printed heading or else by keywords. A topic that is not in the PDF is flagged before anything is spent.
- **Scanned PDFs are transcribed once**, then the saved text is reused.
- **Prompts name only the requested formats**, each with one short example.
- **Output tokens are capped** on every call, and a call cut off mid-way keeps its complete questions.
- **Local checks run first and cost nothing.** They also repair what they can, such as marks that do not add up.
- **Only missing questions are retried**, a limited number of times. Anything already accepted is never paid for twice.
- **Every run's tokens and cost are recorded** and shown on the Dashboard.

The limits are set in `.env`; see [.env.example](.env.example). The answer check adds about $0.0001 per question and can be turned off with `CBSE_VERIFY_ANSWERS=false`. In testing it caught conceptual and arithmetic errors that the local checks cannot see. A person should still review every question before saving: the model can make mistakes that the check misses.

## Where the code is

```text
backend/app/                FastAPI routes, schemas, models and settings
backend/app/db/             Tables, the startup check, and the one-time SQLite copy
backend/alembic/            Database migrations (0001_baseline.py creates every table)
backend/sql/                One-time MySQL setup script
backend/question_banks_cbse/
  engine.py                 Runs a generation: plans calls, checks results, retries
  formats.py                Question types and each subject's paper pattern
  source_text.py            Reads PDFs and finds the text about a topic
  figures.py                Cuts captioned figures out of PDFs for image-based questions
  prompt_builder.py         Prompts and per-format response schemas
  validators.py             Free local checks on each generated item
  gemini_client.py          Gemini REST client
  data/exemplars.json       Style examples, editable
frontend/
  streamlit_app.py          Entry point and sidebar
  views/                    One module per page
  api_client.py             HTTP client for the backend
  ui.py                     Theme and shared display pieces
```

The other files in `question_banks_cbse/`, such as `question_bank.py` and `routes.py`, are the earlier MCQ-only pipeline supplied with the project. The app does not use them, and they need packages and modules that are not part of this repository.

## Tests

```powershell
python -m pytest
python -m ruff check backend/app frontend tests backend/alembic
```

The tests use temporary databases and folders and a fake model, so they cost nothing and cannot touch your data. They run on SQLite by default. To run them on MySQL, create an empty database used only for tests, then set `QBANK_TEST_DATABASE_URL` to it before `pytest`. Every table in it is dropped and recreated for each test.

## Endpoints

```text
GET    /api/v1/health
GET    /api/v1/health/ready
GET    /api/v1/stats

GET    /api/v1/subjects                 POST, and PUT or DELETE /{id}
GET    /api/v1/chapters?subject_id=     POST, and PUT or DELETE /{id}
GET    /api/v1/topics?chapter_id=       POST, and PUT or DELETE /{id}

POST   /api/v1/sources/upload           multipart: file, subject_id, chapter_id
GET    /api/v1/sources?subject_id=&chapter_id=
GET    /api/v1/sources/figures?chapter_id=   captioned figures for image-based questions
GET    /api/v1/sources/{id}
DELETE /api/v1/sources/{id}

GET    /api/v1/questions?subject_id=&chapter_id=&topic_id=&search=&question_type=&difficulty=
POST   /api/v1/questions
GET    /api/v1/questions/{id}           PUT, DELETE

GET    /api/v1/question-generator/status
GET    /api/v1/question-generator/formats?subject_id=
POST   /api/v1/question-generator/estimate
POST   /api/v1/question-generator/generate
POST   /api/v1/question-generator/save-to-question-bank
GET    /api/v1/question-generator/runs

GET    /api/v1/images/{sha256}          a figure's PNG
```

## Docker

To run MySQL in Docker instead of a local install, change both passwords in `docker-compose.yml`, then:

```powershell
docker compose up -d db
```

It creates the `qbank` database and the `qbank_app` user, so skip step 1 of the first-time setup.

## Not built yet

Teacher review, revision history, authentication, publishing and school delivery are later milestones in the roadmap.
