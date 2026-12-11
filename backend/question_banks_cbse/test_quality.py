import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import asyncio
import json

from backend.question_banks_cbse.quality import (
    filter_near_duplicate_questions,
    has_image_dependency,
    mcqs_same_concept,
    physics_concept_errors,
    question_semantic_similarity,
    semantic_question_signature,
    validate_mcq,
)
from backend.question_banks_cbse.repair_question_quality import KNOWN_REPAIRS, clean_legacy_explanation
from backend.question_banks_cbse.question_bank_helpers import parse_json, recover_complete_json_objects
from backend.question_banks_cbse.question_bank import (
    _add_usage,
    _filter_completion_mcqs,
    _semantic_uniqueness_schema,
    _source_pack_topic_pages,
    _filter_semantically_unique_mcqs,
    _audit_full_bank_semantics,
    bulk_question_bank_generator,
    question_bank,
)


class QuestionQualityTests(unittest.TestCase):
    def test_image_dependent_stems_are_rejected(self):
        for stem in (
            "According to Figure 6.41, what is the force?",
            "From the graph shown, find the acceleration.",
            "Refer to the diagram and identify the force.",
            "In the above figure, calculate AB.",
            "See the image and choose the answer.",
            "The graph shown above gives the object's motion. Find its acceleration.",
        ):
            self.assertTrue(has_image_dependency(stem), stem)

    def test_self_contained_graph_concept_is_allowed(self):
        self.assertFalse(has_image_dependency("What does the slope of a velocity-time graph represent?"))

    def test_correct_answer_must_match_exactly_once(self):
        item = {
            "question": "What is 2 + 2?",
            "options": ["3", "4", "5", "6"],
            "correct_answer": "Four",
            "explanation": r"Adding the values gives \(2+2=4\).",
        }
        self.assertIn(
            "correct_answer must exactly equal one and only one option.",
            validate_mcq(item, "easy"),
        )

    def test_physics_graph_mappings(self):
        cases = (
            ("What does the slope of a position-time graph represent?", "Acceleration"),
            ("What does the slope of a velocity-time graph represent?", "Velocity"),
            ("What does the area under a velocity-time graph represent?", "Acceleration"),
            ("What does the area under a force-time graph represent?", "Work"),
            ("What does a horizontal velocity-time graph indicate?", "Increasing acceleration"),
            ("What does a horizontal position-time graph indicate?", "Constant velocity"),
        )
        for question, wrong_answer in cases:
            self.assertTrue(physics_concept_errors(question, wrong_answer), question)

    def test_close_graph_definition_rewrites_share_signature(self):
        first = "What does the slope of a v-t graph represent?"
        second = "Which quantity does the slope of a velocity-time graph indicate?"
        self.assertEqual(semantic_question_signature(first), semantic_question_signature(second))

    def test_near_duplicate_filter_keeps_only_the_first_rewrite(self):
        first = {"question": "Which part of a sperm provides energy for movement?"}
        rewrite = {"question": "Which sperm part provides energy for its movement?"}
        distinct = {"question": "Where does fertilisation usually occur in humans?"}
        self.assertGreaterEqual(question_semantic_similarity(first["question"], rewrite["question"]), 0.72)
        kept, duplicates = filter_near_duplicate_questions([first, rewrite, distinct])
        self.assertEqual(kept, [first, distinct])
        self.assertEqual(duplicates, [rewrite])

    def test_answer_aware_filter_rejects_repeated_disease_facts(self):
        first = {
            "question": "Why are antibiotics ineffective against the common cold and flu?",
            "correct_answer": "Colds and flu are caused by viruses, while antibiotics target bacteria.",
        }
        rewrite = {
            "question": "Why do antibiotics not treat viral illnesses like influenza or a cold?",
            "correct_answer": "Antibiotics work against bacteria, not viruses.",
        }
        distinct = {
            "question": "Which insect transmits malaria to humans?",
            "correct_answer": "Female Anopheles mosquito",
        }
        self.assertTrue(mcqs_same_concept(first, rewrite))
        self.assertFalse(mcqs_same_concept(first, distinct))
        self.assertEqual(filter_near_duplicate_questions([first, rewrite, distinct])[0], [first, distinct])
        fleming = {
            "question": "From which kind of microorganism was Fleming's penicillin prepared?",
            "correct_answer": "Fungi",
        }
        fleming_rewrite = {
            "question": "Penicillin discovered by Fleming came from what type of microorganism?",
            "correct_answer": "Fungi",
        }
        self.assertTrue(mcqs_same_concept(fleming, fleming_rewrite))

    def test_usage_accumulator_accepts_bulk_counter_keys(self):
        totals = {"total_input_tokens": 10, "total_output_tokens": 20, "total_tokens": 30}
        _add_usage(totals, {"input_tokens": 2, "output_tokens": 3, "total_tokens": 5})
        self.assertEqual(totals, {"total_input_tokens": 12, "total_output_tokens": 23, "total_tokens": 35})

    def test_large_semantic_review_schema_has_no_fixed_array_limit(self):
        schema = _semantic_uniqueness_schema(100)
        self.assertNotIn("min_items", schema)
        self.assertNotIn("max_items", schema)

    def test_compiled_pdf_selection_requires_body_evidence(self):
        pages = [
            "Verified Topic Source Pack: Biogeochemical Cycles",
            "Evolution of stars. Biogeochemical Cycles | page 132",
            "Abiotic factors include nutrients. Minerals are recycled by decomposers.",
            "Photosynthesis uses carbon dioxide and water to make glucose.",
        ]
        self.assertEqual(_source_pack_topic_pages(pages, "BIOGEOCHEMICAL CYCLES"), [2, 3])

    def test_semantic_review_does_not_remove_prior_accepted_question(self):
        prior = {"question": "How are minerals returned to the environment?", "correct_answer": "Decomposition"}
        candidates = [
            {"question": "How does decomposition return minerals?", "correct_answer": "Decomposition"},
            {"question": "Which gas is absorbed in photosynthesis?", "correct_answer": "Carbon dioxide"},
        ]
        response = SimpleNamespace(
            content=json.dumps([
                {"question_id": 2, "QC": "fail", "duplicate_of_question_id": 1, "reason": "Same fact"},
                {"question_id": 3, "QC": "pass", "duplicate_of_question_id": None, "reason": "Distinct"},
            ]),
            usage_metadata={},
        )
        with patch("backend.question_banks_cbse.question_bank.ChatGoogleGenerativeAI"), patch(
            "backend.question_banks_cbse.question_bank._ainvoke_json", new=AsyncMock(return_value=response)
        ):
            kept, duplicates = asyncio.run(
                _filter_semantically_unique_mcqs(candidates, "test-model", "biology", "cycles", prior_items=[prior])
            )
        self.assertEqual(kept, [candidates[1]])
        self.assertEqual(duplicates, [candidates[0]])
        self.assertEqual(prior["question"], "How are minerals returned to the environment?")

    def test_incomplete_semantic_review_is_retried(self):
        candidates = [
            {"question": "Where do decomposers return minerals?"},
            {"question": "Which gas is absorbed during photosynthesis?"},
        ]
        bad = SimpleNamespace(
            content=json.dumps([{"question_id": 1, "QC": "pass"}]), usage_metadata={}
        )
        good = SimpleNamespace(
            content=json.dumps([
                {"question_id": 1, "QC": "pass", "duplicate_of_question_id": None},
                {"question_id": 2, "QC": "pass", "duplicate_of_question_id": None},
            ]),
            usage_metadata={},
        )
        with patch("backend.question_banks_cbse.question_bank.ChatGoogleGenerativeAI"), patch(
            "backend.question_banks_cbse.question_bank._ainvoke_json",
            new=AsyncMock(side_effect=[bad, good]),
        ) as reviewer:
            kept, duplicates = asyncio.run(
                _filter_semantically_unique_mcqs(candidates, "test-model", "biology", "cycles")
            )
        self.assertEqual(kept, candidates)
        self.assertEqual(duplicates, [])
        self.assertEqual(reviewer.await_count, 2)

    def test_twice_incomplete_semantic_review_rejects_only_candidates(self):
        candidate = {"question": "What do plants absorb during photosynthesis?"}
        prior = {"question": "How do decomposers recycle minerals?"}
        bad = SimpleNamespace(content="[]", usage_metadata={})
        with patch("backend.question_banks_cbse.question_bank.ChatGoogleGenerativeAI"), patch(
            "backend.question_banks_cbse.question_bank._ainvoke_json",
            new=AsyncMock(side_effect=[bad, bad]),
        ):
            kept, duplicates = asyncio.run(
                _filter_semantically_unique_mcqs(
                    [candidate], "test-model", "biology", "cycles", prior_items=[prior]
                )
            )
        self.assertEqual(kept, [])
        self.assertEqual(duplicates, [candidate])
        self.assertEqual(prior["question"], "How do decomposers recycle minerals?")

    def test_topup_reviews_only_new_candidates(self):
        items = [
            {"question": "What do decomposers release?", "options": ["Minerals", "Heat", "Light", "Plastic"], "correct_answer": "Minerals"},
            {"question": "What gas do plants absorb?", "options": ["Carbon dioxide", "Oxygen", "Helium", "Neon"], "correct_answer": "Carbon dioxide"},
            {"question": "What do plants release in photosynthesis?", "options": ["Oxygen", "Nitrogen", "Helium", "Neon"], "correct_answer": "Oxygen"},
        ]
        request = SimpleNamespace(
            topic_name=["BIOGEOCHEMICAL CYCLES"], chapter_name="Earth as a System",
            subject_name="Biology", difficulty="medium", stream="CBSE", s_id=1,
            c_id=2, t_id=3, cognitive_level="understand",
        )
        review_sizes = []

        async def review(candidates, *args, **kwargs):
            review_sizes.append((len(candidates), len(kwargs.get("prior_items", ()))))
            return candidates, []

        async def topup(*args, **kwargs):
            accepted = args[4]
            accepted.append(items[2])
            return accepted, args[5], len(accepted)

        with patch("backend.question_banks_cbse.question_bank.fetch_existing_mcq_signatures", return_value=(set(), [])), patch(
            "backend.question_banks_cbse.question_bank._safe_pdf_paths", return_value=[]
        ), patch(
            "backend.question_banks_cbse.question_bank._extract_pdf_context",
            new=AsyncMock(return_value=("", "test-model", {"used_pdf": False})),
        ), patch(
            "backend.question_banks_cbse.question_bank.question_bank_generator",
            new=AsyncMock(return_value=(items[:2], {}, 2)),
        ), patch(
            "backend.question_banks_cbse.question_bank.fetch_remaining_questions", new=AsyncMock(side_effect=topup)
        ), patch(
            "backend.question_banks_cbse.question_bank._filter_semantically_unique_mcqs", new=AsyncMock(side_effect=review)
        ):
            data, _, count, _ = asyncio.run(bulk_question_bank_generator(request, 3, store=False))
        self.assertEqual(count, 3)
        self.assertEqual(data, items)
        self.assertEqual(review_sizes, [(2, 0), (1, 2)])

    def test_split_mode_defers_duplicate_review_and_topups(self):
        items = [
            {"question": "What do decomposers release?", "options": ["Minerals", "Heat", "Light", "Plastic"], "correct_answer": "Minerals"},
            {"question": "What gas do plants absorb?", "options": ["Carbon dioxide", "Oxygen", "Helium", "Neon"], "correct_answer": "Carbon dioxide"},
        ]
        request = SimpleNamespace(
            topic_name=["BIOGEOCHEMICAL CYCLES"], chapter_name="Earth as a System",
            subject_name="Biology", difficulty="medium", stream="CBSE", s_id=1,
            c_id=2, t_id=3, cognitive_level="understand",
        )
        with patch("backend.question_banks_cbse.question_bank.fetch_existing_mcq_signatures", return_value=(set(), [])), patch(
            "backend.question_banks_cbse.question_bank._safe_pdf_paths", return_value=[]
        ), patch(
            "backend.question_banks_cbse.question_bank._extract_pdf_context",
            new=AsyncMock(return_value=("", "test-model", {"used_pdf": False})),
        ), patch(
            "backend.question_banks_cbse.question_bank.question_bank_generator",
            new=AsyncMock(return_value=(items, {}, 2)),
        ), patch(
            "backend.question_banks_cbse.question_bank.fetch_remaining_questions", new=AsyncMock()
        ) as topup, patch(
            "backend.question_banks_cbse.question_bank._filter_semantically_unique_mcqs", new=AsyncMock()
        ) as reviewer:
            data, _, count, _ = asyncio.run(
                bulk_question_bank_generator(request, 3, store=False, defer_uniqueness_to_split=True)
            )
        self.assertEqual((data, count), (items, 2))
        topup.assert_not_awaited()
        reviewer.assert_not_awaited()

    def test_short_batch_stores_validated_questions_and_reports_partial(self):
        items = [
            {
                "question": "What role do decomposers play in nutrient cycling?",
                "options": ["Release minerals", "Make starlight", "Form mirrors", "Make plastic"],
                "correct_answer": "Release minerals",
            },
            {
                "question": "Which gas do green plants absorb during photosynthesis?",
                "options": ["Carbon dioxide", "Oxygen", "Helium", "Neon"],
                "correct_answer": "Carbon dioxide",
            },
        ]
        request = SimpleNamespace(
            topic_name=["BIOGEOCHEMICAL CYCLES"], chapter_name="Earth as a System",
            subject_name="Biology", difficulty="medium", stream="CBSE", s_id=1,
            c_id=2, t_id=3, cognitive_level="understand",
        )
        with patch("backend.question_banks_cbse.question_bank.QUESTION_BANK_MAX_SPLIT_WAVES", 1), patch(
            "backend.question_banks_cbse.question_bank.fetch_existing_mcq_signatures", return_value=(set(), [])
        ), patch("backend.question_banks_cbse.question_bank._safe_pdf_paths", return_value=[]), patch(
            "backend.question_banks_cbse.question_bank._extract_pdf_context",
            new=AsyncMock(return_value=("", "test-model", {"used_pdf": False})),
        ), patch(
            "backend.question_banks_cbse.question_bank.bulk_question_bank_generator",
            new=AsyncMock(return_value=(items, {}, len(items), {"used_pdf": False})),
        ), patch(
            "backend.question_banks_cbse.question_bank._filter_semantically_unique_mcqs",
            new=AsyncMock(side_effect=lambda candidates, *args, **kwargs: (candidates, [])),
        ), patch("backend.question_banks_cbse.question_bank.add_mcq_data", return_value=2) as insert:
            data, _, count, report = asyncio.run(question_bank().k_split_and_generate_questions(request, 5))
        self.assertEqual(count, 2)
        self.assertEqual(data, items)
        self.assertEqual(report[-1]["status"], "partial_unique_batch_stored")
        self.assertEqual(insert.call_args.args[1]["number_of_questions"], 2)

    def test_exact_unique_batch_is_stored_atomically(self):
        items = [
            {"question": "What do decomposers release?", "options": ["Minerals", "Heat", "Light", "Plastic"], "correct_answer": "Minerals"},
            {"question": "What gas do plants absorb?", "options": ["Carbon dioxide", "Oxygen", "Helium", "Neon"], "correct_answer": "Carbon dioxide"},
        ]
        request = SimpleNamespace(
            topic_name=["BIOGEOCHEMICAL CYCLES"], chapter_name="Earth as a System",
            subject_name="Biology", difficulty="medium", stream="CBSE", s_id=1,
            c_id=2, t_id=3, cognitive_level="understand",
        )
        with patch("backend.question_banks_cbse.question_bank.fetch_existing_mcq_signatures", return_value=(set(), [])), patch(
            "backend.question_banks_cbse.question_bank._safe_pdf_paths", return_value=[]
        ), patch(
            "backend.question_banks_cbse.question_bank._extract_pdf_context",
            new=AsyncMock(return_value=("", "test-model", {"used_pdf": False})),
        ), patch(
            "backend.question_banks_cbse.question_bank.bulk_question_bank_generator",
            new=AsyncMock(return_value=(items, {}, len(items), {"used_pdf": False})),
        ), patch(
            "backend.question_banks_cbse.question_bank._filter_semantically_unique_mcqs",
            new=AsyncMock(side_effect=lambda candidates, *args, **kwargs: (candidates, [])),
        ), patch(
            "backend.question_banks_cbse.question_bank._audit_full_bank_semantics",
            new=AsyncMock(return_value=(items, [])),
        ), patch("backend.question_banks_cbse.question_bank.add_mcq_data", return_value=2) as insert:
            data, _, count, report = asyncio.run(question_bank().k_split_and_generate_questions(request, 2))
        self.assertEqual((data, count), (items, 2))
        self.assertEqual(report[-1]["status"], "exact_batch_stored")
        self.assertEqual(insert.call_args.args[1]["number_of_questions"], 2)

    def test_final_audit_compares_later_chunks_with_earlier_questions(self):
        items = [{"question": f"Question {index}"} for index in range(12)]
        prior_lengths = []

        async def review(candidates, *args, **kwargs):
            prior_lengths.append(len(kwargs["prior_items"]))
            return candidates, []

        with patch(
            "backend.question_banks_cbse.question_bank._filter_semantically_unique_mcqs",
            new=AsyncMock(side_effect=review),
        ):
            kept, duplicates = asyncio.run(
                _audit_full_bank_semantics(items, "test-model", "biology", "diseases")
            )
        self.assertEqual(kept, items)
        self.assertEqual(duplicates, [])
        self.assertEqual(prior_lengths, [0, 10])

    def test_completion_filter_allows_distinct_hard_variants_but_not_exact_repeats(self):
        first = {
            "question": "A patient receives two doses of a vaccine 28 days apart. Which immune response is expected after the booster?",
            "options": ["Faster secondary response", "No antibodies", "Only innate immunity", "Loss of memory cells"],
            "correct_answer": "Faster secondary response",
        }
        variant = {
            "question": "After a booster dose, why can a vaccinated person respond more rapidly to the same pathogen?",
            "options": ["Memory cells expand quickly", "Antigens disappear", "Red cells divide", "Antibiotics are produced"],
            "correct_answer": "Memory cells expand quickly",
        }
        exact_repeat = dict(first)
        accepted, rejected, _, _ = _filter_completion_mcqs([first, variant, exact_repeat])
        self.assertEqual(accepted, [first, variant])
        self.assertEqual(rejected, [exact_repeat])

    def test_pdf_only_exact_workflow_refills_from_pdf(self):
        request = SimpleNamespace(
            topic_name=["HEALTH AND DISEASE"],
            chapter_name="Why do we fall ill",
            subject_name="BIOLOGY-FC",
            difficulty="medium",
            stream="CBSE",
            vr_streams=None,
            s_id=1,
            vr_subject_id=1,
            c_id=2,
            vr_chapter_id=2,
            t_id=3,
            vr_topic_id=3,
            cognitive_level="analyse",
            year=None,
            vr_ques_id_start=513865,
        )
        pages = [
            {"file": "health.pdf", "page": index, "text": f"Content for page {index}"}
            for index in range(1, 5)
        ]
        source_info = {"used_pdf": True, "scope": "topic", "sources": [{"selected_pages": [1, 2, 3, 4]}]}
        counter = {"value": 0}
        modes = []

        def item(label):
            return {
                "question": f"Hard question {label}",
                "options": [f"A {label}", f"B {label}", f"C {label}", f"D {label}"],
                "correct_answer": f"A {label}",
                "explanation": "The stated relationship gives the required result.",
                "generation_origin": "pdf",
            }

        async def generate(*args, **kwargs):
            mode = kwargs["generation_mode"]
            modes.append(mode)
            count = args[3]
            self.assertEqual(mode, "full_pdf_hard")
            generated = []
            for _ in range(min(2, count)):
                counter["value"] += 1
                generated.append(item(f"pdf-{counter['value']}"))
            return generated, {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}, len(generated)

        with patch(
            "backend.question_banks_cbse.question_bank._extract_pdf_context",
            new=AsyncMock(return_value=({"mode": "topic", "pages": pages}, "test-model", source_info)),
        ), patch(
            "backend.question_banks_cbse.question_bank.fetch_existing_mcq_signatures",
            return_value=(set(), []),
        ), patch(
            "backend.question_banks_cbse.question_bank.question_bank_generator",
            new=AsyncMock(side_effect=generate),
        ), patch("backend.question_banks_cbse.question_bank.add_mcq_data", return_value=5) as insert:
            data, tokens, count, report = asyncio.run(
                question_bank()._generate_full_pdf_exact_bank(request, 5, ["health.pdf"])
            )

        self.assertEqual(count, 5)
        self.assertEqual(len(data), 5)
        self.assertIn("full_pdf_hard", modes)
        self.assertNotIn("fallback_hard", modes)
        self.assertGreaterEqual(tokens["total_tokens"], 4)
        self.assertEqual(report[-1]["status"], "exact_batch_stored")
        self.assertEqual(insert.call_args.args[1]["difficulty"], "medium")
        self.assertFalse(insert.call_args.args[1]["allow_concept_variants"])

    def test_legacy_explanation_cleanup(self):
        raw = "Using F = ma gives 20 N. Let me re-check the options. If forced to choose, use A."
        self.assertEqual(clean_legacy_explanation(raw), "Using F = ma gives 20 N.")

    def test_all_known_repairs_pass(self):
        for question_id, repair in KNOWN_REPAIRS.items():
            answer = repair["options"][int(repair["correct_option"]) - 1]
            errors = validate_mcq(
                {
                    "question": repair["question"],
                    "options": repair["options"],
                    "correct_answer": answer,
                    "explanation": repair["explanation"],
                },
                repair["difficulty"],
            )
            self.assertEqual(errors, [], f"{question_id}: {errors}")

    def test_partial_generation_response_keeps_complete_objects(self):
        raw = '[{"question":"Complete","options":["A","B","C","D"],"correct_answer":"A"},{"question":"Truncated"'
        parsed = recover_complete_json_objects(raw)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["question"], "Complete")

    def test_parser_preserves_unescaped_latex_in_outer_mcq_array(self):
        raw = r'''[{"question":"Use \(v=u+at\) in \text{m/s}.","options":["1","2","3","4"],"correct_answer":"1","explanation":"\frac{1}{2}"}]'''
        parsed = parse_json(raw)
        self.assertIsInstance(parsed[0], dict)
        self.assertEqual(parsed[0]["options"], ["1", "2", "3", "4"])
        self.assertIn(r"\text{m/s}", parsed[0]["question"])
        self.assertEqual(parsed[0]["explanation"], r"\frac{1}{2}")


if __name__ == "__main__":
    unittest.main()
