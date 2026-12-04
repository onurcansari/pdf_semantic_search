"""Documents API Route'lari: yukleme, listeleme, anlamsal arama, istatistik, dosya servisi."""
import os
import shutil
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from loguru import logger
from pydantic import BaseModel
from sqlalchemy.orm import Session

from src.application.services.search_service import SearchService
from src.domain.entities.document import DocumentRole
from src.infrastructure.database.connection import get_db

router = APIRouter(prefix="/api/documents", tags=["Documents"])

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)


def _unique_upload_path(filename: str) -> str:
    """
    Yuklenen dosya icin benzersiz bir yol uretir: "uploads/1a2b3c4d_kitap.pdf".

    Dosyalar sadece kendi adlariyla kaydedildiginde ayni adli ikinci yukleme
    birincinin dosyasinin ustune yaziyordu. Ad icindeki klasor kisimlari da
    atilir ki dosya uploads disina yazilamasin.
    """
    name = os.path.basename(filename.replace("\\", "/")) or "belge.pdf"
    return os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex[:8]}_{name}")


class DocumentResponse(BaseModel):
    id: int
    title: str
    display_name: str
    original_filename: str
    file_size_kb: float
    total_pages: int
    chunk_count: int
    role: str
    status: str
    standard_code: Optional[str] = None
    standard_version: Optional[str] = None
    issuing_body: Optional[str] = None


class SearchRequest(BaseModel):
    query: str
    top_k: int = 8


class CorpusSearchRequest(BaseModel):
    query: str
    role: Optional[str] = None
    top_k: int = 8


class SearchResultResponse(BaseModel):
    chunk_id: str
    document_id: int
    document_title: str
    role: str
    page: int
    similarity: float
    text: str
    highlight: str = ""


class StatsResponse(BaseModel):
    standard_count: int
    report_count: int
    indexed_chunk_count: int


def _to_response(doc) -> DocumentResponse:
    return DocumentResponse(
        id=doc.id,
        title=doc.title,
        display_name=doc.display_name,
        original_filename=doc.original_filename,
        file_size_kb=doc.file_size_kb,
        total_pages=doc.total_pages,
        chunk_count=doc.chunk_count,
        role=doc.role.value,
        status=doc.status.value,
        standard_code=doc.standard_code,
        standard_version=doc.standard_version,
        issuing_body=doc.issuing_body,
    )


def _parse_role(raw: Optional[str]) -> Optional[DocumentRole]:
    """Gecersiz rol degeri 500 degil 400 dondursun."""
    if raw is None or raw == "":
        return None
    try:
        return DocumentRole(raw.upper())
    except ValueError:
        valid = ", ".join(r.value for r in DocumentRole)
        raise HTTPException(status_code=400, detail=f"Gecersiz rol: '{raw}'. Gecerli degerler: {valid}")


def _results_to_response(results, service) -> list:
    """
    Sonuclara belge adini ekler. Tum belgelerde aramada sonuclar birden fazla
    belgeden gelebildigi icin arayuz hangi belge oldugunu gostermeli; adlar
    istek basina bir kez toplanir.
    """
    titles: dict = {}
    for r in results:
        if r.document_id not in titles:
            doc = service.get_document(r.document_id)
            titles[r.document_id] = doc.display_name if doc else "(silinmis dokuman)"
    return [
        SearchResultResponse(
            chunk_id=r.chunk_id,
            document_id=r.document_id,
            document_title=titles[r.document_id],
            role=r.role,
            page=r.page_number,
            similarity=r.similarity_score,
            text=r.text,
            highlight=r.best_sentence,
        )
        for r in results
    ]


# Sabit yollar (/stats, /search) /{document_id} kaliplarindan once gelmeli,
# yoksa FastAPI "stats"i belge numarasi sanip 422 dondurur.

@router.get("/", response_model=list[DocumentResponse])
def list_documents(
    role: Optional[str] = Query(None, description="STANDARD veya REPORT"),
    db: Session = Depends(get_db),
):
    service = SearchService(db)
    return [_to_response(d) for d in service.list_documents(role=_parse_role(role))]


@router.get("/stats", response_model=StatsResponse)
def get_stats(db: Session = Depends(get_db)):
    service = SearchService(db)
    return StatsResponse(**service.get_stats())


@router.post("/search", response_model=list[SearchResultResponse])
def search_corpus(request: CorpusSearchRequest, db: Session = Depends(get_db)):
    """Tum belgelerde ya da role=STANDARD / REPORT ile tek roldeki belgelerde anlamsal arama."""
    # try'in disinda: asagidaki `except Exception` 400'u 500'e cevirirdi.
    role = _parse_role(request.role)
    service = SearchService(db)
    try:
        results = service.search_corpus(query=request.query, role=role, top_k=request.top_k)
        return _results_to_response(results, service)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Arama hatasi: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/upload", status_code=201, response_model=DocumentResponse)
def upload_document(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    role: str = Form(DocumentRole.REPORT.value),
    standard_code: Optional[str] = Form(None),
    standard_version: Optional[str] = Form(None),
    issuing_body: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Sadece PDF dosyasi yuklenebilir.")

    # Dosya diske yazilmadan once: gecersiz rolde geride dosya kalmasin.
    parsed_role = _parse_role(role) or DocumentRole.REPORT
    doc_title = title or file.filename.rsplit(".", 1)[0]

    file_path = _unique_upload_path(file.filename)
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    file_size = os.path.getsize(file_path)

    service = SearchService(db)
    try:
        document = service.upload_document(
            title=doc_title,
            file_path=file_path,
            original_filename=file.filename,
            file_size_bytes=file_size,
            role=parsed_role,
            standard_code=standard_code,
            standard_version=standard_version,
            issuing_body=issuing_body,
        )
        return _to_response(document)
    except Exception as e:
        logger.error(f"Yukleme hatasi: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(document_id: int, db: Session = Depends(get_db)):
    service = SearchService(db)
    document = service.get_document(document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Dokuman bulunamadi.")
    return _to_response(document)


@router.get("/{document_id}/file")
def get_document_file(document_id: int, db: Session = Depends(get_db)):
    service = SearchService(db)
    document = service.get_document(document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Dokuman bulunamadi.")
    if not os.path.exists(document.file_path):
        raise HTTPException(status_code=404, detail="PDF dosyasi diskte bulunamadi.")
    return FileResponse(document.file_path, media_type="application/pdf")


@router.post("/{document_id}/search", response_model=list[SearchResultResponse])
def search_document(document_id: int, request: SearchRequest, db: Session = Depends(get_db)):
    service = SearchService(db)
    try:
        results = service.search(document_id=document_id, query=request.query, top_k=request.top_k)
        return _results_to_response(results, service)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Arama hatasi: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: int, db: Session = Depends(get_db)):
    service = SearchService(db)
    if not service.get_document(document_id):
        raise HTTPException(status_code=404, detail="Dokuman bulunamadi.")
    service.delete_document(document_id)
