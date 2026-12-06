"""
Yapay zeka asistani route'lari.

Uc uc var:
  GET  /status  — ozellik acik mi (API anahtari tanimli mi)
  POST /ask     — acik sayfa (ve varsa secilen kisim) hakkinda soru
  POST /answer  — "cevap modu": arama sonuclarina dayanan, kaynak gosteren cevap
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.api.routes.params import parse_role
from src.application.services import assistant_service
from src.application.services.answer_service import (
    DEFAULT_PASSAGE_COUNT,
    AnswerService,
)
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


class AnswerRequest(BaseModel):
    query: str
    # Kapsam: belge verilirse o belge, yoksa role (STANDARD/REPORT), o da
    # yoksa tum belgeler. Belge verildiginde role yok sayilir.
    document_id: Optional[int] = None
    role: Optional[str] = None
    top_k: int = Field(default=DEFAULT_PASSAGE_COUNT, ge=1, le=12)


class AnswerSourceResponse(BaseModel):
    """Cevaptaki [1], [2] numaralarina karsilik gelen pasajlar, ayni sirada."""

    number: int
    chunk_id: str
    document_id: int
    document_title: str
    role: str
    page: int
    similarity: float
    text: str
    highlight: str = ""


class AnswerResponse(BaseModel):
    query: str
    found: bool
    answer: str = ""
    sources: List[AnswerSourceResponse] = []
    # found=False oldugunda arayuzun gosterecegi aciklama.
    message: str = ""


def get_assistant() -> AssistantService:
    return AssistantService()


def _require_enabled() -> None:
    if not assistant_service.is_enabled():
        raise HTTPException(
            status_code=503, detail="Yapay zekâ özelliği kapalı. GEMINI_API_KEY tanımlı değil."
        )


@router.get("/status", response_model=StatusResponse)
def status():
    return StatusResponse(enabled=assistant_service.is_enabled())


@router.post("/ask", response_model=AskResponse)
def ask(
    request: AskRequest,
    db: Session = Depends(get_db),
    assistant: AssistantService = Depends(get_assistant),
):
    _require_enabled()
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


@router.post("/answer", response_model=AnswerResponse)
def answer(
    request: AnswerRequest,
    db: Session = Depends(get_db),
    assistant: AssistantService = Depends(get_assistant),
):
    """
    Cevap modu: sorguyu arar ve bulunan pasajlardan kaynak gosteren tek bir
    cevap uretir. Arama sonuc listesi yerine dogrudan cevap isteyen kullanim.

    Pasaj bulunamazsa model cagrilmaz; found=False ve bir aciklama doner.
    """
    _require_enabled()
    role = parse_role(request.role)
    search_service = SearchService(db)
    # Belge kapsami istendiyse varligi burada kontrol edilir ki "belge yok"
    # 404, geri kalan istek hatalari (bos sorgu, henuz indekslenmemis belge)
    # 400 dondursun. Ayrimi hata metnine bakarak yapmak kirilgandi.
    if request.document_id is not None and not search_service.get_document(request.document_id):
        raise HTTPException(status_code=404, detail="Dokuman bulunamadi.")

    service = AnswerService(search_service, assistant)
    try:
        result = service.answer(
            query=request.query,
            document_id=request.document_id,
            role=role,
            top_k=request.top_k,
        )
    except AssistantError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Cevap uretme hatasi: {e}")
        raise HTTPException(status_code=500, detail=str(e))

    if not result.found:
        return AnswerResponse(
            query=result.query,
            found=False,
            message="Sorguyla ilgili pasaj bulunamadı. Soruyu farklı kelimelerle deneyin "
                    "ya da arama kapsamını genişletin.",
        )

    return AnswerResponse(
        query=result.query,
        found=True,
        answer=result.answer,
        sources=[
            AnswerSourceResponse(
                number=i + 1,
                chunk_id=source.chunk_id,
                document_id=source.document_id,
                document_title=result.titles.get(source.document_id, ""),
                role=source.role,
                page=source.page_number,
                similarity=source.similarity_score,
                text=source.text,
                highlight=source.best_sentence,
            )
            for i, source in enumerate(result.sources)
        ],
    )
