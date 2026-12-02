"""
PDF Extractor Testleri
Metinli sayfalarin dogrudan okundugunu, taranmis sayfalarin OCR'a gittigini test eder.
"""
import os

import pymupdf
import pytest

from src.rag.pdf_extractor import PDFExtractor

METIN = "Anlamsal arama sistemi taranmis sayfalari da okuyabilmeli"


def _metinli_pdf(yol):
    """Normal metin katmani olan tek sayfalik PDF."""
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 100), METIN, fontsize=14)
    doc.save(str(yol))
    doc.close()


def _taranmis_pdf(yol):
    """Ayni metnin sadece resmi olan, metin katmani olmayan tek sayfalik PDF."""
    kaynak = pymupdf.open()
    kaynak.new_page().insert_text((72, 100), METIN, fontsize=14)
    resim = kaynak[0].get_pixmap(dpi=200)
    kaynak.close()

    doc = pymupdf.open()
    sayfa = doc.new_page()
    sayfa.insert_image(sayfa.rect, pixmap=resim)
    doc.save(str(yol))
    doc.close()


def _sahte_ocr(*satirlar):
    """OCR sonucunu taklit eden tek sayfalik, metin katmanli PDF. Her satir ayri konumda."""
    doc = pymupdf.open()
    sayfa = doc.new_page()
    yazici = pymupdf.TextWriter(sayfa.rect)
    for i, satir in enumerate(satirlar):
        yazici.append((72, 100 + i * 40), satir, font=pymupdf.Font("helv"), fontsize=14)
    yazici.write_text(sayfa)
    return doc


def _tesseract_var_mi():
    try:
        pymupdf.get_tessdata()
        return True
    except Exception:
        return False


