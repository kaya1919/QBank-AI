import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from backend.question_banks_cbse.grammar.engine import (
    GRAMMAR_MAX_TOTAL_TOKENS,
    _GrammarRunDiagnostics,
    _approved_exemplar_candidate,
    _enforce_independent_review,
    _final_grammar_audit,
    _normalise_option_assessment_order,
    _sanitize_grammar_mcqs,
    generate_grammar_question_bank,
)
from backend.question_banks_cbse.grammar.planner import (
    build_plan,
    canonical_exemplar_format,
    difficulty_counts,
    plan_summary,
)
from backend.question_banks_cbse.grammar.rule_bank import resolve_topic, rule_map
from backend.question_banks_cbse.grammar.schemas import GrammarQuestionBankRequest
from backend.question_banks_cbse.grammar.validators import (
    grammar_reasoning_signature,
    validate_grammar_candidate,
)
from backend.question_banks_cbse.db import rotate_correct_option
from backend.question_banks_cbse.question_bank import _frontend_plain_text
from backend.question_banks_cbse.classes import bulk_question_bank_request
from backend.question_banks_cbse.routes import loop_question_bank
from fastapi import Response


def grammar_request(count=90):
    return GrammarQuestionBankRequest(
        vr_streams="9",
        vr_subject="6TH ENGLISH",
        vr_subject_id=36,
        chapter_name="Grammar",
        vr_chapter_id=1099,
        topic_name=["VERBS / ACTION WORDS"],
        vr_topic_id=13595,
        difficulty="medium",
        cognitive_level="understanding",
        number_of_questions=count,
    )


async def pass_final_audit(_llm, _bank, _topic, candidates, _prior, _diagnostics, _attempt):
    return candidates, {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}


class GrammarSchemaTests(unittest.TestCase):
    def test_existing_payload_resolves_grade_and_ids(self):
        request = grammar_request()
        self.assertEqual(request.grade, 6)
        self.assertEqual(request.subject_name, "6TH ENGLISH")
        self.assertEqual(request.s_id, 36)
        self.assertEqual(request.c_id, 1099)
        self.assertEqual(request.t_id, 13595)

    def test_partial_storage_is_the_grammar_default_but_atomic_is_available(self):
        request = grammar_request(5)
        self.assertTrue(request.allow_partial)
        atomic = GrammarQuestionBankRequest(**{**request.model_dump(), "allow_partial": False})
        self.assertFalse(atomic.allow_partial)

    def test_only_one_topic_is_accepted_until_each_topic_has_its_own_id(self):
        payload = grammar_request().model_dump()
        payload["topic_name"] = ["VERBS / ACTION WORDS", "ARTICLES"]
        with self.assertRaisesRegex(ValueError, "exactly one topic"):
            GrammarQuestionBankRequest(**payload)

    def test_grammar_sanitiser_preserves_and_normalises_visible_blank(self):
        item = _sanitize_grammar_mcqs([{"question": r"Riya \_\_\_ to school."}])[0]
        self.assertEqual(item["question"], "Riya ___ to school.")

    def test_safe_option_assessment_permutation_is_reordered(self):
        item = {
            "options": ["walks", "walk", "walking", "walked"],
            "option_assessments": [
                {"option": "walking", "is_correct": False, "reason": "Needs an auxiliary."},
                {"option": "walks", "is_correct": True, "reason": "Agrees with one subject."},
                {"option": "walked", "is_correct": False, "reason": "Past tense."},
                {"option": "walk", "is_correct": False, "reason": "Base form."},
            ],
        }
        result = _normalise_option_assessment_order(item)
        self.assertEqual(
            [assessment["option"] for assessment in result["option_assessments"]],
            result["options"],
        )


