from typing import Any

import requests

GENERATION_TIMEOUT_SECONDS = 300
UPLOAD_TIMEOUT_SECONDS = 90


class ApiClientError(RuntimeError):
    """Raised when the FastAPI service cannot satisfy a frontend request."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def _error_message(response: requests.Response) -> str:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, list):
        # FastAPI request validation returns a list of problems; show them as a sentence.
        messages = [
            str(item.get("msg", "")).removeprefix("Value error, ")
            for item in detail
            if isinstance(item, dict)
        ]
        detail = " ".join(message for message in messages if message)
    return str(detail or f"FastAPI returned HTTP {response.status_code}.")


class QBankApiClient:
    def __init__(
        self,
        base_url: str,
        timeout: float = 10.0,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        data: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> Any:
        try:
            request_kwargs: dict[str, Any] = {
                "params": params,
                "json": json,
                "files": files,
                "timeout": timeout or self.timeout,
            }
            if data is not None:
                request_kwargs["data"] = data
            response = self.session.request(method, f"{self.base_url}{path}", **request_kwargs)
        except requests.Timeout as exc:
            raise ApiClientError("FastAPI took too long to respond. Please try again.") from exc
        except requests.RequestException as exc:
            raise ApiClientError(
                "FastAPI is unavailable. Start the backend and verify the API URL."
            ) from exc

        if not response.ok:
            raise ApiClientError(_error_message(response), status_code=response.status_code)
        if response.status_code == 204:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise ApiClientError("FastAPI returned an invalid JSON response.") from exc

    def _list(self, path: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        payload = self._request("GET", path, params=params)
        if not isinstance(payload, list):
            raise ApiClientError(f"Unexpected list response from {path}.")
        return payload

    def _object(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        payload = self._request(method, path, **kwargs)
        if not isinstance(payload, dict):
            raise ApiClientError(f"Unexpected response from {path}.")
        return payload

    def health(self) -> dict[str, Any]:
        return self._object("GET", "/api/v1/health")

    def stats(self) -> dict[str, Any]:
        return self._object("GET", "/api/v1/stats")

    def coverage(self, subject_id: int | None = None) -> dict[str, Any]:
        params = {"subject_id": subject_id} if subject_id else None
        return self._object("GET", "/api/v1/coverage", params=params)

    # Academic -------------------------------------------------------------------------

    def list_subjects(self, active_only: bool = False) -> list[dict[str, Any]]:
        return self._list("/api/v1/subjects", params={"active_only": active_only})

    def create_subject(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._object("POST", "/api/v1/subjects", json=data)

    def update_subject(self, subject_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._object("PUT", f"/api/v1/subjects/{subject_id}", json=data)

    def delete_subject(self, subject_id: int) -> None:
        self._request("DELETE", f"/api/v1/subjects/{subject_id}")

    def list_chapters(
        self, subject_id: int | None = None, active_only: bool = False
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"active_only": active_only}
        if subject_id:
            params["subject_id"] = subject_id
        return self._list("/api/v1/chapters", params=params)

    def create_chapter(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._object("POST", "/api/v1/chapters", json=data)

    def update_chapter(self, chapter_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._object("PUT", f"/api/v1/chapters/{chapter_id}", json=data)

    def delete_chapter(self, chapter_id: int) -> None:
        self._request("DELETE", f"/api/v1/chapters/{chapter_id}")

    def list_topics(
        self,
        chapter_id: int | None = None,
        subject_id: int | None = None,
        active_only: bool = False,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"active_only": active_only}
        if chapter_id:
            params["chapter_id"] = chapter_id
        if subject_id:
            params["subject_id"] = subject_id
        return self._list("/api/v1/topics", params=params)

    def create_topic(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._object("POST", "/api/v1/topics", json=data)

    def update_topic(self, topic_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._object("PUT", f"/api/v1/topics/{topic_id}", json=data)

    def delete_topic(self, topic_id: int) -> None:
        self._request("DELETE", f"/api/v1/topics/{topic_id}")

    # Sources --------------------------------------------------------------------------

    def list_sources(
        self, subject_id: int | None = None, chapter_id: int | None = None
    ) -> list[dict[str, Any]]:
        params = {
            key: value
            for key, value in {"subject_id": subject_id, "chapter_id": chapter_id}.items()
            if value
        }
        return self._list("/api/v1/sources", params=params or None)

    def upload_source(
        self, subject_id: int, chapter_id: int, file_name: str, content: bytes
    ) -> dict[str, Any]:
        return self._object(
            "POST",
            "/api/v1/sources/upload",
            files={"file": (file_name, content, "application/pdf")},
            data={"subject_id": str(subject_id), "chapter_id": str(chapter_id)},
            timeout=UPLOAD_TIMEOUT_SECONDS,
        )

    def delete_source(self, source_id: int) -> None:
        self._request("DELETE", f"/api/v1/sources/{source_id}")

    def chapter_figures(self, chapter_id: int) -> dict[str, Any]:
        """The captioned figures found in a chapter's PDFs, for image-based questions."""
        return self._object("GET", "/api/v1/sources/figures", params={"chapter_id": chapter_id})

    def image(self, sha256: str) -> bytes:
        """A figure's PNG bytes."""
        try:
            response = self.session.get(
                f"{self.base_url}/api/v1/images/{sha256}", timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise ApiClientError("FastAPI is unavailable. Start the backend.") from exc
        if not response.ok:
            raise ApiClientError(_error_message(response), status_code=response.status_code)
        return response.content

    # Questions ------------------------------------------------------------------------

    def search_questions(
        self,
        search: str | None = None,
        question_type: str | None = None,
        difficulty: str | None = None,
        subject_id: int | None = None,
        chapter_id: int | None = None,
        topic_id: int | None = None,
        limit: int = 20,
        offset: int = 0,
        sort: str | None = None,
    ) -> dict[str, Any]:
        """Return one page of matching questions along with the total match count."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if sort:
            params["sort"] = sort
        for key, value in {
            "search": search,
            "question_type": question_type,
            "difficulty": difficulty,
            "subject_id": subject_id,
            "chapter_id": chapter_id,
            "topic_id": topic_id,
        }.items():
            if value:
                params[key] = value
        payload = self._object("GET", "/api/v1/questions", params=params)
        if not isinstance(payload.get("items"), list):
            raise ApiClientError("Unexpected question-list response format.")
        return payload

    def get_question(self, question_id: int) -> dict[str, Any]:
        return self._object("GET", f"/api/v1/questions/{question_id}")

    def create_question(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._object("POST", "/api/v1/questions", json=data)

    def update_question(self, question_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._object("PUT", f"/api/v1/questions/{question_id}", json=data)

    def delete_question(self, question_id: int) -> None:
        self._request("DELETE", f"/api/v1/questions/{question_id}")

    # Generator ------------------------------------------------------------------------

    def generator_status(self) -> dict[str, Any]:
        return self._object("GET", "/api/v1/question-generator/status")

    def subject_formats(self, subject_id: int) -> dict[str, Any]:
        return self._object(
            "GET", "/api/v1/question-generator/formats", params={"subject_id": subject_id}
        )

    def estimate_generation(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._object("POST", "/api/v1/question-generator/estimate", json=data, timeout=30)

    def generate_questions(self, data: dict[str, Any]) -> dict[str, Any]:
        payload = self._object(
            "POST",
            "/api/v1/question-generator/generate",
            json=data,
            timeout=GENERATION_TIMEOUT_SECONDS,
        )
        if not isinstance(payload.get("questions"), list):
            raise ApiClientError("Unexpected question-generator response format.")
        return payload

    def save_generated_questions(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._object(
            "POST", "/api/v1/question-generator/save-to-question-bank", json=data, timeout=60
        )

    def generation_runs(self, limit: int = 10) -> list[dict[str, Any]]:
        return self._list("/api/v1/question-generator/runs", params={"limit": limit})
