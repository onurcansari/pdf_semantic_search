"""Word (.docx) cikaricisi testleri."""
import pytest
from docx import Document as WordDocument

from src.rag.docx_extractor import BASLIKSIZ_BLOK_PARAGRAF, MAKS_BLOK_KELIME, DocxExtractor


@pytest.fixture
def cikarici():
    return DocxExtractor()


def _belge_yaz(tmp_path, kur) -> str:
    belge = WordDocument()
    kur(belge)
    yol = tmp_path / "belge.docx"
    belge.save(yol)
    return str(yol)


class TestBloklama:
    def test_her_baslik_yeni_blok_acar(self, cikarici, tmp_path):
        def kur(b):
            b.add_heading("Birinci", level=1)
            b.add_paragraph("birinci govde")
            b.add_heading("Ikinci", level=1)
            b.add_paragraph("ikinci govde")

        sonuc = cikarici.extract(_belge_yaz(tmp_path, kur))
        assert sonuc.total_pages == 2
        assert "Birinci" in sonuc.pages[0].text
        assert "ikinci govde" in sonuc.pages[1].text

    def test_baslik_kendi_blogunun_icinde_kalir(self, cikarici, tmp_path):
        """Baslik ayri bir bloga dusmemeli: govdesiyle birlikte aranmali."""
        def kur(b):
            b.add_heading("Kaynak Yontemleri", level=2)
            b.add_paragraph("TIG kaynagi kullanilir.")

        sonuc = cikarici.extract(_belge_yaz(tmp_path, kur))
        assert sonuc.total_pages == 1
        assert "Kaynak Yontemleri" in sonuc.pages[0].text
        assert "TIG" in sonuc.pages[0].text

    def test_baslik_yoksa_sabit_sayida_paragrafa_bolunur(self, cikarici, tmp_path):
        toplam = BASLIKSIZ_BLOK_PARAGRAF * 2 + 3

        def kur(b):
            for i in range(toplam):
                b.add_paragraph(f"paragraf {i}")

        sonuc = cikarici.extract(_belge_yaz(tmp_path, kur))
        # Tek dev blok olusursa parcalayicinin cakisma mantigi ise yaramaz.
        assert sonuc.total_pages == 3

    def test_cok_uzun_blok_bolunur(self, cikarici, tmp_path):
        def kur(b):
            b.add_heading("Tek Baslik", level=1)
            for _ in range(60):
                b.add_paragraph(" ".join(["kelime"] * 20))

        sonuc = cikarici.extract(_belge_yaz(tmp_path, kur))
        assert sonuc.total_pages > 1
        for sayfa in sonuc.pages:
            # Bolme satir sinirinda yapildigi icin esik biraz asilabilir.
            assert sayfa.word_count <= MAKS_BLOK_KELIME + 20

    def test_bos_paragraflar_atlanir(self, cikarici, tmp_path):
        def kur(b):
            b.add_heading("Baslik", level=1)
            b.add_paragraph("")
            b.add_paragraph("   ")
            b.add_paragraph("tek gercek satir")

        sonuc = cikarici.extract(_belge_yaz(tmp_path, kur))
        assert sonuc.pages[0].text.count("\n") == 1


class TestTablolar:
    def test_tablo_hucreleri_okunur(self, cikarici, tmp_path):
        """Havacilik belgelerinde esikler tablodadir; atlanirsa arama kor kalir."""
        def kur(b):
            b.add_heading("Kriterler", level=1)
            t = b.add_table(rows=2, cols=2)
            t.rows[0].cells[0].text = "Olcut"
            t.rows[0].cells[1].text = "Esik"
            t.rows[1].cells[0].text = "Gozeneklilik"
            t.rows[1].cells[1].text = "2.0"

        metin = cikarici.extract(_belge_yaz(tmp_path, kur)).full_text
        assert "Gozeneklilik | 2.0" in metin

    def test_tablo_belge_sirasinda_okunur(self, cikarici, tmp_path):
        """Tablo, ait oldugu basligin blogunda olmali; sona atilmamali."""
        def kur(b):
            b.add_heading("Birinci", level=1)
            t = b.add_table(rows=1, cols=1)
            t.rows[0].cells[0].text = "birinci tablo"
            b.add_heading("Ikinci", level=1)
            b.add_paragraph("ikinci govde")

        sonuc = cikarici.extract(_belge_yaz(tmp_path, kur))
        assert "birinci tablo" in sonuc.pages[0].text
        assert "birinci tablo" not in sonuc.pages[1].text

    def test_birlesik_hucre_tekrarlanmaz(self, cikarici, tmp_path):
        def kur(b):
            b.add_heading("Baslik", level=1)
            t = b.add_table(rows=1, cols=3)
            for h in t.rows[0].cells:
                h.text = "ayni"

        metin = cikarici.extract(_belge_yaz(tmp_path, kur)).full_text
        assert metin.count("ayni") == 1


class TestGenel:
    def test_bos_belge_cokmez(self, cikarici, tmp_path):
        sonuc = cikarici.extract(_belge_yaz(tmp_path, lambda b: None))
        assert sonuc.total_pages == 0
        assert sonuc.full_text == ""

    def test_olmayan_dosya(self, cikarici):
        with pytest.raises(FileNotFoundError):
            cikarici.extract("yok.docx")

    def test_searchable_output_path_yoksayilir(self, cikarici, tmp_path):
        """PDF'e ozel parametre DOCX'te anlamsiz; dosyaya dokunmamali."""
        def kur(b):
            b.add_paragraph("govde")

        yol = _belge_yaz(tmp_path, kur)
        once = open(yol, "rb").read()
        cikarici.extract(yol, searchable_output_path=yol)
        assert open(yol, "rb").read() == once
