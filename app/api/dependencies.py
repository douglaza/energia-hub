from fastapi import Depends, Request
from sqlalchemy.orm import Session
from app.repositories.document_repository import DocumentRepository
from app.services.document_service import DocumentService


def get_session(request: Request):
    with request.app.state.session_factory() as session:
        yield session


def get_document_service(session: Session = Depends(get_session)):
    return DocumentService(DocumentRepository(session))