class GrammarPlannerTests(unittest.TestCase):
    def setUp(self):
        self.bank, self.topic = resolve_topic(6, "VERBS / ACTION WORDS")

    def test_ninety_questions_are_split_equally(self):
        plan = build_plan(self.topic, 90)
        summary = plan_summary(plan)
        self.assertEqual(summary["difficulty"], {"medium": 45, "hard": 45})

    def test_odd_total_has_only_one_question_difference(self):
        self.assertEqual(difficulty_counts(9), {"medium": 5, "hard": 4})

    def test_plan_mixes_all_supported_cognitive_levels_and_formats(self):
        plan = build_plan(self.topic, 90)
        levels = {slot["cognitive_level"] for slot in plan}
        self.assertEqual(levels, {"understanding", "applying", "analyzing", "evaluating"})
        self.assertNotIn("remembering", levels)
        self.assertGreaterEqual(len({slot["question_format"] for slot in plan}), 3)
        self.assertGreaterEqual(len({slot["grammar_rule_id"] for slot in plan}), 3)
        self.assertTrue({slot["grammar_rule_id"] for slot in plan} <= set(rule_map(self.topic)))
        self.assertGreaterEqual(len({slot["reasoning_pattern"] for slot in plan}), 4)

    def test_rule_bank_uses_indian_english(self):
        self.assertEqual(self.bank["english_variety"], "en-IN")
        self.assertEqual(self.bank["spelling_convention"], "British")

    def test_rule_bank_records_the_offline_foundation_and_coverage_gaps(self):
        self.assertTrue(self.bank["foundation_sources"])
        self.assertEqual(len(self.bank["foundation_units"]), 8)
        self.assertIn("Verbs / Action Words", self.bank["foundation_coverage"]["covered"])
        self.assertIn("Reported Speech, Reporting Imperatives and Exclamations", self.bank["foundation_coverage"]["not_covered"])
        self.assertTrue(rule_map(self.topic)["G6-VA-001"]["foundation_scope"])

    def test_all_fifty_keyed_source_exemplars_are_loaded(self):
        self.assertEqual(len(self.topic["exemplars"]), 50)
        self.assertEqual(self.topic["exemplar_source_version"], "grade6_verbs_50_v1")
        self.assertTrue(all(item.get("answer") in {1, 2, 3, 4} for item in self.topic["exemplars"]))

    def test_every_planned_slot_is_grounded_in_a_source_exemplar(self):
        plan = build_plan(self.topic, 90)
        self.assertTrue(all(slot.get("source_exemplar_id") for slot in plan))
        source_by_id = {item["id"]: item for item in self.topic["exemplars"]}
        self.assertTrue(
            all(source_by_id[slot["source_exemplar_id"]]["band"] == slot["difficulty"] for slot in plan)
        )
        self.assertTrue(
            all(source_by_id[slot["source_exemplar_id"]]["rule_id"] == slot["grammar_rule_id"] for slot in plan)
        )

    def test_verb_identification_rule_never_uses_error_format(self):
        plan = build_plan(self.topic, 20)
        self.assertFalse(
            any(
                slot["grammar_rule_id"] == "G6-VA-001"
                and slot["question_format"] == "identify_error"
                for slot in plan
            )
        )

    def test_all_current_topics_use_grounded_medium_hard_plans(self):
        for name in (
            "Nouns", "Pronouns", "Adjectives / Describing Words", "Adverbs",
            "Prepositions", "Conjunctions", "Articles",
        ):
            _bank, topic = resolve_topic(6, name)
            plan = build_plan(topic, 10)
            self.assertEqual(plan_summary(plan)["difficulty"], {"medium": 5, "hard": 5})
            self.assertTrue(all(slot.get("source_exemplar_id") for slot in plan))

    def test_generic_pronoun_mcqs_are_mapped_to_supported_formats(self):
        _bank, topic = resolve_topic(6, "PRONOUNS")
        plan = build_plan(topic, 10)
        exemplars = {item["id"]: item for item in topic["exemplars"]}
        self.assertFalse(
            any(
                slot["difficulty"] == "hard"
                and slot["question_format"] == "fill_in_the_blank"
                for slot in plan
            )
        )
        self.assertTrue(
            all(
                canonical_exemplar_format(exemplars[slot["source_exemplar_id"]])
                == slot["question_format"]
                for slot in plan
            )
        )

    def test_pronoun_plan_uses_cognitive_levels_grounded_by_its_exemplars(self):
        _bank, topic = resolve_topic(6, "PRONOUNS")
        plan = build_plan(topic, 10)
        exemplars = {item["id"]: item for item in topic["exemplars"]}
        self.assertTrue(
            all(
                exemplars[slot["source_exemplar_id"]]["cognitive_level"]
                == slot["cognitive_level"]
                for slot in plan
            )
        )

    def test_approved_exemplar_recovery_candidates_keep_the_slot_contract(self):
        bank, topic = resolve_topic(6, "PRONOUNS")
        rules = rule_map(topic)
        for slot in build_plan(topic, 5):
            candidate = _approved_exemplar_candidate(slot, topic, rules)
            self.assertIsNotNone(candidate)
            self.assertEqual(
                validate_grammar_candidate(candidate, slot, rules[slot["grammar_rule_id"]], bank["grade"]),
                [],
            )


