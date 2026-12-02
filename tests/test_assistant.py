"""
Yapay zeka asistani testleri.
Gercek model cagrilmaz, sahte bir istemci kullanilir. Testler para harcamaz.
"""
from types import SimpleNamespace

import pymupdf
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import assistant_router
from src.application.services.assistant_service import (
    DEFAULT_SELECTION_QUESTION,
    MAX_PAGE_CHARS,
    AssistantError,
    AssistantService,
    build_prompt,
    is_enabled,
    read_page_text,
)


class _SahteModeller:
    """hata tek bir istisna (her modelde) ya da {model: istisna} sozlugu olabilir."""

    def __init__(self, cevap="Yazar burada çocukluğunu anlatıyor.", hata=None):
        self.cevap = cevap
        self.hata = hata
        self.istekler = []

    def generate_content(self, model, contents, config):
        self.istekler.append(SimpleNamespace(model=model, contents=contents, config=config))
        hata = self.hata.get(model) if isinstance(self.hata, dict) else self.hata
        if hata:
            raise hata
        return SimpleNamespace(text=self.cevap)


def _hata(kod):
    hata = RuntimeError("servis hatasi")
    hata.code = kod
    return hata


def _istemci(**kw):
    return SimpleNamespace(models=_SahteModeller(**kw))


@pytest.fixture
def pdf(tmp_path):
    yol = tmp_path / "kitap.pdf"
    belge = pymupdf.open()
    belge.new_page().insert_text((72, 72), "Birinci sayfa: kontes bahcede yuruyordu.")
    belge.new_page().insert_text((72, 72), "Ikinci sayfa: kont ciftcilerle konustu.")
    belge.save(str(yol))
    return str(yol)


class TestSayfaMetni:

    def test_istenen_sayfa_okunur(self, pdf):
        assert "kont ciftcilerle" in read_page_text(pdf, 2)
        assert "kontes" not in read_page_text(pdf, 2)

    def test_olmayan_sayfa_hata_verir(self, pdf):
        with pytest.raises(AssistantError):
            read_page_text(pdf, 3)


class TestIstem:

    def test_secim_ve_soru_istemde_yer_alir(self):
        istem = build_prompt("Kitap", 4, "sayfa metni", "Bu ne demek?", "seçilen cümle")

        assert "Sayfa: 4" in istem
        assert "<sayfa_metni>\nsayfa metni\n</sayfa_metni>" in istem
        assert "<secilen_kisim>\nseçilen cümle\n</secilen_kisim>" in istem
        assert istem.endswith("Soru: Bu ne demek?")

    def test_secim_yoksa_secim_bolumu_olmaz(self):
        assert "<secilen_kisim>" not in build_prompt("Kitap", 1, "metin", "Soru?", "")

    def test_uzun_sayfa_kirpilir(self):
        istem = build_prompt("Kitap", 1, "a" * (MAX_PAGE_CHARS + 500), "Soru?", "")
        assert "a" * MAX_PAGE_CHARS in istem
        assert "a" * (MAX_PAGE_CHARS + 1) not in istem


