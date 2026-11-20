"""Synchronous document endpoints with a separate session for each request."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, Request, UploadFile
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, undefer

from nitobei.models import Document
from nitobei.schemas import DocumentCreate, DocumentDetailResponse, DocumentResponse

router = APIRouter()


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.database_engine) as session:
        try:
            yield session
        except Exception:
            session.rollback()
            raise


DatabaseSession = Annotated[Session, Depends(get_session)]
MAX_CONTENT_BYTES = 1_048_576


def read_text_upload(file: UploadFile) -> str:
    try:
        if not (file.filename or "").lower().endswith(".txt"):
            raise HTTPException(415, "Only .txt files are supported")
        raw = file.file.read(MAX_CONTENT_BYTES + 1)
        if len(raw) > MAX_CONTENT_BYTES:
            raise HTTPException(413, "File content exceeds 1 MiB")
        try:
            content = raw.decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError:
            raise HTTPException(422, "File must contain valid UTF-8 text") from None
        if not content.strip() or "\x00" in content:
            raise HTTPException(422, "File content must be nonblank and contain no NUL characters")
        return content
    finally:
        # FastAPI also closes parsed form files when the request ends.
        file.file.close()


@router.post(
    "/documents/import", response_model=DocumentResponse, status_code=201,
    description=(
        "Import one UTF-8 .txt file (optional UTF-8 BOM). The 1 MiB limit applies "
        "to file content, not the total multipart request body. This endpoint does "
        "not provide production-grade total request limits or complete upload protection."
    ),
    responses={413: {"description": "File content too large"},
               415: {"description": "Unsupported extension"},
               422: {"description": "Invalid title or text"},
               503: {"description": "Database unavailable"}},
)
def import_document(
    session: DatabaseSession,
    file: Annotated[UploadFile, File()],
    title: Annotated[str, Form()],
) -> DocumentResponse:
    try:
        payload = DocumentCreate(title=title)
    except ValidationError:
        file.file.close()
        raise HTTPException(422, "Title must not be blank") from None
    content = read_text_upload(file)
    document = Document(title=payload.title, source_url=None, content=content)
    session.add(document)
    session.flush()
    response = DocumentResponse.model_validate(document)
    session.commit()
    return response


@router.post("/documents", response_model=DocumentResponse, status_code=201)
def create_document(payload: DocumentCreate, session: DatabaseSession) -> DocumentResponse:
    document = Document(
        title=payload.title,
        # Pydantic URL objects are not strings; store their normalized text.
        source_url=str(payload.source_url) if payload.source_url is not None else None,
    )
    session.add(document)
    session.flush()
    # PostgreSQL RETURNING provides the ID/time; avoid a post-commit reload.
    response = DocumentResponse.model_validate(document)
    session.commit()
    return response


@router.get("/documents", response_model=list[DocumentResponse])
def list_documents(session: DatabaseSession) -> list[DocumentResponse]:
    documents = session.scalars(select(Document).order_by(Document.id)).all()
    return [DocumentResponse.model_validate(document) for document in documents]


# Keep literal routes such as /documents/import before this dynamic route.
@router.get(
    "/documents/{document_id}", response_model=DocumentDetailResponse,
    responses={404: {"description": "Document not found"},
               503: {"description": "Database unavailable"}},
)
def get_document(
    document_id: Annotated[int, Path(ge=1, le=2_147_483_647)],
    session: DatabaseSession,
) -> DocumentDetailResponse:
    document = session.scalar(
        select(Document).options(undefer(Document.content)).where(Document.id == document_id)
    )
    if document is None:
        raise HTTPException(404, "Document not found")
    return DocumentDetailResponse.model_validate(document)
