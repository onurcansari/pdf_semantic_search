"""
VectorStore filtre mantigi testleri.

Buradaki testler embedding modelini yuklemez: _build_where bir staticmethod,
yani VectorStore ornegi kurmadan cagrilabiliyor. Modeli yuklemek ~420MB ve
saniyeler sururdu, oysa test edilen sey saf sozdizimi mantigi.
"""
from src.domain.entities.document import DocumentRole
from src.rag.vector_store import VectorStore


class TestBuildWhere:

    def test_filtre_yoksa_none(self):
        """Hicbir kisit verilmezse tum ambarda arama yapilir."""
        assert VectorStore._build_where(None, None) is None

    def test_sadece_dokuman_duz_sozluk(self):
        """Tek kosul $and ile sarilmamali."""
        where = VectorStore._build_where(7, None)
        assert where == {"document_id": 7}

    def test_sadece_rol_duz_sozluk(self):
        where = VectorStore._build_where(None, DocumentRole.STANDARD)
        assert where == {"role": "STANDARD"}

    def test_iki_kosul_and_ile_sarilir(self):
        """
        Chroma iki anahtari duz sozlukte kabul etmez; $and zorunlu.
        Bu yuzden kosul sayisina gore bicim degisiyor.
        """
        where = VectorStore._build_where(3, DocumentRole.REPORT)
        assert where == {"$and": [{"document_id": 3}, {"role": "REPORT"}]}

    def test_document_id_sifir_filtre_sayilir(self):
        """
        0 gecerli bir id degil ama falsy; `if document_id:` yazilmis olsa
        sessizce filtresiz aramaya duserdi. `is not None` kontrolu bunu onler.
        """
        where = VectorStore._build_where(0, None)
        assert where == {"document_id": 0}
