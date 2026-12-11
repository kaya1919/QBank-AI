from sqlalchemy import create_engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text, func
from tenacity import retry, wait_fixed, stop_after_attempt, before_sleep_log
from constants import difficulty_level,cognitive_levels,question_types
from backend.question_banks_cbse.classes import MCQData,Topics, MCQData_prep,Topall_Data,QuestionLevel
from backend.question_banks_cbse.quality import semantic_question_signature, validate_mcq
from dotenv import load_dotenv
import pymysql,os,logging
import re
import random
import uuid as uuid_lib



# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Install pymysql as MySQLdb
pymysql.install_as_MySQLdb()

load_dotenv()
# CBSE question-bank data belongs to its dedicated database.  Do not silently
# fall back to another application's database: that can make reads fail or
# write generated questions to the wrong schema.
DATABASE_URL_9 = os.getenv("DATABASE_URL_9")
if not DATABASE_URL_9:
    raise RuntimeError(
        "CBSE database configuration is missing. Set DATABASE_URL_9 to the "
        "topall_qbank connection string in the environment or .env file."
    )

# The shared legacy setting is commonly stored as an async URL.  This module
# uses both sync (writes/signature lookups) and async engines, so normalize the
# URL for each driver instead of handing an aiomysql URL to SQLAlchemy's sync
# engine.
ASYNC_DATABASE_URL = DATABASE_URL_9
if ASYNC_DATABASE_URL.startswith("mysql+pymysql://"):
    ASYNC_DATABASE_URL = ASYNC_DATABASE_URL.replace("mysql+pymysql://", "mysql+aiomysql://", 1)
DATABASE_URL = ASYNC_DATABASE_URL.replace("mysql+aiomysql://", "mysql+pymysql://", 1)


# Create a new engine instance with connection pooling and pool_recycle to handle timeout issues
engine = create_engine(
    DATABASE_URL,
    # A large, long-lived pool lets stale MySQL connections be reused after
    # the server closes them.  These settings keep the pool modest and test a
    # connection before it is handed to a request.
    pool_size=10,
    max_overflow=10,
    pool_recycle=600,
    pool_pre_ping=True,
    pool_use_lifo=True,
    connect_args={"connect_timeout": 30, "read_timeout": 120, "write_timeout": 120}
)

engine2 = create_async_engine(ASYNC_DATABASE_URL,
    echo=False,
    pool_size=10,
    max_overflow=10,
    pool_timeout=60,
    pool_recycle=600,
    pool_pre_ping=True,
    pool_use_lifo=True,
)

# Use create_async_engine instead of create_engine
engine3 = create_async_engine(
    ASYNC_DATABASE_URL,
    pool_size=10,
    max_overflow=10,
    pool_recycle=600,
    pool_pre_ping=True,
    pool_use_lifo=True,
    echo=False,
    #connect_args={"connect_timeout": 600} #, "read_timeout": 600}  # Increase timeouts
)

# Create session factory
async_session_factory = sessionmaker(
    bind=engine2,
    expire_on_commit=False,
    class_=AsyncSession,
)
# Define a base class for the models
Base = declarative_base()
   
# Variable for retry mechanism
retry_on_failure = retry(
    stop=stop_after_attempt(3),
    wait=wait_fixed(5),
    before_sleep=before_sleep_log(logger, logging.WARNING)
)

def fetch_topic_details(session, selected_input):
    """Fetches topic, subject, and chapter details based on the topic name."""
    topic = session.query(Topics).filter(Topics.t_name == selected_input).first()
    if not topic:
        raise Exception(f"Topic '{selected_input}' not found in the database.")
    return topic.s_no, topic.s_id, topic.c_id  # topic_id, subject_id, chapter_id
                
def scale_score(value, min_old=0, max_old=0.25, min_new=1, max_new=10):
    #return (value - min_old) / (max_old - min_old) * (max_new - min_new) + min_new
    return value


# Create the table in the database if it doesn't exist
#Base.metadata.create_all(engine)


# INSERT BELOW THIS change of code.
def normalize_text(text):
    if text is None:
        return ""
    return " ".join(str(text).strip().lower().split())


