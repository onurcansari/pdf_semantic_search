"""
Cevap modu testleri.

Gercek model cagrilmaz: sahte bir Gemini istemcisi ve sahte bir arama servisi
kullanilir, testler para harcamaz ve agdan bagimsizdir.

Burada dogrulanan davranislar:
  - Pasajlar numaralandirilip modele veriliyor ([1], [2] bu numaralar).
  - Pasaj yoksa model hic cagrilmiyor (dayanak olmadan uydurma riski).
  - Kapsam dogru servise gidiyor (tek belge / tek rol / tum belgeler).
  - Kaynaklar cevaptaki numara sirasiyla, belge adlariyla donuyor.
"""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import assistant_router
from src.application.services.answer_service import (
    MAX_PASSAGE_COUNT,
    AnswerService,
)
from src.application.services.assistant_service import (
    MAX_PASSAGE_CHARS,
    AssistantError,
    AssistantService,
    Passage,
    build_answer_prompt,
)
from src.domain.entities.document import DocumentRole
from src.rag.vector_store import SearchResult


# ── Sahteler ─────────────────────────────────────────────────────────────

class _SahteModeller:
    def __init__(self, cevap="Bakim 500 saatte bir yapilir [1]."):
        self.cevap = cevap
        self.istekler = []

    def generate_content(self, model, contents, config):
        self.istekler.append(SimpleNamespace(model=model, contents=contents, config=config))
        return SimpleNamespace(text=self.cevap)


def _asistan(cevap="Bakim 500 saatte bir yapilir [1]."):
    modeller = _SahteModeller(cevap)
    return AssistantService(client=SimpleNamespace(models=modeller)), modeller


def _sonuc(chunk_id="c1", document_id=1, page=3, text="Motor 500 saatte bir bakim gorur.",
           role=DocumentRole.REPORT.value, cumle="Motor 500 saatte bir bakim gorur."):
    return SearchResult(
        chunk_id=chunk_id,
        text=text,
        document_id=document_id,
        page_number=page,
        chunk_index=0,
        similarity_score=0.81,
        best_sentence=cumle,
        role=role,
    )


class _SahteAramaServisi:
    """SearchService'in AnswerService'in kullandigi uc metodunu taklit eder."""

    def __init__(self, sonuclar=(), belgeler=None):
        self.sonuclar = list(sonuclar)
        self.belgeler = belgeler or {1: SimpleNamespace(display_name="Titresim Raporu")}
        self.cagrilar = []

    def search(self, document_id, query, top_k=8):
        self.cagrilar.append(("search", document_id, query, top_k))
        return self.sonuclar

    def search_corpus(self, query, role=None, top_k=8):
        self.cagrilar.append(("search_corpus", role, query, top_k))
        return self.sonuclar

    def get_document(self, document_id):
        return self.belgeler.get(document_id)


# ── Istem ────────────────────────────────────────────────────────────────

class TestIstem:

    def test_pasajlar_numaralanir_ve_kunye_yazilir(self):
        istem = build_answer_prompt("Bakim ne zaman?", [
            Passage(number=1, document_title="MIL-STD-810H", page=12, text="ilk pasaj"),
            Passage(number=2, document_title="Rapor", page=4, text="ikinci pasaj"),
        ])

        assert istem.startswith("Soru: Bakim ne zaman?")
        assert '<pasaj no="1" belge="MIL-STD-810H" sayfa="12">' in istem
        assert '<pasaj no="2" belge="Rapor" sayfa="4">' in istem
        assert "ilk pasaj" in istem and "ikinci pasaj" in istem

    def test_uzun_pasaj_kirpilir(self):
        istem = build_answer_prompt("Soru?", [
            Passage(number=1, document_title="B", page=1, text="x" * (MAX_PASSAGE_CHARS + 500)),
        ])
        assert "x" * MAX_PASSAGE_CHARS in istem
        assert "x" * (MAX_PASSAGE_CHARS + 1) not in istem

    def test_toplam_sinir_asilinca_son_pasajlar_birakilir(self):
        # Her pasaj sinirin ucte biri kadar: ucu sigar, dorduncusu sigmaz.
        parca = "y" * MAX_PASSAGE_CHARS
        pasajlar = [
            Passage(number=i + 1, document_title="B", page=i + 1, text=parca)
            for i in range(12)
        ]
        istem = build_answer_prompt("Soru?", pasajlar)
        assert '<pasaj no="1"' in istem
        assert '<pasaj no="12"' not in istem


