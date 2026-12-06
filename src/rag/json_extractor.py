"""
JSON dosyalarindan aranabilir metin cikarir.

JSON'da da "sayfa" yoktur; burada birim **kayit**tir. Dosyanin seklinden
kayitlarin ne oldugu su sirayla anlasilir:

    [ {...}, {...} ]            -> her eleman bir kayit
    { "sonuclar": [ {...} ] }   -> tek listesi olan sozluk: o listenin
                                   elemanlari kayit (API ciktilarinin
                                   yaygin sekli)
    { "a": 1, "b": {...} }      -> duz yaprak yollara acilir, sabit sayida
                                   satirlik kayitlara bolunur

Anahtarlar metne dahil edilir: `olcum.titresim.eksen_x: 4.8` satirinda
degerin ne oldugunu soyleyen sey anahtarin kendisidir. Yalnizca degerler
indekslenseydi "4.8" aranabilir olurdu ama "titresim" aranamazdi.

Ic ice yapi nokta ile duzlestirilir, dizi elemanlari koseli parantezle
numaralanir: `olcumler[2].deger`. Boylece arama sonucunda kullanici
degerin dosyadaki yerini okuyabilir.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, Iterable, List, Optional, Tuple

from loguru import logger

from src.rag.extraction import ExtractedDocument, PageContent

# Duz (kayit listesi olmayan) JSON'da bir kayda konacak satir sayisi.
DUZ_KAYIT_SATIR = 25

# Tek bir degerin metne yazilirken kirpilacagi uzunluk. Gomulu base64
# gorseller gibi devasa dizeler indeksi sisirir ve aramaya hicbir sey katmaz.
MAKS_DEGER_UZUNLUK = 300


class JsonExtractor:
    """JSON dosyasini sirali, okunabilir metin kayitlarina cevirir."""

    def extract(
        self, file_path: str, searchable_output_path: Optional[str] = None
    ) -> ExtractedDocument:
        """`searchable_output_path` yoksayilir; JSON zaten metindir."""
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Dosya bulunamadi: {file_path}")

        with open(file_path, "r", encoding="utf-8") as f:
            try:
                veri = json.load(f)
            except json.JSONDecodeError as e:
                # Cagiran tarafin kullaniciya 400 dondurebilmesi icin
                # teknik mesaj yerine nerede bozuldugunu soyleyen bir hata.
                raise ValueError(
                    f"JSON okunamadi (satir {e.lineno}, sutun {e.colno}): {e.msg}"
                ) from e

        kayitlar = self._kayitlara_ayir(veri)

        pages = [
            PageContent(page_number=i, text=metin, word_count=len(metin.split()))
            for i, metin in enumerate(kayitlar, start=1)
        ]
        full_text = "\n\n".join(kayitlar)

        logger.info(
            f"JSON okundu: {os.path.basename(file_path)} -> {len(pages)} kayit."
        )
        return ExtractedDocument(
            file_path=file_path,
            total_pages=len(pages),
            pages=pages,
            full_text=full_text,
            notes={"birim": "kayit"},
        )

    # ── Kayit bulma ──────────────────────────────────────────────────────

    def _kayitlara_ayir(self, veri: Any) -> List[str]:
        liste = self._kayit_listesi(veri)
        if liste is not None:
            kayitlar = [self._metne_cevir(oge) for oge in liste]
            # Listeyi saran sozlukteki diger alanlar (rapor_no, tarih...)
            # kayitlarin icinde degildir ve atlanirsa aranamaz hale gelir.
            # Her kayda kopyalamak yerine basa tek bir "baslik" kaydi
            # konuyor: hicbir alan kaybolmuyor, binlerce kayitli dosyada
            # ayni satirlar binlerce kez tekrarlanmiyor.
            baslik = self._sarmalayici_alanlari(veri)
            if baslik:
                kayitlar.insert(0, baslik)
            return kayitlar

        # Kayit listesi yok: tum yapiyi duzlestirip satirlara bol.
        satirlar = [f"{yol}: {deger}" for yol, deger in self._duzlestir(veri)]
        if not satirlar:
            return []
        return [
            "\n".join(satirlar[i:i + DUZ_KAYIT_SATIR])
            for i in range(0, len(satirlar), DUZ_KAYIT_SATIR)
        ]

    def _sarmalayici_alanlari(self, veri: Any) -> str:
        """Kayit listesini saran sozlugun liste disi alanlarini metne cevirir."""
        if not isinstance(veri, dict):
            return ""
        disinda = {a: d for a, d in veri.items() if not isinstance(d, list)}
        if not disinda:
            return ""
        return "\n".join(f"{yol}: {deger}" for yol, deger in self._duzlestir(disinda))

    @staticmethod
    def _kayit_listesi(veri: Any) -> Optional[list]:
        """Dosyanin kayit listesi varsa dondurur, yoksa None."""
        if isinstance(veri, list):
            return veri

        if isinstance(veri, dict):
            listeler = [d for d in veri.values() if isinstance(d, list) and d]
            # Yalnizca tek bir liste varsa onu kayit listesi saymak guvenli.
            # Birden fazlaysa hangisinin "asil" oldugunu bilemeyiz; tahmin
            # etmek yerine duz yaprak moduna dusuyoruz, boylece hicbir alan
            # kaybolmuyor.
            if len(listeler) == 1:
                return listeler[0]

        return None

    # ── Metne cevirme ────────────────────────────────────────────────────

    def _metne_cevir(self, oge: Any) -> str:
        if isinstance(oge, (dict, list)):
            return "\n".join(f"{yol}: {deger}" for yol, deger in self._duzlestir(oge))
        return self._deger_metni(oge)

    def _duzlestir(self, veri: Any, onek: str = "") -> Iterable[Tuple[str, str]]:
        """Ic ice yapiyi (yol, deger) ciftlerine acar."""
        if isinstance(veri, dict):
            for anahtar, deger in veri.items():
                yeni = f"{onek}.{anahtar}" if onek else str(anahtar)
                yield from self._duzlestir(deger, yeni)

        elif isinstance(veri, list):
            if not veri:
                yield (onek or "deger", "[]")
                return
            for i, deger in enumerate(veri):
                yeni = f"{onek}[{i}]" if onek else f"[{i}]"
                yield from self._duzlestir(deger, yeni)

        else:
            yield (onek or "deger", self._deger_metni(veri))

    @staticmethod
    def _deger_metni(deger: Any) -> str:
        if deger is None:
            return "null"
        if isinstance(deger, bool):
            # Python'un True/False'i yerine JSON yazimi: dosyada goruldugu hal.
            return "true" if deger else "false"
        metin = str(deger)
        if len(metin) > MAKS_DEGER_UZUNLUK:
            metin = metin[:MAKS_DEGER_UZUNLUK] + "..."
        return metin
