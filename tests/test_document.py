"""Document entity testleri (roller: standart + rapor)."""
import pytest

from src.domain.entities.document import (
    MAX_TAG_LENGTH,
    MAX_TAGS,
    Document,
    DocumentRole,
    DocumentStatus,
    MediaType,
)


class TestDocument:

    def test_varsayilan_durum_pending(self):
        doc = Document(
            title="Rapor",
            original_filename="rapor.pdf",
            file_path="/uploads/rapor.pdf",
        )
        assert doc.status == DocumentStatus.PENDING

    def test_varsayilan_rol_report(self):
        """Rol verilmezse dokuman rapor sayilir."""
        doc = Document(title="Rapor")
        assert doc.role == DocumentRole.REPORT
        assert doc.is_standard is False

    def test_file_size_kb_hesaplanir(self):
        doc = Document(title="Rapor", file_size_bytes=2048)
        assert doc.file_size_kb == 2.0

    def test_standart_rolu_taninir(self):
        doc = Document(
            title="Environmental Engineering Considerations",
            role=DocumentRole.STANDARD,
            standard_code="MIL-STD-810H",
        )
        assert doc.is_standard is True

    def test_is_searchable_sadece_completed(self):
        """Indeksleme bitmeden arama yapilamaz."""
        doc = Document(title="Rapor")
        assert doc.is_searchable is False

        doc.status = DocumentStatus.PROCESSING
        assert doc.is_searchable is False

        doc.status = DocumentStatus.COMPLETED
        assert doc.is_searchable is True

    def test_display_name_standart_kunyesiyle(self):
        doc = Document(
            title="Environmental Engineering",
            role=DocumentRole.STANDARD,
            standard_code="MIL-STD-810H",
            standard_version="Rev H",
        )
        assert doc.display_name == "MIL-STD-810H --- Environmental Engineering (Rev H)"

    def test_display_name_surum_yoksa_kisalir(self):
        doc = Document(
            title="Environmental Engineering",
            role=DocumentRole.STANDARD,
            standard_code="MIL-STD-810H",
        )
        assert doc.display_name == "MIL-STD-810H --- Environmental Engineering"

    def test_display_name_rapor_icin_sade_baslik(self):
        doc = Document(title="Titresim Test Raporu", role=DocumentRole.REPORT)
        assert doc.display_name == "Titresim Test Raporu"

    def test_bos_kunye_alanlari_none_olur(self):
        """Bos string kunye, gosterimde '()' gibi artik birakmasin diye None'a cevrilir."""
        doc = Document(
            title="Rapor",
            role=DocumentRole.STANDARD,
            standard_code="   ",
            standard_version="",
            issuing_body="  US DoD  ",
        )
        assert doc.standard_code is None
        assert doc.standard_version is None
        assert doc.issuing_body == "US DoD"
        # Kod None oldugu icin kunyeli gosterim yerine sade baslik donmeli
        assert doc.display_name == "Rapor"


class TestEtiketler:
    """
    Etiketler rolden bagimsiz serbest siniflandirma. Entity bunlari
    normalize eder: ayirici karakter temizlenir, tekrarlar ayiklanir,
    karsilastirma Turkce i/I farkini gozetir.
    """

    def test_bos_ve_bosluklu_etiketler_atilir(self):
        doc = Document(title="Rapor", tags=["  kaynak  ", "", "   ", None, "2024"])
        assert doc.tags == ["kaynak", "2024"]

    def test_tekrarlar_buyuk_kucuk_harf_farkina_bakilmadan_ayiklanir(self):
        doc = Document(title="Rapor", tags=["Kaynak", "kaynak", "KAYNAK"])
        assert doc.tags == ["Kaynak"]

    def test_turkce_i_harfi_ayni_etiket_sayilir(self):
        doc = Document(title="Rapor", tags=["İmalat", "imalat"])
        assert doc.tags == ["İmalat"]

    def test_ayirici_karakter_etiketten_atilir(self):
        """Virgul saklama bicimindeki ayirici: etiket icinde kalirsa tek etiket ikiye bolunur."""
        doc = Document(title="Rapor", tags=["ISO,9001"])
        assert doc.tags == ["ISO 9001"]

    def test_uzun_etiket_kirpilir(self):
        doc = Document(title="Rapor", tags=["e" * 100])
        assert len(doc.tags[0]) == MAX_TAG_LENGTH

    def test_etiket_sayisi_sinirlanir(self):
        doc = Document(title="Rapor", tags=[f"etiket{i}" for i in range(MAX_TAGS + 10)])
        assert len(doc.tags) == MAX_TAGS

    def test_metin_girdi_virgulden_bolunur(self):
        doc = Document(title="Rapor", tags="kaynak, 2024 ,, kaynak")
        assert doc.tags == ["kaynak", "2024"]

    def test_etiket_yoksa_bos_liste(self):
        assert Document(title="Rapor").tags == []

    def test_has_tag_buyuk_kucuk_harf_duyarsiz(self):
        doc = Document(title="Rapor", tags=["Kaynak Yontemi"])
        assert doc.has_tag("kaynak yontemi")
        assert doc.has_tag("  KAYNAK YONTEMI  ")
        assert not doc.has_tag("kaynak")

class TestDosyaTuru:
    """MediaType: dosya turu tespiti ve birim adlandirma."""

    @pytest.mark.parametrize("ad,beklenen", [
        ("rapor.pdf", MediaType.PDF),
        ("talimat.docx", MediaType.DOCX),
        ("olcum.json", MediaType.JSON),
        ("foto.jpg", MediaType.IMAGE),
        ("foto.JPEG", MediaType.IMAGE),
        ("kayit.mp4", MediaType.VIDEO),
        ("kayit.MOV", MediaType.VIDEO),
    ])
    def test_uzantidan_tur(self, ad, beklenen):
        assert MediaType.from_filename(ad) is beklenen

    def test_bilinmeyen_uzanti_pdf_sayilir(self):
        """Tur alani eklenmeden onceki kayitlarin hepsi PDF'ti."""
        assert MediaType.from_filename("eski_dosya") is MediaType.PDF
        assert MediaType.from_filename("") is MediaType.PDF

    @pytest.mark.parametrize("tur,numara,beklenen", [
        (MediaType.PDF, 4, "Sayfa 4"),
        (MediaType.DOCX, 2, "Blok 2"),
        (MediaType.JSON, 7, "Kayit 7"),
        (MediaType.IMAGE, 1, "Gorsel"),
    ])
    def test_birim_etiketi(self, tur, numara, beklenen):
        assert tur.locator_label(numara) == beklenen

    @pytest.mark.parametrize("saniye,beklenen", [
        (0, "00:00"), (45, "00:45"), (135, "02:15"), (3600, "60:00"),
    ])
    def test_videoda_numara_saniyedir(self, saniye, beklenen):
        """Videoda birim numarasi saniye tutar; arayuz o ana atlayabilsin diye."""
        assert MediaType.VIDEO.locator_label(saniye) == beklenen

    def test_belge_varsayilan_turu_pdf(self):
        assert Document(title="a").media_type is MediaType.PDF
