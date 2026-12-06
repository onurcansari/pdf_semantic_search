"""
Word (.docx) belgelerinden metin cikarir.

Word'de "sayfa" diye bir sey yoktur: sayfa bolumleri yazi tipine, kagit
boyutuna ve yazicinin surucusune gore olusur, dosyada saklanmaz. Bu yuzden
burada birim olarak **blok** kullanilir: belge basliklarindan (Heading 1-9)
bolunmus, birbirini izleyen paragraf gruplari. Boylece arama sonucu
"Blok 4" dedginde kullanici belgede anlamli bir yere bakar, rastgele bir
paragraf numarasina degil.

Baslik hic yoksa belge sabit paragraf sayisinda bloklara bolunur; tek bir
dev blok, parcalayicinin cakisma mantigini ise yaramaz hale getirirdi.

Tablolar da okunur: hucreler bos olmayanlar " | " ile birlestirilir.
Havacilik belgelerinde kabul esikleri ve olcum degerleri cogunlukla
tablodadir, atlanmalari aramayi kor eder.
"""
from __future__ import annotations

import os
from typing import List, Optional

from loguru import logger

from src.rag.extraction import ExtractedDocument, PageContent

# Baslik bulunmayan belgelerde bir bloga konacak paragraf sayisi.
BASLIKSIZ_BLOK_PARAGRAF = 12

# Bir blok bu kadar kelimeyi asarsa kendi icinde bolunur. Cok uzun bloklar
# sonuc listesinde kullaniciyi belgenin yanlis yerine goturur.
MAKS_BLOK_KELIME = 400


class DocxExtractor:
    """Word belgesini sirali metin bloklarina cevirir."""

    def extract(
        self, file_path: str, searchable_output_path: Optional[str] = None
    ) -> ExtractedDocument:
        """
        Belgeyi okur ve bloklara boler.

        `searchable_output_path` yoksayilir: PDF'teki gibi dosyaya metin
        katmani eklemek Word'de anlamsizdir, metin zaten metindir. Parametre
        cikarici sozlesmesini bozmamak icin duruyor.
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Dosya bulunamadi: {file_path}")

        from docx import Document as WordDocument

        belge = WordDocument(file_path)
        parcalar = self._oku(belge)
        bloklar = self._bloklara_ayir(parcalar)
        bloklar = self._uzunlari_bol(bloklar)

        pages = [
            PageContent(
                page_number=i,
                text=metin,
                word_count=len(metin.split()),
            )
            for i, metin in enumerate(bloklar, start=1)
        ]
        full_text = "\n\n".join(bloklar)

        logger.info(
            f"DOCX okundu: {os.path.basename(file_path)} -> {len(pages)} blok, "
            f"{len(full_text.split())} kelime."
        )
        return ExtractedDocument(
            file_path=file_path,
            total_pages=len(pages),
            pages=pages,
            full_text=full_text,
            notes={"birim": "blok"},
        )

    # ── Okuma ────────────────────────────────────────────────────────────

    def _oku(self, belge) -> List[tuple]:
        """
        Belgeyi (tur, metin) ciftlerine cevirir; tur "baslik" ya da "metin".

        Paragraflar ve tablolar belge sirasinda okunur: python-docx'in
        `paragraphs` ve `tables` listeleri ayri ayri gelir ve sira bilgisini
        kaybettirir, bu yuzden govde XML'i dogrudan dolasiliyor.
        """
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        parcalar: List[tuple] = []
        govde = belge.element.body

        for cocuk in govde.iterchildren():
            etiket = cocuk.tag.split("}")[-1]

            if etiket == "p":
                paragraf = Paragraph(cocuk, belge)
                metin = paragraf.text.strip()
                if not metin:
                    continue
                tur = "baslik" if self._baslik_mi(paragraf) else "metin"
                parcalar.append((tur, metin))

            elif etiket == "tbl":
                tablo = Table(cocuk, belge)
                for satir in self._tablo_satirlari(tablo):
                    parcalar.append(("metin", satir))

        return parcalar

    @staticmethod
    def _baslik_mi(paragraf) -> bool:
        """Paragraf bir baslik stili mi kullaniyor?"""
        ad = (paragraf.style.name or "") if paragraf.style is not None else ""
        ad = ad.lower()
        # Ingilizce ve Turkce Word surumleri farkli stil adlari uretir.
        return ad.startswith("heading") or ad.startswith("baslik") or ad.startswith("başlık")

    @staticmethod
    def _tablo_satirlari(tablo) -> List[str]:
        """Tablonun her satirini tek satir metne cevirir."""
        satirlar = []
        for satir in tablo.rows:
            hucreler = [h.text.strip() for h in satir.cells]
            # Birlestirilmis hucreler python-docx'te tekrar tekrar gelir.
            tekilf = []
            for h in hucreler:
                if h and (not tekilf or tekilf[-1] != h):
                    tekilf.append(h)
            if tekilf:
                satirlar.append(" | ".join(tekilf))
        return satirlar

    # ── Bloklama ─────────────────────────────────────────────────────────

    @staticmethod
    def _bloklara_ayir(parcalar: List[tuple]) -> List[str]:
        """Baslik gorunce yeni blok acar; baslik blogun ilk satiri olur."""
        if not parcalar:
            return []

        baslik_var = any(tur == "baslik" for tur, _ in parcalar)

        if not baslik_var:
            # Baslik yok: sabit sayida paragrafa bol.
            metinler = [m for _, m in parcalar]
            return [
                "\n".join(metinler[i:i + BASLIKSIZ_BLOK_PARAGRAF])
                for i in range(0, len(metinler), BASLIKSIZ_BLOK_PARAGRAF)
            ]

        bloklar: List[str] = []
        suanki: List[str] = []
        for tur, metin in parcalar:
            if tur == "baslik" and suanki:
                bloklar.append("\n".join(suanki))
                suanki = []
            suanki.append(metin)
        if suanki:
            bloklar.append("\n".join(suanki))
        return bloklar

    @staticmethod
    def _uzunlari_bol(bloklar: List[str]) -> List[str]:
        """MAKS_BLOK_KELIME'yi asan bloklari satir siniri koruyarak boler."""
        sonuc: List[str] = []
        for blok in bloklar:
            if len(blok.split()) <= MAKS_BLOK_KELIME:
                sonuc.append(blok)
                continue

            birikim: List[str] = []
            sayac = 0
            for satir in blok.split("\n"):
                kelime = len(satir.split())
                if birikim and sayac + kelime > MAKS_BLOK_KELIME:
                    sonuc.append("\n".join(birikim))
                    birikim, sayac = [], 0
                birikim.append(satir)
                sayac += kelime
            if birikim:
                sonuc.append("\n".join(birikim))
        return sonuc
