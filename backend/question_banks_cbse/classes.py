from sqlalchemy import create_engine, Column, Integer, String, Text, JSON,BLOB,ARRAY,Float
from pydantic import BaseModel, model_validator
from sqlalchemy.ext.declarative import declarative_base
from langchain_core.output_parsers import JsonOutputParser
from typing import List, Optional
# Define a base class for the models
Base = declarative_base()

class QuestionBankRequest(BaseModel):
    question: Optional[str] = None
    explanation: Optional[str] = None
    correct_opt: Optional[int] = None
    option_a: Optional[str] = None
    option_b: Optional[str] = None
    option_c: Optional[str] = None
    option_d: Optional[str] = None
    difficulty: Optional[int] = None
    question_type: Optional[int] = None
    question_id: Optional[int] = None
    t_id: Optional[int] = None
    s_id: Optional[int] = None
    c_id: Optional[int] = None
    image_url: Optional[str] = None

class slug_data(BaseModel):
    question_id: Optional[int] = None
    question: Optional[str] = None
    topic: Optional[str] = None
    chapter: Optional[str] = None
    subject: Optional[str] = None

class bulk_question_bank_request(BaseModel):
    grade: Optional[int] = None
    stream: Optional[str] = None
    vr_streams: Optional[str] = None
    subject_name: Optional[str] = None
    vr_subject: Optional[str] = None
    s_id: Optional[int] = None
    vr_subject_id: Optional[int] = None
    chapter_name: str
    c_id: Optional[int] = None
    vr_chapter_id: Optional[int] = None
    topic_name: list[str]
    t_id: Optional[int] = None
    vr_topic_id: Optional[int] = None
    difficulty: str
    cognitive_level: str
    number_of_questions: int
    # Grammar requests are dispatched through this existing bulk endpoint.
    # Keep validated grammar MCQs when a different slot cannot be completed;
    # callers can still explicitly request atomic behaviour with false.
    allow_partial: bool = True
    year: int | None = None
    pdf_name: Optional[str] = None
    pdf_paths: Optional[List[str]] = None
    vr_ques_id_start: Optional[int] = 513865

    @model_validator(mode="after")
    def normalize_payload_aliases(self):
        if not self.stream:
            self.stream = self.vr_streams
        if not self.subject_name:
            self.subject_name = self.vr_subject
        if self.stream is None:
            raise ValueError("stream or vr_streams is required")
        if self.subject_name is None:
            raise ValueError("subject_name or vr_subject is required")
        return self

class Topics(Base):
    __tablename__ = 'topics'
    
    s_no = Column(Integer, primary_key=True, autoincrement=True)  # Topic ID
    t_name = Column(Text, nullable=False)
    s_id = Column(Integer, nullable=False)  # Subject ID
    c_id = Column(Integer, nullable=False)  # Chapter ID

from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import Integer, String
class explanation(Base):
    __tablename__ = 'ai_questions_qc'
    #__tablename__ = 'ai_questions'
    __table_args__ = {'extend_existing': True}
    s_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    option_a: Mapped[str] = mapped_column(String)
    option_b: Mapped[str] = mapped_column(String)
    option_c: Mapped[str] = mapped_column(String)
    option_d: Mapped[str] = mapped_column(String)
    correct_opt: Mapped[int] = mapped_column(Integer)
    answer_desc: Mapped[str] = mapped_column(String)


class slug(Base):
    __tablename__ = 'ai_questions'
    __table_args__ = {'extend_existing': True}
    s_no = Column(Integer, primary_key=True)
    slug = Column(Text, nullable=False)
    title = Column(Text, nullable=False)
    description = Column(Text, nullable=False)

class qc(Base):
    __tablename__ = 'ai_questions_qc'
    #__tablename__ = 'ai_questions'
    __table_args__ = {'extend_existing': True}
    s_no = Column(Integer, primary_key=True)
    result = Column(Integer, nullable=True)
    reason = Column(Text, nullable=True)