class TestSoru:

    def test_cevap_dondurulur_ve_sayfa_metni_gonderilir(self, pdf):
        istemci = _istemci()
        servis = AssistantService(client=istemci, model="test-model")

        cevap = servis.ask("Kitap", pdf, 2, "Kont kiminle konuştu?")

        assert cevap == "Yazar burada çocukluğunu anlatıyor."
        istek = istemci.models.istekler[0]
        assert istek.model == "test-model"
        assert "kont ciftcilerle konustu" in istek.contents
        assert "Kont kiminle konuştu?" in istek.contents
        assert "okuma yardımcısısın" in istek.config.system_instruction

    def test_sadece_secimle_varsayilan_soru_sorulur(self, pdf):
        istemci = _istemci()

        AssistantService(client=istemci).ask("Kitap", pdf, 1, "", selection="kontes bahçede")

        assert istemci.models.istekler[0].contents.endswith(f"Soru: {DEFAULT_SELECTION_QUESTION}")

    def test_soru_ve_secim_bossa_model_cagrilmaz(self, pdf):
        istemci = _istemci()

        with pytest.raises(AssistantError):
            AssistantService(client=istemci).ask("Kitap", pdf, 1, "  ", selection="")
        assert istemci.models.istekler == []

    def test_bos_cevap_hata_olur(self, pdf):
        with pytest.raises(AssistantError):
            AssistantService(client=_istemci(cevap=None)).ask("Kitap", pdf, 1, "Soru?")

    @pytest.mark.parametrize("kod, beklenen", [
        (429, "sınırı doldu"),
        (403, "API anahtarını"),
        (503, "yanıt vermiyor"),
        (None, "İnternet"),
    ])
    def test_servis_hatasi_anlasilir_mesaja_cevrilir(self, pdf, kod, beklenen):
        with pytest.raises(AssistantError, match=beklenen):
            AssistantService(client=_istemci(hata=_hata(kod))).ask("Kitap", pdf, 1, "Soru?")

    @pytest.mark.parametrize("kod", [503, 429, None])
    def test_ana_model_yogunsa_yedek_model_cevaplar(self, pdf, kod):
        istemci = _istemci(hata={"ana": _hata(kod)})
        servis = AssistantService(client=istemci, model="ana", fallback_model="yedek")

        assert servis.ask("Kitap", pdf, 1, "Soru?") == "Yazar burada çocukluğunu anlatıyor."
        assert [i.model for i in istemci.models.istekler] == ["ana", "yedek"]

    def test_anahtar_hatasinda_yedek_model_denenmez(self, pdf):
        istemci = _istemci(hata={"ana": _hata(403)})
        servis = AssistantService(client=istemci, model="ana", fallback_model="yedek")

        with pytest.raises(AssistantError, match="API anahtarını"):
            servis.ask("Kitap", pdf, 1, "Soru?")
        assert [i.model for i in istemci.models.istekler] == ["ana"]

    def test_zaman_asimi_anlasilir_mesaja_cevrilir(self, pdf):
        class ReadTimeout(Exception):
            pass

        with pytest.raises(AssistantError, match="zamanında"):
            AssistantService(client=_istemci(hata=ReadTimeout())).ask("Kitap", pdf, 1, "Soru?")


class TestAyar:

    def test_anahtar_yoksa_kapali(self, monkeypatch):
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
        assert not is_enabled()

    def test_anahtar_varsa_acik(self, monkeypatch):
        monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
        monkeypatch.setenv("GEMINI_API_KEY", "test")
        assert is_enabled()


class _SahteAramaServisi:
    def __init__(self, belge):
        self.belge = belge

    def get_document(self, belge_id):
        return self.belge if self.belge and self.belge.id == belge_id else None


@pytest.fixture
def api(pdf, monkeypatch):
    belge = SimpleNamespace(id=1, title="Kitap", file_path=pdf)
    monkeypatch.setattr(assistant_router, "SearchService", lambda db: _SahteAramaServisi(belge))
    app = FastAPI()
    app.include_router(assistant_router.router)
    istemci = _istemci()
    app.dependency_overrides[assistant_router.get_db] = lambda: None
    app.dependency_overrides[assistant_router.get_assistant] = lambda: AssistantService(client=istemci)
    return TestClient(app)


class TestApi:

    def test_durum_anahtara_gore_doner(self, api, monkeypatch):
        monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        assert api.get("/api/assistant/status").json() == {"enabled": False}
        monkeypatch.setenv("GEMINI_API_KEY", "test")
        assert api.get("/api/assistant/status").json() == {"enabled": True}

    def test_anahtar_yoksa_soru_reddedilir(self, api, monkeypatch):
        monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        cevap = api.post("/api/assistant/ask", json={"document_id": 1, "page": 1, "question": "Soru?"})
        assert cevap.status_code == 503

    def test_soru_cevaplanir(self, api, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test")
        cevap = api.post("/api/assistant/ask", json={"document_id": 1, "page": 2, "question": "Soru?"})
        assert cevap.status_code == 200
        assert cevap.json() == {"answer": "Yazar burada çocukluğunu anlatıyor."}

    def test_olmayan_belge_404(self, api, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test")
        cevap = api.post("/api/assistant/ask", json={"document_id": 9, "page": 1, "question": "Soru?"})
        assert cevap.status_code == 404

    def test_olmayan_sayfa_400(self, api, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test")
        cevap = api.post("/api/assistant/ask", json={"document_id": 1, "page": 5, "question": "Soru?"})
        assert cevap.status_code == 400
        assert cevap.json()["detail"] == "Sayfa bulunamadı."
