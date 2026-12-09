"""Documents API Route'lari: yukleme, listeleme, anlamsal arama, istatistik, dosya servisi."""
import mimetypes
import os
import shutil
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from loguru import logger
from pydantic import BaseModel
from sqlalchemy.orm import Session

from src.api.routes.params import parse_role, parse_tags
from src.application.services.search_service import SearchService
from src.rag import link_source
from src.rag.extraction import get_extractor, supported_extensions
from src.domain.entities.document import DocumentRole, MediaType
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
    media_type: str
    status: str
    standard_code: Optional[str] = None
    standard_version: Optional[str] = None
    issuing_body: Optional[str] = None
    tags: list[str] = []
    # Baglantiyla eklendiyse kaynak adres. Arayuz YouTube videolarinda
    # gomulu oynaticiyi buradan kuruyor.
    source_url: Optional[str] = None
    # YouTube videolarinda gomulu oynatici adresi; sunucuda uretiliyor ki
    # web ve mobil ayni ayristirmayi iki kez yazmasin.
    embed_url: Optional[str] = None


class UrlUploadRequest(BaseModel):
    url: str
    title: Optional[str] = None
    role: str = DocumentRole.REPORT.value
    tags: Optional[str] = None
    # Istege bagli video araligi (saniye). Yalnizca YouTube'da: model
    # videonun sadece bu kismini isler ve yalnizca onun kotasini harcar.
    start_seconds: Optional[int] = None
    end_seconds: Optional[int] = None


class TagsRequest(BaseModel):
    tags: list[str]


class TagSummaryResponse(BaseModel):
    tag: str
    document_count: int


class SearchRequest(BaseModel):
    query: str
    top_k: int = 8


class CorpusSearchRequest(BaseModel):
    query: str
    role: Optional[str] = None
    # Arayuzdeki suzgecler. Servis bunlari zaten destekliyordu; uc nokta
    # disari acmadigi icin istemciler kullanamiyordu.
    tag: Optional[str] = None
    media_type: Optional[str] = None
    top_k: int = 8


class SearchResultResponse(BaseModel):
    chunk_id: str
    document_id: int
    document_title: str
    role: str
    page: int
    # Birimin kullaniciya gosterilecek adi: "Sayfa 4", "Blok 2", "02:15".
    # Sunucuda uretiliyor ki web ve mobil ayni etiketi iki yerde
    # hesaplamasin ve zamanla birbirinden ayrilmasin.
    locator: str
    media_type: str
    similarity: float
    text: str
    highlight: str = ""


class SupportedTypesResponse(BaseModel):
    """Arayuzun dosya secicisini ve dogrulamasini kurdugu liste."""

    extensions: list[str]


class UnitResponse(BaseModel):
    """Belgeden cikarilan tek bir metin birimi."""

    number: int
    locator: str
    text: str


class StatsResponse(BaseModel):
    standard_count: int
    report_count: int
    indexed_chunk_count: int


def _parse_media_type(raw: Optional[str]) -> Optional[MediaType]:
    """Taninmayan tur sessizce yoksayilir: suzgec yerine hata vermek,
    arayuz yeni bir tur gonderdiginde aramayi tamamen bozardi."""
    if not raw:
        return None
    try:
        return MediaType(raw.strip().upper())
    except ValueError:
        logger.warning(f"Taninmayan media_type suzgeci yoksayildi: {raw!r}")
        return None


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
        media_type=doc.media_type.value,
        status=doc.status.value,
        standard_code=doc.standard_code,
        standard_version=doc.standard_version,
        issuing_body=doc.issuing_body,
        source_url=getattr(doc, "source_url", None),
        embed_url=link_source.gomme_adresi(getattr(doc, "source_url", None)),
        tags=doc.tags,
    )


def _results_to_response(results, service) -> list:
    """
    Sonuclara belge adini ve tur bilgisini ekler. Tum belgelerde aramada
    sonuclar birden fazla belgeden gelebildigi icin arayuz hangi belge
    oldugunu gostermeli; belge bilgileri istek basina bir kez toplanir.

    Birim etiketi ("Sayfa 4", "02:15") burada uretiliyor: belgenin turunu
    bilen tek yer burasi ve etiketi istemcilerin hesaplamasi, ayni mantigin
    web ile mobilde iki kez yazilmasi demek olurdu.
    """
    bilgi: dict = {}
    for r in results:
        if r.document_id not in bilgi:
            doc = service.get_document(r.document_id)
            bilgi[r.document_id] = (
                (doc.display_name, doc.media_type)
                if doc
                else ("(silinmis dokuman)", MediaType.PDF)
            )
    sonuclar = []
    for r in results:
        baslik, tur = bilgi[r.document_id]
        sonuclar.append(
            SearchResultResponse(
                chunk_id=r.chunk_id,
                document_id=r.document_id,
                document_title=baslik,
                role=r.role,
                page=r.page_number,
                locator=tur.locator_label(r.page_number),
                media_type=tur.value,
                similarity=r.similarity_score,
                text=r.text,
                highlight=r.best_sentence,
            )
        )
    return sonuclar


