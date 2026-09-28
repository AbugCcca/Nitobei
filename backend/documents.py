"""Synchronous document endpoints with a separate session for each request."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from models import Document
from schemas import DocumentCreate, DocumentResponse

router = APIRouter()


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.database_engine) as session:
        try:
            yield session
        except Exception:
            session.rollback()
            raise


DatabaseSession = Annotated[Session, Depends(get_session)]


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
