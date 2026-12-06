"""
Cikarici kaydi (registry) testleri.

Buradaki asil sinav, yeni bir bicim eklendiginde sistemin geri kalaninin
degismeden calisabilmesi: her cikarici ayni sozlesmeyi dondurmeli ve
desteklenen her uzanti bir dosya turune karsilik gelmeli.
"""
import pytest

from src.domain.entities.document import MediaType
from src.rag.extraction import (
    ExtractedDocument,
    UnsupportedFileError,
    get_extractor,
    register,
    supported_extensions,
)


class TestKayit:
    def test_desteklenen_uzantilar_nokta_ile_baslar(self):
        assert supported_extensions()
        assert all(u.startswith(".") for u in supported_extensions())

    def test_pdf_docx_json_destekleniyor(self):
        for uzanti in (".pdf", ".docx", ".json"):
            assert uzanti in supported_extensions()

    def test_dogru_cikariciyi_secer(self):
        assert type(get_extractor("a.pdf")).__name__ == "PDFExtractor"
        assert type(get_extractor("a.docx")).__name__ == "DocxExtractor"
        assert type(get_extractor("a.json")).__name__ == "JsonExtractor"

    def test_uzanti_buyuk_harfli_olabilir(self):
        assert type(get_extractor("RAPOR.DOCX")).__name__ == "DocxExtractor"

    def test_desteklenmeyen_uzanti_hata_verir(self):
        with pytest.raises(UnsupportedFileError) as e:
            get_extractor("tablo.xlsx")
        # Hata mesaji kullaniciya ne yukleyebilecegini soylemeli.
        assert ".pdf" in str(e.value)

    def test_uzantisiz_dosya_hata_verir(self):
        with pytest.raises(UnsupportedFileError):
            get_extractor("LICENSE")

    def test_register_nokta_ister(self):
        with pytest.raises(ValueError):
            register("txt", "bir.modul", "BirSinif")


class TestSozlesme:
    """Desteklenen her uzanti bir dosya turune cevrilebilmeli."""

    def test_her_uzantinin_bir_dosya_turu_var(self):
        # MediaType.from_filename taninmayani PDF sayar; burada o varsayilana
        # dusup dusmedigimizi degil, gercekten eslestigini dogruluyoruz.
        from src.domain.entities.document import _UZANTI_TURU

        for uzanti in supported_extensions():
            assert uzanti in _UZANTI_TURU, f"{uzanti} icin MediaType tanimlanmamis"

    def test_cikaricilarin_hepsinde_extract_var(self):
        for uzanti in supported_extensions():
            assert callable(getattr(get_extractor(f"a{uzanti}"), "extract", None))


class TestCiktiSozlesmesi:
    """Cikaricilar ayni yapiyi dondurmeli; aramanin dayandigi sey bu."""

    @staticmethod
    def _dogrula(sonuc: ExtractedDocument):
        assert isinstance(sonuc, ExtractedDocument)
        assert sonuc.total_pages == len(sonuc.pages)
        # Birim numaralari 1'den baslayip kesintisiz artmali: arayuz
        # "Blok 3" dedginde kullanicinin saydigi sira bu.
        assert [p.page_number for p in sonuc.pages] == list(range(1, len(sonuc.pages) + 1))
        for p in sonuc.pages:
            assert p.word_count == len(p.text.split())

    def test_docx_sozlesmeye_uyuyor(self, tmp_path):
        from docx import Document as WordDocument

        yol = tmp_path / "a.docx"
        belge = WordDocument()
        belge.add_heading("Baslik", level=1)
        belge.add_paragraph("Govde metni burada.")
        belge.save(yol)
        self._dogrula(get_extractor(str(yol)).extract(str(yol)))

    def test_json_sozlesmeye_uyuyor(self, tmp_path):
        yol = tmp_path / "a.json"
        yol.write_text('[{"a": 1}, {"a": 2}]', encoding="utf-8")
        self._dogrula(get_extractor(str(yol)).extract(str(yol)))
