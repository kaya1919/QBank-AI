from typing import Any

from fastapi.testclient import TestClient

from backend.app.api.routes import generator as generator_routes

P = "/api/v1"


def create_curriculum(client: TestClient, class_name: str = "12") -> tuple[int, int, int]:
    subject = client.post(
        f"{P}/subjects", json={"subject_name": "Physics", "class_name": class_name}
    )
    subject_id = subject.json()["subject_id"]
    chapter = client.post(
        f"{P}/chapters", json={"subject_id": subject_id, "chapter_name": "Ray Optics"}
    )
    chapter_id = chapter.json()["chapter_id"]
    topic = client.post(
        f"{P}/topics", json={"chapter_id": chapter_id, "topic_name": "Total Internal Reflection"}
    )
    return subject_id, chapter_id, topic.json()["topic_id"]


def upload(
    client: TestClient, subject_id: int, chapter_id: int, content: bytes, name: str = "notes.pdf"
) -> Any:
    return client.post(
        f"{P}/sources/upload",
        data={"subject_id": subject_id, "chapter_id": chapter_id},
        files={"file": (name, content, "application/pdf")},
    )


def mcq_payload(chapter_id: int, topic_id: int | None = None) -> dict[str, Any]:
    return {
        "question_text": "Which fraction is equivalent to one half?",
        "question_type": "MCQ",
        "difficulty": "EASY",
        "answer": "2/4",
        "explanation": "Multiplying top and bottom by two gives 2/4.",
        "options": ["1/4", "2/4", "3/4", "4/4"],
        "chapter_id": chapter_id,
        "topic_id": topic_id,
    }


def generation_body(chapter_id: int, topic_id: int, counts: dict[str, int]) -> dict[str, Any]:
    return {
        "chapter_id": chapter_id,
        "topic_id": topic_id,
        "difficulty": "medium",
        "number_of_questions": sum(counts.values()),
        "question_type_counts": counts,
    }


# --- Health ---------------------------------------------------------------------------


def test_health(client: TestClient) -> None:
    response = client.get(f"{P}/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


# --- Academic -------------------------------------------------------------------------


def test_academic_hierarchy_links_subject_chapter_topic(client: TestClient) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)

    subjects = client.get(f"{P}/subjects").json()
    assert [item["subject_label"] for item in subjects] == ["Class 12 · Physics"]
    assert subjects[0]["chapter_count"] == 1

    chapters = client.get(f"{P}/chapters", params={"subject_id": subject_id}).json()
    assert chapters[0]["subject_label"] == "Class 12 · Physics"
    assert chapters[0]["topic_count"] == 2

    topics = client.get(f"{P}/topics", params={"chapter_id": chapter_id}).json()
    assert [topic["topic_name"] for topic in topics] == ["Overall", "Total Internal Reflection"]
    selected = next(topic for topic in topics if topic["topic_id"] == topic_id)
    assert selected["chapter_name"] == "Ray Optics"
    assert selected["subject_id"] == subject_id


def test_every_chapter_has_a_protected_overall_topic(client: TestClient) -> None:
    subject = client.post(
        f"{P}/subjects", json={"subject_name": "Physics", "class_name": "12"}
    ).json()
    chapter = client.post(
        f"{P}/chapters",
        json={"subject_id": subject["subject_id"], "chapter_name": "Ray Optics"},
    ).json()

    assert chapter["topic_count"] == 1
    overall = client.get(f"{P}/topics", params={"chapter_id": chapter["chapter_id"]}).json()[0]
    assert (overall["topic_name"], overall["code"], overall["order_no"]) == (
        "Overall",
        "__OVERALL__",
        0,
    )
    assert (
        client.put(f"{P}/topics/{overall['topic_id']}", json={"topic_name": "Changed"}).status_code
        == 409
    )
    assert client.delete(f"{P}/topics/{overall['topic_id']}").status_code == 409
    assert client.delete(f"{P}/chapters/{chapter['chapter_id']}").status_code == 204


