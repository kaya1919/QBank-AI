from fastapi.testclient import TestClient


def source_payload() -> dict[str, str]:
    return {
        "file_name": "hegp201.pdf",
        "sha256": "a" * 64,
        "academic_session": "2026-27",
        "class_name": "8",
        "subject": "Mathematics",
        "book": "Book 2",
        "language": "English",
        "lifecycle_status": "ACTIVE",
    }


def test_health(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_source_chapter_topic_flow(client: TestClient) -> None:
    source_response = client.post("/api/v1/sources", json=source_payload())
    assert source_response.status_code == 201
    source_id = source_response.json()["id"]

    chapter_response = client.post(
        "/api/v1/chapters",
        json={"source_id": source_id, "name": "Fractions in Disguise", "code": "CH01"},
    )
    assert chapter_response.status_code == 201
    chapter_id = chapter_response.json()["id"]

    topic_response = client.post(
        "/api/v1/topics",
        json={"chapter_id": chapter_id, "name": "Equivalent Fractions", "code": "T01"},
    )
    assert topic_response.status_code == 201

    assert len(client.get("/api/v1/sources").json()) == 1
    assert len(client.get(f"/api/v1/chapters?source_id={source_id}").json()) == 1
    assert len(client.get(f"/api/v1/topics?chapter_id={chapter_id}").json()) == 1


def test_duplicate_source_hash_is_rejected(client: TestClient) -> None:
    assert client.post("/api/v1/sources", json=source_payload()).status_code == 201
    response = client.post("/api/v1/sources", json=source_payload())
    assert response.status_code == 409

