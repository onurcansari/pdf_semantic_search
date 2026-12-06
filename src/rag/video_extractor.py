"""
Videolardan zaman damgali, aranabilir metin uretir.

Video, Gemini'ye bir butun olarak gonderilir: model hem goruntuyu hem sesi
anlar, bu yuzden ayri bir konusma tanima adimi yoktur. Modelden ciktiyi
zaman damgali bolumler halinde vermesi istenir:

    00:00 | Teknisyen turbin kapagini sokuyor, torkmetre kullaniliyor.
    00:45 | Kanat yuzeyinde korozyon goruluyor, yakin cekim yapiliyor.

Her bolum bir arama birimi olur ve **birim numarasi o bolumun baslangic
saniyesidir**. Boylece arama sonucuna tiklayan kullanici videonun tam o
anina atlayabilir; ayri bir zaman alani tasimaya gerek kalmaz.

Modelin ciktisi serbest metindir ve bicime her zaman birebir uymayabilir;
bu yuzden ayristirma bagislayici davranir ve hicbir damga okunamazsa tum
metin tek bolum olarak (00:00) saklanir. Metnin tamamen kaybolmasindansa
zaman bilgisi olmadan aranabilir olmasi yeglenir.
"""
from __future__ import annotations

import os
import re
from typing import List, Optional, Tuple

from loguru import logger

from src.rag import gemini_client
from src.rag.extraction import ExtractedDocument, PageContent

# Bu boyutu asan dosyalar reddedilir. Yukleme ve islenme suresi dosyayla
# birlikte buyur; cok buyuk bir kaydin istegi zaman asimina ugratmasindansa
# kullaniciya bastan soylemek daha iyi.
MAKS_BOYUT_MB = 300

# Model cok kisa araliklarla bolerse binlerce birim olusur; cok uzun
# araliklarla bolerse sonuca tiklayan kullanici yanlis yere duser.
HEDEF_BOLUM_SANIYE = 30

TALIMAT = f"""Sen teknik bir belgeleme asistanisin. Sana verilen videoyu, \
daha sonra arama yapilabilmesi icin Turkce olarak bolumlere ayirip anlat.

Kurallar:
- Her satir su bicimde olsun: DD:SS | aciklama
- Yaklasik her {HEDEF_BOLUM_SANIYE} saniyede bir yeni satir yaz; konu \
degisiyorsa daha erken bolebilirsin.
- Her satirda hem GORUNEN hem SOYLENEN seyi anlat. Konusma varsa onemli \
cumleleri aktar.
- Yalnizca videoda olani yaz, tahmin yurutme.
- Ekranda gorunen yazi, olcum degeri, etiket ve kodlari aynen aktar.
- Hasar, kacak, catlak, alarm gibi onemli durumlari acikca adlandir.
- Madde isareti, baslik ya da ek aciklama yazma; sadece bu satirlar."""

# "00:45 | metin", "1:02:03 | metin", "[00:45] metin" gibi yazimlari kabul eder.
_SATIR = re.compile(
    r"^\s*\[?(?P<saat>\d{1,2}:)?(?P<dakika>\d{1,3}):(?P<saniye>\d{2})\]?\s*[|\-–:]?\s*(?P<metin>.+?)\s*$"
)


