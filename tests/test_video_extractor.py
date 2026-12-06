"""
Video cikaricisi testleri.

Gercek Gemini cagrisi yapilmaz. Testlerin agirligi, modelin serbest metin
dondurmesinden kaynaklanan belirsizlige karsi ayristirmanin dayanikli
olmasinda: bicim bozulsa bile metin kaybolmamali.
"""
from types import SimpleNamespace

import pytest

from src.rag.gemini_client import GeminiClient
from src.rag.video_extractor import MAKS_BOYUT_MB, VideoExtractor


@pytest.fixture
def video(tmp_path) -> str:
    yol = tmp_path / "kayit.mp4"
    yol.write_bytes(b"sahte video verisi")
    return str(yol)


def _sahte_gemini(cevap: str, kayit=None):
    """Yukleme ve uretimi taklit eden sahte istemci."""

    class Dosyalar:
        def upload(self, file):
            if kayit is not None:
                kayit.append(("upload", file))
            return SimpleNamespace(name="files/abc", state=SimpleNamespace(name="ACTIVE"))

        def get(self, name):
            return SimpleNamespace(name=name, state=SimpleNamespace(name="ACTIVE"))

        def delete(self, name):
            if kayit is not None:
                kayit.append(("delete", name))

    class Modeller:
        def generate_content(self, model, contents, config):
            if kayit is not None:
                kayit.append(("generate", contents))
            return SimpleNamespace(text=cevap)

    return GeminiClient(client=SimpleNamespace(files=Dosyalar(), models=Modeller()))


@pytest.fixture(autouse=True)
def anahtari_kaldir(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)


class TestSozlesme:
    def test_bolumler_birim_olur(self, video):
        cevap = "00:00 | Kapak sokuluyor.\n00:30 | Korozyon goruluyor."
        sonuc = VideoExtractor(gemini=_sahte_gemini(cevap)).extract(video)
        assert sonuc.total_pages == 2

    def test_birim_numarasi_saniyedir(self, video):
        """Arayuz sonuca tiklayinca videonun o anina atlayabilmeli."""
        cevap = "00:00 | Baslangic.\n02:15 | Olcum aliniyor."
        sonuc = VideoExtractor(gemini=_sahte_gemini(cevap)).extract(video)
        assert [p.page_number for p in sonuc.pages] == [0, 135]

    def test_saat_iceren_damga_okunur(self, video):
        sonuc = VideoExtractor(gemini=_sahte_gemini("1:02:03 | Son kontrol.")).extract(video)
        assert sonuc.pages[0].page_number == 3723

    def test_olmayan_dosya(self):
        with pytest.raises(FileNotFoundError):
            VideoExtractor().extract("yok.mp4")


class TestAyristirmaDayanikliligi:
    def test_damgasiz_satir_onceki_bolume_eklenir(self, video):
        """Model aciklamayi alt satira tasirsa metin parcalanmamali."""
        cevap = "00:00 | Ilk cumle.\ndevami burada\n00:30 | Ikinci bolum."
        sonuc = VideoExtractor(gemini=_sahte_gemini(cevap)).extract(video)
        assert sonuc.total_pages == 2
        assert "devami burada" in sonuc.pages[0].text

    def test_hic_damga_yoksa_tek_bolum_olur(self, video):
        """Metnin kaybolmasindansa zaman bilgisiz aranabilir olmasi yeg."""
        sonuc = VideoExtractor(gemini=_sahte_gemini("Bastan sona duz anlatim.")).extract(video)
        assert sonuc.total_pages == 1
        assert sonuc.pages[0].page_number == 0
        assert "duz anlatim" in sonuc.pages[0].text

    def test_koseli_parantezli_damga_okunur(self, video):
        sonuc = VideoExtractor(gemini=_sahte_gemini("[00:45] Kanat inceleniyor.")).extract(video)
        assert sonuc.pages[0].page_number == 45

    def test_bos_cevap_hata_verir(self, video):
        """
        Model hic cevap vermediyse yukleme basarisiz olmali.

        Bos bir belge olusturulsaydi kullanici videoyu listede gorur ama
        hicbir aramada bulamazdi; hatanin gorunur olmasi daha iyi.
        """
        from src.rag.gemini_client import GeminiError

        with pytest.raises(GeminiError):
            VideoExtractor(gemini=_sahte_gemini("   ")).extract(video)

    def test_bos_satirlar_atlanir(self, video):
        cevap = "00:00 | Ilk.\n\n\n00:30 | Ikinci."
        assert VideoExtractor(gemini=_sahte_gemini(cevap)).extract(video).total_pages == 2


class TestSinirlar:
    def test_cok_buyuk_video_reddedilir(self, tmp_path):
        """Zaman asimina ugramaktansa bastan soylemek daha iyi."""
        yol = tmp_path / "dev.mp4"
        yol.write_bytes(b"0" * int((MAKS_BOYUT_MB + 1) * 1024 * 1024))
        with pytest.raises(ValueError, match="cok buyuk"):
            VideoExtractor().extract(str(yol))

    def test_anahtar_yoksa_anlasilir_hata(self, video):
        """Gorselden farkli olarak videonun OCR gibi bir yedek yolu yok."""
        with pytest.raises(ValueError, match="GEMINI_API_KEY"):
            VideoExtractor().extract(video)


class TestKaynakYonetimi:
    def test_yuklenen_dosya_silinir(self, video):
        kayit = []
        VideoExtractor(gemini=_sahte_gemini("00:00 | Test.", kayit)).extract(video)
        islemler = [ad for ad, _ in kayit]
        assert islemler == ["upload", "generate", "delete"]

    def test_uretim_hata_verse_de_dosya_silinir(self, video, monkeypatch):
        kayit = []
        istemci = _sahte_gemini("00:00 | Test.", kayit)

        def patla(*a, **k):
            raise RuntimeError("model hatasi")

        monkeypatch.setattr(istemci, "generate", patla)
        with pytest.raises(RuntimeError):
            VideoExtractor(gemini=istemci).extract(video)
        # Yukleme yapildiysa silme de yapilmali, yoksa kota dolar.
        assert ("delete", "files/abc") in kayit
