"""
Yapay zeka asistani route'lari.

Uc uc var:
  GET  /status  — ozellik acik mi (API anahtari tanimli mi)
  POST /ask     — acik sayfa (ve varsa secilen kisim) hakkinda soru
  POST /answer  — "cevap modu": arama sonuclarina dayanan, kaynak gosteren cevap
  POST /chat    — sohbet: aramayi modelin kendisi yaptigi, cok turlu asistan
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
from src.application.services.chat_service import AcikSayfa, ChatService
from src.application.services.search_service import SearchService
from src.domain.entities.document import MediaType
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


# ── Sohbet ──────────────────────────────────────────────────────────────────

class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant|model)$")
    # Sayfada metin secilip sorulduysa soru bos olabilir, o zaman secilen
    # kismin sade bir aciklamasi istenir.
    content: str = ""
    # Kullanicinin sayfada secip sordugu kisim ve sayfasi (istege bagli).
    quote: str = Field(default="", max_length=5000)
    quote_page: Optional[int] = Field(default=None, ge=1)


class ChatRequest(BaseModel):
    # Gecmis sunucuda tutulmaz, istemci her istekte gonderir: boylece birden
    # fazla sekme ve mobil istemci ayni anda calisabilir, sunucu yeniden
    # baslatildiginda sohbet kaybolmaz.
    messages: List[ChatMessage] = Field(min_length=1, max_length=40)
    # Kullanicinin o an baktigi belge ve sayfa (istege bagli). Verilirse
    # asistan "bu sayfa" diye sorulan sorulari o sayfanin metniyle cevaplar.
    document_id: Optional[int] = None
    page: Optional[int] = Field(default=None, ge=1)


class ChatToolCall(BaseModel):
    """Modelin hangi araci hangi argumanlarla cagirdigi."""

    name: str
    args: dict = {}


class ChatResponse(BaseModel):
    reply: str
    # Cevaptaki [1], [2] numaralariyla ayni sirada; arayuz atiflari buna baglar.
    sources: List[AnswerSourceResponse] = []
    tool_calls: List[ChatToolCall] = []


def _acik_sayfa(search: SearchService, document_id: Optional[int], page: Optional[int]):
    """Acik sayfanin metnini okur. Okunamazsa sohbet sayfasiz devam eder."""
    if not document_id or not page:
        return None
    document = search.get_document(document_id)
    if not document:
        return None
    try:
        if document.media_type == MediaType.PDF:
            metin = assistant_service.read_page_text(document.file_path, page)
        else:
            # Word ve JSON gibi turlerde sayfa dosyadan degil, indekslenmis
            # parcalardan toplanir.
            metin = "\n".join(
                p["text"] for p in search.get_document_chunks(document_id) if p["page_number"] == page
            )
    except Exception as e:
        logger.warning(f"Sohbet icin acik sayfa okunamadi (belge={document_id}, sayfa={page}): {e}")
        metin = ""
    return AcikSayfa(document_id=document_id, page=page, text=metin)


@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, db: Session = Depends(get_db)):
    """
    Belgeler hakkinda konusan asistan.

    Cevap modundan farki, aramayi modelin kendisinin yapmasi: soruyu
    anlayip gerekirse rol ya da etikete gore daraltarak birden fazla arama
    yapabilir. Kullanilabilecek araclar arama ve listelemeyle sinirlidir.
    """
    _require_enabled()

    if request.messages[-1].role not in ("user",):
        raise HTTPException(status_code=400, detail="Son mesaj kullanicinin olmali.")

    search = SearchService(db)
    service = ChatService(search)
    acik_sayfa = _acik_sayfa(search, request.document_id, request.page)
    try:
        sonuc = service.chat([m.model_dump() for m in request.messages], acik_sayfa)
    except AssistantError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return ChatResponse(
        reply=sonuc.reply,
        sources=[
            AnswerSourceResponse(
                number=i,
                chunk_id=r.chunk_id,
                document_id=r.document_id,
                document_title=sonuc.titles.get(r.document_id, ""),
                role=r.role,
                page=r.page_number,
                similarity=r.similarity_score,
                text=r.text,
                highlight=r.best_sentence,
            )
            for i, r in enumerate(sonuc.sources, start=1)
        ],
        tool_calls=[ChatToolCall(**c) for c in sonuc.tool_calls],
    )
