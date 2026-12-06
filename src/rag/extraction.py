"""
Dosya bicimlerinden metin cikarma sozlesmesi ve kaydi (registry).

Projenin geri kalani -- parcalama, embedding, hibrit arama, cevap modu --
metnin hangi dosyadan geldigini bilmez. Hepsi `ExtractedDocument` uzerinden
calisir: sirali, numarali metin birimleri. Yeni bir bicim eklemek, bu
sozlesmeyi karsilayan bir cikarici yazip kayda eklemekten ibarettir; arama
tarafinda tek satir degismez.

`PageContent.page_number` birimin sira numarasidir ve bicime gore anlami
degisir:

    PDF    -> sayfa numarasi        (1, 2, 3...)
    DOCX   -> blok numarasi         (1, 2, 3...)
    JSON   -> kayit numarasi        (1, 2, 3...)
    IMAGE  -> her zaman 1           (tek birim)
    VIDEO  -> parcanin baslangic saniyesi  (0, 30, 60...)

Videoda sira numarasi yerine saniye tutulmasi bilincli: arayuzun sonuca
atlamak icin zaten saniyeye ihtiyaci var, ayri bir alan eklenseydi butun
vektor hatti boyunca tasinmasi gerekirdi. Birimin nasil adlandirilacagini
(`Sayfa 3`, `Blok 12`, `02:15`) belgenin media_type'i soyler.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Protocol


@dataclass
class PageContent:
    """Belgedeki tek bir metin birimi. Anlami icin modul aciklamasina bak."""

    page_number: int
    text: str
    word_count: int


@dataclass
class ExtractedDocument:
    """Bir dosyadan cikarilan tum metin, sirali birimler halinde."""

    file_path: str
    total_pages: int
    pages: List[PageContent]
    full_text: str
    ocr_page_count: int = 0
    # Cikarici serbest not birakabilir (video suresi, JSON kayit sayisi...).
    # Yalnizca kayit ve teshis icin; arama bu alani kullanmaz.
    notes: Dict[str, str] = field(default_factory=dict)


class Extractor(Protocol):
    """Bir dosya biciminden metin cikaran bilesen."""

    def extract(
        self, file_path: str, searchable_output_path: Optional[str] = None
    ) -> ExtractedDocument:
        ...


class UnsupportedFileError(ValueError):
    """Uzantisi desteklenmeyen dosya."""


# Uzanti -> cikaricinin bulundugu modul ve sinif adi.
#
# Siniflar burada dogrudan import edilmiyor: her cikarici kendi agir
# bagimliligini getiriyor (pymupdf, python-docx, pillow, google-genai).
# Hepsi modul yuklenirken import edilseydi, yalnizca PDF kullanan bir
# kurulumda bile hepsinin yuklu olmasi gerekirdi.
_KAYIT: Dict[str, tuple] = {
    ".pdf": ("src.rag.pdf_extractor", "PDFExtractor"),
    ".docx": ("src.rag.docx_extractor", "DocxExtractor"),
    ".json": ("src.rag.json_extractor", "JsonExtractor"),
    ".png": ("src.rag.image_extractor", "ImageExtractor"),
    ".jpg": ("src.rag.image_extractor", "ImageExtractor"),
    ".jpeg": ("src.rag.image_extractor", "ImageExtractor"),
    ".webp": ("src.rag.image_extractor", "ImageExtractor"),
    ".bmp": ("src.rag.image_extractor", "ImageExtractor"),
    ".tif": ("src.rag.image_extractor", "ImageExtractor"),
    ".tiff": ("src.rag.image_extractor", "ImageExtractor"),
    ".mp4": ("src.rag.video_extractor", "VideoExtractor"),
    ".mov": ("src.rag.video_extractor", "VideoExtractor"),
    ".avi": ("src.rag.video_extractor", "VideoExtractor"),
    ".mkv": ("src.rag.video_extractor", "VideoExtractor"),
    ".webm": ("src.rag.video_extractor", "VideoExtractor"),
}


def supported_extensions() -> List[str]:
    """Desteklenen uzantilar, nokta dahil ve sirali."""
    return sorted(_KAYIT)


def register(extension: str, module_name: str, class_name: str) -> None:
    """Kayda yeni bir cikarici ekler. Uzanti noktayla baslamali."""
    if not extension.startswith("."):
        raise ValueError(f"Uzanti nokta ile baslamali: {extension!r}")
    _KAYIT[extension.lower()] = (module_name, class_name)


def get_extractor(file_path: str, **kwargs) -> Extractor:
    """
    Dosyanin uzantisina uygun cikariciyi olusturur.

    Uzanti desteklenmiyorsa UnsupportedFileError yukselir; cagiran taraf
    bunu kullaniciya 400 olarak dondurebilir.
    """
    extension = os.path.splitext(file_path)[1].lower()
    kayit = _KAYIT.get(extension)
    if kayit is None:
        desteklenen = ", ".join(supported_extensions())
        raise UnsupportedFileError(
            f"Desteklenmeyen dosya turu: '{extension or file_path}'. "
            f"Desteklenenler: {desteklenen}"
        )

    module_name, class_name = kayit
    from importlib import import_module

    try:
        module = import_module(module_name)
    except ImportError as e:
        raise UnsupportedFileError(
            f"'{extension}' icin gereken paket kurulu degil: {e}"
        ) from e

    return getattr(module, class_name)(**kwargs)