def normalize_option_text(text):
    if text is None:
        return ""
    return " ".join(
        "".join(ch.lower() if ch.isalnum() else " " for ch in str(text)).split()
    )


def ensure_db_options(entry):
    options = [str(opt).strip() for opt in entry.get("options") or []]
    correct_answer = str(entry.get("correct_answer", "")).strip()
    entry["question_type"] = "single_correct_answer"
    entry["options"] = options
    if correct_answer:
        entry["correct_answer"] = correct_answer


_OPTION_LABEL_REFERENCE = re.compile(
    r"\b(option|choice)\s*(number|no\.?|#)?\s*([A-Da-d]|[1-4])\b",
    re.IGNORECASE,
)

def _remap_option_labels(text, old_to_new):
    """Keep explanation labels aligned when option rotation changes positions."""
    if not text:
        return text

    def replace(match):
        label = match.group(3)
        old_index = (
            ord(label.casefold()) - ord("a") + 1
            if label.casefold() in {"a", "b", "c", "d"}
            else int(label)
        )
        new_index = old_to_new.get(old_index, old_index)
        new_label = chr(ord("A") + new_index - 1) if label.isalpha() else str(new_index)
        if label.islower():
            new_label = new_label.lower()
        return match.group(0)[:-len(label)] + new_label

    return _OPTION_LABEL_REFERENCE.sub(replace, str(text))


def rotate_correct_option(entry, target_index):
    """Move the keyed option while preserving explanation/assessment references."""
    options = list(entry.get("options") or [])
    correct_answer = entry.get("correct_answer")
    matches = [index for index, option in enumerate(options) if option == correct_answer]
    if len(options) != 4 or len(matches) != 1:
        return
    current_index = matches[0]
    target_index = int(target_index) % 4
    if current_index == target_index:
        return
    old_options = list(options)
    correct_option = options.pop(current_index)
    options.insert(target_index, correct_option)
    old_to_new = {
        old_index + 1: options.index(old_option) + 1
        for old_index, old_option in enumerate(old_options)
    }
    entry["options"] = options
    entry["explanation"] = _remap_option_labels(entry.get("explanation"), old_to_new)
    assessments = entry.get("option_assessments") or []
    if len(assessments) == 4:
        by_option = {str(value.get("option")): value for value in assessments if isinstance(value, dict)}
        entry["option_assessments"] = [by_option.get(option, {}) for option in options]


def normalized_key(value):
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")


def decode_db_text(value):
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", errors="replace")
    return str(value or "")


def mcq_signature_from_parts(question, option_a, option_b, option_c, option_d, correct_opt):
    def normalize_part(value):
        return re.sub(r"[^a-z0-9]+", " ", decode_db_text(value).lower()).strip()

    return (
        normalize_part(question),
        normalize_part(option_a),
        normalize_part(option_b),
        normalize_part(option_c),
        normalize_part(option_d),
        str(correct_opt or "").strip(),
    )


def question_signature_from_text(question):
    normalized_question = re.sub(
        r"[^a-z0-9]+",
        " ",
        decode_db_text(question).replace("\x0c", "\\f").lower(),
    ).strip()
    return ("question", normalized_question)


def question_signature_from_entry(entry):
    return semantic_question_signature(entry.get("question"))


def mcq_signature_from_entry(entry):
    options = list(entry.get("options") or [])
    options.extend([""] * (4 - len(options)))
    correct_answer = str(entry.get("correct_answer", "")).strip()
    correct_opt = ""
    for index, option in enumerate(options[:4], start=1):
        if normalize_text(option) == normalize_text(correct_answer):
            correct_opt = str(index)
            break
    return mcq_signature_from_parts(
        entry.get("question"),
        options[0],
        options[1],
        options[2],
        options[3],
        correct_opt,
    )