# Sabit yollar (/stats, /search) /{document_id} kaliplarindan once gelmeli,
# yoksa FastAPI "stats"i belge numarasi sanip 422 dondurur.


@router.get("/supported-types", response_model=SupportedTypesResponse)
def supported_types():
    """
    Yuklenebilen dosya uzantilari.

    Arayuz bu listeyi kullanir; kendi icinde ikinci bir liste tutsaydi yeni
    bir bicim eklendiginde guncellenmesi unutulurdu.
    """
    return SupportedTypesResponse(extensions=supported_extensions())

@router.get("/", response_model=list[DocumentResponse])
def list_documents(
    role: Optional[str] = Query(None, description="STANDARD veya REPORT"),
    tag: Optional[str] = Query(None, description="Yalnizca bu etiketi tasiyan belgeler"),
    db: Session = Depends(get_db),
):
    service = SearchService(db)
    documents = service.list_documents(role=parse_role(role), tag=tag)
    return [_to_response(d) for d in documents]


@router.get("/tags", response_model=list[TagSummaryResponse])
def list_tags(db: Session = Depends(get_db)):
    """Kullanilan tum etiketler, belge sayisiyla ve cok kullanilan basta."""
    return [TagSummaryResponse(**t) for t in SearchService(db).list_tags()]


@router.get("/stats", response_model=StatsResponse)
def get_stats(db: Session = Depends(get_db)):
    service = SearchService(db)
    return StatsResponse(**service.get_stats())


@router.post("/search", response_model=list[SearchResultResponse])
def search_corpus(request: CorpusSearchRequest, db: Session = Depends(get_db)):
    """Tum belgelerde ya da role=STANDARD / REPORT ile tek roldeki belgelerde anlamsal arama."""
    # try'in disinda: asagidaki `except Exception` 400'u 500'e cevirirdi.
    role = parse_role(request.role)
    media_type = _parse_media_type(request.media_type)
    service = SearchService(db)
    try:
        results = service.search_filtered(
            query=request.query,
            role=role,
            tag=request.tag,
            media_type=media_type,
            top_k=request.top_k,
        )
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
    tags: Optional[str] = Form(None, description="Virgulle ayrilmis etiketler"),
    db: Session = Depends(get_db),
):
    # Desteklenen uzantilarin tek kaynagi cikarici kaydi; burada ayri bir
    # liste tutulsaydi yeni bir bicim eklendiginde guncellenmesi unutulurdu.
    izinli = supported_extensions()
    uzanti = os.path.splitext(file.filename or "")[1].lower()
    if uzanti not in izinli:
        raise HTTPException(
            status_code=400,
            detail=f"Desteklenmeyen dosya turu. Yuklenebilenler: {', '.join(izinli)}",
        )

    # Dosya diske yazilmadan once: gecersiz rolde geride dosya kalmasin.
    parsed_role = parse_role(role) or DocumentRole.REPORT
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
            tags=parse_tags(tags),
        )
        return _to_response(document)
    except Exception as e:
        logger.error(f"Yukleme hatasi: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/upload-url", status_code=201, response_model=DocumentResponse)
