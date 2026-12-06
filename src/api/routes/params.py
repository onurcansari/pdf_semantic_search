"""
Route'larin paylastigi istek parametresi cozumleyicileri.

Hem belge hem asistan route'lari "role" alani aliyor; cozumlemeyi tek yerde
tutmak iki yerde ayri dogrulama (ve birinde eksik dogrulama) olmasini onler.
"""
from typing import Optional

from fastapi import HTTPException

from src.domain.entities.document import DocumentRole


def parse_role(raw: Optional[str]) -> Optional[DocumentRole]:
    """Gecersiz rol degeri 500 degil 400 dondursun. Bos deger "suzme yok" demektir."""
    if raw is None or raw == "":
        return None
    try:
        return DocumentRole(raw.upper())
    except ValueError:
        valid = ", ".join(r.value for r in DocumentRole)
        raise HTTPException(
            status_code=400, detail=f"Gecersiz rol: '{raw}'. Gecerli degerler: {valid}"
        )


def parse_tags(raw: Optional[str]) -> list:
    """
    Form alanindan gelen virgulle ayrilmis etiket metnini listeye cevirir.
    Temizleme ve tekrar ayiklama Document.normalize_tags'te yapilir.
    """
    return [part for part in (raw or "").split(",")]
