"""
Sohbet asistani testleri.

Gercek Gemini cagrisi yapilmaz; sahte istemci once arac cagrisi, sonra
metin cevabi dondurerek modelin davranisini taklit eder. Testlerin konusu
model degil, **arac dongusu**: araclarin dogru argumanlarla calistirilmasi,
sonuclarin numaralandirilmasi, dongunun sonlanmasi ve hatalarin sohbeti
dusurmemesi.
"""
from types import SimpleNamespace
from typing import List, Optional

import pytest

from src.application.services.chat_service import (
    MAKS_ARAC_TURU,
    MAKS_GECMIS,
    MAKS_SONUC,
    ChatService,
)
from src.domain.entities.document import Document, DocumentRole, MediaType
from src.rag.gemini_client import GeminiClient
from src.rag.vector_store import SearchResult


# ── Sahteler ────────────────────────────────────────────────────────────────

def _sonuc(document_id=1, page=3, text="Kabul esigi 4.5 g RMS.", chunk="c1") -> SearchResult:
    return SearchResult(
        chunk_id=chunk,
        text=text,
        document_id=document_id,
        page_number=page,
        chunk_index=0,
        similarity_score=0.8,
        best_sentence=text,
        role=DocumentRole.REPORT.value,
    )


def _belge(doc_id=1, baslik="Titresim Raporu", tur=MediaType.PDF, etiketler=None) -> Document:
    return Document(
        id=doc_id,
        title=baslik,
        original_filename="a.pdf",
        file_path="/x/a.pdf",
        role=DocumentRole.REPORT,
        media_type=tur,
        tags=etiketler or [],
    )


class SahteArama:
    """SearchService'in sohbetin kullandigi kadarini taklit eder."""

    def __init__(self, sonuclar=None, belgeler=None):
        self.sonuclar = sonuclar if sonuclar is not None else [_sonuc()]
        self.belgeler = belgeler if belgeler is not None else [_belge()]
        self.cagrilar: List[dict] = []

    def search_filtered(self, query, role=None, tag=None, media_type=None, top_k=8):
        self.cagrilar.append(
            {"ad": "search_filtered", "query": query, "role": role,
             "tag": tag, "media_type": media_type, "top_k": top_k}
        )
        return self.sonuclar

    def search(self, document_id, query, top_k=8):
        self.cagrilar.append(
            {"ad": "search", "document_id": document_id, "query": query, "top_k": top_k}
        )
        return self.sonuclar

    def list_documents(self, role=None, tag=None):
        self.cagrilar.append({"ad": "list_documents", "role": role, "tag": tag})
        return self.belgeler

    def get_document(self, document_id):
        return next((b for b in self.belgeler if b.id == document_id), None)


def _arac_cevabi(ad: str, args: dict):
    """Modelin arac cagirdigi bir cevabi taklit eder."""
    parca = SimpleNamespace(function_call=SimpleNamespace(name=ad, args=args), text=None)
    return SimpleNamespace(
        candidates=[SimpleNamespace(content=SimpleNamespace(parts=[parca], role="model"))],
        text=None,
    )


def _metin_cevabi(metin: str):
    parca = SimpleNamespace(function_call=None, text=metin)
    return SimpleNamespace(
        candidates=[SimpleNamespace(content=SimpleNamespace(parts=[parca], role="model"))],
        text=metin,
    )


def _sahte_gemini(cevaplar: list, kayit: Optional[list] = None) -> GeminiClient:
    """Verilen cevaplari sirayla dondurur."""
    kalan = list(cevaplar)

    class Modeller:
        def generate_content(self, model, contents, config):
            if kayit is not None:
                kayit.append({"contents": contents, "config": config})
            return kalan.pop(0) if kalan else _metin_cevabi("bitti")

    return GeminiClient(client=SimpleNamespace(models=Modeller()))


def _servis(arama=None, cevaplar=None, kayit=None):
    return ChatService(arama or SahteArama(), gemini=_sahte_gemini(cevaplar or [], kayit))


# ── Testler ─────────────────────────────────────────────────────────────────