class MCQData(Base):
    __tablename__ = 'ai_questions' # ai_questions_variations
    #__tablename__ = 'ai_questions_qc'
    __table_args__ = {'extend_existing': True}
    s_no = Column(Integer, primary_key=True, autoincrement=True)
    question = Column(Text, nullable=False)
    correct_opt = Column(String(255), nullable=False)
    option_a = Column(Text, nullable=False)  # Option A
    option_b = Column(Text, nullable=False)  # Option B
    option_c = Column(Text, nullable=False)  # Option C
    option_d = Column(Text, nullable=False)  # Option D
    answer_desc = Column(Text, nullable=False)
    difficulty = Column(Integer, nullable=False)
    question_type = Column(Integer, nullable=False)
    t_id = Column(Integer, nullable=False)  # Topic ID
    s_id = Column(Integer, nullable=False)  # Subject ID
    c_id = Column(Integer, nullable=False)  # Chapter ID
    cognitive_level=Column(Integer, nullable=False)
    keywords = Column(Text, nullable=True)
    total_score=Column(Float, nullable=False)
     # New columns for each score
    content_accuracy = Column(Float, nullable=True)
    question_construction = Column(Float, nullable=True)
    subject_specific_criteria = Column(Float, nullable=True)
    cognitive_level_assessment = Column(Float, nullable=True)
    difficulty_calibration = Column(Float, nullable=True)
    discrimination_power = Column(Float, nullable=True)
    time_requirement = Column(Float, nullable=True)
    step_complexity = Column(Float, nullable=True)
    concept_integration = Column(Float, nullable=True)
    reasoning_depth = Column(Float, nullable=True)
    # scaled scored 
    time_requirement_scaled = Column(Float, nullable=True)
    step_complexity_scaled = Column(Float, nullable=True)
    concept_integration_scaled = Column(Float, nullable=True)
    reasoning_depth_scaled = Column(Float, nullable=True)
    difficulty_scaled = Column(Float, nullable=True)
    estimated_time=Column(Float, nullable=True)
    
    QC = Column(Text, nullable=False)
    violations = Column(JSON, nullable=True)
    
    recommendations = Column(JSON, nullable=True)
    category_scores = Column(JSON, nullable=True)

    # Detailed Score Breakdown for Categories
    content_accuracy_details = Column(JSON, nullable=True)
    question_construction_details = Column(JSON, nullable=True)
    subject_specific_details = Column(JSON, nullable=True)
    difficulty_calibration_details = Column(JSON, nullable=True)
    discrimination_power_details = Column(JSON, nullable=True)
    # New Version control
    original_question_id=Column(Text, nullable=True)
    variation_type=Column(Text, nullable=True)
    change_log=Column(Text, nullable=True)
    question_origin=Column(Integer, nullable=False) 
    year=Column(Integer, nullable=False) 

class MCQData_prep(Base):
    __tablename__ = 'ai_questions_cbse'
    __table_args__ = {'extend_existing': True}

    s_no = Column(Integer, primary_key=True, autoincrement=True)
    question = Column(Text, nullable=False)
    correct_opt = Column(String(255), nullable=False)
    option_a = Column(Text, nullable=False)  # Option A
    option_b = Column(Text, nullable=False)  # Option B
    option_c = Column(Text, nullable=False)  # Option C
    option_d = Column(Text, nullable=False)  # Option D
    answer_desc = Column(Text, nullable=False)
    difficulty = Column(Integer, nullable=False)
    question_type = Column(Integer, nullable=False)
    t_id = Column(Integer, nullable=False)  # Topic ID
    s_id = Column(Integer, nullable=False)  # Subject ID
    c_id = Column(Integer, nullable=False)  # Chapter ID
    cognitive_level=Column(Integer, nullable=False)
    keywords = Column(Text, nullable=True)
    total_score=Column(Float, nullable=False)
     # New columns for each score
    content_accuracy = Column(Float, nullable=True)
    question_construction = Column(Float, nullable=True)
    subject_specific_criteria = Column(Float, nullable=True)
    cognitive_level_assessment = Column(Float, nullable=True)
    difficulty_calibration = Column(Float, nullable=True)
    discrimination_power = Column(Float, nullable=True)
    time_requirement = Column(Float, nullable=True)
    step_complexity = Column(Float, nullable=True)
    concept_integration = Column(Float, nullable=True)
    reasoning_depth = Column(Float, nullable=True)
    # scaled scored 
    time_requirement_scaled = Column(Float, nullable=True)
    step_complexity_scaled = Column(Float, nullable=True)
    concept_integration_scaled = Column(Float, nullable=True)
    reasoning_depth_scaled = Column(Float, nullable=True)
    difficulty_scaled = Column(Float, nullable=True)
    estimated_time=Column(Float, nullable=True)
    
    QC = Column(Text, nullable=False)
    violations = Column(JSON, nullable=True)
    
    recommendations = Column(JSON, nullable=True)
    category_scores = Column(JSON, nullable=True)

    # Detailed Score Breakdown for Categories
    content_accuracy_details = Column(JSON, nullable=True)
    question_construction_details = Column(JSON, nullable=True)
    subject_specific_details = Column(JSON, nullable=True)
    difficulty_calibration_details = Column(JSON, nullable=True)
    discrimination_power_details = Column(JSON, nullable=True)
    # New Version control
    original_question_id=Column(Text, nullable=True)
    variation_type=Column(Text, nullable=True)
    change_log=Column(Text, nullable=True)
    question_origin=Column(Integer, nullable=False) 
    year=Column(Integer, nullable=True) 

