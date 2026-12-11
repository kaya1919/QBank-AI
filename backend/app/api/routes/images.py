"""Figures printed with image-based questions, served by the SHA-256 of their PNG."""

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import FileResponse

from backend.question_banks_cbse import figures

router = APIRouter()


@router.get("/{sha256}", response_class=FileResponse)
def get_image(sha256: str) -> FileResponse:
    path = figures.image_path(sha256.removesuffix(".png"))
    if path is None or not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found.")
    # A name is the hash of the content, so the file behind it never changes.
    return FileResponse(
        path,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )
