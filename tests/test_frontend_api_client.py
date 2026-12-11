import json
from typing import Any

import pytest
import requests

from frontend.api_client import ApiClientError, QBankApiClient


class FakeResponse:
    def __init__(self, payload: Any = None, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.ok = status_code < 400

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("no JSON")
        return self._payload


class FakeSession:
    def __init__(self, response: FakeResponse | None = None, error: Exception | None = None):
        self.response = response or FakeResponse([])
        self.error = error
        self.requests: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append({"method": method, "url": url, **kwargs})
        if self.error:
            raise self.error
        return self.response


def client_with(session: FakeSession) -> QBankApiClient:
    return QBankApiClient("http://api/", session=session)


def test_base_url_is_joined_without_a_double_slash() -> None:
    session = FakeSession(FakeResponse({"status": "ok"}))
    client_with(session).health()
    assert session.requests[0]["url"] == "http://api/api/v1/health"


def test_unavailable_api_gives_a_helpful_message() -> None:
    session = FakeSession(error=requests.ConnectionError("refused"))
    with pytest.raises(ApiClientError, match="FastAPI is unavailable"):
        client_with(session).health()


def test_timeout_gets_its_own_message() -> None:
    session = FakeSession(error=requests.Timeout("slow"))
    with pytest.raises(ApiClientError, match="too long"):
        client_with(session).health()


def test_api_error_detail_is_passed_through() -> None:
    session = FakeSession(FakeResponse({"detail": "Subject not found."}, status_code=404))
    with pytest.raises(ApiClientError, match="Subject not found") as error:
        client_with(session).list_subjects()
    assert error.value.status_code == 404


def test_validation_errors_become_one_readable_sentence() -> None:
    detail = [
        {"msg": "Value error, The question types add up to 9, but the total is 8.", "loc": ["body"]}
    ]
    session = FakeSession(FakeResponse({"detail": detail}, status_code=422))
    with pytest.raises(ApiClientError) as error:
        client_with(session).generate_questions({})
    assert str(error.value) == "The question types add up to 9, but the total is 8."


def test_non_json_error_still_reports_the_status() -> None:
    session = FakeSession(FakeResponse(None, status_code=500))
    with pytest.raises(ApiClientError, match="HTTP 500"):
        client_with(session).stats()


def test_no_content_returns_none() -> None:
    session = FakeSession(FakeResponse(None, status_code=204))
    assert client_with(session).delete_subject(1) is None
    assert session.requests[0]["method"] == "DELETE"


def test_search_sends_only_the_filters_in_use() -> None:
    session = FakeSession(FakeResponse({"items": [], "total": 0}))

    client_with(session).search_questions(subject_id=1, topic_id=7, limit=20, offset=40)

    assert session.requests[0]["params"] == {
        "limit": 20,
        "offset": 40,
        "subject_id": 1,
        "topic_id": 7,
    }


def test_search_returns_the_total_along_with_the_items() -> None:
    session = FakeSession(FakeResponse({"items": [{"question_id": 1}], "total": 569208}))
    assert client_with(session).search_questions()["total"] == 569208


def test_search_rejects_an_unexpected_shape() -> None:
    session = FakeSession(FakeResponse({"total": 1}))
    with pytest.raises(ApiClientError, match="Unexpected question-list"):
        client_with(session).search_questions()


def test_chapter_list_passes_its_subject() -> None:
    session = FakeSession(FakeResponse([]))
    client_with(session).list_chapters(subject_id=1, active_only=True)
    assert session.requests[0]["params"] == {"active_only": True, "subject_id": 1}


def test_topic_list_can_filter_by_chapter_or_subject() -> None:
    session = FakeSession(FakeResponse([]))
    client_with(session).list_topics(chapter_id=3)
    assert session.requests[0]["params"] == {"active_only": False, "chapter_id": 3}


def test_upload_sends_the_subject_chapter_and_file() -> None:
    session = FakeSession(FakeResponse({"message": "ok", "source": {}}))

    client_with(session).upload_source(1, 3, "notes.pdf", b"%PDF-1.7")

    request = session.requests[0]
    assert request["url"].endswith("/api/v1/sources/upload")
    assert request["data"] == {"subject_id": "1", "chapter_id": "3"}
    assert request["files"]["file"] == ("notes.pdf", b"%PDF-1.7", "application/pdf")


def test_generation_allows_a_long_timeout() -> None:
    session = FakeSession(FakeResponse({"questions": []}))
    client_with(session).generate_questions({"chapter_id": 3})
    assert session.requests[0]["timeout"] == 300
    assert json.dumps(session.requests[0]["json"]) == '{"chapter_id": 3}'


def test_generation_rejects_an_unexpected_shape() -> None:
    session = FakeSession(FakeResponse({"generated_count": 1}))
    with pytest.raises(ApiClientError, match="Unexpected question-generator"):
        client_with(session).generate_questions({})


def test_list_endpoints_reject_a_non_list() -> None:
    session = FakeSession(FakeResponse({"oops": True}))
    with pytest.raises(ApiClientError, match="Unexpected list"):
        client_with(session).list_sources()