def test_duplicate_names_are_refused_ignoring_case(client: TestClient) -> None:
    subject_id, chapter_id, _ = create_curriculum(client)

    assert (
        client.post(
            f"{P}/subjects", json={"subject_name": "PHYSICS", "class_name": "12"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{P}/chapters", json={"subject_id": subject_id, "chapter_name": "ray optics"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{P}/topics",
            json={"chapter_id": chapter_id, "topic_name": "total internal reflection"},
        ).status_code
        == 409
    )


def test_same_subject_name_is_allowed_in_another_class(client: TestClient) -> None:
    create_curriculum(client)
    response = client.post(f"{P}/subjects", json={"subject_name": "Physics", "class_name": "11"})
    assert response.status_code == 201


def test_chapter_requires_an_existing_subject(client: TestClient) -> None:
    response = client.post(f"{P}/chapters", json={"subject_id": 9999, "chapter_name": "Anything"})
    assert response.status_code == 404


def test_blank_names_are_rejected(client: TestClient) -> None:
    response = client.post(f"{P}/subjects", json={"subject_name": "   ", "class_name": "12"})
    assert response.status_code == 422


def test_curriculum_can_be_edited_and_marked_inactive(client: TestClient) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)

    chapter = client.put(
        f"{P}/chapters/{chapter_id}",
        json={"chapter_name": "Optics", "code": "PH09", "order_no": 9, "status": "INACTIVE"},
    ).json()
    assert (chapter["chapter_name"], chapter["code"], chapter["order_no"]) == (
        "Optics",
        "PH09",
        9,
    )

    assert client.get(f"{P}/chapters", params={"active_only": True}).json() == []
    assert len(client.get(f"{P}/chapters").json()) == 1

    topic = client.put(f"{P}/topics/{topic_id}", json={"topic_name": "TIR"}).json()
    assert topic["topic_name"] == "TIR"
    assert client.put(f"{P}/subjects/{subject_id}", json={"code": "042"}).json()["code"] == "042"


def test_dropdown_lists_are_not_truncated_at_fifty(client: TestClient) -> None:
    subject_id, _, _ = create_curriculum(client)
    for number in range(60):
        client.post(
            f"{P}/chapters", json={"subject_id": subject_id, "chapter_name": f"Chapter {number}"}
        )
    assert len(client.get(f"{P}/chapters", params={"subject_id": subject_id}).json()) == 61


def test_delete_is_blocked_while_content_depends_on_it(client: TestClient) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    question = client.post(f"{P}/questions", json=mcq_payload(chapter_id, topic_id)).json()

    response = client.delete(f"{P}/topics/{topic_id}")
    assert response.status_code == 409
    assert "1 question" in response.json()["detail"]
    assert client.delete(f"{P}/chapters/{chapter_id}").status_code == 409
    assert "1 chapter" in client.delete(f"{P}/subjects/{subject_id}").json()["detail"]

    assert client.delete(f"{P}/questions/{question['question_id']}").status_code == 204
    assert client.delete(f"{P}/topics/{topic_id}").status_code == 204
    assert client.delete(f"{P}/chapters/{chapter_id}").status_code == 204
    assert client.delete(f"{P}/subjects/{subject_id}").status_code == 204


# --- Sources --------------------------------------------------------------------------


def test_upload_attaches_a_pdf_to_subject_and_chapter(
    client: TestClient, sample_pdf: bytes, isolated_files
) -> None:
    subject_id, chapter_id, _ = create_curriculum(client)

    response = upload(client, subject_id, chapter_id, sample_pdf)

    assert response.status_code == 201
    body = response.json()
    assert body["already_submitted"] is False
    assert body["message"] == ("Source submitted to Class 12 · Physics › Ray Optics: notes.pdf")
    assert body["source"]["page_count"] == 3
    assert body["source"]["image_page_count"] == 0
    assert (isolated_files / "notes.pdf").read_bytes() == sample_pdf

    listed = client.get(f"{P}/sources", params={"chapter_id": chapter_id}).json()
    assert [item["file_name"] for item in listed] == ["notes.pdf"]
    assert listed[0]["subject_label"] == "Class 12 · Physics"


def test_resubmitting_the_same_file_changes_nothing(client: TestClient, sample_pdf: bytes) -> None:
    subject_id, chapter_id, _ = create_curriculum(client)
    upload(client, subject_id, chapter_id, sample_pdf)

    response = upload(client, subject_id, chapter_id, sample_pdf)

    assert response.json()["already_submitted"] is True
    assert len(client.get(f"{P}/sources").json()) == 1


def test_one_pdf_can_serve_two_chapters(client: TestClient, sample_pdf: bytes) -> None:
    subject_id, chapter_id, _ = create_curriculum(client)
    other = client.post(
        f"{P}/chapters", json={"subject_id": subject_id, "chapter_name": "Wave Optics"}
    )

    assert upload(client, subject_id, chapter_id, sample_pdf).status_code == 201
    assert upload(client, subject_id, other.json()["chapter_id"], sample_pdf).status_code == 201

    assert len(client.get(f"{P}/sources").json()) == 2