class Topall_Data(Base):
    __tablename__ = 'vr_questions' 
    vr_ques_id = Column(Integer, primary_key=True, autoincrement=True)
    vr_subject_id = Column(Integer, nullable=False)
    vr_chapter_id = Column(Integer, nullable=False)
    vr_topic_id = Column(Integer, nullable=False)
    vr_question = Column(BLOB, nullable=False)
    vr_quesimage = Column(String(1000), nullable=False, default="#")
    vr_difficulty = Column(String(1000), nullable=False)
    vr_optionA = Column(BLOB, nullable=False)
    vr_optA_img = Column(String(1000), nullable=False, default="#")
    vr_optionB = Column(BLOB, nullable=False)
    vr_optB_img = Column(String(1000), nullable=False, default="#")
    vr_optionC = Column(BLOB, nullable=False)
    vr_optC_img = Column(String(3000), nullable=False, default="#")
    vr_optionD = Column(BLOB, nullable=False)
    vr_optD_img = Column(String(1000), nullable=False, default="#")
    vr_crctoption = Column(String(1000), nullable=False)
    vr_ansdesc = Column(BLOB, nullable=False)
    vr_ansdesc_img = Column(String(1000), nullable=False, default="#")
    vr_operator = Column(String(250), nullable=False, default="0")
    vr_faculty1 = Column(Integer, nullable=False, default=0)
    vr_faculty2 = Column(Integer, nullable=False, default=0)
    vr_correction_count = Column(Integer, nullable=False, default=0)
    vr_approved = Column(Integer, nullable=False, default=0)
    vr_unapproved = Column(Integer, nullable=False, default=0)
    vr_streams = Column(String(200), nullable=False, default="0")
    vr_deleted = Column(Integer, nullable=False, default=0)
    vr_integer_type = Column(Integer, nullable=False, default=0)
    vr_ques_type = Column(Integer, nullable=False)
    vr_ins_id = Column(Integer, nullable=False, default=0)
    vr_qc_status = Column(Integer, nullable=False, default=0)
    vr_qc_user = Column(String(200), nullable=False, default="None")
    vr_status = Column(Integer, nullable=False, default=1)
    uuid = Column(String(200), nullable=True)
    vr_duplicates = Column(Integer, nullable=False, default=0)
    is_ncert = Column(Integer, nullable=False, default=1)
    vr_previous_info = Column(Text, nullable=True)
    vr_ai_ques_id = Column(Integer, nullable=False, default=0)
    # vr_questions in DATABASE_URL_9 does not currently have cognitive_level or estimated_time columns.
    #keywords = Column(Text, nullable=True)


class QuestionLevel(Base):
    __tablename__ = 'vr_question_levels'
    __table_args__ = {'extend_existing': True}

    vr_sno = Column(Integer, primary_key=True, autoincrement=True)
    vr_ques_id = Column(Integer, nullable=False)
    cognitive_level = Column(Integer, nullable=True)
    time_required = Column(Integer, nullable=True)


# Options parser
class options(BaseModel):
    solution: Optional[str] = None
    correct_answer: Optional[str] = None
    options: Optional[List[str]] = None
options_parser = JsonOutputParser(pydantic_object=options)


# QC result parser
class options(BaseModel):
    result: Optional[str] = None
    reason: Optional[str] = None

result_parser = JsonOutputParser(pydantic_object=options)

class expl_parse(BaseModel):
    explanation: Optional[str] = None

explanation_parser = JsonOutputParser(pydantic_object=expl_parse)


class tagging_parse(BaseModel):
    concepts: Optional[str] = None
    cognitive_level: Optional[str] = None
    question_type: Optional[str] = None


question_type_parser = JsonOutputParser(pydantic_object=tagging_parse)