class TestPDFExtractor:

    def test_metinli_sayfada_ocr_calismaz(self, tmp_path, monkeypatch):
        """Metni olan sayfa OCR'a gonderilmemeli."""
        yol = tmp_path / "metinli.pdf"
        _metinli_pdf(yol)
        extractor = PDFExtractor()
        monkeypatch.setattr(extractor, "_ocr_page", lambda page: pytest.fail("OCR cagrilmamaliydi"))

        sonuc = extractor.extract(str(yol))

        assert sonuc.ocr_page_count == 0
        assert "Anlamsal arama" in sonuc.pages[0].text

    def test_taranmis_sayfa_ocr_ile_okunur(self, tmp_path, monkeypatch):
        """Metni bos sayfa OCR'a gitmeli ve OCR metni sayfaya yazilmali."""
        yol = tmp_path / "taranmis.pdf"
        _taranmis_pdf(yol)
        extractor = PDFExtractor()
        monkeypatch.setattr(extractor, "_ocr_page", lambda page: _sahte_ocr("OCR ile okunan metin"))

        sonuc = extractor.extract(str(yol))

        assert sonuc.ocr_page_count == 1
        assert sonuc.pages[0].page_number == 1
        assert sonuc.pages[0].text == "OCR ile okunan metin"

    def test_ocr_kapaliysa_taranmis_sayfa_atlanir(self, tmp_path):
        """ocr_enabled=False iken eski davranis korunmali."""
        yol = tmp_path / "taranmis.pdf"
        _taranmis_pdf(yol)

        sonuc = PDFExtractor(ocr_enabled=False).extract(str(yol))

        assert sonuc.pages == []
        assert sonuc.ocr_page_count == 0

    def test_tesseract_yoksa_hata_vermez(self, tmp_path, monkeypatch):
        """OCR hata verirse yukleme dusmemeli, sayfa atlanmali."""
        yol = tmp_path / "taranmis.pdf"
        _taranmis_pdf(yol)

        def hata(*args, **kwargs):
            raise RuntimeError("tesseract bulunamadi")

        monkeypatch.setattr(pymupdf.Pixmap, "pdfocr_tobytes", hata)
        extractor = PDFExtractor()

        sonuc = extractor.extract(str(yol))

        assert sonuc.pages == []
        assert extractor._ocr_available is False

    def test_ocr_gurultusu_suzulur(self):
        """Logo ve cercevelerden gelen anlamsiz satirlar atilmali, gercek metin kalmali."""
        ocr_cikti = "\n".join([
            "si",
            "FIRAT ÜNİVERSİTESİ BİLGİSAYAR MÜHENDİSLİĞİ e",
            "ae",
            ":",
            "| VizE siNAVI- 28.11.2023",
            "ya ee",
            "5 vü",
            "—",
            "SS rp",
            "- Ç",
            "ÇOKTAN SEÇMELİ SORULAR (70 P)",
            "ka kl",
            "G1. Farklı derslere kayıtlı öğrencileri",
            "12",
        ])

        sonuc = PDFExtractor._filter_ocr_noise(ocr_cikti).splitlines()

        assert sonuc == [
            "FIRAT ÜNİVERSİTESİ BİLGİSAYAR MÜHENDİSLİĞİ e",
            "| VizE siNAVI- 28.11.2023",
            "ÇOKTAN SEÇMELİ SORULAR (70 P)",
            "G1. Farklı derslere kayıtlı öğrencileri",
        ]

    def test_suzgec_sadece_ocr_metnine_uygulanir(self, tmp_path):
        """Normal metin katmanindaki kisa satirlar silinmemeli."""
        yol = tmp_path / "kisa.pdf"
        doc = pymupdf.open()
        sayfa = doc.new_page()
        sayfa.insert_text((72, 100), METIN, fontsize=14)
        sayfa.insert_text((72, 130), "a) ok", fontsize=14)
        doc.save(str(yol))
        doc.close()

        sonuc = PDFExtractor().extract(str(yol))

        assert "a) ok" in sonuc.pages[0].text

    def test_aranabilir_pdf_kaydedilir(self, tmp_path, monkeypatch):
        """Taranmis sayfa, metin katmani eklenmis haliyle ayni dosyanin uzerine yazilmali."""
        yol = tmp_path / "taranmis.pdf"
        _taranmis_pdf(yol)
        assert pymupdf.open(str(yol))[0].get_text().strip() == ""
        extractor = PDFExtractor()
        monkeypatch.setattr(extractor, "_ocr_page", lambda page: _sahte_ocr("OCR ile okunan metin"))

        extractor.extract(str(yol), searchable_output_path=str(yol))

        kaydedilen = pymupdf.open(str(yol))
        assert len(kaydedilen) == 1
        assert "OCR ile okunan metin" in kaydedilen[0].get_text()
        kaydedilen.close()
        assert not (tmp_path / "taranmis.pdf.tmp").exists()

    def test_ocr_yoksa_dosya_degismez(self, tmp_path):
        """Hic sayfa OCR'a gitmediyse dosya yeniden yazilmamali."""
        yol = tmp_path / "metinli.pdf"
        _metinli_pdf(yol)
        once = yol.read_bytes()

        PDFExtractor().extract(str(yol), searchable_output_path=str(yol))

        assert yol.read_bytes() == once

    def test_karisik_belgede_sayfa_sirasi_korunur(self, tmp_path, monkeypatch):
        """Metinli ve taranmis sayfalar karisikken sadece taranmis sayfa degismeli, sira bozulmamali."""
        taranmis = tmp_path / "taranmis.pdf"
        _taranmis_pdf(taranmis)
        doc = pymupdf.open(str(taranmis))
        doc.insert_page(0, text="Birinci sayfa normal metin iceriyor burada")
        doc.new_page().insert_text((72, 100), "Ucuncu sayfa da normal metin iceriyor burada")
        yol = tmp_path / "karisik.pdf"
        doc.save(str(yol))
        doc.close()
        extractor = PDFExtractor()
        monkeypatch.setattr(extractor, "_ocr_page", lambda page: _sahte_ocr("Ikinci sayfa OCR metni"))

        sonuc = extractor.extract(str(yol), searchable_output_path=str(yol))

        assert sonuc.ocr_page_count == 1
        kaydedilen = pymupdf.open(str(yol))
        metinler = [s.get_text() for s in kaydedilen]
        kaydedilen.close()
        assert len(metinler) == 3
        assert "Birinci" in metinler[0]
        assert "Ikinci sayfa OCR metni" in metinler[1]
        assert "Ucuncu" in metinler[2]

    def test_gurultu_gorunmez_katmana_yazilmaz(self, tmp_path, monkeypatch):
        """Kaydedilen katman ile arama metni ayni olmali ki arayuz vurgulayabilsin."""
        yol = tmp_path / "taranmis.pdf"
        _taranmis_pdf(yol)
        extractor = PDFExtractor()
        monkeypatch.setattr(
            extractor, "_ocr_page",
            lambda page: _sahte_ocr("Öğrenci kayıt problemi", "SS rp", "Modüller basit tutulur"),
        )

        sonuc = extractor.extract(str(yol), searchable_output_path=str(yol))

        kaydedilen = pymupdf.open(str(yol))
        katman = kaydedilen[0].get_text()
        kaydedilen.close()
        assert "SS rp" not in katman
        assert "Öğrenci kayıt problemi" in katman and "Modüller basit tutulur" in katman
        assert PDFExtractor._clean_text(katman) == sonuc.pages[0].text

    def test_orijinal_resim_korunur(self, tmp_path, monkeypatch):
        """OCR sonrasi sayfada orijinal resim kalmali, OCR'a verilen resim eklenmemeli."""
        yol = tmp_path / "taranmis.pdf"
        _taranmis_pdf(yol)
        once = pymupdf.open(str(yol))
        resim_once = [(r[2], r[3]) for r in once[0].get_images()]
        once.close()
        extractor = PDFExtractor()
        monkeypatch.setattr(extractor, "_ocr_page", lambda page: _sahte_ocr("OCR ile okunan metin"))

        extractor.extract(str(yol), searchable_output_path=str(yol))

        sonra = pymupdf.open(str(yol))
        resim_sonra = [(r[2], r[3]) for r in sonra[0].get_images(full=True)]
        sonra.close()
        assert resim_sonra == resim_once

    def test_ocr_sadece_resim_bolgesinde_yapilir(self, tmp_path, monkeypatch):
        """Fotograf sayfanin ortasindaysa OCR o bolgede yapilmali, metin de oraya yerlesmeli."""
        kaynak = pymupdf.open()
        kaynak.new_page(width=400, height=200).insert_text((20, 100), METIN, fontsize=12)
        resim = kaynak[0].get_pixmap(dpi=100)
        kaynak.close()
        bolge = pymupdf.Rect(0, 300, 595, 600)
        yol = tmp_path / "ortada.pdf"
        doc = pymupdf.open()
        doc.new_page().insert_image(bolge, pixmap=resim)
        doc.save(str(yol))
        doc.close()

        extractor = PDFExtractor()
        monkeypatch.setattr(extractor, "_ocr_page", lambda page: _sahte_ocr("OCR ile okunan metin"))

        acik = pymupdf.open(str(yol))
        resim_yeri = acik[0].get_image_rects(acik[0].get_images()[0][0])[0]
        bulunan = PDFExtractor._ocr_region(acik[0])
        acik.close()
        assert bulunan == resim_yeri
        assert bolge.contains(bulunan)

        extractor.extract(str(yol), searchable_output_path=str(yol))

        kaydedilen = pymupdf.open(str(yol))
        kelimeler = kaydedilen[0].get_text("words")
        kaydedilen.close()
        assert kelimeler
        assert all(bolge.contains(pymupdf.Rect(k[:4])) for k in kelimeler)

    def test_resimsiz_sayfada_bolge_tum_sayfadir(self):
        doc = pymupdf.open()
        sayfa = doc.new_page()
        assert PDFExtractor._ocr_region(sayfa) == sayfa.rect

    @staticmethod
    def _satirli_sayfa(satirlar):
        """(x, y, metin) listesinden metin katmanli tek sayfa."""
        doc = pymupdf.open()
        sayfa = doc.new_page()
        yazici = pymupdf.TextWriter(sayfa.rect)
        for x, y, metin in satirlar:
            yazici.append((x, y), metin, font=pymupdf.Font("helv"), fontsize=10)
        yazici.write_text(sayfa)
        return doc

    def test_iki_sutunda_once_sol_sonra_sag_okunur(self):
        """Ayni hizadaki sol ve sag satirlar karismamali, baslik yerinde kalmali."""
        satirlar = [(60, 60, "SINAV SORULARI VE CEVAP KAGIDI BASLIGI BURADA YER ALIR UZUN SATIR")]
        for i in range(10):
            y = 100 + i * 20
            satirlar.append((40, y, f"Sol sutun satiri numara {i}"))
            satirlar.append((320, y, f"Sag sutun satiri numara {i}"))
        doc = self._satirli_sayfa(satirlar)

        metinler = [m for _, m in PDFExtractor._lines_in_reading_order(doc[0])]

        assert metinler[0].startswith("SINAV SORULARI")
        assert metinler[1:11] == [f"Sol sutun satiri numara {i}" for i in range(10)]
        assert metinler[11:] == [f"Sag sutun satiri numara {i}" for i in range(10)]

    def test_kisa_sikli_tek_sutunda_sira_degismez(self):
        """Sagi bos kalan kisa satirlar sahte sutun boslugu sayilmamali."""
        satirlar = []
        for i in range(6):
            satirlar.append((40, 80 + i * 60, f"{i + 1}. Bu uzun bir soru cumlesidir ve sayfanin genisligince devam eder mi"))
            satirlar.append((40, 100 + i * 60, f"A) Kisa sik {i}"))
        doc = self._satirli_sayfa(satirlar)

        metinler = [m for _, m in PDFExtractor._lines_in_reading_order(doc[0])]

        assert metinler == [m for _, _, m in satirlar]

    def test_kisa_sik_gurultu_sayilmaz(self):
        assert not PDFExtractor._is_noise_line("C)Ad")
        assert not PDFExtractor._is_noise_line("b) Su")
        assert PDFExtractor._is_noise_line("ae")

    @staticmethod
    def _kitap_pdf(yol, sayfa_sayisi):
        """Tek sayfalarda kitap adi, cift sayfalarda yazar adi, altta sayfa numarasi."""
        kelimeler = ["elma", "armut", "kiraz", "erik", "incir", "ayva", "dut", "nar", "kavun", "karpuz"]
        doc = pymupdf.open()
        for i in range(sayfa_sayisi):
            sayfa = doc.new_page()
            sayfa.insert_text((72, 50), "Vadideki Zambak" if i % 2 == 0 else "Honore de Balzac")
            sayfa.insert_text((72, 100), f"Bu sayfada {kelimeler[i]} anlatiliyor.")
            if i == 3:
                sayfa.insert_text((72, 130), "Vadideki Zambak romanin adidir.")
                sayfa.insert_text((72, 160), "Vadideki Zambak")
                sayfa.insert_text((72, 190), "Son govde satiri.")
            sayfa.insert_text((300, 800), str(i + 1))
        doc.save(str(yol))
        doc.close()

    def test_tekrar_eden_ust_bilgi_atilir(self, tmp_path):
        yol = tmp_path / "kitap.pdf"
        self._kitap_pdf(yol, 10)

        sonuc = PDFExtractor(ocr_enabled=False).extract(str(yol))

        assert all("Honore" not in p.text for p in sonuc.pages)
        assert sonuc.pages[0].text == "Bu sayfada elma anlatiliyor."

    def test_metnin_ortasindaki_ayni_ifade_kalir(self, tmp_path):
        """Basliktaki ifade sayfanin ortasinda gecerse silinmemeli."""
        yol = tmp_path / "kitap.pdf"
        self._kitap_pdf(yol, 10)

        sonuc = PDFExtractor(ocr_enabled=False).extract(str(yol))

        dorduncu = sonuc.pages[3].text
        assert "Vadideki Zambak romanin adidir." in dorduncu
        assert "Vadideki Zambak\nSon govde satiri." in dorduncu

    def test_az_sayfali_belgede_ust_bilgi_atilmaz(self, tmp_path):
        """Iki sayfalik belgede tekrar eden satir baslik sayilmamali."""
        yol = tmp_path / "kisa.pdf"
        self._kitap_pdf(yol, 2)

        sonuc = PDFExtractor(ocr_enabled=False).extract(str(yol))

        assert sonuc.pages[0].text.startswith("Vadideki Zambak")

    def test_golge_duzlestirilir(self):
        """Golgeli bolgedeki kagit beyaza cekilmeli, yazi koyu kalmali."""
        import numpy as np

        w, h = 256, 256
        kagit = np.tile(np.linspace(240, 90, w, dtype=np.float32), (h, 1))  # soldan saga koyulasan golge
        resim = kagit.copy()
        resim[100:110, 20:236] *= 0.3  # golgeyi de kesen koyu bir yazi seridi
        pix = pymupdf.Pixmap(pymupdf.csGRAY, w, h, resim.astype(np.uint8).tobytes(), False)

        duz = PDFExtractor._flatten_background(pix)
        sonuc = np.frombuffer(duz.samples, dtype=np.uint8).reshape(h, w)

        assert sonuc[30:60, 200:230].mean() > 220  # golgeli kagit artik acik
        assert sonuc[102:108, 200:230].mean() < 120  # yazi hala koyu

    @pytest.mark.skipif(not _tesseract_var_mi(), reason="Tesseract kurulu degil")
    def test_gercek_ocr(self, tmp_path):
        """Tesseract kuruluysa resimdeki metin gercekten okunmali."""
        yol = tmp_path / "taranmis.pdf"
        _taranmis_pdf(yol)

        sonuc = PDFExtractor(ocr_language="eng").extract(str(yol), searchable_output_path=str(yol))

        assert sonuc.ocr_page_count == 1
        metin = sonuc.pages[0].text.lower()
        assert "anlamsal" in metin and "sayfalari" in metin
        katman = pymupdf.open(str(yol))[0].get_text().lower()
        assert "anlamsal" in katman


def test_yumusak_tireyle_bolunen_kelime_birlesir():
    """Dizgide satir sonunda bolunen kelimeler arama icin tek kelime olmali."""
    assert PDFExtractor._clean_text("\"Dü­\nşünce iradeye\" orta­ sında") == "\"Düşünce iradeye\" ortasında"


def test_aranabilir_pdf_yerine_konamazsa_hata_vermez(tmp_path, monkeypatch):
    """Windows'ta acik dosya degistirilemez. Yukleme bu yuzden dusmemeli."""
    hedef = tmp_path / "kitap.pdf"
    hedef.write_bytes(b"orijinal")

    def acik_dosya(*_):
        raise PermissionError("[WinError 5] Erisim engellendi")

    monkeypatch.setattr(os, "replace", acik_dosya)
    pdf = pymupdf.open()
    pdf.new_page()

    PDFExtractor._save_searchable(pdf, str(hedef))

    assert hedef.read_bytes() == b"orijinal"
    assert not (tmp_path / "kitap.pdf.tmp").exists()