def test_upload_rejects_a_chapter_from_another_subject(
    client: TestClient, sample_pdf: bytes
) -> None:
    _, chapter_id, _ = create_curriculum(client)
    other = client.post(
        f"{P}/subjects", json={"subject_name": "History", "class_name": "12"}
    ).json()

    response = upload(client, other["subject_id"], chapter_id, sample_pdf)

    assert response.status_code == 422
    assert "does not belong" in response.json()["detail"]


def test_upload_rejects_a_file_that_is_not_a_pdf(client: TestClient) -> None:
    subject_id, chapter_id, _ = create_curriculum(client)
    response = upload(client, subject_id, chapter_id, b"not a pdf")
    assert response.status_code == 422


def test_deleting_a_source_keeps_its_questions_and_a_shared_file(
    client: TestClient, sample_pdf: bytes, isolated_files, fake_llm
) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    other = client.post(
        f"{P}/chapters", json={"subject_id": subject_id, "chapter_name": "Wave Optics"}
    )
    source = upload(client, subject_id, chapter_id, sample_pdf).json()["source"]
    second = upload(client, subject_id, other.json()["chapter_id"], sample_pdf).json()["source"]
    generated = client.post(
        f"{P}/question-generator/generate",
        json=generation_body(chapter_id, topic_id, {"MCQ": 1}),
    ).json()
    client.post(
        f"{P}/question-generator/save-to-question-bank",
        json={
            "generation_run_id": generated["generation_run_id"],
            "chapter_id": chapter_id,
            "topic_id": topic_id,
            "questions": generated["questions"],
        },
    )

    assert client.delete(f"{P}/sources/{source['source_id']}").status_code == 204

    assert client.get(f"{P}/questions").json()["total"] == 1
    assert client.get(f"{P}/questions").json()["items"][0]["source_id"] is None
    assert (isolated_files / "notes.pdf").is_file(), "another chapter still uses this file"

    assert client.delete(f"{P}/sources/{second['source_id']}").status_code == 204
    assert not (isolated_files / "notes.pdf").exists()


# --- Questions and Browse -------------------------------------------------------------


def test_question_crud(client: TestClient) -> None:
    _, chapter_id, topic_id = create_curriculum(client)
    created = client.post(f"{P}/questions", json=mcq_payload(chapter_id, topic_id))
    assert created.status_code == 201
    question_id = created.json()["question_id"]
    assert created.json()["marks"] == 1, "marks default to the format's marks"
    assert created.json()["topic_name"] == "Total Internal Reflection"

    assert client.get(f"{P}/questions/{question_id}").json()["answer"] == "2/4"

    updated = client.put(f"{P}/questions/{question_id}", json={"difficulty": "MEDIUM"})
    assert updated.status_code == 200
    assert updated.json()["difficulty"] == "MEDIUM"

    assert client.delete(f"{P}/questions/{question_id}").status_code == 204
    assert client.get(f"{P}/questions/{question_id}").status_code == 404


def test_mcq_answer_must_match_an_option(client: TestClient) -> None:
    _, chapter_id, topic_id = create_curriculum(client)
    payload = mcq_payload(chapter_id, topic_id) | {"answer": "5/4"}

    response = client.post(f"{P}/questions", json=payload)

    assert response.status_code == 422
    assert "must exactly match" in str(response.json()["detail"])


def test_marks_must_suit_the_format(client: TestClient) -> None:
    _, chapter_id, topic_id = create_curriculum(client)
    payload = mcq_payload(chapter_id, topic_id) | {"marks": 5}
    assert client.post(f"{P}/questions", json=payload).status_code == 422


def test_invalid_update_returns_a_clear_message_not_a_server_error(client: TestClient) -> None:
    _, chapter_id, topic_id = create_curriculum(client)
    question = client.post(f"{P}/questions", json=mcq_payload(chapter_id, topic_id)).json()

    response = client.put(
        f"{P}/questions/{question['question_id']}", json={"answer": "not an option"}
    )

    assert response.status_code == 422
    assert "must exactly match" in response.json()["detail"]


def test_changing_type_applies_the_new_formats_marks(client: TestClient) -> None:
    _, chapter_id, topic_id = create_curriculum(client)
    question = client.post(f"{P}/questions", json=mcq_payload(chapter_id, topic_id)).json()

    response = client.put(
        f"{P}/questions/{question['question_id']}",
        json={"question_type": "LA_5", "options": None, "answer": "A long answer."},
    )

    assert response.status_code == 200
    assert response.json()["marks"] == 5