def upload_document_from_url(
    request: UrlUploadRequest,
    db: Session = Depends(get_db),
):
    """
    Baglantiyla verilen bir videoyu ekler.

    YouTube adresleri indirilmez; Gemini adresi dogrudan okuyabildigi icin
    model videoyu kendi cekiyor. Dogrudan bir video dosyasina isaret eden
    adres (ornegin .../kayit.mp4) ise indirilir ve o noktadan sonra
    karsidan yuklenmis bir dosyadan farki kalmaz.
    """
    service = SearchService(db)
    try:
        document = service.upload_from_url(
            url=request.url,
            title=request.title,
            role=parse_role(request.role) or DocumentRole.REPORT,
            tags=parse_tags(request.tags),
            upload_dir=UPLOAD_DIR,
            baslangic=request.start_seconds,
            bitis=request.end_seconds,
        )
        return _to_response(document)
    except link_source.LinkError as e:
        # Kullanicinin duzeltebilecegi bir sey: adres yanlis ya da desteklenmiyor.
        raise HTTPException(status_code=400, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Baglantidan yukleme hatasi: {e}")
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(document_id: int, db: Session = Depends(get_db)):
    service = SearchService(db)
    document = service.get_document(document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Dokuman bulunamadi.")
    return _to_response(document)


@router.get("/{document_id}/units", response_model=list[UnitResponse])
def get_document_units(document_id: int, db: Session = Depends(get_db)):
    """
    Belgeden cikarilan metin birimlerini dondurur.

    PDF ve gorseller tarayicida dogrudan gosterilebilir; Word, JSON ve
    videonun ise gosterilecek bir "sayfasi" yoktur. Arayuz bu uctan gelen
    metni gosterir: Word'de bloklar, JSON'da kayitlar, videoda zaman
    damgali bolumler (yani altyazi dokumu).

    Metin saklanmiyor, istek aninda dosyadan yeniden cikariliyor. Word ve
    JSON icin bu islem ucuz. Video ve fotograf icin degil: ikisinin metni
    model cagrisiyla uretiliyor. Her goruntulemede yeni cagri yapilmasin ve
    ekranda aramanin kullandigi metnin aynisi gorunsun diye bu ikisi vektor
    katmanindaki parcalardan okunuyor.
    """
    service = SearchService(db)
    document = service.get_document(document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Dokuman bulunamadi.")

    if document.media_type in (MediaType.VIDEO, MediaType.IMAGE):
        return _units_from_chunks(service, document)

    if not os.path.exists(document.file_path):
        raise HTTPException(status_code=404, detail="Dosya diskte bulunamadi.")
    try:
        extracted = get_extractor(document.file_path).extract(document.file_path)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Belge okunamadi: {e}")

    return [
        UnitResponse(
            number=p.page_number,
            locator=document.media_type.locator_label(p.page_number),
            text=p.text,
        )
        for p in extracted.pages
    ]


def _units_from_chunks(service, document) -> list:
    """
    Video ve fotograf birimlerini indekslenmis parcalardan toplar.

    Yeniden cozumlemek yeni bir model cagrisi demek olurdu; metin zaten
    indekslenirken uretildi ve vektor katmaninda duruyor. Uzun bir birim
    birden fazla parcaya bolunmus olabilir, parcalar ortusme atilarak
    yeniden birlestirilir.
    """
    parcalar = service.get_document_chunks(document.id)
    gruplar = {}
    for parca in parcalar:
        gruplar.setdefault(parca["page_number"], []).append(parca["text"])
    gorulen = {numara: _ortusmeyi_atarak_birlestir(metinler) for numara, metinler in gruplar.items()}
    return [
        UnitResponse(
            number=numara,
            locator=document.media_type.locator_label(numara),
            text=metin,
        )
        for numara, metin in sorted(gorulen.items())
    ]


def _ortusmeyi_atarak_birlestir(metinler: list) -> str:
    """
    Ardisik parcalari tek metne cevirir.

    Parcalayici komsu parcalari birkac kelime ortusturuyor (baglam icin).
    Duz birlestirmede bu kelimeler iki kez gorunurdu. Ortusme miktari sabit
    varsayilmiyor: onceki parcanin sonu ile sonrakinin basinin en uzun ortak
    kismi bulunup atiliyor, parcalama ayari degisse de dogru calisir.
    """
    kelimeler = []
    for metin in metinler:
        yeni = metin.split()
        en_uzun = 0
        for k in range(min(len(kelimeler), len(yeni)), 0, -1):
            if kelimeler[-k:] == yeni[:k]:
                en_uzun = k
                break
        kelimeler.extend(yeni[en_uzun:])
    return " ".join(kelimeler)


@router.get("/{document_id}/file")
def get_document_file(document_id: int, db: Session = Depends(get_db)):
    service = SearchService(db)
    document = service.get_document(document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Dokuman bulunamadi.")
    if not os.path.exists(document.file_path):
        raise HTTPException(status_code=404, detail="Dosya diskte bulunamadi.")
    # Tarayici gorseli gosterip videoyu oynatabilsin diye tur dosyadan
    # cikariliyor; sabit "application/pdf" PDF disindaki her seyi bozardi.
    mime, _ = mimetypes.guess_type(document.file_path)
    return FileResponse(document.file_path, media_type=mime or "application/octet-stream")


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


@router.put("/{document_id}/tags", response_model=DocumentResponse)
def set_tags(document_id: int, request: TagsRequest, db: Session = Depends(get_db)):
    """
    Belgenin etiketlerini verilen listeyle degistirir (ekleme degil, yerine koyma).
    Bos liste gondermek tum etiketleri siler.
    """
    try:
        return _to_response(SearchService(db).set_tags(document_id, request.tags))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/{document_id}/reindex", response_model=DocumentResponse)
def reindex_document(document_id: int, db: Session = Depends(get_db)):
    """
    Belgeyi diskteki PDF'inden yeniden okur ve parcalarini bastan uretir.
    Parcalama/OCR kodu degistiginde belgeyi silip tekrar yuklemeye gerek kalmaz.
    """
    service = SearchService(db)
    # Belgenin varligi burada ayrica kontrol edilir: "belge yok" (404) ile
    # "PDF diskte yok" (400) ayrimini hata metnine bakarak yapmak kirilgandi,
    # iki mesaj da "bulunamadi" geciyor.
    if not service.get_document(document_id):
        raise HTTPException(status_code=404, detail="Dokuman bulunamadi.")
    try:
        return _to_response(service.reindex_document(document_id))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Yeniden indeksleme hatasi: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: int, db: Session = Depends(get_db)):
    service = SearchService(db)
    if not service.get_document(document_id):
        raise HTTPException(status_code=404, detail="Dokuman bulunamadi.")
    service.delete_document(document_id)
