"""
Fotograflardan aranabilir metin uretir.

Bir gorselde arama yapabilmek icin once gorselin metne cevrilmesi gerekir.
Iki kaynak birlestirilir:

1. **OCR** — gorselin uzerindeki yazi (etiket, plaka, olcu cihazi ekrani,
   el yazisi not). Tesseract ile yerelde okunur.
2. **Yapay zeka aciklamasi** — gorselde ne oldugunu anlatan metin
   ("kaynak dikisinde boyuna catlak", "sokulmus turbin kanadi").

Ikisi birlikte tutulur cunku birbirinin acigini kapatir: OCR yazisiz bir
hasar fotografinda hicbir sey bulamaz, yapay zeka ise bir seri numarasini
yanlis okuyabilir ama OCR onu birebir verir.

Anahtar tanimli degilse yalnizca OCR calisir; yukleme basarisiz olmaz,
gorsel yine de yazisi uzerinden aranabilir kalir. Model cagrisi
basarisiz olursa da ayni sekilde davranilir: bir aciklamanin olmamasi
belgenin tamamen kaybolmasindan iyidir.
"""
from __future__ import annotations

import mimetypes
import os
from typing import Optional

from loguru import logger

from src.rag import gemini_client
from src.rag.extraction import ExtractedDocument, PageContent

# Gorsel bu kenar uzunlugunu asarsa kucultulerek gonderilir. Model zaten
# kendi icinde olcekliyor; buyuk dosya yalnizca istegi yavaslatir.
MAKS_KENAR = 1600

# Aciklama bu kadar kelimeyi gecmesin; amac belgeyi anlatmak, roman yazmak degil.
ACIKLAMA_TALIMATI = """Sen teknik bir belgeleme asistanisin. Sana verilen \
fotografi, daha sonra arama yapilabilmesi icin Turkce olarak tanimla.

Kurallar:
- Yalnizca fotografta GORDUGUN seyi yaz. Tahmin yurutme, yorum katma.
- Nesneleri, malzemeleri, durumlari ve varsa hasarlari (catlak, korozyon, \
deformasyon, kacak) acikca adlandir.
- Fotografta okunabilen yazi, etiket, kod ve sayilari aynen aktar.
- Olcum cihazi varsa gosterdigi degeri yaz.
- 120 kelimeyi gecme, duz metin yaz, madde isareti kullanma.
- Fotografin ne oldugu anlasilmiyorsa bunu acikca soyle."""


class ImageExtractor:
    """Fotografi OCR metni ve yapay zeka aciklamasiyla aranabilir hale getirir."""

    def __init__(self, gemini: Optional[gemini_client.GeminiClient] = None):
        # Testler sahte istemci verebilsin diye disaridan alinabiliyor.
        self._gemini = gemini

    def extract(
        self, file_path: str, searchable_output_path: Optional[str] = None
    ) -> ExtractedDocument:
        """`searchable_output_path` yoksayilir; gorsele metin katmani eklenmez."""
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Dosya bulunamadi: {file_path}")

        ocr_metni = self._ocr(file_path)
        aciklama = self._aciklama(file_path)

        bolumler = []
        if aciklama:
            bolumler.append(aciklama)
        if ocr_metni:
            # Etiketlenmesi onemli: arama sonucunda kullanici hangi kismin
            # gorselden birebir okundugunu, hangisinin yorum oldugunu gorsun.
            bolumler.append(f"Gorseldeki yazi: {ocr_metni}")

        metin = "\n\n".join(bolumler)
        if not metin:
            # Bos metin indekslenirse belge aranamaz ama sistemde durur.
            # Kullaniciya durumu soyleyen bir satir birakmak daha yararli.
            metin = "Bu gorselden okunabilir metin veya aciklama uretilemedi."

        sayfa = PageContent(page_number=1, text=metin, word_count=len(metin.split()))
        logger.info(
            f"Gorsel okundu: {os.path.basename(file_path)} "
            f"(aciklama={'var' if aciklama else 'yok'}, "
            f"ocr={'var' if ocr_metni else 'yok'})"
        )
        return ExtractedDocument(
            file_path=file_path,
            total_pages=1,
            pages=[sayfa],
            full_text=metin,
            ocr_page_count=1 if ocr_metni else 0,
            notes={"birim": "gorsel"},
        )

    # ── OCR ──────────────────────────────────────────────────────────────

    @staticmethod
    def _ocr(file_path: str) -> str:
        """Gorseldeki yaziyi okur. Tesseract yoksa bos doner, hata vermez."""
        try:
            import pymupdf

            with pymupdf.open(file_path) as gorsel:
                pdf_baytlari = gorsel.convert_to_pdf()
            with pymupdf.open("pdf", pdf_baytlari) as pdf:
                # Tesseract'in Turkce paketi yoksa pymupdf hata yukseltir;
                # asagida yakalaniyor ve OCR'siz devam ediliyor.
                doku = pdf[0].get_textpage_ocr(language="tur+eng", dpi=200, full=True)
                return " ".join(pdf[0].get_text(textpage=doku).split())
        except Exception as e:
            logger.warning(f"Gorsel OCR yapilamadi ({os.path.basename(file_path)}): {e}")
            return ""

    # ── Yapay zeka aciklamasi ────────────────────────────────────────────

    def _aciklama(self, file_path: str) -> str:
        """Modele gorseli tanimlatir. Anahtar yoksa ya da hata olursa bos doner."""
        if self._gemini is None and not gemini_client.is_enabled():
            logger.info("GEMINI_API_KEY yok; gorsel yalnizca OCR ile indeksleniyor.")
            return ""

        try:
            baytlar, mime = self._gonderilecek_gorsel(file_path)
            from google.genai import types

            istemci = self._gemini or gemini_client.GeminiClient()
            return istemci.generate(
                [types.Part.from_bytes(data=baytlar, mime_type=mime), "Bu fotografi tanimla."],
                ACIKLAMA_TALIMATI,
            )
        except Exception as e:
            # Aciklama uretilememesi yuklemeyi dusurmez: gorsel OCR metniyle
            # (ya da hic metinsiz) sistemde kalir, sonra yeniden indekslenebilir.
            logger.warning(f"Gorsel aciklamasi uretilemedi ({os.path.basename(file_path)}): {e}")
            return ""

    @staticmethod
    def _gonderilecek_gorsel(file_path: str) -> tuple:
        """Gorseli okur, gerekiyorsa kucultur; (baytlar, mime) dondurur."""
        mime, _ = mimetypes.guess_type(file_path)
        ham = open(file_path, "rb").read()

        try:
            import io

            from PIL import Image

            with Image.open(io.BytesIO(ham)) as img:
                if max(img.size) <= MAKS_KENAR:
                    return ham, mime or "image/jpeg"
                img = img.convert("RGB")
                img.thumbnail((MAKS_KENAR, MAKS_KENAR))
                tampon = io.BytesIO()
                img.save(tampon, format="JPEG", quality=85)
                return tampon.getvalue(), "image/jpeg"
        except Exception as e:
            # Kucultme basarisiz olduysa dosyayi oldugu gibi gondermek
            # denemeye deger; model buyuk gorseli de kabul edebilir.
            logger.warning(f"Gorsel kucultulemedi, ham hali gonderiliyor: {e}")
            return ham, mime or "image/jpeg"
