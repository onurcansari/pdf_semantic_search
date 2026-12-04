"""Document entity testleri (roller: standart + rapor)."""
from src.domain.entities.document import Document, DocumentRole, DocumentStatus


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
