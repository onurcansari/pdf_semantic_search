"""
DocumentRepository testleri.

Standartlar ve raporlar ayni tabloda, role kolonuyla ayrilir; bu testler
ozellikle rol filtresini, kunye alanlarinin ve etiketlerin gidis-donusunu
ve eski veritabanlarina kolonlarin eklenmesini dogruluyor. Gecici SQLite kullanilir,
proje veritabanina dokunulmaz.
"""
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from src.domain.entities.document import Document, DocumentRole, DocumentStatus
from src.infrastructure.database.connection import Base, create_tables
from src.infrastructure.models.orm_models import DocumentModel  # noqa: F401 (tablo kaydi)
from src.infrastructure.repositories.document_repository import DocumentRepository


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


@pytest.fixture
def repo(db):
    return DocumentRepository(db)


def _standard(code: str = "MIL-STD-810H") -> Document:
    return Document(
        title="Environmental Engineering",
        original_filename=f"{code}.pdf",
        file_path=f"/uploads/{code}.pdf",
        role=DocumentRole.STANDARD,
        standard_code=code,
        standard_version="Rev H",
        issuing_body="US DoD",
    )


def _report(title: str = "Titresim Test Raporu") -> Document:
    return Document(
        title=title,
        original_filename="rapor.pdf",
        file_path="/uploads/rapor.pdf",
        role=DocumentRole.REPORT,
    )


class TestDocumentRepository:

    def test_kaydedilen_dokuman_id_alir(self, repo):
        saved = repo.save(_report())
        assert saved.id is not None

    def test_rol_ve_kunye_gidis_donusu_korunur(self, repo):
        saved = repo.save(_standard())
        fetched = repo.get_by_id(saved.id)

        assert fetched.role == DocumentRole.STANDARD
        assert fetched.standard_code == "MIL-STD-810H"
        assert fetched.standard_version == "Rev H"
        assert fetched.issuing_body == "US DoD"

    def test_rapor_kunye_alanlari_none_kalir(self, repo):
        saved = repo.save(_report())
        fetched = repo.get_by_id(saved.id)

        assert fetched.role == DocumentRole.REPORT
        assert fetched.standard_code is None
        assert fetched.issuing_body is None

    def test_rol_filtresi_sadece_o_rolu_dondurur(self, repo):
        repo.save(_standard("MIL-STD-810H"))
        repo.save(_standard("DO-178C"))
        repo.save(_report())

        standards = repo.get_all(role=DocumentRole.STANDARD)
        reports = repo.get_all(role=DocumentRole.REPORT)

        assert len(standards) == 2
        assert len(reports) == 1
        assert all(d.is_standard for d in standards)

    def test_rol_verilmezse_hepsi_doner(self, repo):
        repo.save(_standard())
        repo.save(_report())
        assert len(repo.get_all()) == 2

    def test_update_status_sayilari_da_yazar(self, repo):
        saved = repo.save(_report())
        repo.update_status(
            saved.id,
            DocumentStatus.COMPLETED,
            total_pages=42,
            chunk_count=117,
        )
        fetched = repo.get_by_id(saved.id)

        assert fetched.status == DocumentStatus.COMPLETED
        assert fetched.total_pages == 42
        assert fetched.chunk_count == 117
        assert fetched.is_searchable is True

    def test_olmayan_dokuman_update_status_patlamaz(self, repo):
        repo.update_status(9999, DocumentStatus.COMPLETED)  # sessizce gecmeli

    def test_silinen_dokuman_bulunamaz(self, repo):
        saved = repo.save(_report())
        repo.delete(saved.id)
        assert repo.get_by_id(saved.id) is None

    def test_olmayan_dokuman_getirilince_none(self, repo):
        assert repo.get_by_id(9999) is None