class VideoExtractor:
    """Videoyu zaman damgali metin bolumlerine cevirir."""

    def __init__(self, gemini: Optional[gemini_client.GeminiClient] = None):
        self._gemini = gemini

    def extract(
        self, file_path: str, searchable_output_path: Optional[str] = None
    ) -> ExtractedDocument:
        """`searchable_output_path` yoksayilir; video dosyasi degistirilmez."""
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Dosya bulunamadi: {file_path}")

        boyut_mb = os.path.getsize(file_path) / (1024 * 1024)
        if boyut_mb > MAKS_BOYUT_MB:
            raise ValueError(
                f"Video cok buyuk ({boyut_mb:.0f} MB). "
                f"En fazla {MAKS_BOYUT_MB} MB yuklenebilir."
            )

        if self._gemini is None and not gemini_client.is_enabled():
            # Gorselden farkli olarak burada yedek bir yol yok: video
            # yalnizca model araciligiyla metne cevriliyor. Sessizce bos
            # bir belge olusturmak yerine durumu soylemek dogru.
            raise ValueError(
                "Video indekslemek icin yapay zeka gerekli, GEMINI_API_KEY tanimli degil."
            )

        metin = self._cozumle(file_path)
        return self._belgeye_cevir(
            metin, kaynak=file_path, ad=os.path.basename(file_path)
        )

    def extract_url(self, url: str) -> ExtractedDocument:
        """
        Diske inmeden, baglantidaki videoyu cozumler.

        Gemini bir YouTube adresini kendisi okuyabildigi icin video
        indirilmiyor. Ayristirma ve birim uretimi dosyadan okunan videoyla
        birebir ayni: tek fark, modele neyin verildigi.
        """
        if self._gemini is None and not gemini_client.is_enabled():
            raise ValueError(
                "Video indekslemek icin yapay zeka gerekli, GEMINI_API_KEY tanimli degil."
            )

        metin = self._cozumle_url(url)
        return self._belgeye_cevir(metin, kaynak=url, ad=url)

    def _belgeye_cevir(self, metin: str, kaynak: str, ad: str) -> ExtractedDocument:
        """Model ciktisini arama birimlerine cevirir; iki kaynak da buradan gecer."""
        bolumler = self._bolumlere_ayir(metin)

        pages = [
            PageContent(page_number=saniye, text=govde, word_count=len(govde.split()))
            for saniye, govde in bolumler
        ]
        full_text = "\n".join(f"{self._damga(s)} {g}" for s, g in bolumler)

        logger.info(f"Video okundu: {ad} -> {len(pages)} bolum.")
        return ExtractedDocument(
            file_path=kaynak,
            total_pages=len(pages),
            pages=pages,
            full_text=full_text,
            notes={"birim": "an", "bolum_sayisi": str(len(pages))},
        )

    # ── Model cagrisi ────────────────────────────────────────────────────

    def _cozumle(self, file_path: str) -> str:
        """Videoyu yukler, modele anlattirir ve yuklenen dosyayi siler."""
        istemci = self._gemini or gemini_client.GeminiClient()
        dosya = istemci.upload_file(file_path)
        try:
            return istemci.generate([dosya, "Bu videoyu bolumlere ayirip anlat."], TALIMAT)
        finally:
            # Kaynagi birakmak icin: Google birkac gun sonra kendisi de siler.
            istemci.delete_file(dosya)

    def _cozumle_url(self, url: str) -> str:
        """Baglantiyi modele verir; dosya yuklenmedigi icin silinecek de bir sey yok."""
        from google.genai import types

        istemci = self._gemini or gemini_client.GeminiClient()
        parca = types.Part(file_data=types.FileData(file_uri=url, mime_type="video/*"))
        return istemci.generate([parca, "Bu videoyu bolumlere ayirip anlat."], TALIMAT)

    # ── Ayristirma ───────────────────────────────────────────────────────

    @classmethod
    def _bolumlere_ayir(cls, metin: str) -> List[Tuple[int, str]]:
        """
        Model ciktisini (saniye, metin) ciftlerine cevirir.

        Damga tasimayan satirlar bir onceki bolumun devami sayilir: model
        bazen aciklamayi alt satira tasir ve bu satirlar atilsa metin
        parcalanir.
        """
        bolumler: List[Tuple[int, List[str]]] = []
        for satir in (metin or "").splitlines():
            if not satir.strip():
                continue
            eslesme = _SATIR.match(satir)
            if eslesme:
                bolumler.append((cls._saniye(eslesme), [eslesme.group("metin")]))
            elif bolumler:
                bolumler[-1][1].append(satir.strip())

        if not bolumler:
            # Hicbir damga okunamadi: metni kaybetmek yerine tek bolum yap.
            govde = " ".join((metin or "").split())
            return [(0, govde)] if govde else []

        return [(saniye, " ".join(satirlar).strip()) for saniye, satirlar in bolumler]

    @staticmethod
    def _saniye(eslesme) -> int:
        """Yakalanan damgayi saniyeye cevirir; saat kismi varsa hesaba katar."""
        saat = int((eslesme.group("saat") or "0:")[:-1])
        dakika = int(eslesme.group("dakika"))
        saniye = int(eslesme.group("saniye"))
        return saat * 3600 + dakika * 60 + saniye

    @staticmethod
    def _damga(saniye: int) -> str:
        dakika, kalan = divmod(max(0, saniye), 60)
        return f"{dakika:02d}:{kalan:02d}"
