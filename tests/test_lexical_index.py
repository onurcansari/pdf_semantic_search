"""
Kelime aramasi (BM25) ve hibrit arama testleri.
Gercek model yerine kelime ortusmesine bakan sahte bir embed kullanilir.
"""
import uuid

import chromadb
import pytest

from src.rag.chunker import TextChunk
from src.rag.lexical_index import BM25Index, reciprocal_rank_fusion, tokenize
from src.rag.vector_store import VectorStore


class TestBM25:

    def test_turkce_ekler_ayni_koke_iner(self):
        assert tokenize("Kontun KAHYALIĞINI yaptım") == ["kontu", "kahya", "yaptı"]
        assert tokenize("kahyası") == ["kahya"]

    def test_tek_harfler_atilir(self):
        assert tokenize("A) süt ve 3 kahve") == ["süt", "ve", "kahve"]

    def test_kelimesi_gecen_parca_ilk_sirada(self):
        dizin = BM25Index([
            "Kontes bahçede yürüyordu.",
            "Kontun kahyalığını yaptım, paraları tahsil ettim.",
            "Kont çiftçilerle konuşmaya gitti.",
        ])
        assert dizin.rank("kontun kahyalığını yaptım")[0] == 1

    def test_hic_gecmeyen_parca_siralanmaz(self):
        dizin = BM25Index(["süt eklenir", "kahve demlenir"])
        assert dizin.rank("süt") == [0]
        assert dizin.rank("çay") == []

    def test_nadir_kelime_sik_kelimeden_agir_basar(self):
        dizin = BM25Index(["kontes geldi", "kontes gitti", "kontes ve Arabelle"])
        assert dizin.rank("kontes Arabelle")[0] == 2

    def test_bos_dizin(self):
        assert BM25Index([]).rank("süt") == []


class TestRRF:

    def test_iki_listede_de_gecen_one_cikar(self):
        assert reciprocal_rank_fusion([["a", "b", "c"], ["c", "d"]])[0] == "c"

    def test_esit_puanda_ilk_liste_once(self):
        assert reciprocal_rank_fusion([["a"], ["b"]]) == ["a", "b"]

    def test_tek_listede_gecen_de_kalir(self):
        assert set(reciprocal_rank_fusion([["a", "b"], ["c"]])) == {"a", "b", "c"}


class _SahteEmbed:
    """Her metni sozluk kelimelerinin var/yok vektorune cevirir. Modelden gecen metinleri sayar."""

    SOZLUK = ["süt", "kahve", "uml", "java"]

    def __init__(self):
        self.gecen_metin = 0
        self.gecenler = []

    def __call__(self, input):
        self.gecen_metin += len(input)
        self.gecenler.extend(input)
        return [[1.0 if k in m.lower() else 0.0 for k in self.SOZLUK] + [0.01] for m in input]

    def embed_query(self, input):
        return self(input)

    def name(self):
        return "sahte"

    def is_legacy(self):
        return False


@pytest.fixture
def depo():
    store = VectorStore.__new__(VectorStore)
    store._client = chromadb.EphemeralClient()
    store._embedding_fn = _SahteEmbed()
    store._collection = store._client.create_collection(
        name=f"test_{uuid.uuid4().hex}", embedding_function=store._embedding_fn,
        metadata={"hnsw:space": "cosine"},
    )
    store._sentences = store._client.create_collection(
        name=f"cumle_{uuid.uuid4().hex}", embedding_function=store._embedding_fn,
        metadata={"hnsw:space": "cosine"},
    )
    store._lexical = {}
    return store


def _parcalar(*metinler):
    return [
        TextChunk(chunk_id=f"doc_1_chunk_{i}", text=m, page_number=i + 1, chunk_index=i, word_count=len(m.split()))
        for i, m in enumerate(metinler)
    ]


class TestHibritArama:

    def test_modelin_kacirdigi_parca_kelime_aramasiyla_aday_olur(self, depo, monkeypatch):
        """
        Sahte model sorguyu 'java' parcalarina yakin bulur, aranan parcayi en sona koyar.
        Kelime aramasi o parcayi yine de one almali. Cumle siralamasi ayri test edildigi
        icin burada devre disi.
        """
        monkeypatch.setattr("src.rag.vector_store.rerank_by_sentence", lambda r, q, e: r)
        depo.add_chunks(_parcalar(
            *[f"Javascript dersi {i}." for i in range(30)],
            "Kontun kahyalığını yaptım.",
        ), document_id=1)

        sonuc = depo.search("javayı kahyalığını yaptım", document_id=1, top_k=3)

        assert sonuc[0].page_number == 31

    def test_baska_belgenin_parcalari_karismaz(self, depo):
        depo.add_chunks(_parcalar("Süt eklenebilir."), document_id=1)
        depo.add_chunks([TextChunk("doc_2_chunk_0", "Süt eklenebilir.", 1, 0, 2)], document_id=2)

        sonuc = depo.search("süt", document_id=1, top_k=5)

        assert [r.document_id for r in sonuc] == [1]

    def test_yeni_parca_eklenince_dizin_yenilenir(self, depo):
        depo.add_chunks(_parcalar("Kahve demlenir."), document_id=1)
        assert depo.search("java", document_id=1, top_k=1)[0].page_number == 1

        depo.add_chunks(_parcalar("Kahve demlenir.", "Java ile kodlayın."), document_id=1)

        assert depo.search("java", document_id=1, top_k=1)[0].page_number == 2

    def test_bos_belgede_sonuc_yok(self, depo):
        assert depo.search("süt", document_id=99, top_k=5) == []