# ── AssistantService.answer ──────────────────────────────────────────────

class TestAsistanCevabi:

    def test_pasajlardan_cevap_uretilir(self):
        asistan, modeller = _asistan()
        cevap = asistan.answer("Bakim ne zaman?", [
            Passage(number=1, document_title="Rapor", page=3, text="500 saat"),
        ])

        assert cevap == "Bakim 500 saatte bir yapilir [1]."
        assert len(modeller.istekler) == 1
        # Cevap modu kendi sistem talimatiyla gider, sayfa aciklama talimatiyla degil.
        assert "belge araştırma asistanısın" in modeller.istekler[0].config.system_instruction

    def test_pasaj_yoksa_model_cagrilmaz(self):
        asistan, modeller = _asistan()
        with pytest.raises(AssistantError):
            asistan.answer("Bakim ne zaman?", [])
        assert modeller.istekler == []

    def test_bos_soru_reddedilir(self):
        asistan, modeller = _asistan()
        with pytest.raises(AssistantError):
            asistan.answer("   ", [Passage(number=1, document_title="B", page=1, text="metin")])
        assert modeller.istekler == []


# ── AnswerService ────────────────────────────────────────────────────────

class TestCevapServisi:

    def test_belge_kapsami_tek_belgede_arar(self):
        arama = _SahteAramaServisi([_sonuc()])
        asistan, _ = _asistan()
        sonuc = AnswerService(arama, asistan).answer("Bakim?", document_id=1)

        assert sonuc.found is True
        assert sonuc.answer == "Bakim 500 saatte bir yapilir [1]."
        assert arama.cagrilar[0][0] == "search"
        assert arama.cagrilar[0][1] == 1

    def test_rol_kapsami_korpusta_arar(self):
        arama = _SahteAramaServisi([_sonuc(role=DocumentRole.STANDARD.value)])
        asistan, _ = _asistan()
        AnswerService(arama, asistan).answer("Bakim?", role=DocumentRole.STANDARD)

        assert arama.cagrilar[0][0] == "search_corpus"
        assert arama.cagrilar[0][1] == DocumentRole.STANDARD

    def test_kapsam_verilmezse_tum_belgelerde_arar(self):
        arama = _SahteAramaServisi([_sonuc()])
        asistan, _ = _asistan()
        AnswerService(arama, asistan).answer("Bakim?")

        assert arama.cagrilar[0][0] == "search_corpus"
        assert arama.cagrilar[0][1] is None

    def test_sonuc_yoksa_found_false_ve_model_cagrilmaz(self):
        arama = _SahteAramaServisi([])
        asistan, modeller = _asistan()
        sonuc = AnswerService(arama, asistan).answer("Bakim?")

        assert sonuc.found is False
        assert sonuc.answer == ""
        assert sonuc.sources == []
        assert modeller.istekler == []

    def test_pasajlar_sira_numarasiyla_modele_gider(self):
        arama = _SahteAramaServisi([
            _sonuc(chunk_id="c1", page=3),
            _sonuc(chunk_id="c2", page=7, text="Ikinci parca metni."),
        ])
        asistan, modeller = _asistan()
        AnswerService(arama, asistan).answer("Bakim?")

        istem = modeller.istekler[0].contents
        assert '<pasaj no="1" belge="Titresim Raporu" sayfa="3">' in istem
        assert '<pasaj no="2" belge="Titresim Raporu" sayfa="7">' in istem

    def test_kaynaklar_ve_belge_adlari_donuyor(self):
        arama = _SahteAramaServisi([_sonuc(document_id=1)])
        asistan, _ = _asistan()
        sonuc = AnswerService(arama, asistan).answer("Bakim?")

        assert [s.chunk_id for s in sonuc.sources] == ["c1"]
        assert sonuc.titles == {1: "Titresim Raporu"}

    def test_silinmis_belge_adi_bos_birakilmaz(self):
        arama = _SahteAramaServisi([_sonuc(document_id=99)], belgeler={})
        asistan, _ = _asistan()
        sonuc = AnswerService(arama, asistan).answer("Bakim?")

        assert sonuc.titles[99] == "(silinmis dokuman)"

    @pytest.mark.parametrize("istenen,beklenen", [(0, 1), (-5, 1), (99, MAX_PASSAGE_COUNT)])
    def test_top_k_sinirlanir(self, istenen, beklenen):
        arama = _SahteAramaServisi([_sonuc()])
        asistan, _ = _asistan()
        AnswerService(arama, asistan).answer("Bakim?", top_k=istenen)

        assert arama.cagrilar[0][3] == beklenen


