"""
Document entity.
Kullanicinin yukledigi ve uzerinde anlamsal arama yapilan PDF.

Belgenin sistemdeki islevini `role` alani soyler: referans alinan bir
standart mi, incelenen bir rapor mu. Ikisi de ayni tabloda, ayni vektor
koleksiyonunda durur; standarda ozgu kunye alanlari (kod, surum, yayinlayan
kurum) opsiyoneldir ve raporlarda bos kalir.

Etiketler (`tags`) rolden bagimsiz, serbest siniflandirmadir: "2024",
"tedarikci", "kaynak-yontemi" gibi. Rol belgenin sistemdeki islevini
soyler ve sabit bir kumeden gelir; etiket kullanicinin kendi duzenidir,
bir belgede birden fazla olabilir.
"""
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import List, Optional

# Etiketlerin veritabaninda saklandigi ayirici. Etiket metninden bu karakter
# atilir ki geri okurken tek etiket ikiye bolunmesin.
TAG_SEPARATOR = ","
MAX_TAG_LENGTH = 40
MAX_TAGS = 20


def fold_tag(value: str) -> str:
    """
    Etiketi karsilastirma bicimine cevirir: buyuk/kucuk harf ve I harfinin
    dort varyanti (I, ı, İ, i) tek harf sayilir.

    Turkce'de "I"nin kucugu "ı", "i"nin buyugu "İ"dir; kurallara harfiyen
    uyulursa kullanicinin ASCII klavyeyle yazdigi "IMALAT", kendi yazdigi
    "İmalat" etiketini bulamaz. Etiket serbest metin oldugu icin burada
    bagislayici davranmak, dilbilgisine uymaktan daha yararli.
    """
    return (
        value.replace("ı", "i").replace("İ", "i").replace("I", "i").strip().casefold()
    )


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

    # Serbest etiketler. Sirasi kullanicinin yazdigi sira, tekrarsiz.
    tags: List[str] = field(default_factory=list)

    created_at: Optional[datetime] = field(default=None)

    def __post_init__(self):
        # Kunye alanlari serbest ama bos string'le kirletilmesin: "" yerine None.
        # Aksi halde arayuzde "ISO 9001 --- baslik ()" gibi cikti olusur.
        self.standard_code = self._clean(self.standard_code)
        self.standard_version = self._clean(self.standard_version)
        self.issuing_body = self._clean(self.issuing_body)
        self.tags = self.normalize_tags(self.tags)

    @staticmethod
    def normalize_tags(values) -> List[str]:
        """
        Etiket listesini temizler: bosluklari atar, ayiriciyi siler, uzunlugu
        kirpar, buyuk/kucuk harf farkini yok sayarak tekrarlari ayiklar ve
        yazilma sirasini korur.

        Ayni etiketin "Kaynak" ve "kaynak" diye iki kez durmasi, listeyi ve
        etiket filtresini bolerdi; ilk yazilan bicim korunur.
        """
        if not values:
            return []
        if isinstance(values, str):
            values = values.split(TAG_SEPARATOR)

        result: List[str] = []
        seen = set()
        for raw in values:
            if raw is None:
                continue
            tag = " ".join(str(raw).replace(TAG_SEPARATOR, " ").split())[:MAX_TAG_LENGTH].strip()
            if not tag:
                continue
            key = fold_tag(tag)
            if key in seen:
                continue
            seen.add(key)
            result.append(tag)
            if len(result) >= MAX_TAGS:
                break
        return result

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

    def has_tag(self, tag: str) -> bool:
        """Etiket karsilastirmasi buyuk/kucuk harf ve I varyantlarina duyarsizdir."""
        wanted = fold_tag(tag)
        return any(fold_tag(t) == wanted for t in self.tags)

    @property
    def display_name(self) -> str:
        """Standartlar kunyesiyle, raporlar sade basligiyla gosterilir."""
        if not self.is_standard or not self.standard_code:
            return self.title
        if self.standard_version:
            return f"{self.standard_code} --- {self.title} ({self.standard_version})"
        return f"{self.standard_code} --- {self.title}"
