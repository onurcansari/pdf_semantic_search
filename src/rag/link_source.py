"""
Baglantiyla verilen videolari kaynagina gore ayirir ve gerekirse indirir.

Iki tur baglanti var ve ikisi bambaska yollardan islenir:

**YouTube** indirilmez. Gemini bir YouTube adresini dogrudan okuyabiliyor,
bu yuzden adres oldugu gibi modele verilir. Diske hicbir sey yazilmaz;
boylece hem indirme kodu hem de telif tarafi tamamen devre disi kalir.
Karsiligi: dosya sunucuda olmadigi icin goruntuleyici kendi oynaticisini
degil YouTube'un gomulu oynaticisini acar.

**Dogrudan video adresi** (`.../kayit.mp4`) indirilir ve o andan sonra
karsidan yuklenmis bir dosyadan hicbir farki kalmaz: ayni okuyucu, ayni
parcalama, ayni goruntuleyici. Bu yuzden indirme disinda tek satir ozel
kod yoktur.

Indirme, kullanicinin yazdigi bir adrese gider; bu yuzden birkac kisit
var: yalnizca http/https, yerel ve ic ag adresleri reddedilir (sunucunun
kendi agindaki servislere istek attirmanin yolu olmasin) ve boyut
indirilirken sayilir -- `Content-Length` yalan soyleyebilir ya da hic
gelmeyebilir.
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
from dataclasses import dataclass
from enum import Enum
from typing import Optional
from urllib.parse import urlparse, parse_qs

import httpx
from loguru import logger

# Indirilen dosya icin ust sinir. video_extractor'in sinirindan buyuk
# olmasinin anlami yok; buyuk bir dosyayi indirip sonra reddetmek
# kullanicinin zamanini bosa harcar.
from src.rag.video_extractor import MAKS_BOYUT_MB

INDIRME_ZAMAN_ASIMI_S = 120.0

# Bir seferde okunan parca. Boyut kontrolu bu adimlarla yapilir.
PARCA_BAYT = 1024 * 1024

_YOUTUBE_SUNUCULARI = {
    "youtube.com", "www.youtube.com", "m.youtube.com",
    "youtu.be", "www.youtu.be", "music.youtube.com",
}

# Dogrudan indirilebilecek video uzantilari. video_extractor'in kabul
# ettigi turlerle ayni olmasi gerekir.
_VIDEO_UZANTILARI = {".mp4", ".mov", ".mkv", ".webm", ".avi"}

# "youtube.com/watch?v=XYZ", "youtu.be/XYZ", "youtube.com/shorts/XYZ"
_KISA_YOL = re.compile(r"^/(shorts|embed|v)/([A-Za-z0-9_-]{6,})")


class LinkError(ValueError):
    """Baglanti kullanilamaz; mesaji dogrudan kullaniciya gosterilebilir."""


class LinkTuru(str, Enum):
    YOUTUBE = "YOUTUBE"
    DOGRUDAN = "DOGRUDAN"


@dataclass
class LinkKaynagi:
    """Cozumlenmis bir baglanti."""

    tur: LinkTuru
    url: str

    # YouTube'da video kimligi; gomulu oynatici bununla kuruluyor.
    video_id: Optional[str] = None

    @property
    def onerilen_ad(self) -> str:
        """Belgeye verilecek dosya adi."""
        if self.tur is LinkTuru.YOUTUBE:
            # Uzanti, media_type'in VIDEO secmesi icin gerekli.
            return f"youtube_{self.video_id}.mp4"
        ad = os.path.basename(urlparse(self.url).path) or "video.mp4"
        return ad


def gomme_adresi(url: Optional[str]) -> Optional[str]:
    """
    YouTube adresini gomulu oynatici adresine cevirir; digerleri icin None.

    Bu donusum sunucuda yapiliyor: web ve mobil kendi ayristirmasini
    yazsaydi ayni kural iki yerde dururdu ve biri degisince digeri geride
    kalirdi. `nocookie` alan adi, izleyici takibini azaltmak icin.
    """
    if not url:
        return None
    try:
        kaynak = cozumle(url)
    except LinkError:
        return None
    if kaynak.tur is not LinkTuru.YOUTUBE:
        return None
    return f"https://www.youtube-nocookie.com/embed/{kaynak.video_id}"


def cozumle(url: str) -> LinkKaynagi:
    """Baglantinin hangi yoldan islenecegini belirler."""
    url = (url or "").strip()
    if not url:
        raise LinkError("Bağlantı boş olamaz.")

    parca = urlparse(url)
    if parca.scheme not in ("http", "https"):
        raise LinkError("Yalnızca http ve https bağlantıları kullanılabilir.")
    if not parca.netloc:
        raise LinkError("Bağlantı geçersiz görünüyor.")

    if parca.hostname and parca.hostname.lower() in _YOUTUBE_SUNUCULARI:
        video_id = _youtube_kimligi(parca)
        if not video_id:
            raise LinkError(
                "YouTube bağlantısında video kimliği bulunamadı. "
                "Adresin youtube.com/watch?v=... biçiminde olduğundan emin olun."
            )
        return LinkKaynagi(tur=LinkTuru.YOUTUBE, url=url, video_id=video_id)

    uzanti = os.path.splitext(parca.path)[1].lower()
    if uzanti not in _VIDEO_UZANTILARI:
        raise LinkError(
            "Bu bağlantı desteklenmiyor. YouTube adresi verin ya da doğrudan "
            f"bir video dosyasına ({', '.join(sorted(_VIDEO_UZANTILARI))}) işaret eden "
            "bir adres kullanın."
        )
    return LinkKaynagi(tur=LinkTuru.DOGRUDAN, url=url)


def _youtube_kimligi(parca) -> Optional[str]:
    sunucu = (parca.hostname or "").lower()
    if sunucu in ("youtu.be", "www.youtu.be"):
        return parca.path.lstrip("/").split("/")[0] or None

    if parca.path == "/watch":
        degerler = parse_qs(parca.query).get("v")
        return degerler[0] if degerler else None

    eslesme = _KISA_YOL.match(parca.path)
    return eslesme.group(2) if eslesme else None


# ── Indirme ──────────────────────────────────────────────────────────────

def indir(kaynak: LinkKaynagi, hedef_yol: str) -> int:
    """
    Dogrudan video adresini indirir ve yazilan bayt sayisini dondurur.

    Yarim kalan indirmede dosya silinir: diskte bozuk bir video birakmak,
    sonradan okunamayan bir belge olarak karsimiza cikardi.
    """
    if kaynak.tur is not LinkTuru.DOGRUDAN:
        raise LinkError("Bu bağlantı indirilmez.")

    _adres_guvenli_mi(urlparse(kaynak.url).hostname)

    sinir = MAKS_BOYUT_MB * 1024 * 1024
    yazilan = 0
    try:
        with httpx.stream(
            "GET", kaynak.url, timeout=INDIRME_ZAMAN_ASIMI_S, follow_redirects=True
        ) as cevap:
            if cevap.status_code >= 400:
                raise LinkError(
                    f"Bağlantıya ulaşılamadı (HTTP {cevap.status_code}). "
                    "Adresin herkese açık olduğundan emin olun."
                )
            with open(hedef_yol, "wb") as f:
                for parca in cevap.iter_bytes(PARCA_BAYT):
                    yazilan += len(parca)
                    if yazilan > sinir:
                        # Content-Length yalan soyleyebilir ya da hic
                        # gelmeyebilir; gercek olcu yazilan bayttir.
                        raise LinkError(
                            f"Video çok büyük. En fazla {MAKS_BOYUT_MB} MB indirilebilir."
                        )
                    f.write(parca)
    except httpx.HTTPError as e:
        _sil(hedef_yol)
        raise LinkError(f"Video indirilemedi: {e}") from e
    except Exception:
        _sil(hedef_yol)
        raise

    if yazilan == 0:
        _sil(hedef_yol)
        raise LinkError("Bağlantıdan boş yanıt geldi.")

    logger.info(f"Video indirildi: {kaynak.url} -> {yazilan / 1024 / 1024:.1f} MB")
    return yazilan


def _sil(yol: str) -> None:
    try:
        if os.path.exists(yol):
            os.remove(yol)
    except OSError:
        pass


def _adres_guvenli_mi(sunucu: Optional[str]) -> None:
    """
    Yerel ve ic ag adreslerini reddeder.

    Kullanicinin yazdigi bir adrese istek atiyoruz. Engel olmasa
    `http://127.0.0.1:8000/...` ya da bulut saglayicilarinin kimlik ucu
    gibi yalnizca sunucunun erisebildigi yerlere istek attirilabilirdi.
    """
    if not sunucu:
        raise LinkError("Bağlantıda sunucu adı yok.")

    try:
        adresler = {bilgi[4][0] for bilgi in socket.getaddrinfo(sunucu, None)}
    except socket.gaierror as e:
        raise LinkError(f"Sunucu adı çözülemedi: {sunucu}") from e

    for ham in adresler:
        ip = ipaddress.ip_address(ham)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            raise LinkError(
                "Bu adres yerel ya da iç ağa işaret ediyor; indirilmesine izin verilmiyor."
            )