class GrammarValidatorTests(unittest.TestCase):
    def setUp(self):
        self.bank, self.topic = resolve_topic(6, "VERBS / ACTION WORDS")
        self.rules = rule_map(self.topic)
        self.slot = {
            "slot_id": "G0001",
            "grammar_rule_id": "G6-VA-002",
            "grammar_rule_version": "1.0",
            "question_format": "fill_in_the_blank",
            "difficulty": "medium",
            "cognitive_level": "understanding",
            "reasoning_pattern": "contextual_application",
        }
        self.item = {
            **self.slot,
            "question": "Which verb correctly completes the sentence: Riya ___ to school every day?",
            "options": ["walks", "walk", "walking", "walked"],
            "correct_answer": "walks",
            "explanation": "The singular subject Riya agrees with walks in the simple present.",
            "question_type": "single_correct_answer",
            "estimated_time": 1,
            "concepts": ["subject-verb agreement"],
            "option_assessments": [
                {"option": "walks", "is_correct": True, "reason": "It agrees with a singular subject."},
                {"option": "walk", "is_correct": False, "reason": "It is the base form."},
                {"option": "walking", "is_correct": False, "reason": "It needs an auxiliary."},
                {"option": "walked", "is_correct": False, "reason": "It is past tense."},
            ],
        }

    def errors(self, item=None, slot=None):
        return validate_grammar_candidate(
            item or self.item,
            slot or self.slot,
            self.rules["G6-VA-002"],
            6,
        )

    def test_valid_candidate_passes(self):
        self.assertEqual(self.errors(), [])

    def test_candidate_without_model_only_option_assessments_can_reach_independent_qc(self):
        item = {**self.item, "option_assessments": []}
        self.assertEqual(self.errors(item), [])

    def test_multiple_valid_options_are_rejected(self):
        item = {**self.item, "option_assessments": [dict(value) for value in self.item["option_assessments"]]}
        item["option_assessments"][1]["is_correct"] = True
        self.assertTrue(any("exactly one" in error for error in self.errors(item)))

    def test_correct_explanation_with_different_wording_is_not_rejected_by_keywords(self):
        item = {
            **self.item,
            "explanation": "Riya names one person, so the present-tense verb form is walks.",
        }
        self.assertEqual(self.errors(item), [])

    def test_explanation_stated_option_must_match_derived_database_option(self):
        item = {
            **self.item,
            "explanation": "Rule: a singular subject takes walks. Therefore, option B is correct.",
        }
        errors = self.errors(item)
        self.assertTrue(any("vr_crctoption" in error for error in errors))

    def test_correct_explanation_option_label_is_accepted(self):
        item = {
            **self.item,
            "explanation": "Rule: a singular subject takes walks. Therefore, answer: A.",
        }
        self.assertEqual(self.errors(item), [])

    def test_invalid_explanation_option_label_is_rejected(self):
        item = {**self.item, "explanation": "Therefore, option E is correct."}
        self.assertTrue(any("invalid option label" in error for error in self.errors(item)))

    def test_self_contradictory_explanation_is_rejected(self):
        item = {
            **self.item,
            "correct_answer": "walkied",
            "options": ["walkied", "walked", "walk", "walking"],
            "explanation": "'walkied' is correct because the correct form is 'walked', not 'walkied'.",
        }
        self.assertTrue(any("contradicts itself" in error for error in self.errors(item)))

    def test_hard_single_feature_sentence_choice_is_rejected(self):
        slot = {
            **self.slot,
            "difficulty": "hard",
            "cognitive_level": "analyzing",
            "question_format": "choose_correct_sentence",
        }
        item = {
            **self.item,
            **slot,
            "question": "Choose the sentence with correct verb agreement.",
        }
        errors = validate_grammar_candidate(item, slot, self.rules["G6-VA-002"], 6)
        self.assertTrue(any("multiple clues" in error for error in errors))

    def test_hard_contextual_blank_with_linked_clues_is_allowed(self):
        slot = {
            **self.slot,
            "difficulty": "hard",
            "cognitive_level": "applying",
            "reasoning_pattern": "multi_clue_application",
        }
        item = {
            **self.item,
            **slot,
            "question": "By the time Riya arrived, her friends ___ the work.",
            "options": ["finish", "had finished", "are finishing", "will finish"],
            "correct_answer": "had finished",
            "explanation": "Had finished is correct because the work ended before Riya arrived.",
            "option_assessments": [
                {"option": "finish", "is_correct": False, "reason": "The base form lacks the required tense."},
                {"option": "had finished", "is_correct": True, "reason": "Past perfect marks the earlier past action."},
                {"option": "are finishing", "is_correct": False, "reason": "Present progressive conflicts with the past context."},
                {"option": "will finish", "is_correct": False, "reason": "Future tense conflicts with the completed earlier action."},
            ],
        }
        self.assertEqual(validate_grammar_candidate(item, slot, self.rules["G6-VA-002"], 6), [])

    def test_fill_in_blank_requires_exactly_three_underscores(self):
        missing = {**self.item, "question": "Riya walks to school every day."}
        malformed = {**self.item, "question": "Riya _ to school every day."}
        self.assertTrue(any("clearly marked" in error for error in self.errors(missing)))
        self.assertTrue(any("exactly three underscores" in error for error in self.errors(malformed)))

    def test_missing_explanation_is_rejected(self):
        item = {**self.item, "explanation": ""}
        self.assertTrue(any("Explanation" in error for error in self.errors(item)))

    def test_sample_approved_correlative_agreement_is_not_rejected_as_unsupported(self):
        item = {**self.item, "question": "Choose the verb for an either Ravi or his friends construction."}
        self.assertFalse(any("unsupported" in error for error in self.errors(item)))

    def test_grade_mismatch_is_rejected(self):
        item = {**self.item, "question": "Which ergative anticausative alternation is correct?"}
        self.assertTrue(any("Grade 6" in error for error in self.errors(item)))

    def test_difficulty_mismatch_is_rejected(self):
        item = {**self.item, "difficulty": "hard"}
        self.assertTrue(any("difficulty" in error for error in self.errors(item)))

    def test_hard_direct_identification_is_rejected(self):
        slot = {
            **self.slot,
            "difficulty": "hard",
            "cognitive_level": "analyzing",
            "question_format": "choose_correct_sentence",
            "reasoning_pattern": "multi_clue_application",
        }
        item = {
            **self.item,
            **slot,
            "question": "Which word is a verb?",
            "options": ["walks", "blue", "table", "slowly"],
            "correct_answer": "walks",
            "explanation": "Walks is the keyed answer because it expresses an action.",
            "option_assessments": [],
        }
        errors = validate_grammar_candidate(item, slot, self.rules["G6-VA-002"], 6)
        self.assertTrue(any("direct recall" in error for error in errors))
        self.assertTrue(any("not analyzing" in error for error in errors))

    def test_easy_item_cannot_claim_evaluating_demand(self):
        slot = {
            **self.slot,
            "difficulty": "easy",
            "cognitive_level": "evaluating",
            "reasoning_pattern": "contextual_application",
        }
        item = {**self.item, **slot}
        errors = validate_grammar_candidate(item, slot, self.rules["G6-VA-002"], 6)
        self.assertTrue(any("Easy grammar items" in error for error in errors))

    def test_placeholder_distractor_is_rejected(self):
        item = {**self.item, "options": ["walks", "walk", "walking", "None of the above"]}
        self.assertTrue(any("meaningful grammar distractors" in error for error in self.errors(item)))

    def test_explanation_must_identify_the_key(self):
        item = {
            **self.item,
            "explanation": "A singular subject needs the third-person form in this sentence.",
        }
        self.assertTrue(any("identify the keyed answer" in error for error in self.errors(item)))

    def test_reasoning_signature_detects_lexical_template_rewrites(self):
        first = "Which sentence uses 'watch' as an action verb?"
        second = "Which sentence uses 'fly' as an action verb?"
        self.assertEqual(grammar_reasoning_signature(first), grammar_reasoning_signature(second))