def test_assertion_reason_gets_the_standard_options(client: TestClient) -> None:
    _, chapter_id, _ = create_curriculum(client)
    option = "Assertion (A) is true, but Reason (R) is false."
    response = client.post(
        f"{P}/questions",
        json={
            "question_text": "Assertion (A): x.\nReason (R): y.",
            "question_type": "AR",
            "difficulty": "EASY",
            "answer": option,
            "chapter_id": chapter_id,
        },
    )
    assert response.status_code == 201
    assert len(response.json()["options"]) == 4
    assert option in response.json()["options"]


def test_topic_must_belong_to_selected_chapter(client: TestClient) -> None:
    subject_id, _, topic_id = create_curriculum(client)
    second = client.post(
        f"{P}/chapters", json={"subject_id": subject_id, "chapter_name": "Other"}
    ).json()

    response = client.post(f"{P}/questions", json=mcq_payload(second["chapter_id"], topic_id))

    assert response.status_code == 422
    assert "does not belong" in response.json()["detail"]


def test_browse_total_reflects_each_filter(client: TestClient) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    other_subject = client.post(
        f"{P}/subjects", json={"subject_name": "History", "class_name": "12"}
    ).json()
    other_chapter = client.post(
        f"{P}/chapters", json={"subject_id": other_subject["subject_id"], "chapter_name": "Harappa"}
    ).json()
    for index in range(3):
        client.post(
            f"{P}/questions",
            json=mcq_payload(chapter_id, topic_id) | {"question_text": f"Optics {index}?"},
        )
    client.post(
        f"{P}/questions",
        json=mcq_payload(chapter_id) | {"question_text": "No topic?", "difficulty": "HARD"},
    )
    client.post(
        f"{P}/questions",
        json=mcq_payload(other_chapter["chapter_id"]) | {"question_text": "Harappan seals?"},
    )

    def total(**params: int | str) -> int:
        return client.get(f"{P}/questions", params=params).json()["total"]

    assert total() == 5, "no filter counts the whole bank"
    assert total(subject_id=subject_id) == 4
    assert total(subject_id=other_subject["subject_id"]) == 1
    assert total(chapter_id=chapter_id) == 4
    assert total(topic_id=topic_id) == 3
    assert total(difficulty="HARD") == 1
    assert total(search="harappan") == 1
    assert total(subject_id=subject_id, search="harappan") == 0


def test_browse_reports_the_full_total_while_returning_one_page(client: TestClient) -> None:
    _, chapter_id, _ = create_curriculum(client)
    for index in range(25):
        client.post(
            f"{P}/questions", json=mcq_payload(chapter_id) | {"question_text": f"Question {index}?"}
        )

    page = client.get(f"{P}/questions", params={"limit": 20, "offset": 20}).json()

    assert page["total"] == 25
    assert len(page["items"]) == 5


def test_search_treats_percent_as_plain_text(client: TestClient) -> None:
    _, chapter_id, _ = create_curriculum(client)
    client.post(
        f"{P}/questions", json=mcq_payload(chapter_id) | {"question_text": "Grew 5% a year"}
    )
    client.post(f"{P}/questions", json=mcq_payload(chapter_id) | {"question_text": "Grew a lot"})

    assert client.get(f"{P}/questions", params={"search": "5%"}).json()["total"] == 1
    assert client.get(f"{P}/questions", params={"search": "%"}).json()["total"] == 1


def test_stats_count_every_format(client: TestClient) -> None:
    _, chapter_id, topic_id = create_curriculum(client)
    client.post(f"{P}/questions", json=mcq_payload(chapter_id, topic_id))
    client.post(
        f"{P}/questions",
        json={
            "question_text": "Explain.",
            "question_type": "LA_5",
            "difficulty": "HARD",
            "answer": "Because.",
            "chapter_id": chapter_id,
        },
    )

    stats = client.get(f"{P}/stats").json()

    assert stats["questions"] == 2
    assert stats["by_type"] == {"LA_5": 1, "MCQ": 1}
    assert stats["by_subject"] == {"Class 12 · Physics": 2}
    assert stats["topics_covered"] == 1


# --- Generator ------------------------------------------------------------------------