def fetch_existing_mcq_signatures(chapter_id, topic_id, example_limit=120):
    if chapter_id in (None, "") or topic_id in (None, ""):
        return set(), []

    # Question-stem signatures reject semantic duplicates, so the four option
    # BLOBs are not needed here.  Fetching only the stem greatly reduces the
    # result packet for topics that already contain thousands of questions.
    statement = text(
        """
        SELECT vr_question
        FROM vr_questions
        WHERE vr_chapter_id = :chapter_id
          AND vr_topic_id = :topic_id
          AND vr_deleted = 0
        ORDER BY vr_ques_id
        """
    )
    parameters = {"chapter_id": int(chapter_id), "topic_id": int(topic_id)}

    for attempt in range(3):
        session = get_session()
        try:
            rows = session.execute(statement, parameters).mappings().all()
            signatures = set()
            for row in rows:
                question = row["vr_question"]
                signatures.add(question_signature_from_text(question))
                signatures.add(semantic_question_signature(decode_db_text(question)))
            examples = [decode_db_text(row["vr_question"]) for row in rows[:example_limit]]
            return signatures, examples
        except DBAPIError as exc:
            # Error 2013 / packet-sequence failures mean this particular
            # server connection cannot be trusted.  Remove it and retry with
            # a fresh pooled connection.
            session.invalidate()
            if attempt == 2:
                raise
            logger.warning(
                "Existing-question lookup lost its MySQL connection; retrying (%s/3): %s",
                attempt + 1,
                exc,
            )
        finally:
            session.close()


QUESTION_TYPE_IDS = {
    "statement": 1,
    "statement_based": 1,
    "statements": 1,
    "matching": 2,
    "matching_type": 2,
    "assertion_reason": 3,
    "assertion_reasoning": 3,
    "assertion": 3,
    "graphs": 4,
    "graph": 4,
    "diagram": 5,
    "diagram_based_question": 5,
    "numericals": 6,
    "numerical": 6,
    "numerical_problem": 6,
    "conceptual": 7,
    "direct": 7,
    "direct_concept_based": 7,
    "single_correct_answer": 7,
}

COGNITIVE_LEVEL_IDS = {
    normalized_key(key): value
    for key, value in cognitive_levels.items()
}
COGNITIVE_LEVEL_IDS.update(
    {
        "understand": 2,
        "understanding": 2,
        "apply": 3,
        "application": 3,
        "analyse": 4,
        "analyze": 4,
        "analysis": 4,
    }
)


def get_question_type_id(value):
    key = normalized_key(value)
    if key not in QUESTION_TYPE_IDS:
        logger.warning("Unknown question_type %r; defaulting to conceptual.", value)
    return QUESTION_TYPE_IDS.get(key, 7)


def get_cognitive_level_id(value):
    key = normalized_key(value)
    if key not in COGNITIVE_LEVEL_IDS:
        logger.warning("Unknown cognitive_level %r; defaulting to understanding.", value)
    return COGNITIVE_LEVEL_IDS.get(key, 2)


def random_cognitive_level_id():
    return random.choice([1, 2, 3, 4, 5, 6])


def difficulty_sequence_for_count(count):
    count = max(0, int(count))
    if count == 0:
        return []

    ratios = [(1, 0.3), (2, 0.3), (3, 0.4)]
    counts = {difficulty: int(count * ratio) for difficulty, ratio in ratios}
    assigned = sum(counts.values())

    remainders = sorted(
        (
            (count * ratio - counts[difficulty], difficulty)
            for difficulty, ratio in ratios
        ),
        reverse=True,
    )
    for _, difficulty in remainders[: count - assigned]:
        counts[difficulty] += 1

    sequence = (
        [1] * counts[1] +
        [2] * counts[2] +
        [3] * counts[3]
    )
    random.shuffle(sequence)
    return sequence


def parse_estimated_time(value):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"\d+(?:\.\d+)?", str(value))
    return float(match.group(0)) if match else None


def estimated_time_or_default(value, default=1.0):
    return parse_estimated_time(value) or default


def time_required_or_default(value, default=1):
    parsed = estimated_time_or_default(value, default)
    return max(1, int(round(parsed)))


def to_db_blob(value):
    if value is None:
        return b""
    if isinstance(value, bytes):
        return value
    return fix_latex_control_sequences(value).encode("utf-8")


def fix_latex_control_sequences(value):
    text_value = str(value)
    replacements = {
        "\x0crac": r"\frac",
        "\text": r"\text",
        "\times": r"\times",
        "\theta": r"\theta",
        "\tan": r"\tan",
        "\triangle": r"\triangle",
        "\to": r"\to",
    }
    for broken, fixed in replacements.items():
        text_value = text_value.replace(broken, fixed)
    return text_value