class GrammarIsolationTests(unittest.IsolatedAsyncioTestCase):
    def test_independent_review_rejects_multiple_defensible_options_even_if_qc_says_pass(self):
        candidate = {
            "difficulty": "hard",
            "cognitive_level": "applying",
            "options": ["a few apples and some rice", "many apples and a lot of rice", "few apples and little rice", "several apples and much rice"],
            "correct_answer": "a few apples and some rice",
        }
        review = {
            "question_id": 1,
            "QC": "pass",
            "violations": [],
            "failed_component": None,
            "repair_action": None,
            "reason": "",
            "valid_option_numbers": [1, 2, 3, 4],
            "independently_correct_answer": "a few apples and some rice",
            "actual_difficulty": "hard",
            "actual_cognitive_level": "applying",
            "natural_and_clear": True,
            "topic_relevant": True,
            "distractors_plausible": True,
            "explanation_accurate": True,
            "is_duplicate": False,
            "duplicate_reference": "",
            **{f"option_{number}_reason": "Grammatically defensible." for number in range(1, 5)},
        }
        checked = _enforce_independent_review([candidate], [review])
        self.assertEqual(checked[0]["QC"], "fail")
        self.assertTrue(any("exactly one defensible" in value for value in checked[0]["violations"]))

    def test_independent_review_rejects_inflated_difficulty_and_weak_distractors(self):
        candidate = {
            "difficulty": "hard",
            "cognitive_level": "analyzing",
            "options": ["choir", "pack", "herd", "flock"],
            "correct_answer": "choir",
        }
        review = {
            "question_id": 1,
            "QC": "pass",
            "violations": [],
            "failed_component": None,
            "repair_action": None,
            "reason": "",
            "valid_option_numbers": [1],
            "independently_correct_answer": "choir",
            "actual_difficulty": "easy",
            "actual_cognitive_level": "remembering",
            "natural_and_clear": True,
            "topic_relevant": True,
            "distractors_plausible": False,
            "explanation_accurate": True,
            "is_duplicate": False,
            "duplicate_reference": "",
            **{f"option_{number}_reason": "Reviewed independently." for number in range(1, 5)},
        }
        checked = _enforce_independent_review([candidate], [review])
        self.assertEqual(checked[0]["QC"], "fail")
        self.assertTrue(any("planned difficulty" in value for value in checked[0]["violations"]))
        self.assertTrue(any("distractors" in value for value in checked[0]["violations"]))

    def test_diagnostics_classifies_and_stops_repeated_failures(self):
        diagnostics = _GrammarRunDiagnostics(
            "batch-1", 2, {"total_input_tokens": 0, "total_output_tokens": 0, "total_tokens": 0}
        )
        diagnostics.reject("G0001", 1, "structural_validation", "OPTION_COUNT_INVALID", "Expected four options.", "G6-VA-001")
        diagnostics.reject("G0001", 2, "structural_validation", "OPTION_COUNT_INVALID", "Expected four options.", "G6-VA-001")
        diagnostics.reject("G0001", 3, "structural_validation", "OPTION_COUNT_INVALID", "Expected four options.", "G6-VA-001")
        report = diagnostics.report()
        self.assertEqual(report["structural_failures"], 3)
        self.assertEqual(report["rejection_details"][0]["reason_code"], "OPTION_COUNT_INVALID")
        self.assertIn("G0001", diagnostics.blocked_slots)

    def test_token_budget_prevents_another_model_call(self):
        diagnostics = _GrammarRunDiagnostics(
            "batch-2", 1, {"total_input_tokens": 0, "total_output_tokens": 0, "total_tokens": GRAMMAR_MAX_TOTAL_TOKENS}
        )
        self.assertFalse(diagnostics.start_call())
        self.assertEqual(diagnostics.failure_reason, "TOKEN_BUDGET_EXCEEDED")

    def test_database_option_rotation_remaps_explanation_labels(self):
        item = {
            "options": ["Correct", "Wrong one", "Wrong two", "Wrong three"],
            "correct_answer": "Correct",
            "explanation": "Option A is correct; option C is a distractor.",
        }
        rotate_correct_option(item, 3)
        self.assertEqual(item["options"][3], "Correct")
        self.assertIn("Option D is correct", item["explanation"])
        self.assertIn("option B is a distractor", item["explanation"])

    def test_long_escaped_blanks_are_normalized(self):
        self.assertEqual(
            _frontend_plain_text(r"Choose: \_\_\_\_\_\_ the verb."),
            "Choose: ___ the verb.",
        )

    def test_clearest_action_question_with_two_active_candidates_is_rejected(self):
        _bank, topic = resolve_topic(6, "VERBS / ACTION WORDS")
        slot = {
            "slot_id": "G0099",
            "grammar_rule_id": "G6-VA-008",
            "grammar_rule_version": "1.0",
            "question_format": "best_correction",
            "difficulty": "medium",
            "cognitive_level": "applying",
            "reasoning_pattern": "contextual_application",
        }
        item = {
            **slot,
            "question": "Which sentence shows the action and the performer most clearly?",
            "options": [
                "The prize was received by the student.",
                "Winning the competition led to the student receiving the prize.",
                "The student had won the competition and received the prize.",
                "The student won the competition and received the prize.",
            ],
            "correct_answer": "The student won the competition and received the prize.",
            "explanation": "The active sentence clearly names the performer.",
            "question_type": "single_correct_answer",
        }
        self.assertTrue(any("multiple defensible" in error for error in validate_grammar_candidate(item, slot, rule_map(topic)["G6-VA-008"], 6)))

    async def test_final_audit_rejection_is_fail_closed_and_diagnostic(self):
        bank, topic = resolve_topic(6, "VERBS / ACTION WORDS")
        candidate = {
            "slot_id": "G0001",
            "grammar_rule_id": "G6-VA-001",
            "question_format": "choose_correct_sentence",
            "difficulty": "medium",
            "cognitive_level": "understanding",
            "reasoning_pattern": "rule_contrast",
            "question": "Which sentence uses run as an action verb?",
            "options": ["We run daily.", "A run is fun.", "The run ended.", "That was a run."],
            "correct_answer": "We run daily.",
            "explanation": "We run daily is correct because run expresses an action.",
        }
        response = MagicMock(
            content=json.dumps([{
                "question_id": 1,
                "QC": "fail",
                "violations": ["Two options are defensible."],
                "failed_component": "answer_uniqueness",
                "repair_action": "regenerate_question",
                "reason": "The answer is ambiguous.",
            }]),
            usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        )
        diagnostics = _GrammarRunDiagnostics(
            "batch-final", 1,
            {"total_input_tokens": 0, "total_output_tokens": 0, "total_tokens": 0},
        )
        with patch(
            "backend.question_banks_cbse.grammar.engine._ainvoke_json",
            new=AsyncMock(return_value=response),
        ):
            passed, _usage = await _final_grammar_audit(
                MagicMock(), bank, topic, [candidate], [], diagnostics, 1
            )
        self.assertEqual(passed, [])
        self.assertEqual(diagnostics.semantic_audit_failures, 1)
        self.assertEqual(diagnostics.details[0]["reason_code"], "FINAL_QC_REJECTED")

    async def test_large_final_audit_avoids_gemini_state_explosion_schema(self):
        bank, topic = resolve_topic(6, "VERBS / ACTION WORDS")
        candidates = [
            {
                "slot_id": f"G000{i}",
                "grammar_rule_id": "G6-VA-001",
                "question": f"Question {i}",
                "options": ["a", "b", "c", "d"],
                "correct_answer": "a",
                "difficulty": "medium",
                "cognitive_level": "understanding",
            }
            for i in range(1, 4)
        ]
        review = {
            "question_id": 1,
            "QC": "fail",
            "violations": ["test"],
            "failed_component": "test",
            "repair_action": "regenerate_question",
            "reason": "test",
        }
        response = MagicMock(
            content=json.dumps([review, {**review, "question_id": 2}, {**review, "question_id": 3}]),
            usage_metadata={"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
        )
        diagnostics = _GrammarRunDiagnostics(
            "batch-large-audit", 3,
            {"total_input_tokens": 0, "total_output_tokens": 0, "total_tokens": 0},
        )
        with patch(
            "backend.question_banks_cbse.grammar.engine._ainvoke_json",
            new=AsyncMock(return_value=response),
        ) as invoke:
            passed, _usage = await _final_grammar_audit(
                MagicMock(), bank, topic, candidates, [], diagnostics, 1
            )
        self.assertEqual(passed, [])
        self.assertIsNone(invoke.await_args.args[2])
        self.assertEqual(diagnostics.semantic_audit_failures, 3)
        self.assertEqual(diagnostics.processing_failures, 0)

    async def test_malformed_final_audit_cannot_accept_unchecked_questions(self):
        bank, topic = resolve_topic(6, "VERBS / ACTION WORDS")
        candidate = {"slot_id": "G0001", "grammar_rule_id": "G6-VA-001", "question": "Test"}
        diagnostics = _GrammarRunDiagnostics(
            "batch-malformed", 1,
            {"total_input_tokens": 0, "total_output_tokens": 0, "total_tokens": 0},
        )
        with patch(
            "backend.question_banks_cbse.grammar.engine._ainvoke_json",
            new=AsyncMock(side_effect=ValueError("malformed reviewer response")),
        ):
            passed, _usage = await _final_grammar_audit(
                MagicMock(), bank, topic, [candidate], [], diagnostics, 1
            )
        self.assertEqual(passed, [])
        self.assertEqual(diagnostics.processing_failures, 1)

    async def test_existing_loop_route_dispatches_grammar_without_legacy_generator(self):
        request = bulk_question_bank_request(
            grade=6,
            vr_streams="9",
            vr_subject="6TH ENGLISH",
            vr_subject_id=36,
            chapter_name="Grammar",
            vr_chapter_id=1099,
            topic_name=["VERBS / ACTION WORDS"],
            vr_topic_id=13595,
            difficulty="medium",
            cognitive_level="understanding",
            number_of_questions=10,
        )
        grammar_result = (
            [],
            {"total_input_tokens": 0, "total_output_tokens": 0, "total_tokens": 0},
            0,
            [{"status": "quality_shortfall"}],
        )
        with (
            patch(
                "backend.question_banks_cbse.routes.generate_grammar_question_bank",
                new=AsyncMock(return_value=grammar_result),
            ) as grammar_generator,
            patch.object(
                __import__("backend.question_banks_cbse.routes", fromlist=["k_question_banks_cbse"]).k_question_banks_cbse,
                "k_question_bank_generator",
                new=AsyncMock(side_effect=AssertionError("legacy PDF generator called")),
            ) as legacy_generator,
        ):
            response = Response()
            result = await loop_question_bank(request, response)

        grammar_generator.assert_awaited_once()
        legacy_generator.assert_not_awaited()
        self.assertEqual(response.status_code, 422)
        self.assertEqual(result["Result Report"][0]["status"], "quality_shortfall")

    async def test_engine_never_calls_pdf_or_vision_paths(self):
        # Controlled dry-run equivalent of the requested five-question payload:
        # all model/database edges are mocked, so no live generation or write occurs.
        request = grammar_request(5)

        async def fake_validated_batch(_llm, _qc_llm, _bank, _topic, _rules, slots, _excluded, *_args):
            items = []
            for slot in slots:
                answer = f"correct {slot['slot_id']}"
                items.append(
                    {
                        **slot,
                        "question": f"Unique grammar question {slot['slot_id']} with enough context for an answer?",
                        "options": [answer, f"wrong a {slot['slot_id']}", f"wrong b {slot['slot_id']}", f"wrong c {slot['slot_id']}"],
                        "correct_answer": answer,
                        "explanation": "The approved verb rule determines this form.",
                        "cognitive_level": slot["cognitive_level"],
                        "question_type": "single_correct_answer",
                        "estimated_time": 1,
                        "concepts": [slot["grammar_rule_id"]],
                        "option_assessments": [],
                        "QC": "pass",
                    }
                )
            return items, {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}

        def keep_structural(items, seen, prior_items=()):
            return items, [], seen

        with (
            patch("backend.question_banks_cbse.grammar.engine.ChatGoogleGenerativeAI", return_value=MagicMock()),
            patch("backend.question_banks_cbse.grammar.engine.fetch_existing_mcq_signatures", return_value=(set(), [])),
            patch("backend.question_banks_cbse.grammar.engine._validated_batch", side_effect=fake_validated_batch),
            patch("backend.question_banks_cbse.grammar.engine._final_grammar_audit", new=pass_final_audit),
            patch("backend.question_banks_cbse.grammar.engine.grammar_reasoning_signature", side_effect=lambda value: value),
            patch("backend.question_banks_cbse.grammar.engine._filter_unique_mcqs", side_effect=keep_structural),
            patch("backend.question_banks_cbse.grammar.engine.add_mcq_data", return_value=5) as insert,
            patch("backend.question_banks_cbse.question_bank._safe_pdf_paths", side_effect=AssertionError("PDF path called")) as pdf_paths,
            patch("backend.question_banks_cbse.question_bank._extract_pdf_context", new=AsyncMock(side_effect=AssertionError("PDF extraction called"))) as pdf_extract,
        ):
            items, _tokens, stored, reports = await generate_grammar_question_bank(request)

        self.assertEqual(len(items), 5)
        self.assertEqual(stored, 5)
        self.assertEqual(reports[0]["pdf_calls"], 0)
        self.assertEqual(reports[0]["vision_calls"], 0)
        self.assertIn("rejection_diagnostics", reports[0])
        self.assertEqual(reports[0]["rejection_diagnostics"]["structural_failures"], 0)
        pdf_paths.assert_not_called()
        pdf_extract.assert_not_called()
        payload = insert.call_args.args[1]
        self.assertTrue(payload["use_item_difficulty"])
        self.assertTrue(payload["use_item_cognitive_level"])
        self.assertFalse(payload["require_exact_count"])

    async def test_top_up_retries_each_missing_slot_individually(self):
        request = grammar_request(2)
        batch_sizes = []

        def candidate(slot):
            answer = f"correct {slot['slot_id']}"
            return {
                **slot,
                "question": f"Unique grammar question {slot['slot_id']} with enough context for an answer?",
                "options": [answer, f"wrong a {slot['slot_id']}", f"wrong b {slot['slot_id']}", f"wrong c {slot['slot_id']}"],
                "correct_answer": answer,
                "explanation": "The approved verb rule determines this form.",
                "question_type": "single_correct_answer",
                "estimated_time": 1,
                "concepts": [slot["grammar_rule_id"]],
                "option_assessments": [],
                "QC": "pass",
            }

        async def fake_validated_batch(_llm, _qc_llm, _bank, _topic, _rules, slots, _excluded, *_args):
            batch_sizes.append(len(slots))
            # Simulate one omitted initial slot.  The focused top-up must then
            # request only that slot and complete the atomic insertion.
            if len(batch_sizes) == 1:
                return [candidate(slots[0])], {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
            return [candidate(slots[0])], {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}

        def keep_structural(items, seen, prior_items=()):
            return items, [], seen

        with (
            patch("backend.question_banks_cbse.grammar.engine.ChatGoogleGenerativeAI", return_value=MagicMock()),
            patch("backend.question_banks_cbse.grammar.engine.fetch_existing_mcq_signatures", return_value=(set(), [])),
            patch("backend.question_banks_cbse.grammar.engine._validated_batch", side_effect=fake_validated_batch),
            patch("backend.question_banks_cbse.grammar.engine._final_grammar_audit", new=pass_final_audit),
            patch("backend.question_banks_cbse.grammar.engine.grammar_reasoning_signature", side_effect=lambda value: value),
            patch("backend.question_banks_cbse.grammar.engine._filter_unique_mcqs", side_effect=keep_structural),
            patch("backend.question_banks_cbse.grammar.engine.add_mcq_data", return_value=2),
        ):
            items, _tokens, stored, reports = await generate_grammar_question_bank(request)

        self.assertEqual(batch_sizes, [2, 1])
        self.assertEqual(len(items), 2)
        self.assertEqual(stored, 2)
        self.assertEqual(reports[0]["status"], "complete")

    async def test_validated_partial_grammar_batch_is_stored_by_default(self):
        request = grammar_request(2)

        def candidate(slot):
            answer = f"correct {slot['slot_id']}"
            return {
                **slot,
                "question": f"Unique grammar question {slot['slot_id']} with enough context for an answer?",
                "options": [answer, "wrong a", "wrong b", "wrong c"],
                "correct_answer": answer,
                "explanation": "The approved verb rule determines this form.",
                "question_type": "single_correct_answer",
                "estimated_time": 1,
                "concepts": [slot["grammar_rule_id"]],
                "option_assessments": [],
                "QC": "pass",
            }

        async def one_valid_slot(_llm, _qc_llm, _bank, _topic, _rules, slots, *_args):
            # Accept only the first planned slot. The remaining slot never
            # becomes valid, so the run must store the first item as partial.
            if slots[0]["slot_id"] == "G0001":
                return [candidate(slots[0])], {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
            return [], {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}

        def keep_structural(items, seen, prior_items=()):
            return items, [], seen

        with (
            patch("backend.question_banks_cbse.grammar.engine.ChatGoogleGenerativeAI", return_value=MagicMock()),
            patch("backend.question_banks_cbse.grammar.engine.fetch_existing_mcq_signatures", return_value=(set(), [])),
            patch("backend.question_banks_cbse.grammar.engine._validated_batch", side_effect=one_valid_slot),
            patch("backend.question_banks_cbse.grammar.engine._final_grammar_audit", new=pass_final_audit),
            patch("backend.question_banks_cbse.grammar.engine._filter_unique_mcqs", side_effect=keep_structural),
            patch("backend.question_banks_cbse.grammar.engine.add_mcq_data", return_value=1) as insert,
        ):
            _items, _tokens, stored, reports = await generate_grammar_question_bank(request)

        self.assertEqual(stored, 1)
        self.assertEqual(reports[0]["status"], "partial_complete")
        self.assertEqual(reports[0]["shortfall"], 1)
        self.assertFalse(insert.call_args.args[1]["require_exact_count"])


if __name__ == "__main__":
    unittest.main()
