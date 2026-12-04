"""
Document entity.
Kullanicinin yukledigi ve uzerinde anlamsal arama yapilan PDF.

Belgenin sistemdeki islevini `role` alani soyler: referans alinan bir
standart mi, incelenen bir rapor mu. Ikisi de ayni tabloda, ayni vektor
koleksiyonunda durur; standarda ozgu kunye alanlari (kod, surum, yayinlayan
kurum) opsiyoneldir ve raporlarda bos kalir.
"""
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class DocumentRole(str, Enum):
    """Dokumanin sistemdeki islevi."""

    STANDARD = "STANDARD"  # Referans korpusu: ISO 9001, TS EN 1090...
    REPORT = "REPORT"      # Incelenen belge (varsayilan)


class DocumentStatus(str, Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


@dataclass
class Document:
    id: Optional[int] = None
    title: str = ""
    original_filename: str = ""
    file_path: str = ""
    file_size_bytes: int = 0
    total_pages: int = 0
    chunk_count: int = 0
    role: DocumentRole = DocumentRole.REPORT
    status: DocumentStatus = DocumentStatus.PENDING

    # Yalnizca STANDARD rolu icin anlamli, hepsi opsiyonel kunye alanlari.
    standard_code: Optional[str] = None      # "ISO 9001"
    standard_version: Optional[str] = None   # "2015"
    issuing_body: Optional[str] = None       # "ISO"

    created_at: Optional[datetime] = field(default=None)

    def __post_init__(self):
        # Kunye alanlari serbest ama bos string'le kirletilmesin: "" yerine None.
        # Aksi halde arayuzde "ISO 9001 --- baslik ()" gibi cikti olusur.
        self.standard_code = self._clean(self.standard_code)
        self.standard_version = self._clean(self.standard_version)
        self.issuing_body = self._clean(self.issuing_body)

    @staticmethod
    def _clean(value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @property
    def file_size_kb(self) -> float:
        return round(self.file_size_bytes / 1024, 1)

    @property
    def is_standard(self) -> bool:
        return self.role == DocumentRole.STANDARD

    @property
    def is_searchable(self) -> bool:
        """Indeksleme bitmeden arama yapilamaz."""
        return self.status == DocumentStatus.COMPLETED

    @property
    def display_name(self) -> str:
        """Standartlar kunyesiyle, raporlar sade basligiyla gosterilir."""
        if not self.is_standard or not self.standard_code:
            return self.title
        if self.standard_version:
            return f"{self.standard_code} --- {self.title} ({self.standard_version})"
        return f"{self.standard_code} --- {self.title}"