def test_generator_status_reports_a_missing_key_without_any_network_call(
    client: TestClient,
) -> None:
    response = client.get(f"{P}/question-generator/status")
    assert response.status_code == 200
    assert response.json()["configured"] is False
    assert "GOOGLE_API_KEY" in response.json()["message"]


def test_formats_follow_the_subjects_paper_pattern(client: TestClient) -> None:
    def formats_for(name: str, class_name: str = "12") -> dict[str, Any]:
        subject = client.post(
            f"{P}/subjects", json={"subject_name": name, "class_name": class_name}
        ).json()
        return client.get(
            f"{P}/question-generator/formats", params={"subject_id": subject["subject_id"]}
        ).json()

    history = formats_for("History")
    codes = {item["code"]: item for item in history["formats"]}
    assert codes["LA_8"]["marks"] == 8
    assert codes["LA_8"]["word_range"] == [300, 350]
    assert codes["CASE"]["label"] == "Source Based"
    assert "21 MCQ" in history["blueprint"]

    economics = {item["code"] for item in formats_for("Economics")["formats"]}
    assert {"SA_4", "LA_6"} <= economics

    junior = formats_for("7TH MATHS", class_name="7")
    assert junior["blueprint"] is None, "the Class XII pattern must not be shown for Class 7"
    assert {"MCQ", "VSA", "SA_2", "SA_3", "LA_5"} <= {item["code"] for item in junior["formats"]}


def test_generation_needs_a_source_first(client: TestClient, fake_llm) -> None:
    _, chapter_id, topic_id = create_curriculum(client)

    response = client.post(
        f"{P}/question-generator/generate", json=generation_body(chapter_id, topic_id, {"MCQ": 1})
    )

    assert response.status_code == 422
    assert "Submit a source PDF" in response.json()["detail"]
    assert fake_llm.calls == []


def test_counts_must_add_up_to_the_total(client: TestClient, sample_pdf: bytes, fake_llm) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    upload(client, subject_id, chapter_id, sample_pdf)
    body = generation_body(chapter_id, topic_id, {"MCQ": 2, "LA_5": 1})
    body["number_of_questions"] = 5

    response = client.post(f"{P}/question-generator/generate", json=body)

    assert response.status_code == 422
    assert "add up to 3" in str(response.json()["detail"])
    assert fake_llm.calls == []


def test_unknown_question_type_is_rejected(client: TestClient) -> None:
    _, chapter_id, topic_id = create_curriculum(client)
    response = client.post(
        f"{P}/question-generator/generate",
        json=generation_body(chapter_id, topic_id, {"ESSAY": 1}),
    )
    assert response.status_code == 422


def test_topic_must_belong_to_the_chapter_when_generating(
    client: TestClient, sample_pdf: bytes, fake_llm
) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    other = client.post(
        f"{P}/chapters", json={"subject_id": subject_id, "chapter_name": "Other"}
    ).json()
    upload(client, subject_id, other["chapter_id"], sample_pdf)

    response = client.post(
        f"{P}/question-generator/generate",
        json=generation_body(other["chapter_id"], topic_id, {"MCQ": 1}),
    )

    assert response.status_code == 422
    assert "does not belong" in response.json()["detail"]


