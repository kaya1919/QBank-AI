# Import FastAPI from the fastapi module
from fastapi import HTTPException,Request,Response
from backend.question_banks_cbse.question_bank import question_bank_generator, k_question_banks_cbse
from backend.question_banks_cbse.question_bank_variation import bulk_question_bank_generator_variation
from backend.question_banks_cbse.question_explanation import question_explanation_generator,question_tagger,questions_QC,questions_choices_regenerate,question_tagger_topall
from backend.question_banks_cbse.classes import QuestionBankRequest
from backend.question_banks_cbse.classes import slug_data, bulk_question_bank_request
from seo.app import generate_slug,generate_desc
from backend.question_banks_cbse.topwall_questions import topwall_tag
from backend.question_banks_cbse.cbse_run_logger import cbse_run_logger
from backend.question_banks_cbse.grammar.engine import generate_grammar_question_bank
from backend.question_banks_cbse.grammar.schemas import GrammarQuestionBankRequest
from fastapi import APIRouter, HTTPException

router = APIRouter()


@router.post("/grammar_question_bank")
async def grammar_question_bank(request: GrammarQuestionBankRequest, response: Response):
    """Generate grade-scoped grammar MCQs without using PDF or vision paths."""
    try:
        all_data, token_totals, stored_count, result_report = (
            await generate_grammar_question_bank(request)
        )
        if not result_report or result_report[0].get("status") not in {"complete", "partial_complete"}:
            response.status_code = 422
        return {
            "All Data": all_data,
            "Token Totals": token_totals,
            "No of Mcqs": stored_count,
            "Result Report": result_report,
        }
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Grammar question generation failed") from exc



# CBSE question bank
@router.post("/cbse_question_bank")
async def question_bank(selected_subject,selected_chapter,selected_input, difficulty, No):
    try:    
        response,tokens,count =await question_bank_generator(selected_subject,selected_input, difficulty, int(No))
        return {"tokens":tokens,"No of Mcqs":count,"response": response}
    except Exception as e:
        print(f"Error occurred: {e}")
        response.status_code = 422
        return {
            "All Data": [],
            "Token Totals": {},
            "Result Report": [{
                "status": "generation_error",
                "error": str(e),
                "statement": "Question generation stopped before questions could be created. Check PDF extraction and vision-model configuration.",
            }],
        }


# Loop CBSE question bank
@router.post("/loop_cbse_question_bank")
async def loop_question_bank(request: bulk_question_bank_request, response: Response):
    run_id = cbse_run_logger.new_run_id()
    run_timer = cbse_run_logger.new_timer()
    run_start_timestamp = cbse_run_logger.now_iso()
    cbse_run_logger.log_run_start(
        run_id=run_id,
        subject_name=request.subject_name,
        chapter_name=request.chapter_name,
        topic_name=request.topic_name,
        number_of_questions=request.number_of_questions,
        start_timestamp=run_start_timestamp,
    )
    try:    
        if request.chapter_name.strip().casefold() == "grammar":
            grammar_request = GrammarQuestionBankRequest(**request.model_dump())
            all_data, token_totals, len_data, result_report = (
                await generate_grammar_question_bank(grammar_request)
            )
        else:
            all_data, token_totals, len_data, result_report = (
                await k_question_banks_cbse.k_question_bank_generator(request)
            )
        prompt_tokens = int(token_totals.get("total_input_tokens", 0) if token_totals else 0)
        output_tokens = int(token_totals.get("total_output_tokens", 0) if token_totals else 0)
        total_tokens = int(token_totals.get("total_tokens", 0) if token_totals else 0)
        cbse_run_logger.log_api_call(
            run_id=run_id,
            prompt_tokens=prompt_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
        )
        cbse_run_logger.log_run_end(
            run_id=run_id,
            total_prompt_tokens=prompt_tokens,
            total_output_tokens=output_tokens,
            total_tokens=total_tokens,
            start_timer=run_timer,
        )
        if any(
            report.get("status") in {
                "partial_unique_batch_unavailable",
                "question_batch_not_stored",
                "exact_count_unavailable",
                "quality_shortfall",
            }
            for report in result_report
        ):
            response.status_code = 422
        return {
            "All Data": all_data,
            "Token Totals": token_totals,
            "Result Report": result_report,
        }
    except Exception as e:
        print(f"Error occurred: {e}")
        return None
    
    
# CBSE question bank with variation
@router.post("/cbse_question_bank_with_variation")
async def question_bank_variation(selected_subject,selected_chapter,selected_input,difficulty,No,year,question_id,mcq):
    try:
        No = int(No)
        response,tokens =await bulk_question_bank_generator_variation(selected_subject,selected_chapter,selected_input,difficulty,No,year,question_id,mcq)
        return {"tokens":tokens,"No of Mcqs":len(response),"response": response}
    except Exception as e:
        print(f"Error occurred: {e}")
        return None

# CBSE question bank Explanation
@router.post("/cbse_question_bank_explanation")
async def question_bank_explanation(request: Request):
    try:
        body = await request.body()
        body_str = body.decode("utf-8")
        api_call="YES"
        response =await question_explanation_generator(body_str,api_call)
        return {"No of Mcqs":len(response),"response": response}
    except Exception as e:
        print(f"Error occurred: {e}")
        return None

# Question bank tagging
@router.post("/cbse_question_bank_tagging")
async def question_bank_tagger(request: QuestionBankRequest):
    try:
        response =await question_tagger(request)
        return {"No of Mcqs":len(response),"response": response}
    except Exception as e:
        print(f"Error occurred: {e}")
        return None

# Top all Question bank tagging
@router.post("/cbse_topall_question_bank_tagging")
async def question_bank_tagger(request: QuestionBankRequest):
    try:
        response =await question_tagger_topall(request)
        return {"No of Mcqs":len(response),"response": response}
    except Exception as e:
        print(f"Error occurred: {e}")
        return None

# Question bank options regenerate
@router.post("/cbse_question_bank_options")
async def question_bank_options(request: QuestionBankRequest):
    try:
        response,explanation =await questions_choices_regenerate(request)
        return {"response": response,"explanation":explanation}
    except Exception as e:
        print(f"Error occurred: {e}")
        return None

# Question bank QC
@router.post("/cbse_question_bank_qc")
async def question_bank_qc(request: QuestionBankRequest):
    try:
        response =await questions_QC(request)
        return {"response": response}
    except Exception as e:
        print(f"Error occurred: {e}")
        return None

# CBSE TopAll Tagging questions
@router.post("/cbse-topwall-tag-mcqs")
async def topall_mcqs_tagger(request_data: QuestionBankRequest):
    try:
        result = await topwall_tag.topall_question_tagger(request_data)
        return {"result": result}
    except Exception as e:
        print(f"Error occurred: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")

# CBSE Slug generator
@router.post("/cbse_slug")
async def slugs_gen(request: slug_data):
    try:
        response,tokens =await generate_slug(request)
        return {"response": response,"tokens": tokens}
    except Exception as e:
        print(f"Error occurred: {e}")
        return None
    
# CBSE slug description generator
@router.post("/cbse_seo_description")
async def slugs_gen(request: slug_data):
    try:
        response,tokens =await generate_desc(request)
        return {"response": response,"tokens": tokens,"input":request}
    except Exception as e:
        print(f"Error occurred: {e}")
        return None
    