class TestTemel:
    def test_arac_gerekmeyen_soru_dogrudan_cevaplanir(self):
        servis = _servis(cevaplar=[_metin_cevabi("Merhaba, nasil yardimci olabilirim?")])
        sonuc = servis.chat([{"role": "user", "content": "merhaba"}])
        assert "Merhaba" in sonuc.reply
        assert sonuc.sources == []

    def test_bos_mesaj_hata_verir(self):
        with pytest.raises(ValueError):
            _servis().chat([{"role": "user", "content": "   "}])

    def test_cevap_bossa_aciklayici_metin_doner(self):
        """Bos balon gostermek yerine kullaniciya ne yapacagini soyle."""
        sonuc = _servis(cevaplar=[_metin_cevabi("")]).chat(
            [{"role": "user", "content": "soru"}]
        )
        assert sonuc.reply.strip()


class TestAracDongusu:
    def test_model_arama_yapip_sonra_cevaplar(self):
        arama = SahteArama()
        servis = _servis(
            arama,
            [_arac_cevabi("belge_ara", {"sorgu": "titresim esigi"}),
             _metin_cevabi("Esik 4.5 g RMS [1].")],
        )
        sonuc = servis.chat([{"role": "user", "content": "titresim esigi nedir?"}])
        assert "4.5" in sonuc.reply
        assert arama.cagrilar[0]["query"] == "titresim esigi"

    def test_sonuclar_numaralandirilir(self):
        """Modelin gordugu [1], [2] ile arayuzun gosterdigi sira ayni olmali."""
        arama = SahteArama(sonuclar=[_sonuc(chunk="a"), _sonuc(chunk="b")])
        servis = _servis(
            arama,
            [_arac_cevabi("belge_ara", {"sorgu": "x"}), _metin_cevabi("cevap [1] ve [2]")],
        )
        sonuc = servis.chat([{"role": "user", "content": "soru"}])
        assert [s.chunk_id for s in sonuc.sources] == ["a", "b"]

    def test_iki_arama_numaralari_birikir(self):
        """Ikinci aramanin ilk sonucu [1] degil, bir onceki listenin devami olmali."""
        arama = SahteArama(sonuclar=[_sonuc(chunk="a")])
        servis = _servis(
            arama,
            [_arac_cevabi("belge_ara", {"sorgu": "x"}),
             _arac_cevabi("belge_ara", {"sorgu": "y"}),
             _metin_cevabi("cevap [2]")],
        )
        sonuc = servis.chat([{"role": "user", "content": "soru"}])
        assert len(sonuc.sources) == 2

    def test_arac_cagrilari_kaydedilir(self):
        arama = SahteArama()
        servis = _servis(
            arama,
            [_arac_cevabi("belge_ara", {"sorgu": "x", "rol": "STANDARD"}), _metin_cevabi("ok")],
        )
        sonuc = servis.chat([{"role": "user", "content": "soru"}])
        assert sonuc.tool_calls == [{"name": "belge_ara", "args": {"sorgu": "x", "rol": "STANDARD"}}]

    def test_sonsuz_arama_dongusu_kesilir(self):
        """Model arama yapmayi birakmazsa istek hic bitmezdi."""
        arama = SahteArama()
        cevaplar = [_arac_cevabi("belge_ara", {"sorgu": f"deneme {i}"}) for i in range(20)]
        servis = _servis(arama, cevaplar)
        sonuc = servis.chat([{"role": "user", "content": "soru"}])
        aramalar = [c for c in arama.cagrilar if c["ad"] == "search_filtered"]
        assert len(aramalar) <= MAKS_ARAC_TURU
        assert sonuc.reply