def test_full_flow_from_upload_to_browse_for_every_format(
    client: TestClient, sample_pdf: bytes, fake_llm
) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    upload(client, subject_id, chapter_id, sample_pdf)
    counts = {"MCQ": 2, "AR": 1, "VSA": 1, "SA_2": 1, "SA_3": 1, "LA_5": 1, "CASE": 1}

    estimate = client.post(
        f"{P}/question-generator/estimate", json=generation_body(chapter_id, topic_id, counts)
    ).json()
    assert estimate["cost_usd"] > 0
    assert estimate["context"]["scope"] == "topic_section"
    assert fake_llm.calls == [], "an estimate must never call the model"

    result = client.post(
        f"{P}/question-generator/generate", json=generation_body(chapter_id, topic_id, counts)
    ).json()
    assert result["generated_count"] == 8, (result["shortfall"], result["rejected"])
    assert result["answers_checked"] is True
    assert result["difficulty_checked"] is True
    assert result["shortfall"] == {}
    assert result["answers_checked"] is True
    assert result["usage"]["cost_usd"] > 0

    marks = {question["question_type"]: question["marks"] for question in result["questions"]}
    assert marks == {
        "MCQ": 1,
        "AR": 1,
        "VSA": 1,
        "SA_2": 2,
        "SA_3": 3,
        "LA_5": 5,
        "CASE": 4,
    }

    saved = client.post(
        f"{P}/question-generator/save-to-question-bank",
        json={
            "generation_run_id": result["generation_run_id"],
            "chapter_id": chapter_id,
            "topic_id": topic_id,
            "questions": result["questions"],
        },
    ).json()
    assert saved["saved_count"] == 8
    assert saved["by_type"]["CASE"] == 1

    # This is what used to be broken: subjective questions saved but were never listed.
    page = client.get(f"{P}/questions", params={"topic_id": topic_id, "limit": 50}).json()
    assert page["total"] == 8
    assert {item["question_type"] for item in page["items"]} == set(counts)

    stored = {item["question_type"]: item for item in page["items"]}
    assert stored["LA_5"]["marking_scheme"][0]["point"] == "first idea"
    assert stored["CASE"]["sub_parts"][1]["answer"] == "s"
    assert stored["MCQ"]["answer"] == "second choice"

    runs = client.get(f"{P}/question-generator/runs").json()
    assert runs[0]["status"] == "GENERATED"
    assert runs[0]["saved_count"] == 8
    assert runs[0]["subject_label"] == "Class 12 · Physics"
    generation = client.get(f"{P}/stats").json()["generation"]
    assert generation["runs"] == 1
    # Numbers, not text: MySQL returns sums as decimals, which JSON would turn into strings.
    assert all(isinstance(generation[key], int) for key in ("input_tokens", "questions_generated"))
    assert isinstance(generation["cost_usd"], float)


def test_overall_generates_from_the_whole_pdf(
    client: TestClient, sample_pdf: bytes, fake_llm
) -> None:
    subject_id, chapter_id, _ = create_curriculum(client)
    upload(client, subject_id, chapter_id, sample_pdf)
    topics = client.get(f"{P}/topics", params={"chapter_id": chapter_id}).json()
    overall_id = next(topic["topic_id"] for topic in topics if topic["code"] == "__OVERALL__")
    body = generation_body(chapter_id, overall_id, {"MCQ": 1})

    estimate = client.post(f"{P}/question-generator/estimate", json=body).json()
    assert estimate["context"]["scope"] == "whole_pdf"
    assert estimate["context"]["pages"] == ["notes.pdf (p. 1-3)"]

    result = client.post(f"{P}/question-generator/generate", json=body).json()
    assert result["generated_count"] == 1
    authoring_prompt = next(
        call["prompt"] for call in fake_llm.calls if "WRITE EXACTLY" in call["prompt"]
    )
    assert "Whole chapter" in authoring_prompt
    assert "Distribute the questions across different ideas" in authoring_prompt
    assert 'test the topic "Overall"' not in authoring_prompt


def test_saving_the_same_batch_twice_does_not_duplicate(
    client: TestClient, sample_pdf: bytes, fake_llm
) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    upload(client, subject_id, chapter_id, sample_pdf)
    result = client.post(
        f"{P}/question-generator/generate", json=generation_body(chapter_id, topic_id, {"MCQ": 2})
    ).json()
    body = {"chapter_id": chapter_id, "topic_id": topic_id, "questions": result["questions"]}

    client.post(f"{P}/question-generator/save-to-question-bank", json=body)
    again = client.post(f"{P}/question-generator/save-to-question-bank", json=body).json()

    assert again["saved_count"] == 0
    assert again["skipped_duplicates"] == 2
    assert client.get(f"{P}/questions").json()["total"] == 2


def test_failed_generation_is_recorded_and_reported(
    client: TestClient, sample_pdf: bytes, fake_llm
) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    upload(client, subject_id, chapter_id, sample_pdf)
    fake_llm.fail_with = generator_routes.GeneratorServiceError("Gemini's rate limit was reached.")

    response = client.post(
        f"{P}/question-generator/generate", json=generation_body(chapter_id, topic_id, {"MCQ": 1})
    )

    assert response.status_code == 503
    assert "rate limit" in response.json()["detail"]
    run = client.get(f"{P}/question-generator/runs").json()[0]
    assert run["status"] == "FAILED"
    assert "rate limit" in run["error"]


def test_generation_is_capped_per_run(client: TestClient, sample_pdf: bytes, fake_llm) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    upload(client, subject_id, chapter_id, sample_pdf)

    response = client.post(
        f"{P}/question-generator/generate",
        json=generation_body(chapter_id, topic_id, {"MCQ": 51}),
    )

    assert response.status_code == 422
    assert "at most 50" in response.json()["detail"]


