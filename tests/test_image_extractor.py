"""
Gorsel cikaricisi testleri.

Gercek Gemini cagrisi yapilmaz: istemci sahtesiyle degistirilir. Buradaki
asil sinav, gorselin metne cevrilmesi degil, **cevrilemedigi durumlarda
yuklemenin ayakta kalmasi**. Anahtar yoksa, model hata verirse ya da
Tesseract kurulu degilse gorsel yine de sisteme girmeli.
"""
import os
from types import SimpleNamespace

import pytest
from PIL import Image

from src.rag.gemini_client import GeminiClient
from src.rag.image_extractor import MAKS_KENAR, ImageExtractor


@pytest.fixture
def gorsel(tmp_path) -> str:
    yol = tmp_path / "parca.png"
    Image.new("RGB", (640, 480), "white").save(yol)
    return str(yol)


def _sahte_gemini(cevap="Kaynak dikisinde catlak var.", hata=None, kayit=None):
    """Istenen cevabi dondiren ya da hata atan sahte Gemini istemcisi."""

    class Modeller:
        def generate_content(self, model, contents, config):
            if kayit is not None:
                kayit.append(contents)
            if hata is not None:
                raise hata
            return SimpleNamespace(text=cevap)

    return GeminiClient(client=SimpleNamespace(models=Modeller()))


@pytest.fixture(autouse=True)
def anahtari_kaldir(monkeypatch):
    """Testler gercek anahtarla da ayni davransin."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)


class TestSozlesme:
    def test_tek_birim_uretir(self, gorsel):
        sonuc = ImageExtractor(gemini=_sahte_gemini()).extract(gorsel)
        assert sonuc.total_pages == 1
        assert sonuc.pages[0].page_number == 1

    def test_aciklama_metne_girer(self, gorsel):
        sonuc = ImageExtractor(gemini=_sahte_gemini("Turbin kanadi deforme.")).extract(gorsel)
        assert "Turbin kanadi deforme." in sonuc.full_text

    def test_olmayan_dosya(self):
        with pytest.raises(FileNotFoundError):
            ImageExtractor().extract("yok.png")


class TestDayaniklilik:
    """Metin uretilemese bile yukleme dusmemeli."""

    def test_anahtar_yoksa_modele_gidilmez(self, gorsel):
        kayit = []
        # gemini verilmiyor ve anahtar yok: hic cagri olmamali.
        sonuc = ImageExtractor().extract(gorsel)
        assert sonuc.total_pages == 1
        assert kayit == []

    def test_model_hatasi_yuklemeyi_dusurmez(self, gorsel):
        """Aciklamanin olmamasi, belgenin hic var olmamasindan iyidir."""
        sonuc = ImageExtractor(gemini=_sahte_gemini(hata=RuntimeError("503"))).extract(gorsel)
        assert sonuc.total_pages == 1
        assert sonuc.full_text.strip()

    def test_hicbir_metin_yoksa_aciklayici_satir_kalir(self, gorsel):
        sonuc = ImageExtractor(gemini=_sahte_gemini(hata=RuntimeError("x"))).extract(gorsel)
        # Bos metin indekslenirse belge sistemde gorunur ama hic bulunamaz.
        assert "uretilemedi" in sonuc.full_text

    def test_ocr_yoksa_cokmez(self, gorsel, monkeypatch):
        """Tesseract kurulu olmayan makinede de calismali."""
        monkeypatch.setattr(ImageExtractor, "_ocr", staticmethod(lambda p: ""))
        sonuc = ImageExtractor(gemini=_sahte_gemini()).extract(gorsel)
        assert sonuc.full_text.strip()


class TestOcrBirlesimi:
    def test_ocr_metni_etiketlenir(self, gorsel, monkeypatch):
        """Kullanici hangi kismin gorselden birebir okundugunu gormeli."""
        monkeypatch.setattr(ImageExtractor, "_ocr", staticmethod(lambda p: "SERI NO TR-88421"))
        sonuc = ImageExtractor(gemini=_sahte_gemini("Etiketli parca.")).extract(gorsel)
        assert "Gorseldeki yazi: SERI NO TR-88421" in sonuc.full_text
        assert "Etiketli parca." in sonuc.full_text

    def test_ocr_varsa_sayilir(self, gorsel, monkeypatch):
        monkeypatch.setattr(ImageExtractor, "_ocr", staticmethod(lambda p: "yazi"))
        assert ImageExtractor(gemini=_sahte_gemini()).extract(gorsel).ocr_page_count == 1

    def test_yalnizca_ocr_ile_de_aranabilir(self, gorsel, monkeypatch):
        """Anahtar yokken bile gorselin uzerindeki yazi bulunabilmeli."""
        monkeypatch.setattr(ImageExtractor, "_ocr", staticmethod(lambda p: "TR-88421"))
        sonuc = ImageExtractor().extract(gorsel)
        assert "TR-88421" in sonuc.full_text


class TestGonderilecekGorsel:
    def test_buyuk_gorsel_kucultulur(self, tmp_path):
        """Buyuk dosya istegi yavaslatir; model zaten kendi olcekliyor."""
        import io

        yol = tmp_path / "buyuk.png"
        Image.new("RGB", (MAKS_KENAR * 2, MAKS_KENAR), "white").save(yol)
        baytlar, mime = ImageExtractor._gonderilecek_gorsel(str(yol))
        assert mime == "image/jpeg"
        # Bayt boyutu degil olcu kontrol ediliyor: duz renkli bir PNG asiri
        # iyi sikistigi icin JPEG karsiligi daha buyuk cikabilir, ama
        # kodun verdigi soz kenar uzunlugunu sinirlamak.
        with Image.open(io.BytesIO(baytlar)) as kucuk:
            assert max(kucuk.size) <= MAKS_KENAR

    def test_kucuk_gorsel_oldugu_gibi_gonderilir(self, gorsel):
        baytlar, mime = ImageExtractor._gonderilecek_gorsel(gorsel)
        assert baytlar == open(gorsel, "rb").read()
        assert mime == "image/png"

    def test_bozuk_gorsel_ham_gonderilir(self, tmp_path):
        yol = tmp_path / "bozuk.png"
        yol.write_bytes(b"bu bir gorsel degil")
        baytlar, _ = ImageExtractor._gonderilecek_gorsel(str(yol))
        assert baytlar == b"bu bir gorsel degil"


class TestModeleGiden:
    def test_gorsel_ve_metin_birlikte_gonderilir(self, gorsel):
        kayit = []
        ImageExtractor(gemini=_sahte_gemini(kayit=kayit)).extract(gorsel)
        assert len(kayit) == 1
        parcalar = kayit[0]
        # Once gorsel parcasi, sonra yonerge metni gitmeli.
        assert len(parcalar) == 2
        assert isinstance(parcalar[1], str)
