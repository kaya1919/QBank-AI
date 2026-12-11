from pathlib import Path

import pytest

from backend.question_banks_cbse.storage import PdfStorageError, store_uploaded_pdf


def test_store_uploaded_pdf_sanitizes_name_and_preserves_content(tmp_path: Path) -> None:
    content = b"%PDF-1.7\nexample"

    stored = store_uploaded_pdf("../CBSE:chapter?.PDF", content, destination=tmp_path)

    assert stored.path.parent == tmp_path
    assert stored.path.name == "CBSE_chapter.pdf"
    assert stored.path.read_bytes() == content
    assert not stored.already_existed


def test_store_uploaded_pdf_does_not_overwrite_different_file(tmp_path: Path) -> None:
    first = store_uploaded_pdf("chapter.pdf", b"%PDF-1.7\nfirst", destination=tmp_path)
    second = store_uploaded_pdf("chapter.pdf", b"%PDF-1.7\nsecond", destination=tmp_path)

    assert first.path != second.path
    assert first.path.read_bytes() == b"%PDF-1.7\nfirst"
    assert second.path.read_bytes() == b"%PDF-1.7\nsecond"


@pytest.mark.parametrize(
    ("file_name", "content"),
    [("chapter.txt", b"%PDF-1.7\nexample"), ("chapter.pdf", b"not a pdf")],
)
def test_store_uploaded_pdf_rejects_invalid_upload(
    tmp_path: Path,
    file_name: str,
    content: bytes,
) -> None:
    with pytest.raises(PdfStorageError):
        store_uploaded_pdf(file_name, content, destination=tmp_path)