def test_deleting_a_topic_keeps_the_cost_history(
    client: TestClient, sample_pdf: bytes, fake_llm
) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    upload(client, subject_id, chapter_id, sample_pdf)
    client.post(
        f"{P}/question-generator/generate", json=generation_body(chapter_id, topic_id, {"MCQ": 1})
    )

    assert client.delete(f"{P}/topics/{topic_id}").status_code == 204

    runs = client.get(f"{P}/question-generator/runs").json()
    assert len(runs) == 1
    assert runs[0]["topic_name"] is None
    assert runs[0]["cost_usd"] > 0


def test_a_retry_avoids_questions_generated_earlier_but_not_saved(
    client: TestClient, sample_pdf: bytes, fake_llm
) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    upload(client, subject_id, chapter_id, sample_pdf)
    body = generation_body(chapter_id, topic_id, {"MCQ": 1}) | {
        "avoid_questions": ["Why does a wilting houseplant recover after watering?"]
    }

    response = client.post(f"{P}/question-generator/generate", json=body)

    assert response.status_code == 200, response.text
    authoring = [call["prompt"] for call in fake_llm.calls if "WRITE EXACTLY" in call["prompt"]]
    assert "wilting houseplant" in authoring[0]


def test_generator_status_gives_the_rupee_rate_for_cost_display(client: TestClient) -> None:
    status = client.get(f"{P}/question-generator/status").json()
    assert status["usd_to_inr"] > 0


# --- Difficulty mix ---------------------------------------------------------------------


def test_a_difficulty_mix_splits_the_questions_across_levels(
    client: TestClient, sample_pdf: bytes, fake_llm
) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    upload(client, subject_id, chapter_id, sample_pdf)
    body = generation_body(chapter_id, topic_id, {"MCQ": 6, "SA_3": 4}) | {
        "difficulty_mix": {"easy": 30, "medium": 20, "hard": 50}
    }

    estimate = client.post(f"{P}/question-generator/estimate", json=body).json()
    plan = estimate["difficulty_plan"]
    assert {level: sum(counts.values()) for level, counts in plan.items()} == {
        "easy": 3,
        "medium": 2,
        "hard": 5,
    }
    assert fake_llm.calls == []

    result = client.post(f"{P}/question-generator/generate", json=body).json()

    levels = [question["difficulty"] for question in result["questions"]]
    assert result["generated_count"] == 10, (result["shortfall"], result["rejected"])
    assert (levels.count("EASY"), levels.count("MEDIUM"), levels.count("HARD")) == (3, 2, 5)
    assert result["difficulty_plan"] == plan
    authoring = [call["prompt"] for call in fake_llm.calls if "WRITE EXACTLY" in call["prompt"]]
    for level in ("Easy", "Medium", "Hard"):
        assert any(level.upper() in prompt or level in prompt for prompt in authoring)
    run = client.get(f"{P}/question-generator/runs").json()[0]
    assert run["difficulty"] == "MIXED"


def test_a_mix_with_one_level_is_an_ordinary_single_level_run(
    client: TestClient, sample_pdf: bytes, fake_llm
) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    upload(client, subject_id, chapter_id, sample_pdf)
    body = generation_body(chapter_id, topic_id, {"MCQ": 2}) | {
        "difficulty_mix": {"easy": 0, "medium": 0, "hard": 100}
    }

    result = client.post(f"{P}/question-generator/generate", json=body).json()

    assert {question["difficulty"] for question in result["questions"]} == {"HARD"}
    assert client.get(f"{P}/question-generator/runs").json()[0]["difficulty"] == "HARD"


def test_a_difficulty_mix_must_add_up_to_100(client: TestClient) -> None:
    body = generation_body(1, 1, {"MCQ": 2}) | {
        "difficulty_mix": {"easy": 30, "medium": 30, "hard": 30}
    }

    response = client.post(f"{P}/question-generator/estimate", json=body)

    assert response.status_code == 422
    assert "90%" in response.text


def test_a_difficulty_plan_must_match_the_type_counts(client: TestClient) -> None:
    body = generation_body(1, 1, {"MCQ": 2}) | {
        "difficulty_plan": {"easy": {"MCQ": 1}, "hard": {"SA_3": 1}}
    }

    response = client.post(f"{P}/question-generator/estimate", json=body)

    assert response.status_code == 422
    assert "does not match" in response.text


