"""Yapay zeka asistani route'lari: ozelligin acik olup olmadigi ve soru sorma."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.application.services import assistant_service
from src.application.services.assistant_service import AssistantError, AssistantService
from src.application.services.search_service import SearchService
from src.infrastructure.database.connection import get_db

router = APIRouter(prefix="/api/assistant", tags=["Assistant"])


class StatusResponse(BaseModel):
    enabled: bool


class AskRequest(BaseModel):
    document_id: int
    page: int = Field(ge=1)
    question: str = ""
    selection: str = ""


class AskResponse(BaseModel):
    answer: str


def get_assistant() -> AssistantService:
    return AssistantService()


@router.get("/status", response_model=StatusResponse)
def status():
    return StatusResponse(enabled=assistant_service.is_enabled())


@router.post("/ask", response_model=AskResponse)
def ask(
    request: AskRequest,
    db: Session = Depends(get_db),
    assistant: AssistantService = Depends(get_assistant),
):
    if not assistant_service.is_enabled():
        raise HTTPException(status_code=503, detail="Yapay zekâ özelliği kapalı. GEMINI_API_KEY tanımlı değil.")
    document = SearchService(db).get_document(request.document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Dokuman bulunamadi.")
    try:
        answer = assistant.ask(
            title=document.title,
            file_path=document.file_path,
            page_number=request.page,
            question=request.question,
            selection=request.selection,
        )
    except AssistantError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return AskResponse(answer=answer)
