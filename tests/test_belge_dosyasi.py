"""
Yuklenen PDF dosyasinin adlandirilmasi ve silinmesi testleri.
"""
import os

from src.api.routes.documents_router import UPLOAD_DIR, _unique_upload_path
from src.application.services.search_service import SearchService
from src.domain.entities.document import Document


class TestYuklemeAdi:

    def test_ayni_adli_yuklemeler_ayri_dosyaya_gider(self):
        birinci = _unique_upload_path("Vadideki Zambak.pdf")
        ikinci = _unique_upload_path("Vadideki Zambak.pdf")

        assert birinci != ikinci
        assert os.path.dirname(birinci) == UPLOAD_DIR
        assert birinci.endswith("_Vadideki Zambak.pdf")

    def test_klasor_kismi_atilir(self):
        for ad in ("../../gizli.pdf", "..\\..\\gizli.pdf", "C:\\Users\\x\\gizli.pdf"):
            yol = _unique_upload_path(ad)
            assert os.path.dirname(yol) == UPLOAD_DIR
            assert yol.endswith("_gizli.pdf")


class _SahteDepo:
    def __init__(self, belgeler):
        self.belgeler = {b.id: b for b in belgeler}

    def get_by_id(self, belge_id):
        return self.belgeler.get(belge_id)

    def get_all(self):
        return list(self.belgeler.values())

    def delete(self, belge_id):
        self.belgeler.pop(belge_id, None)


class _SahteVektor:
    def __init__(self):
        self.silinen = []

    def delete_by_document(self, belge_id):
        self.silinen.append(belge_id)


def _servis(*belgeler):
    servis = SearchService.__new__(SearchService)
    servis._repo = _SahteDepo(belgeler)
    servis._vector_store = _SahteVektor()
    return servis


def _belge(belge_id, yol):
    return Document(id=belge_id, title="Kitap", original_filename="kitap.pdf", file_path=str(yol))


class TestSilme:

    def test_kayit_parcalar_ve_dosya_silinir(self, tmp_path):
        dosya = tmp_path / "a_kitap.pdf"
        dosya.write_bytes(b"pdf")
        servis = _servis(_belge(1, dosya))

        servis.delete_document(1)

        assert servis._repo.get_by_id(1) is None
        assert servis._vector_store.silinen == [1]
        assert not dosya.exists()

    def test_baska_kayit_ayni_dosyayi_kullaniyorsa_dosya_kalir(self, tmp_path):
        """Eski surumde ayni adli yuklemeler tek dosyayi paylasiyordu."""
        dosya = tmp_path / "kitap.pdf"
        dosya.write_bytes(b"pdf")
        servis = _servis(_belge(1, dosya), _belge(2, dosya))

        servis.delete_document(2)

        assert dosya.exists()
        servis.delete_document(1)
        assert not dosya.exists()

    def test_dosya_zaten_yoksa_kayit_yine_silinir(self, tmp_path):
        servis = _servis(_belge(1, tmp_path / "yok.pdf"))

        servis.delete_document(1)

        assert servis._repo.get_by_id(1) is None
