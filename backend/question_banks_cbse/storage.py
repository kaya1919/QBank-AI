import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent
PDF_STORAGE_DIR = BACKEND_ROOT / "pdfs"
MAX_PDF_BYTES = 50 * 1024 * 1024


class PdfStorageError(ValueError):
    """Raised when an uploaded file cannot be safely stored as a PDF."""


@dataclass(frozen=True)
class StoredPdf:
    path: Path
    sha256: str
    size_bytes: int
    already_existed: bool


def _safe_pdf_name(file_name: str) -> str:
    base_name = Path(file_name).name.strip()
    if Path(base_name).suffix.lower() != ".pdf":
        raise PdfStorageError("Only PDF files can be submitted.")
    safe_stem = re.sub(r"[^A-Za-z0-9._ -]+", "_", Path(base_name).stem)
    safe_stem = safe_stem.strip(" ._") or "uploaded_source"
    return f"{safe_stem}.pdf"


def store_uploaded_pdf(
    file_name: str,
    content: bytes,
    destination: Path = PDF_STORAGE_DIR,
) -> StoredPdf:
    if not content:
        raise PdfStorageError("The selected PDF is empty.")
    if len(content) > MAX_PDF_BYTES:
        raise PdfStorageError("The PDF exceeds the 50 MB upload limit.")
    if not content.startswith(b"%PDF-"):
        raise PdfStorageError("The uploaded file does not contain a valid PDF signature.")

    safe_name = _safe_pdf_name(file_name)
    digest = hashlib.sha256(content).hexdigest()
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / safe_name

    if target.exists():
        existing_content = target.read_bytes()
        if hashlib.sha256(existing_content).hexdigest() == digest:
            return StoredPdf(target, digest, len(content), already_existed=True)
        target = destination / f"{Path(safe_name).stem}_{digest[:8]}.pdf"
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
            return StoredPdf(target, digest, len(content), already_existed=True)

    target.write_bytes(content)
    return StoredPdf(target, digest, len(content), already_existed=False)