# ── API ──────────────────────────────────────────────────────────────────

@pytest.fixture
def api(monkeypatch):
    arama = _SahteAramaServisi([
        _sonuc(chunk_id="c1", page=3),
        _sonuc(chunk_id="c2", page=7, text="Ikinci parca."),
    ])
    monkeypatch.setattr(assistant_router, "SearchService", lambda db: arama)
    app = FastAPI()
    app.include_router(assistant_router.router)
    asistan, _ = _asistan()
    app.dependency_overrides[assistant_router.get_db] = lambda: None
    app.dependency_overrides[assistant_router.get_assistant] = lambda: asistan
    istemci = TestClient(app)
    istemci.arama = arama
    return istemci


class TestApi:

    def test_anahtar_yoksa_reddedilir(self, api, monkeypatch):
        monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        assert api.post("/api/assistant/answer", json={"query": "Bakim?"}).status_code == 503

    def test_cevap_ve_kaynaklar_doner(self, api, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test")
        cevap = api.post("/api/assistant/answer", json={"query": "Bakim ne zaman?"})

        assert cevap.status_code == 200, cevap.text
        veri = cevap.json()
        assert veri["found"] is True
        assert veri["answer"] == "Bakim 500 saatte bir yapilir [1]."
        # Kaynak numaralari 1'den baslar ve cevaptaki [n] ile ayni sirada.
        assert [k["number"] for k in veri["sources"]] == [1, 2]
        assert [k["page"] for k in veri["sources"]] == [3, 7]
        assert veri["sources"][0]["document_title"] == "Titresim Raporu"
        assert veri["sources"][0]["highlight"] == "Motor 500 saatte bir bakim gorur."

    def test_sonuc_yoksa_found_false_ve_aciklama(self, api, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test")
        api.arama.sonuclar = []
        cevap = api.post("/api/assistant/answer", json={"query": "Olmayan konu"})

        assert cevap.status_code == 200
        veri = cevap.json()
        assert veri["found"] is False
        assert veri["sources"] == []
        assert "pasaj bulunamadı" in veri["message"]

    def test_olmayan_belge_404(self, api, monkeypatch):
        """Belge kapsami istendi ama belge yok: 404, 400 degil."""
        monkeypatch.setenv("GEMINI_API_KEY", "test")
        cevap = api.post("/api/assistant/answer", json={"query": "Bakim?", "document_id": 404})
        assert cevap.status_code == 404
        assert cevap.json()["detail"] == "Dokuman bulunamadi."

    def test_belge_kapsami_mevcut_belgeyle_calisir(self, api, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test")
        cevap = api.post("/api/assistant/answer", json={"query": "Bakim?", "document_id": 1})
        assert cevap.status_code == 200, cevap.text
        assert cevap.json()["found"] is True

    def test_gecersiz_rol_400(self, api, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test")
        cevap = api.post("/api/assistant/answer", json={"query": "Bakim?", "role": "YANLIS"})
        assert cevap.status_code == 400

    def test_top_k_ust_sinirin_ustu_reddedilir(self, api, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test")
        cevap = api.post("/api/assistant/answer", json={"query": "Bakim?", "top_k": 50})
        assert cevap.status_code == 422

    def test_arama_hatasi_400(self, api, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test")

        def patlat(*a, **kw):
            raise ValueError("Arama sorgusu bos olamaz.")

        api.arama.search_corpus = patlat
        cevap = api.post("/api/assistant/answer", json={"query": "  x  "})
        assert cevap.status_code == 400