class TestCumleVektorleri:
    """Cumle vektorleri indekslerken saklanir, aramada model yalnizca sorgu icin cagrilir."""

    def test_indekslerken_cumleler_saklanir(self, depo):
        depo.add_chunks(_parcalar("Kahve ücreti ödenir. Süt eklenebilir.", "UML çizin."), document_id=1)

        saklanan = depo._sentences.get(include=["documents"])["documents"]

        assert sorted(saklanan) == ["Kahve ücreti ödenir.", "Süt eklenebilir.", "UML çizin."]

    def test_aramada_cumleler_modelden_gecmez(self, depo):
        depo.add_chunks(_parcalar(*[f"Kahve {i} demlenir. Süt eklenebilir." for i in range(10)]), document_id=1)
        depo._embedding_fn.gecenler = []

        sonuc = depo.search("süt", document_id=1, top_k=3)

        assert "Süt eklenebilir." not in depo._embedding_fn.gecenler
        assert sonuc[0].best_sentence == "Süt eklenebilir."

    def test_saklanan_vektorle_ayni_sonuc_cikar(self, depo):
        """Hizlandirma siralamayi ya da secilen cumleyi degistirmemeli."""
        from src.rag.vector_store import rerank_by_sentence
        depo.add_chunks(_parcalar(
            "Kahve ücreti ödenir. Yağsız süt veya soya eklenebilir.",
            "UML diyagramını Java ile kodlayınız.",
            "Süt ve kahve birlikte servis edilir.",
        ), document_id=1)

        hizli = depo.search("süt kahve", document_id=1, top_k=3)
        yavas = rerank_by_sentence(
            [r.__class__(**{**r.__dict__, "best_sentence": "", "sentence_score": 0.0}) for r in hizli],
            "süt kahve", depo._embedding_fn,
        )

        assert [(r.chunk_id, r.best_sentence, r.similarity_score) for r in hizli] ==                [(r.chunk_id, r.best_sentence, r.similarity_score) for r in yavas]

    def test_eski_belgede_cumleler_ilk_aramada_saklanir(self, depo):
        """Bu ozellikten once indekslenmis belgede cumle vektoru yoktur."""
        depo.add_chunks(_parcalar("Kahve ücreti ödenir. Süt eklenebilir."), document_id=1)
        depo._sentences.delete(where={"document_id": 1})

        assert depo.search("süt", document_id=1, top_k=1)[0].best_sentence == "Süt eklenebilir."
        depo._embedding_fn.gecenler = []
        depo.search("süt", document_id=1, top_k=1)

        assert "Süt eklenebilir." not in depo._embedding_fn.gecenler

    def test_eski_surumle_saklanan_cumle_kullanilmaz(self, depo, monkeypatch):
        depo.add_chunks(_parcalar("Kahve ücreti ödenir. Süt eklenebilir."), document_id=1)
        monkeypatch.setattr(VectorStore, "SENTENCE_UNITS_VERSION", 2)
        depo._embedding_fn.gecenler = []

        depo.search("süt", document_id=1, top_k=1)

        assert {"Kahve ücreti ödenir.", "Süt eklenebilir."} <= set(depo._embedding_fn.gecenler)

    def test_belge_silinince_cumleleri_de_silinir(self, depo):
        depo.add_chunks(_parcalar("Süt eklenebilir."), document_id=1)
        depo.add_chunks([TextChunk("doc_2_chunk_0", "Kahve demlenir.", 1, 0, 2)], document_id=2)

        depo.delete_by_document(1)

        assert depo._sentences.get(include=["documents"])["documents"] == ["Kahve demlenir."]


class _OkunamayanVektor:
    """Chroma'nin ara sira verdigi 'Error finding id' hatasini taklit eder."""

    def __init__(self, koleksiyon):
        self._k = koleksiyon

    def get(self, *args, include=None, **kwargs):
        if include and "embeddings" in include:
            raise RuntimeError("Error executing plan: Internal error: Error finding id")
        return self._k.get(*args, include=include, **kwargs)

    def __getattr__(self, ad):
        return getattr(self._k, ad)


class TestChromaHatasi:

    def test_parca_vektorleri_okunamazsa_arama_yine_calisir(self, depo):
        depo.add_chunks(_parcalar("Kahve demlenir.", "UML çizin. Java ile kodlayın."), document_id=1)
        depo._collection = _OkunamayanVektor(depo._collection)

        sonuc = depo.search("java", document_id=1, top_k=1)

        assert sonuc[0].page_number == 2
        assert sonuc[0].best_sentence == "Java ile kodlayın."

    def test_cumle_vektorleri_okunamazsa_cumle_yine_secilir(self, depo):
        depo.add_chunks(_parcalar("Kahve ücreti ödenir. Süt eklenebilir."), document_id=1)
        depo._sentences = _OkunamayanVektor(depo._sentences)

        sonuc = depo.search("süt", document_id=1, top_k=1)

        assert sonuc[0].best_sentence == "Süt eklenebilir."
