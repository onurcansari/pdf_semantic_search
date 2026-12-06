"""
PDF'ten sayfa sayfa temiz metin cikaran modul.

Metin katmani olmayan (taranmis) sayfalar Tesseract OCR ile okunur.
Istenirse bu sayfalara gorunmez metin katmani eklenmis PDF de kaydedilir.
Tesseract kurulu degilse bu sayfalar eskisi gibi atlanir ve uyari loglanir.
"""
import os
from pathlib import Path
from typing import List, Optional

from loguru import logger

import pymupdf

# Bu iki yapi tum cikaricilarin ortak sozlesmesidir, bkz. src/rag/extraction.py.
# Buradan da disa aktariliyorlar: eskiden burada tanimliydilar ve projenin
# baska yerleri hala buradan import ediyor.
from src.rag.extraction import ExtractedDocument, PageContent

__all__ = ["ExtractedDocument", "PageContent", "PDFExtractor"]


class PDFExtractor:
    """
    PDF dosyalarindan temiz metin cikarir.

    Kullanim:
        extractor = PDFExtractor()
        doc = extractor.extract("rapor.pdf")
        print(doc.total_pages)

    Parametreler:
        ocr_enabled: Metni bos sayfalarda OCR denensin mi.
        ocr_language: Tesseract dil kodlari ("tur+eng" = Turkce ve Ingilizce).
        ocr_dpi: Sayfanin OCR icin resme cevrilme cozunurlugu.
        min_text_chars: Bundan az karakter cikan sayfa taranmis sayilir.
    """

    def __init__(
        self,
        ocr_enabled: bool = True,
        ocr_language: str = "tur+eng",
        ocr_dpi: int = 300,
        min_text_chars: int = 20,
    ):
        self.ocr_enabled = ocr_enabled
        self.ocr_language = ocr_language
        self.ocr_dpi = ocr_dpi
        self.min_text_chars = min_text_chars
        self._ocr_available = True

    def extract(self, file_path: str, searchable_output_path: Optional[str] = None) -> ExtractedDocument:
        """
        PDF'in metnini sayfa sayfa cikarir.

        searchable_output_path verilirse ve en az bir sayfa OCR ile okunduysa,
        taranmis sayfalarina gorunmez metin katmani eklenmis PDF bu yola kaydedilir.
        Boylece arayuz (pdf.js) bu sayfalarda da metni secebilir ve vurgulayabilir.
        Yol, okunan dosyanin kendisi de olabilir.
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"PDF bulunamadi: {file_path}")

        logger.info(f"PDF okunuyor: {path.name}")

        pdf = pymupdf.open(str(path))
        raw_pages = []
        ocr_count = 0

        for page_num in range(len(pdf)):
            page = pdf[page_num]
            raw_text = page.get_text("text")

            if self._needs_ocr(raw_text):
                ocr_raw_doc = self._ocr_page(page)
                if ocr_raw_doc is not None:
                    # Gorunmez katman sadece gurultu olmayan satirlarla yeniden
                    # yazilir. Metin bu katmandan alinir ki arama sonucu ile
                    # arayuzun vurguladigi katman birebir ayni olsun.
                    ocr_page_doc = self._build_clean_layer(ocr_raw_doc[0])
                    ocr_raw_doc.close()
                    ocr_text = ocr_page_doc[0].get_text("text")
                    if ocr_text.strip():
                        raw_text = ocr_text
                        ocr_count += 1
                        # Orijinal sayfa ve resmi oldugu gibi kalir, ustune
                        # sadece gorunmez OCR metni bindirilir.
                        page.show_pdf_page(self._ocr_region(page), ocr_page_doc, 0)
                    ocr_page_doc.close()

            raw_pages.append(raw_text)

        # Her sayfada tekrar eden ust/alt bilgi (kitap adi, bolum adi) arama
        # metnine karismasin: yoksa ilk cumleye yapisir ve her sayfada eslesir.
        repeated = self._find_repeated_margins(raw_pages)
        pages = []
        for page_num, raw_text in enumerate(raw_pages):
            clean_text = self._clean_text(self._strip_margins(raw_text, repeated))

            if clean_text.strip():
                pages.append(PageContent(
                    page_number=page_num + 1,
                    text=clean_text,
                    word_count=len(clean_text.split()),
                ))

        if searchable_output_path and ocr_count:
            self._save_searchable(pdf, searchable_output_path)  # pdf'i kapatir
        else:
            pdf.close()

        full_text = "\n\n".join(p.text for p in pages)
        total_words = sum(p.word_count for p in pages)

        logger.info(
            f"PDF okundu: {len(pages)} sayfa, {total_words} kelime"
            + (f", {ocr_count} sayfa OCR ile okundu" if ocr_count else "")
        )

        return ExtractedDocument(
            file_path=str(path),
            total_pages=len(pages),
            pages=pages,
            full_text=full_text,
            ocr_page_count=ocr_count,
        )

    # Sayfanin bastan ve sondan kac satiri ust/alt bilgi adayi sayilir.
    MARGIN_LINES = 2
    # Bir satir en az bu kadar sayfada ve sayfalarin bu oraninda tekrar etmeli.
    MARGIN_MIN_PAGES = 3
    MARGIN_MIN_RATIO = 0.2

    @staticmethod
    def _margin_key(line: str) -> str:
        """Sayfa numarasi degisse de ayni kalsin diye rakamlar atilir."""
        import re
        return re.sub(r"\s+", " ", re.sub(r"\d+", "", line)).strip().lower()

    @classmethod
    def _edge_lines(cls, text: str) -> List[str]:
        lines = [line for line in text.splitlines() if line.strip()]
        if len(lines) <= 2 * cls.MARGIN_LINES:
            return lines
        return lines[:cls.MARGIN_LINES] + lines[-cls.MARGIN_LINES:]

    @classmethod
    def _find_repeated_margins(cls, raw_pages: List[str]) -> set:
        """
        Sayfalarin ilk ve son satirlarinda tekrar eden ust/alt bilgileri bulur.

        Kitaplarda tek ve cift sayfalarda farkli baslik olabildigi icin (kitap
        adi / yazar adi) esik dusuk tutulur: sayfalarin %20'si yeterli.
        """
        from collections import Counter
        counts = Counter()
        for text in raw_pages:
            keys = {cls._margin_key(line) for line in cls._edge_lines(text)}
            counts.update(k for k in keys if k)
        needed = max(cls.MARGIN_MIN_PAGES, cls.MARGIN_MIN_RATIO * len(raw_pages))
        return {key for key, n in counts.items() if n >= needed}

    @classmethod
    def _strip_margins(cls, text: str, repeated: set) -> str:
        """Tekrar eden ust/alt bilgileri sadece sayfanin basindan ve sonundan siler."""
        if not repeated:
            return text
        lines = text.splitlines()
        content = [i for i, line in enumerate(lines) if line.strip()]
        edges = set(content[:cls.MARGIN_LINES] + content[-cls.MARGIN_LINES:])
        return "\n".join(
            line for i, line in enumerate(lines)
            if not (i in edges and cls._margin_key(line) in repeated)
        )

    def _needs_ocr(self, raw_text: str) -> bool:
        """Sayfanin metin katmani bos ya da cok kisaysa taranmis kabul edilir."""
        return (
            self.ocr_enabled
            and self._ocr_available
            and len(raw_text.strip()) < self.min_text_chars
        )

    def _ocr_page(self, page) -> Optional["pymupdf.Document"]:
        """
        Sayfayi resme cevirip Tesseract ile okur.

        Sonuc tek sayfalik bir PDF'tir ve sadece gorunmez OCR metin katmanini
        icerir. Metin bu sayfadan get_text ile alinir. Basarisizsa None doner.

        Tesseract'a golgesi duzlestirilmis resim verilir. Bu resim sonradan
        silinir, sayfada orijinal resim gorunmeye devam eder.
        """
        try:
            pix = page.get_pixmap(
                dpi=self.ocr_dpi, colorspace=pymupdf.csGRAY, clip=self._ocr_region(page)
            )
            # Tesseract gri tek kanalli resimden metin cikarmiyor, RGB veriyoruz.
            flat = pymupdf.Pixmap(pymupdf.csRGB, self._flatten_background(pix))
            pdf_bytes = flat.pdfocr_tobytes(compress=True, language=self.ocr_language)
            ocr_doc = pymupdf.open("pdf", pdf_bytes)
            ocr_page = ocr_doc[0]
            for img in ocr_page.get_images():
                ocr_page.delete_image(img[0])
            return ocr_doc
        except Exception as e:
            # Tesseract ya da dil paketi yoksa her sayfada tekrar denemeyelim.
            self._ocr_available = False
            logger.warning(
                f"OCR yapilamadi, taranmis sayfalar atlanacak. "
                f"Tesseract ve '{self.ocr_language}' dil paketleri kurulu mu? Hata: {e}"
            )
            return None

    @staticmethod
    def _ocr_region(page) -> "pymupdf.Rect":
        """
        OCR yapilacak bolge: sayfadaki resimlerin kapladigi alan.

        Fotograf sayfanin sadece bir kismindaysa etrafindaki bos beyaz alan
        Tesseract'in sayfa duzenini yanlis cozmesine ve satir atlamasina yol
        aciyor. Tam sayfa taramalarda bu bolge zaten sayfanin tamamidir.
        Dondurulmus sayfalarda koordinatlar karisabilecegi icin tum sayfa kullanilir.
        """
        if page.rotation:
            return page.rect
        region = pymupdf.Rect()
        for img in page.get_images(full=True):
            for rect in page.get_image_rects(img[0]):
                region |= rect
        region &= page.rect
        return region if not region.is_empty else page.rect

    @staticmethod
    def _save_searchable(pdf, output_path: str) -> None:
        """Metin katmani eklenmis PDF'i once gecici dosyaya yazar, sonra yerine koyar."""
        tmp_path = f"{output_path}.tmp"
        pdf.save(tmp_path, garbage=3, deflate=True)
        pdf.close()
        try:
            os.replace(tmp_path, output_path)
        except OSError as e:
            # Windows'ta dosya baska bir yerde aciksa (ornegin tarayici gosteriyorsa)
            # yerine konamaz. Metin yine indekslenir, sadece taranmis sayfalarda vurgu olmaz.
            logger.warning(f"Aranabilir PDF yerine konamadi, orijinal dosya kaliyor: {e}")
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            return
        logger.info(f"Aranabilir PDF kaydedildi: {Path(output_path).name}")

    @staticmethod
    def _flatten_background(gray: "pymupdf.Pixmap") -> "pymupdf.Pixmap":
        """
        Fotografla cekilmis sayfalardaki golgeyi ve isik farkini giderir.

        Her 32x32 piksellik bolgenin en acik tonu o bolgenin kagit rengi kabul
        edilir. Resim bu arka plana bolununce kagit her yerde beyaz olur, yazi
        koyu kalir. Tesseract golgeli bolgeleri ancak boyle okuyabiliyor.
        """
        import numpy as np

        h, w = gray.h, gray.w
        img = np.frombuffer(gray.samples, dtype=np.uint8).reshape(h, gray.stride)[:, :w]
        img = img.astype(np.float32)

        blk = 32
        ph, pw = -(-h // blk) * blk, -(-w // blk) * blk
        padded = np.pad(img, ((0, ph - h), (0, pw - w)), mode="edge")
        bg = padded.reshape(ph // blk, blk, pw // blk, blk).max(axis=(1, 3))

        # Bolgeler arasi gecisi yumusat (3x3 ortalama)
        rows, cols = bg.shape
        edged = np.pad(bg, 1, mode="edge")
        bg = sum(edged[i:i + rows, j:j + cols] for i in range(3) for j in range(3)) / 9
        bg = np.repeat(np.repeat(bg, blk, axis=0), blk, axis=1)[:h, :w]

        out = np.clip(img / np.maximum(bg, 1) * 255, 0, 255).astype(np.uint8)
        return pymupdf.Pixmap(pymupdf.csGRAY, w, h, out.tobytes(), False)

    @classmethod
    def _build_clean_layer(cls, ocr_page) -> "pymupdf.Document":
        """
        OCR sayfasindaki gurultu olmayan satirlari ayni konumlarina gorunmez
        metin olarak yazar ve bunu yeni tek sayfalik bir PDF olarak dondurur.

        Gurultuyu mevcut katmandan silmek guvenli degil, cunku bazi gurultu
        harfleri iyi satirlarin ustune dusuyor ve onlari da kesiyor.
        """
        font = pymupdf.Font("helv")
        doc = pymupdf.open()
        page = doc.new_page(width=ocr_page.rect.width, height=ocr_page.rect.height)
        for rect, text in cls._lines_in_reading_order(ocr_page):
            if cls._is_noise_line(text) or rect.height <= 0:
                continue
            fontsize = rect.height * 0.8
            origin = pymupdf.Point(rect.x0, rect.y1 - rect.height * 0.2)
            writer = pymupdf.TextWriter(page.rect)
            writer.append(origin, text, font=font, fontsize=fontsize)
            # Satiri OCR'in buldugu genislige yatayda sigdir.
            scale_x = rect.width / max(font.text_length(text, fontsize=fontsize), 1)
            writer.write_text(page, render_mode=3, morph=(origin, pymupdf.Matrix(scale_x, 1)))
        return doc

    @staticmethod
    def _is_rule_mark(word: str) -> bool:
        """Sutunlari ayiran dikey cizginin OCR'daki karsiligi: "|", "l", "[" gibi."""
        return word.strip("|!l[]") == ""

    @classmethod
    def _lines_in_reading_order(cls, ocr_page) -> List[tuple]:
        """
        OCR satirlarini (Rect, metin) olarak okuma sirasinda dondurur.

        Tesseract iki sutunlu sayfalarda ayni hizadaki sol ve sag satirlari art
        arda veriyor, bazen de tek satirda birlestiriyor. Sutun boslugu
        bulunursa satirlar o bosluktan bolunur, once sol sutun yukaridan asagi,
        sonra sag sutun yazilir. Iki sutuna yayilan satirlar (baslik gibi)
        bolum ayiraci olarak yerinde kalir. Tek sutunlu sayfada sira degismez.
        """
        lines: dict = {}
        for w in ocr_page.get_text("words"):
            if not cls._is_rule_mark(w[4]):
                lines.setdefault((w[5], w[6]), []).append(w)
        lines = list(lines.values())

        def unit(words):
            words = sorted(words, key=lambda w: w[0])
            rect = pymupdf.Rect(words[0][:4])
            for w in words[1:]:
                rect |= pymupdf.Rect(w[:4])
            return rect, " ".join(w[4] for w in words)

        gutter = cls._find_column_gutter(lines, ocr_page.rect.width)
        if gutter is None:
            return [unit(ws) for ws in lines]

        spanning, columns = [], ([], [])
        for ws in lines:
            if cls._crosses(ws, gutter):
                spanning.append(unit(ws))
                continue
            for column, part in zip(columns, ([w for w in ws if w[2] <= gutter],
                                              [w for w in ws if w[0] >= gutter])):
                if part:
                    column.append(unit(part))
        columns = tuple(cls._merge_same_row(c) for c in columns)

        def mid(u):
            return (u[0].y0 + u[0].y1) / 2

        ordered, top = [], float("-inf")
        for span in sorted(spanning, key=mid) + [None]:
            bottom = float("inf") if span is None else mid(span)
            for column in columns:
                ordered += [u for u in column if top <= mid(u) < bottom]
            if span is not None:
                ordered.append(span)
                top = bottom
        return ordered

    @classmethod
    def _find_column_gutter(cls, lines: List[list], width: float) -> Optional[float]:
        """
        Iki sutun arasindaki dikey boslugun x konumunu bulur, yoksa None.

        Sayfanin %30 ile %70'i arasinda, gercek metin satirlarinin en fazla
        %15'inin icinden gectigi bir x aranir. Sagda en az 8 satir ve
        satirlarin en az %25'i kalmali. Bu sart, sagi bos kalan kisa sik
        satirlarinin tek sutunlu sayfada sahte bosluk gibi gorunmesini onler.
        """
        text_lines = [ws for ws in lines if not cls._is_noise_line(" ".join(w[4] for w in ws))]
        if not text_lines:
            return None
        best = None
        for step in range(60, 141):
            x = width * step / 200
            crossing = right = 0
            for ws in text_lines:
                if cls._crosses(ws, x):
                    crossing += 1
                elif any(w[0] >= x for w in ws):
                    right += 1
            total = len(text_lines)
            if crossing / total > 0.15 or right < 8 or right / total < 0.25:
                continue
            key = (crossing, abs(step - 100))
            if best is None or key < best[0]:
                best = (key, x)
        return None if best is None else best[1]

    @staticmethod
    def _crosses(words: list, x: float) -> bool:
        """
        Satir x'teki dikey cizgiyi geciyor mu: bir kelime x'in ustundeyse ya da
        x'in iki yanindaki kelimeler arasi normal kelime araligi kadarsa
        (satir yuksekliginin 0,8 katindan az). Kelime arasi yaklasik ucte bir
        satir yuksekligi, sutun arasi ise bundan belirgin sekilde genis.
        """
        if any(w[0] < x < w[2] for w in words):
            return True
        left = [w for w in words if w[2] <= x]
        right = [w for w in words if w[0] >= x]
        if not left or not right:
            return False
        height = max(w[3] - w[1] for w in words)
        gap = min(w[0] for w in right) - max(w[2] for w in left)
        return gap < 0.8 * height

    @staticmethod
    def _merge_same_row(units: List[tuple]) -> List[tuple]:
        """Ayni hizadaki parcalari birlestirir (iki yana yasli satirlari OCR kelime kelime veriyor)."""
        merged: List[tuple] = []
        for rect, text in sorted(units, key=lambda u: (u[0].y0 + u[0].y1) / 2):
            if merged:
                prev_rect, prev_text = merged[-1]
                same_row = abs((rect.y0 + rect.y1) / 2 - (prev_rect.y0 + prev_rect.y1) / 2) \
                    < 0.5 * min(rect.height, prev_rect.height)
                if same_row:
                    left, right = sorted([(prev_rect, prev_text), (rect, text)], key=lambda u: u[0].x0)
                    merged[-1] = (prev_rect | rect, left[1] + " " + right[1])
                    continue
            merged.append((rect, text))
        return merged

    @staticmethod
    def _is_noise_line(line: str) -> bool:
        """
        OCR'in logo, cerceve, muhur ve golgelerden urettigi anlamsiz satirlari tanir.

        Bir satir su iki kosulu birden saglarsa gercek metin sayilir:
        - Bosluk disindaki karakterlerin en az yarisi harf ya da rakam.
        - En az 3 harflik bir kelime ya da en az 2 basamakli bir sayi iceriyor.
        Ornek: "FIRAT UNIVERSITESI" ve "28.11.2023" kalir, "ae", "SS rp", "= ee" gider.
        """
        import re
        chars = line.replace(" ", "").replace("\t", "")
        # Tek basina sayi (sayfa numarasi) _clean_text'te de siliniyor,
        # katmanda kalirsa arayuzdeki eslesme bozulur.
        if not chars or chars.isdigit():
            return True
        # Sik satirlari kisa olabilir: "C)Ad", "b) Su"
        if re.match(r"^\W*[A-Ea-e][).]\s*[^\W\d_]{2,}", line):
            return False
        alnum_ratio = sum(c.isalnum() for c in chars) / len(chars)
        has_word = re.search(r"[^\W\d_]{3,}", line) is not None
        has_number = re.search(r"\d{2,}", line) is not None
        return not (alnum_ratio >= 0.5 and (has_word or has_number))

    @classmethod
    def _filter_ocr_noise(cls, text: str) -> str:
        """Metindeki gurultu satirlarini atar (bkz. _is_noise_line)."""
        return "\n".join(line for line in text.splitlines() if not cls._is_noise_line(line))

    @staticmethod
    def _clean_text(text: str) -> str:
        """Gereksiz bosluk ve karakterleri temizler."""
        import re
        # Satir sonunda yumusak tireyle bolunen kelimeleri birlestir: "Dü\xad\nşünce" -> "Düşünce".
        # Yoksa kelime iki parca kalir, hem model hem kelime aramasi onu tanimaz.
        text = re.sub(r"­\s*", "", text)
        text = re.sub(r" {2,}", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"^\s*\d+\s*$", "", text, flags=re.MULTILINE)
        return text.strip()