def test_missing_questions_are_reported_by_level_and_regenerated_at_those_levels(
    client: TestClient, sample_pdf: bytes, fake_llm
) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    upload(client, subject_id, chapter_id, sample_pdf)
    # Every Hard draft is judged Easy: two levels below, so it is rejected, not kept.
    fake_llm.verify_actual_difficulty = {"": "EASY"}
    body = generation_body(chapter_id, topic_id, {"MCQ": 2, "SA_3": 2}) | {
        "difficulty_mix": {"easy": 50, "medium": 0, "hard": 50}
    }

    result = client.post(f"{P}/question-generator/generate", json=body).json()

    assert result["shortfall_by_difficulty"] == {"hard": {"MCQ": 1, "SA_3": 1}}
    assert result["shortfall"] == {"MCQ": 1, "SA_3": 1}

    fake_llm.verify_actual_difficulty = {}
    fake_llm.calls.clear()
    retry = client.post(
        f"{P}/question-generator/generate",
        json=generation_body(chapter_id, topic_id, result["shortfall"])
        | {"difficulty_plan": result["shortfall_by_difficulty"]},
    ).json()

    assert retry["shortfall"] == {}
    assert {question["difficulty"] for question in retry["questions"]} == {"HARD"}


def test_saved_questions_are_avoided_only_when_asked(
    client: TestClient, sample_pdf: bytes, fake_llm
) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    upload(client, subject_id, chapter_id, sample_pdf)
    saved = client.post(f"{P}/questions", json=mcq_payload(chapter_id, topic_id))
    assert saved.status_code < 300, saved.text
    text = mcq_payload(chapter_id, topic_id)["question_text"]
    body = generation_body(chapter_id, topic_id, {"MCQ": 1})

    for avoid, expected in ((True, True), (False, False)):
        fake_llm.calls.clear()
        client.post(f"{P}/question-generator/generate", json=body | {"avoid_saved": avoid})
        assert any(text in call["prompt"] for call in fake_llm.calls) is expected


def test_question_search_can_be_sorted(client: TestClient) -> None:
    _, chapter_id, topic_id = create_curriculum(client)
    for text, difficulty in (
        ("Which fraction is a medium one?", "MEDIUM"),
        ("Which fraction is a hard one?", "HARD"),
        ("Which fraction is an easy one?", "EASY"),
    ):
        payload = mcq_payload(chapter_id, topic_id) | {
            "question_text": text,
            "difficulty": difficulty,
        }
        assert client.post(f"{P}/questions", json=payload).status_code == 201

    def order(sort: str) -> list[str]:
        items = client.get(f"{P}/questions", params={"sort": sort}).json()["items"]
        return [item["difficulty"] for item in items]

    assert order("easy_first") == ["EASY", "MEDIUM", "HARD"]
    assert order("hard_first") == ["HARD", "MEDIUM", "EASY"]
    assert order("oldest") == ["MEDIUM", "HARD", "EASY"]
    assert client.get(f"{P}/questions", params={"sort": "sideways"}).status_code == 422


def test_coverage_counts_each_topic_by_difficulty_and_lists_empty_ones(
    client: TestClient,
) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    empty = client.post(f"{P}/topics", json={"chapter_id": chapter_id, "topic_name": "Prisms"})
    empty_id = empty.json()["topic_id"]
    for difficulty in ("EASY", "EASY", "HARD"):
        payload = mcq_payload(chapter_id, topic_id) | {"difficulty": difficulty}
        assert client.post(f"{P}/questions", json=payload).status_code == 201
    assert client.post(f"{P}/questions", json=mcq_payload(chapter_id)).status_code == 201

    chapters = client.get(f"{P}/coverage", params={"subject_id": subject_id}).json()["chapters"]

    assert len(chapters) == 1
    chapter = chapters[0]
    assert chapter["total"] == 4
    assert chapter["sources"] == 0
    assert chapter["without_topic"] == 1
    topics = {topic["topic_id"]: topic for topic in chapter["topics"]}
    assert topics[topic_id]["total"] == 3
    assert topics[topic_id]["by_difficulty"] == {"EASY": 2, "MEDIUM": 0, "HARD": 1}
    assert topics[topic_id]["by_type"] == {"MCQ": 3}
    assert topics[empty_id]["total"] == 0
    assert sum(topic["overall"] for topic in chapter["topics"]) == 1
    other_subject = create_curriculum(client, class_name="11")[0]
    assert (
        client.get(f"{P}/coverage", params={"subject_id": other_subject}).json()["chapters"][0][
            "total"
        ]
        == 0
    )
    assert len(client.get(f"{P}/coverage").json()["chapters"]) == 2