class TestEskiVeritabani:
    """Rol kolonlarindan once olusturulmus pdf_search.db dosyalari acilabilmeli."""

    def test_eksik_kolonlar_eklenir_ve_eski_kayit_rapor_sayilir(self, tmp_path):
        engine = create_engine(f"sqlite:///{tmp_path / 'eski.db'}")
        with engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE documents (id INTEGER PRIMARY KEY, title VARCHAR NOT NULL, "
                "original_filename VARCHAR NOT NULL, file_path VARCHAR NOT NULL, "
                "file_size_bytes INTEGER, total_pages INTEGER, chunk_count INTEGER, "
                "status VARCHAR, created_at DATETIME)"
            ))
            conn.execute(text(
                "INSERT INTO documents (title, original_filename, file_path, file_size_bytes, "
                "total_pages, chunk_count, status) VALUES ('Eski', 'eski.pdf', 'uploads/eski.pdf', 0, 1, 1, 'COMPLETED')"
            ))

        create_tables(bind=engine)
        create_tables(bind=engine)  # ikinci kez calismasi zararsiz olmali

        kolonlar = {c["name"] for c in inspect(engine).get_columns("documents")}
        assert {"role", "standard_code", "standard_version", "issuing_body", "tags"} <= kolonlar

        session = sessionmaker(bind=engine)()
        try:
            repo = DocumentRepository(session)
            eski = repo.get_all()[0]
            assert eski.role == DocumentRole.REPORT
            assert eski.standard_code is None
            # Etiket kolonu once yoktu: eski kayitlar etiketsiz sayilir, hata vermez.
            assert eski.tags == []
            assert [d.id for d in repo.get_all(role=DocumentRole.REPORT)] == [eski.id]
        finally:
            session.close()
        engine.dispose()


class TestEtiketler:
    """
    Etiketler tek kolonda virgulle ayrilmis metin olarak durur; repository
    bunu listeye cevirir ve etiket suzgecini entity uzerinden uygular.
    """

    def test_etiketler_kaydedilir_ve_geri_okunur(self, repo):
        kayit = repo.save(Document(
            title="Rapor", original_filename="r.pdf", file_path="/uploads/r.pdf",
            tags=["kaynak", "2024"],
        ))
        assert kayit.tags == ["kaynak", "2024"]
        assert repo.get_by_id(kayit.id).tags == ["kaynak", "2024"]

    def test_etiketsiz_belge_bos_liste_doner(self, repo):
        kayit = repo.save(_report())
        assert repo.get_by_id(kayit.id).tags == []

    def test_update_tags_eskisinin_yerine_gecer(self, repo):
        kayit = repo.save(Document(
            title="Rapor", original_filename="r.pdf", file_path="/uploads/r.pdf",
            tags=["eski"],
        ))
        guncel = repo.update_tags(kayit.id, ["yeni", "2025"])

        assert guncel.tags == ["yeni", "2025"]
        assert repo.get_by_id(kayit.id).tags == ["yeni", "2025"]

    def test_update_tags_bos_liste_etiketleri_siler(self, repo):
        kayit = repo.save(Document(
            title="Rapor", original_filename="r.pdf", file_path="/uploads/r.pdf",
            tags=["silinecek"],
        ))
        assert repo.update_tags(kayit.id, []).tags == []

    def test_update_tags_normalize_eder(self, repo):
        kayit = repo.save(_report())
        guncel = repo.update_tags(kayit.id, ["  Kaynak  ", "kaynak", ""])
        assert guncel.tags == ["Kaynak"]

    def test_update_tags_olmayan_belge_none_doner(self, repo):
        assert repo.update_tags(999, ["x"]) is None

    def test_etiket_suzgeci_tam_eslesme_arar(self, repo):
        """LIKE ile suzmek "kaynak" ararken "kaynak-yontemi"ni de yakalardi."""
        a = repo.save(Document(title="A", original_filename="a.pdf", file_path="/a.pdf",
                               tags=["kaynak"]))
        repo.save(Document(title="B", original_filename="b.pdf", file_path="/b.pdf",
                           tags=["kaynak-yontemi"]))

        assert [d.id for d in repo.get_all(tag="kaynak")] == [a.id]

    def test_etiket_suzgeci_buyuk_kucuk_harf_duyarsiz(self, repo):
        kayit = repo.save(Document(title="A", original_filename="a.pdf", file_path="/a.pdf",
                                   tags=["İmalat"]))
        assert [d.id for d in repo.get_all(tag="IMALAT")] == [kayit.id]

    def test_etiket_ve_rol_suzgeci_birlikte_calisir(self, repo):
        standart = _standard()
        standart.tags = ["2024"]
        standart = repo.save(standart)
        rapor = _report()
        rapor.tags = ["2024"]
        repo.save(rapor)

        bulunan = repo.get_all(role=DocumentRole.STANDARD, tag="2024")
        assert [d.id for d in bulunan] == [standart.id]

    def test_olmayan_etiket_bos_liste_doner(self, repo):
        repo.save(_report())
        assert repo.get_all(tag="yok") == []