def score_value(entry, *keys, default=0):
    value = entry.get("scores", {})
    for key in keys:
        if not isinstance(value, dict):
            return default
        value = value.get(key, default)
    return value if isinstance(value, (int, float)) else default


def get_correct_option_index(correct_answer, options):
    correct_answer_raw = str(correct_answer).strip()
    options_raw = [str(opt).strip() for opt in options]
    matches = [index for index, option in enumerate(options_raw) if option == correct_answer_raw]
    if len(matches) != 1:
        raise ValueError(
            f"Correct answer must exactly match one unique option; got {correct_answer_raw!r} "
            f"for options {options_raw!r}"
        )
    return matches[0] + 1

def get_session():
    """Creates and returns a new database session."""
    Session = sessionmaker(bind=engine)
    return Session()


def ensure_vr_questions_auto_increment(session, start_value=513865):
    """Set the next vr_questions id floor without overriding existing higher ids."""
    start_value = int(start_value)
    session.execute(text(f"ALTER TABLE vr_questions AUTO_INCREMENT = {start_value}"))


def ensure_vr_recent_update_table(session):
    session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS vr_recent_update (
                sno INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                ques_id INT NOT NULL,
                uuid VARCHAR(200) NULL,
                topic_id INT NOT NULL,
                correction_count INT NOT NULL DEFAULT 0,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                KEY idx_vr_recent_update_ques_id (ques_id),
                KEY idx_vr_recent_update_topic_id (topic_id)
            )
            """
        )
    )


async def get_session_3():
    """Creates and returns a new database session."""
    async_session_factory = sessionmaker(
    bind=engine3,
    expire_on_commit=False,
    class_=AsyncSession)
    return async_session_factory()

# Create session factory


# @retry_on_failure
# def add_mcq_data(all_data,selected_subject, selected_chapter, selected_input, difficulty):
#     "New generated questions are inserted"
#     # Create a session
#     session = get_session()
    
#     try:        
#         topic_id, subject_id, chapter_id = fetch_topic_details(session, selected_input)
#         # Determine the correct option number based on the correct answer
         
#         # Process data in batches
#         # Insert the data into the database
#         for entry in all_data:
#             try:
#                 correct_answer = entry['correct_answer']
#                 correct_opt = entry['options'].index(correct_answer) + 1
#                 difficulty_calibration_scores = [entry['scores']["difficulty_calibration"]["time_requirement"],entry['scores']["difficulty_calibration"]["concept_integration"]]
#                 individual_scores = [entry['scores']["content_accuracy"],entry['scores']["question_construction"],entry['scores']["subject_specific_criteria"],entry['scores']["cognitive_level_assessment"],entry['scores']["discrimination_power"]]+difficulty_calibration_scores
                
#                 # Calculate each scaled score separately
#                 time_requirement_scaled = scale_score(entry['scores']["difficulty_calibration"]["time_requirement"])
#                 step_complexity_scaled = 0 #scale_score(entry['scores']["difficulty_calibration"]["step_complexity"])
#                 concept_integration_scaled = scale_score(entry['scores']["difficulty_calibration"]["concept_integration"])
#                 reasoning_depth_scaled = 0 #scale_score(entry['scores']["difficulty_calibration"]["reasoning_depth"])

#                 # Calculate the average of the scaled scores
#                 average_score = (time_requirement_scaled + step_complexity_scaled + concept_integration_scaled + reasoning_depth_scaled) / 2


#                 # mcq = MCQData(
#                 mcq = MCQData_prep(
#                     question=entry['question'],
#                     correct_opt=correct_opt,
#                     option_a=entry['options'][0],  # First option
#                     option_b=entry['options'][1],  # Second option
#                     option_c=entry['options'][2],  # Third option
#                     option_d=entry['options'][3],  # Fourth option
#                     answer_desc=entry['explanation'],
#                     difficulty=difficulty_level[difficulty.lower()],
#                     question_type=question_types[entry["question_type"]], #"single correct answer",
#                     keywords=entry['concepts'],
#                     cognitive_level=cognitive_levels[entry["cognitive_level"].lower()],
#                     t_id=topic_id,  # Insert the topic_id (s_no)
#                     s_id=subject_id,  # Insert the subject_id (s_id)
#                     c_id=chapter_id, # Insert the chapter_id (c_id)
#                     estimated_time=entry["estimated_time"],
#                     # Insert individual scores
                    
#                     content_accuracy=entry['scores']["content_accuracy"],
#                     question_construction=entry['scores']["question_construction"],
#                     subject_specific_criteria=entry['scores']["subject_specific_criteria"],
#                     cognitive_level_assessment=entry['scores']["cognitive_level_assessment"],
#                     discrimination_power=entry['scores']["discrimination_power"],
#                     difficulty_calibration=sum(difficulty_calibration_scores),
#                     time_requirement= entry['scores']["difficulty_calibration"]["time_requirement"],
#                     step_complexity= 0, # entry['scores']["difficulty_calibration"]["step_complexity"],
#                     concept_integration= entry['scores']["difficulty_calibration"]["concept_integration"],
#                     reasoning_depth= 0 ,# entry['scores']["difficulty_calibration"]["reasoning_depth"],
                    

#                     #to keep it responsibly , we need to addanother funtio that imitates this function to not dirupt the flow but currently there is not other w
#                     #if only there was a line exosting of the last written line 
#                     # Apply the scaling to each score
#                     #erase anby content to its original follicular form and then apply the score and then add one 
#                     #take another naem and start 
#                     time_requirement_scaled = time_requirement_scaled,
#                     step_complexity_scaled = step_complexity_scaled,
#                     concept_integration_scaled = concept_integration_scaled,
#                     reasoning_depth_scaled = reasoning_depth_scaled,
#                     difficulty_scaled = average_score,
                    
#                     QC = entry["QC"],
#                     recommendations=entry['recommendations'],
#                     category_scores=entry['categoryScores'],

#                     content_accuracy_details=entry['categoryScores']['contentAccuracy'] if 'contentAccuracy' in entry['categoryScores'] else None,
#                     question_construction_details=entry['categoryScores']['question_construction'] if 'question_construction' in entry['categoryScores'] else None,
#                     subject_specific_details=entry['categoryScores']['subject_specific_criteria'] if 'subject_specific_criteria' in entry['categoryScores'] else None,
#                     difficulty_calibration_details=entry['categoryScores']['difficulty_calibration'] if 'difficulty_calibration' in entry['categoryScores'] else None,
#                     discrimination_power_details=entry['categoryScores']['discrimination_power'] if 'discrimination_power' in entry['categoryScores'] else None,
#                     violations=entry["violations"],
#                     # Sum all individual score
#                     total_score = sum(individual_scores) * difficulty,
#                     question_origin=1 )
#                 session.add(mcq)
#             except Exception as e:
#                     # Log the error for debugging purposes
#                     print(f"Error inserting entry: {e}")
#                     # Optionally continue to next entry
#                     continue
            
#             # Commit the transaction after each batch
#             session.commit()
#             logger.info(f"Committed batch of {len(all_data)} records.")
    
#     except pymysql.MySQLError as e:
#         # Rollback in case of a MySQL error
#         session.rollback()
#         logger.error(f"MySQL error occurred: {e}")
#         raise  # Trigger retry
    
#     except Exception as e:
#         # Handle other exceptions
#         session.rollback()
#         logger.error(f"An error occurred: {e}")
#         raise
    
#     finally:
#         # Ensure the session is closed
#         session.close()
#         logger.info("Session closed.")

#k_code for cbse top up of topic wise questions

@retry_on_failure
def add_mcq_data(all_data, payload):
    """
    Insert generated questions using payload values only.
    No DB fetch for topic / subject / chapter.
    """

    session = get_session()

    try:
        # Required payload fields
        subject_id = payload.get("vr_subject_id", payload.get("s_id"))
        chapter_id = payload.get("vr_chapter_id", payload.get("c_id"))
        topic_id = payload.get("vr_topic_id", payload.get("t_id"))
        required_values = {
            "vr_subject_id": subject_id,
            "vr_chapter_id": chapter_id,
            "vr_topic_id": topic_id,
            "difficulty": payload.get("difficulty"),
            "number_of_questions": payload.get("number_of_questions"),
        }
        missing_fields = [field for field, value in required_values.items() if value in [None, ""]]

        if missing_fields:
            raise ValueError(f"Missing required payload fields: {', '.join(missing_fields)}")

        subject_id = int(subject_id)
        chapter_id = int(chapter_id)
        topic_id = int(topic_id)
        vr_streams = str(payload.get("vr_streams") or payload.get("stream") or "0")
        number_of_questions = int(payload["number_of_questions"])
        ensure_vr_questions_auto_increment(session, payload.get("vr_ques_id_start", 513865))
        ensure_vr_recent_update_table(session)
        # difficulty mapping confirmed by you
        difficulty_map = {
            "easy": 1,
            "medium": 2,
            "intermediate": 2,
            "hard": 3,
            "difficult": 3
        }

        # Safety: if generated questions count differs from payload count,
        # adjust according to actual data length
        actual_count = len(all_data)
        requested_difficulty = normalized_key(payload["difficulty"])
        if requested_difficulty not in difficulty_map:
            raise ValueError(f"Unsupported difficulty: {payload['difficulty']!r}")
        allow_concept_variants = bool(payload.get("allow_concept_variants"))
        existing_signatures, _ = fetch_existing_mcq_signatures(chapter_id, topic_id)
        # Continue the A/B/C/D cycle from questions already stored for this
        # topic, so separate Easy/Medium/Hard insert lanes do not all restart
        # with option A.
        option_rotation_offset = int(
            session.query(func.count(Topall_Data.vr_ques_id)).filter(
                Topall_Data.vr_chapter_id == chapter_id,
                Topall_Data.vr_topic_id == topic_id,
            ).scalar() or 0
        ) % 4

        inserted_count = 0
        skipped_entries = []

        for index, entry in enumerate(all_data):
            try:
                ensure_db_options(entry)
                # Use the number of successfully prepared rows so every stored
                # batch cycles its correct option through A, B, C, and D.
                rotate_correct_option(entry, option_rotation_offset + inserted_count)
                entry_difficulty = (
                    normalized_key(entry.get("difficulty"))
                    if payload.get("use_item_difficulty")
                    else requested_difficulty
                )
                if entry_difficulty not in difficulty_map:
                    raise ValueError(f"Unsupported item difficulty: {entry.get('difficulty')!r}")
                row_difficulty = difficulty_map[entry_difficulty]
                validation_errors = validate_mcq(entry, expected_difficulty=entry_difficulty)
                if validation_errors:
                    raise ValueError("; ".join(validation_errors))
                option_texts = [str(option or "").strip().lower() for option in entry.get("options", [])[:4]]
                invalid_options = {"", "#", "none", "null", "nan"}
                if (
                    len(option_texts) != 4
                    or any(option in invalid_options for option in option_texts)
                    or len(set(option_texts)) < 4
                ):
                    skipped_entries.append({"index": index, "error": "Missing or duplicate options inside generated MCQ."})
                    logger.warning("Skipping MCQ with missing or duplicate options at index %s for topic_id %s.", index, topic_id)
                    continue
                entry_signature = mcq_signature_from_entry(entry)
                entry_question_signature = question_signature_from_entry(entry)
                entry_exact_question_signature = question_signature_from_text(entry["question"])
                if entry_signature in existing_signatures:
                    skipped_entries.append({"index": index, "error": "Duplicate MCQ already exists for this chapter/topic."})
                    logger.warning("Skipping duplicate MCQ at index %s for topic_id %s.", index, topic_id)
                    continue
                if allow_concept_variants:
                    # The exact-count full-PDF workflow intentionally permits
                    # different hard applications of one principle.  It still
                    # blocks an identical normalized stem.
                    if entry_exact_question_signature in existing_signatures:
                        skipped_entries.append({"index": index, "error": "Exact duplicate question stem already exists for this chapter/topic."})
                        logger.warning("Skipping exact duplicate MCQ at index %s for topic_id %s.", index, topic_id)
                        continue
                elif entry_question_signature in existing_signatures:
                    skipped_entries.append({"index": index, "error": "Duplicate question stem already exists for this chapter/topic."})
                    logger.warning("Skipping duplicate question stem at index %s for topic_id %s.", index, topic_id)
                    continue
                correct_answer = entry["correct_answer"]
                correct_opt = str(get_correct_option_index(correct_answer, entry["options"]))

                difficulty_calibration_scores = [
                    score_value(entry, "difficulty_calibration", "time_requirement"),
                    score_value(entry, "difficulty_calibration", "concept_integration")
                ]

                individual_scores = [
                    score_value(entry, "content_accuracy"),
                    score_value(entry, "question_construction"),
                    score_value(entry, "subject_specific_criteria"),
                    score_value(entry, "cognitive_level_assessment"),
                    score_value(entry, "discrimination_power")
                ] + difficulty_calibration_scores

                time_requirement_scaled = scale_score(
                    score_value(entry, "difficulty_calibration", "time_requirement")
                )
                step_complexity_scaled = 0
                concept_integration_scaled = scale_score(
                    score_value(entry, "difficulty_calibration", "concept_integration")
                )
                reasoning_depth_scaled = 0

                average_score = (
                    time_requirement_scaled +
                    step_complexity_scaled +
                    concept_integration_scaled +
                    reasoning_depth_scaled
                ) / 2

                row_cognitive_level = (
                    get_cognitive_level_id(entry.get("cognitive_level"))
                    if payload.get("use_item_cognitive_level")
                    else random_cognitive_level_id()
                )
                row_time_required = time_required_or_default(entry.get("estimated_time"))

                mcq = Topall_Data(
                    vr_subject_id=subject_id,
                    vr_chapter_id=chapter_id,
                    vr_topic_id=topic_id,
                    vr_question=to_db_blob(entry["question"]),
                    vr_quesimage="#",
                    vr_difficulty=str(row_difficulty),
                    vr_optionA=to_db_blob(entry["options"][0]),
                    vr_optA_img="#",
                    vr_optionB=to_db_blob(entry["options"][1]),
                    vr_optB_img="#",
                    vr_optionC=to_db_blob(entry["options"][2]),
                    vr_optC_img="#",
                    vr_optionD=to_db_blob(entry["options"][3]),
                    vr_optD_img="#",
                    vr_crctoption=correct_opt,
                    vr_ansdesc=to_db_blob(entry["explanation"]),
                    vr_ansdesc_img="#",
                    vr_operator="0",
                    vr_faculty1=0,
                    vr_faculty2=0,
                    vr_correction_count=0,
                    vr_approved=0,
                    vr_unapproved=0,
                    vr_streams=vr_streams,
                    vr_deleted=0,
                    vr_integer_type=0,
                    vr_ques_type=7,
                    vr_ins_id=0,
                    vr_qc_status=0,
                    vr_qc_user="None",
                    vr_status=1,
                    uuid=str(uuid_lib.uuid4()),
                    vr_duplicates=0,
                    is_ncert=1,
                    vr_ai_ques_id=0
                )

                session.add(mcq)
                session.flush()
                session.add(
                    QuestionLevel(
                        vr_ques_id=mcq.vr_ques_id,
                        cognitive_level=row_cognitive_level,
                        time_required=row_time_required,
                    )
                )
                inserted_count += 1
                existing_signatures.add(entry_signature)
                existing_signatures.add(entry_question_signature)
                existing_signatures.add(entry_exact_question_signature)

            except Exception as e:
                skipped_entries.append({"index": index, "error": str(e)})
                logger.error(f"Skipping entry at index {index}: {e}")
                continue

        # commit once after all rows
        if not inserted_count:
            raise ValueError(f"No valid rows to insert. Skipped entries: {skipped_entries[:5]}")
        if payload.get("require_exact_count") and inserted_count != actual_count:
            raise ValueError(
                f"Exact-count insert rejected: expected {actual_count} valid rows, "
                f"but only {inserted_count} passed. No rows were committed. "
                f"Skipped entries: {skipped_entries[:5]}"
            )

        session.commit()
        logger.info(f"Committed {inserted_count} records successfully. Skipped {len(skipped_entries)} records.")
        return inserted_count

    except pymysql.MySQLError as e:
        session.rollback()
        logger.error(f"MySQL error occurred: {e}")
        raise

    except Exception as e:
        session.rollback()
        logger.error(f"An error occurred: {e}")
        raise

    finally:
        session.close()
        logger.info("Session closed.")