class TestArgumanlar:
    def test_rol_ve_etiket_aktarilir(self):
        arama = SahteArama()
        servis = _servis(
            arama,
            [_arac_cevabi("belge_ara", {"sorgu": "x", "rol": "STANDARD", "etiket": "2026"}),
             _metin_cevabi("ok")],
        )
        servis.chat([{"role": "user", "content": "soru"}])
        cagri = arama.cagrilar[0]
        assert cagri["role"] is DocumentRole.STANDARD
        assert cagri["tag"] == "2026"

    def test_dosya_turu_aktarilir(self):
        arama = SahteArama()
        servis = _servis(
            arama,
            [_arac_cevabi("belge_ara", {"sorgu": "x", "dosya_turu": "VIDEO"}), _metin_cevabi("ok")],
        )
        servis.chat([{"role": "user", "content": "soru"}])
        assert arama.cagrilar[0]["media_type"] is MediaType.VIDEO

    def test_gecersiz_rol_yoksayilir(self):
        """Model uydurma bir deger verirse arama patlamamali, daralma olmamali."""
        arama = SahteArama()
        servis = _servis(
            arama,
            [_arac_cevabi("belge_ara", {"sorgu": "x", "rol": "SAHTE"}), _metin_cevabi("ok")],
        )
        servis.chat([{"role": "user", "content": "soru"}])
        assert arama.cagrilar[0]["role"] is None

    def test_adet_sinirlanir(self):
        arama = SahteArama()
        servis = _servis(
            arama, [_arac_cevabi("belge_ara", {"sorgu": "x", "adet": 500}), _metin_cevabi("ok")]
        )
        servis.chat([{"role": "user", "content": "soru"}])
        assert arama.cagrilar[0]["top_k"] == MAKS_SONUC

    def test_belge_icinde_arama(self):
        arama = SahteArama()
        servis = _servis(
            arama,
            [_arac_cevabi("belge_icinde_ara", {"belge_id": 7, "sorgu": "catlak"}),
             _metin_cevabi("ok")],
        )
        servis.chat([{"role": "user", "content": "soru"}])
        assert arama.cagrilar[0] == {"ad": "search", "document_id": 7, "query": "catlak", "top_k": MAKS_SONUC}

    def test_belgeleri_listeleme(self):
        arama = SahteArama(belgeler=[_belge(1, "Rapor A"), _belge(2, "Rapor B")])
        servis = _servis(
            arama, [_arac_cevabi("belgeleri_listele", {}), _metin_cevabi("iki belge var")]
        )
        sonuc = servis.chat([{"role": "user", "content": "neler var?"}])
        assert sonuc.reply
        assert arama.cagrilar[0]["ad"] == "list_documents"


class TestDayaniklilik:
    def test_arac_hatasi_sohbeti_dusurmez(self):
        """Hata modele geri verilmeli ki baska bir argumanla tekrar denesin."""
        class Patlayan(SahteArama):
            def search_filtered(self, **kw):
                raise ValueError("gecersiz sorgu")

        servis = _servis(
            Patlayan(),
            [_arac_cevabi("belge_ara", {"sorgu": ""}), _metin_cevabi("Aramada sorun oldu.")],
        )
        sonuc = servis.chat([{"role": "user", "content": "soru"}])
        assert sonuc.reply == "Aramada sorun oldu."

    def test_bilinmeyen_arac_cokmez(self):
        """Model olmayan bir arac uydurursa istek dusmemeli."""
        servis = _servis(
            SahteArama(), [_arac_cevabi("silip_at", {}), _metin_cevabi("Bunu yapamam.")]
        )
        sonuc = servis.chat([{"role": "user", "content": "sil"}])
        assert sonuc.reply == "Bunu yapamam."

    def test_sonuc_bulunamazsa_modele_soylenir(self):
        arama = SahteArama(sonuclar=[])
        servis = _servis(
            arama, [_arac_cevabi("belge_ara", {"sorgu": "yok"}), _metin_cevabi("Bulamadim.")]
        )
        assert servis.chat([{"role": "user", "content": "soru"}]).reply == "Bulamadim."


class TestGecmis:
    def test_assistant_rolu_modele_cevrilir(self):
        """Gemini 'assistant' demez, 'model' der."""
        kayit = []
        servis = _servis(cevaplar=[_metin_cevabi("ok")], kayit=kayit)
        servis.chat([
            {"role": "user", "content": "ilk"},
            {"role": "assistant", "content": "cevap"},
            {"role": "user", "content": "ikinci"},
        ])
        roller = [c.role for c in kayit[0]["contents"]]
        assert roller == ["user", "model", "user"]

    def test_uzun_gecmis_kirpilir(self):
        kayit = []
        servis = _servis(cevaplar=[_metin_cevabi("ok")], kayit=kayit)
        servis.chat([{"role": "user", "content": f"m{i}"} for i in range(MAKS_GECMIS + 10)])
        assert len(kayit[0]["contents"]) == MAKS_GECMIS

    def test_bos_mesajlar_atlanir(self):
        kayit = []
        servis = _servis(cevaplar=[_metin_cevabi("ok")], kayit=kayit)
        servis.chat([
            {"role": "user", "content": "   "},
            {"role": "user", "content": "gercek soru"},
        ])
        assert len(kayit[0]["contents"]) == 1
