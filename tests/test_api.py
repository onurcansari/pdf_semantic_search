"""
Uctan uca API testleri.

Belge rolleri (standart / rapor), uc arama kapsami (tek belge, tek rol, tum
belgeler), etiketler ve yeniden indeksleme HTTP katmanindan ChromaDB'ye kadar
dogru calisiyor mu, bunu dogrular.

Izolasyon: testler kendi gecici SQLite dosyasini, kendi ChromaDB dizinini ve
kendi uploads klasorunu kullanir; proje kokundeki pdf_search.db ve
chroma_db'ye dokunulmaz. Test PDF'leri de burada uretilir, baska bir projeden
dosya beklenmez.

Not: bu dosya embedding modelini bellege yukler (ilk calistirmada saniyeler
surer). Hizli geri bildirim icin yalnizca birim testleri kosturmak isterseniz:
    pytest tests/ --ignore=tests/test_api.py
"""
import io
import os

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

PDF_PAGES = [
    "Section 1: Engine Maintenance Schedule. "
    "The engine must undergo a full inspection every 500 flight hours. "
    "Inspection records shall be retained for the life of the aircraft.",

    "Section 2: Safety Equipment Requirements. "
    "All personnel working near the aircraft must wear protective equipment. "
    "Eye protection is mandatory during fueling operations.",

    "Section 3: Vibration Testing Procedures. "
    "Vibration levels on the turbine assembly must be measured at three axes. "
    "Random vibration shall be applied for sixty minutes per axis.",
]


def _make_pdf(path: str) -> None:
    """Sayfa basina bir bolum iceren kucuk bir PDF uretir."""
    doc = pymupdf.open()
    for text in PDF_PAGES:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(60, 60, 540, 400), text, fontsize=11)
    doc.save(path)
    doc.close()


@pytest.fixture(scope="module")
def pdf_path(tmp_path_factory) -> str:
    path = str(tmp_path_factory.mktemp("pdfs") / "test_standard.pdf")
    _make_pdf(path)
    return path


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("api")

    # ChromaDB: singleton'i startup ondan once kuruyoruz ki uygulama proje
    # kokundeki chroma_db'yi degil gecici dizini kullansin.
    from src.rag import vector_store as vs
    vs._singleton = vs.VectorStore(persist_dir=str(tmp / "chroma"))

    # Yuklenen dosyalar da gecici dizine gitsin.
    from src.api.routes import documents_router as dr
    original_upload_dir = dr.UPLOAD_DIR
    dr.UPLOAD_DIR = str(tmp / "uploads")
    os.makedirs(dr.UPLOAD_DIR, exist_ok=True)

    # Gecici SQLite + get_db override'i.
    from src.infrastructure.database.connection import Base, get_db
    from src.infrastructure.models import orm_models  # noqa: F401 (tablo kaydi)

    engine = create_engine(
        f"sqlite:///{tmp / 'test.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    import main

    # startup'taki create_tables() proje kokunde gercek bir .db dosyasi
    # olusturur; testte buna gerek yok, tablolari yukarida kendimiz kurduk.
    original_create_tables = main.create_tables
    main.create_tables = lambda: None
    main.app.dependency_overrides[get_db] = override_get_db

    with TestClient(main.app) as c:
        yield c

    main.app.dependency_overrides.clear()
    main.create_tables = original_create_tables
    dr.UPLOAD_DIR = original_upload_dir
    vs._singleton = None


def _upload(client, pdf_path, **data):
    with open(pdf_path, "rb") as f:
        return client.post(
            "/api/documents/upload",
            files={"file": ("test_standard.pdf", f, "application/pdf")},
            data=data,
        )


@pytest.fixture(scope="module")
def standard(client, pdf_path) -> dict:
    r = _upload(
        client,
        pdf_path,
        role="STANDARD",
        title="Environmental Engineering",
        standard_code="MIL-STD-810H",
        standard_version="Rev H",
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture(scope="module")
def report(client, pdf_path) -> dict:
    r = _upload(client, pdf_path, role="REPORT", title="Titresim Test Raporu")
    assert r.status_code == 201, r.text
    return r.json()


# ── Temel ────────────────────────────────────────────────────────────────

class TestBasics:

    def test_health(self, client):
        assert client.get("/health").json() == {"status": "healthy"}

    def test_stats_literal_yol_id_ile_cakismiyor(self, client):
        """
        /stats, /{document_id} kalibindan ONCE tanimli olmali; aksi halde
        FastAPI "stats"i int id sanip 422 dondurur.
        """
        r = client.get("/api/documents/stats")
        assert r.status_code == 200
        assert set(r.json()) == {"standard_count", "report_count", "indexed_chunk_count"}


# ── Yukleme ──────────────────────────────────────────────────────────────

class TestUpload:

    def test_standart_indekslenir(self, standard):
        assert standard["status"] == "COMPLETED"
        assert standard["chunk_count"] > 0
        assert standard["total_pages"] == len(PDF_PAGES)

    def test_standart_display_name_kunyeli(self, standard):
        assert standard["display_name"] == (
            "MIL-STD-810H --- Environmental Engineering (Rev H)"
        )

    def test_rapor_display_name_sade(self, report):
        assert report["display_name"] == "Titresim Test Raporu"
        assert report["standard_code"] is None

    def test_ayni_adli_ikinci_pdf_ilkini_ezmez(self, standard, report):
        """
        Ayni adli ikinci PDF diskte ilkinin uzerine yazmamali; ikisi de kendi
        dosyasini gostermeli.
        """
        assert standard["id"] != report["id"]
        # Gosterilen ad ayni kalir...
        assert standard["original_filename"] == report["original_filename"]
        # ...ama ikisi de kendi dosyasindan servis edilebilir olmali
        # (bkz. TestFileAndDelete.test_her_dokuman_kendi_dosyasini_servis_eder)

    def test_pdf_olmayan_dosya_reddedilir(self, client):
        r = client.post(
            "/api/documents/upload",
            files={"file": ("notlar.txt", b"duz metin", "text/plain")},
        )
        assert r.status_code == 400

    def test_gecersiz_rol_400(self, client, pdf_path):
        r = _upload(client, pdf_path, role="SACMA")
        assert r.status_code == 400


# ── Listeleme ────────────────────────────────────────────────────────────

class TestListing:

    def test_rol_filtresi(self, client, standard, report):
        standards = client.get("/api/documents/", params={"role": "STANDARD"}).json()
        reports = client.get("/api/documents/", params={"role": "REPORT"}).json()

        assert all(d["role"] == "STANDARD" for d in standards)
        assert all(d["role"] == "REPORT" for d in reports)
        assert standard["id"] in [d["id"] for d in standards]
        assert report["id"] in [d["id"] for d in reports]

    def test_rol_verilmezse_hepsi(self, client, standard, report):
        ids = [d["id"] for d in client.get("/api/documents/").json()]
        assert standard["id"] in ids and report["id"] in ids

    def test_gecersiz_rol_filtresi_400(self, client):
        assert client.get("/api/documents/", params={"role": "SACMA"}).status_code == 400

    def test_olmayan_dokuman_404(self, client):
        assert client.get("/api/documents/999999").status_code == 404


# ── Dokuman ici arama (anlamsal Ctrl+F) ──────────────────────────────────

class TestDocumentSearch:

    def test_sonuc_doner_ve_sadece_o_dokumandan(self, client, standard):
        r = client.post(
            f"/api/documents/{standard['id']}/search",
            json={"query": "vibration testing", "top_k": 3},
        )
        assert r.status_code == 200
        hits = r.json()
        assert len(hits) > 0
        assert all(h["document_id"] == standard["id"] for h in hits)

    def test_sonuc_dokuman_basligi_ve_sayfa_tasiyor(self, client, standard):
        hits = client.post(
            f"/api/documents/{standard['id']}/search",
            json={"query": "vibration testing", "top_k": 3},
        ).json()
        assert hits[0]["document_title"] == standard["display_name"]
        assert 1 <= hits[0]["page"] <= len(PDF_PAGES)

    def test_dogru_sayfayi_bulur(self, client, standard):
        """Titresim 3. sayfada; goruntuleyici o sayfaya atlayacagi icin onemli."""
        hits = client.post(
            f"/api/documents/{standard['id']}/search",
            json={"query": "vibration levels turbine assembly", "top_k": 1},
        ).json()
        assert hits[0]["page"] == 3

    def test_capraz_dil_turkce_sorgu_ingilizce_metin(self, client, standard):
        """
        Belge Ingilizce, sorgu Turkce: cok dilli embedding modeli sayesinde
        dogru sayfa bulunur.
        """
        hits = client.post(
            f"/api/documents/{standard['id']}/search",
            json={"query": "titresim testi nasil yapilir", "top_k": 1},
        ).json()
        assert hits[0]["page"] == 3

    def test_bos_sorgu_400(self, client, standard):
        r = client.post(
            f"/api/documents/{standard['id']}/search", json={"query": "   "}
        )
        assert r.status_code == 400

    def test_olmayan_dokumanda_arama_400(self, client):
        r = client.post("/api/documents/999999/search", json={"query": "test"})
        assert r.status_code == 400


# ── Tum belgelerde / tek roldeki belgelerde arama ──────────────────────

class TestCorpusSearch:

    def test_sadece_standart_korpusu(self, client, standard, report):
        hits = client.post(
            "/api/documents/search",
            json={"query": "vibration testing", "role": "STANDARD", "top_k": 10},
        ).json()
        assert len(hits) > 0
        assert {h["role"] for h in hits} == {"STANDARD"}

    def test_sadece_raporlar(self, client, standard, report):
        hits = client.post(
            "/api/documents/search",
            json={"query": "vibration testing", "role": "REPORT", "top_k": 10},
        ).json()
        assert len(hits) > 0
        assert {h["role"] for h in hits} == {"REPORT"}

    def test_tum_ambar_iki_rolu_de_gorur(self, client, standard, report):
        hits = client.post(
            "/api/documents/search", json={"query": "vibration testing", "top_k": 30}
        ).json()
        assert {h["role"] for h in hits} == {"STANDARD", "REPORT"}

    def test_gecersiz_rol_400(self, client):
        r = client.post("/api/documents/search", json={"query": "test", "role": "SACMA"})
        assert r.status_code == 400

    def test_bos_sorgu_400(self, client):
        assert client.post("/api/documents/search", json={"query": ""}).status_code == 400


# ── PDF servisi ve silme ─────────────────────────────────────────────────

class TestFileAndDelete:

    def test_pdf_servis_edilir(self, client, standard):
        r = client.get(f"/api/documents/{standard['id']}/file")
        assert r.status_code == 200
        assert r.content[:4] == b"%PDF"

    def test_her_dokuman_kendi_dosyasini_servis_eder(self, client, standard, report):
        a = client.get(f"/api/documents/{standard['id']}/file")
        b = client.get(f"/api/documents/{report['id']}/file")
        assert a.status_code == b.status_code == 200
        assert a.content[:4] == b.content[:4] == b"%PDF"

    def test_olmayan_dokumanin_dosyasi_404(self, client):
        assert client.get("/api/documents/999999/file").status_code == 404

    def test_silme_vektorleri_de_siler(self, client, pdf_path):
        """Silinen dokumanin chunklari aramada hala cikiyorsa silme eksik."""
        created = _upload(
            client, pdf_path, role="REPORT", title="Silinecek Rapor"
        ).json()

        hits = client.post(
            "/api/documents/search", json={"query": "vibration testing", "top_k": 30}
        ).json()
        assert created["id"] in {h["document_id"] for h in hits}

        assert client.delete(f"/api/documents/{created['id']}").status_code == 204

        hits_after = client.post(
            "/api/documents/search", json={"query": "vibration testing", "top_k": 30}
        ).json()
        assert created["id"] not in {h["document_id"] for h in hits_after}
        assert client.get(f"/api/documents/{created['id']}").status_code == 404

    def test_olmayan_dokumani_silmek_404(self, client):
        assert client.delete("/api/documents/999999").status_code == 404


# ── Arayuz-API sozlesmesi ────────────────────────────────────────────────

# Asagidaki alan kumeleri ui.html'den cikarildi (doc.*/d.role, r.*/result.*,
# s.* erisimleri). Arayuz bu adlara dogrudan bagli; API'de biri yeniden
# adlandirilirsa arayuz sessizce bozulur -- hata vermez, sadece "undefined"
# gosterir ya da sayfaya atlamaz. Bu testler o sessiz kirilmayi yakalar.
# ui.html'de yeni bir alan okunmaya baslanirsa buraya da eklenmeli.
UI_DOC_FIELDS = {
    "id", "display_name", "status", "total_pages", "file_size_kb", "role", "tags",
    # Arayuz hangi goruntuleyiciyi acacagina buna bakarak karar veriyor.
    "media_type",
    # Baglantiyla eklenen videolarda gomulu oynatici bunlardan kuruluyor.
    "source_url", "embed_url",
}
UI_RESULT_FIELDS = {
    "document_id", "document_title", "page", "role", "similarity", "text", "highlight",
    # Sonucun nasil adlandirilacagi ("Sayfa 4" / "02:15") ve nereye
    # atlanacagi bu iki alandan belirleniyor.
    "locator", "media_type",
}
UI_STATS_FIELDS = {"standard_count", "report_count", "indexed_chunk_count"}


class TestUiContract:

    def test_sayfa_servis_edilir(self, client):
        r = client.get("/")
        assert r.status_code == 200
        assert "<!doctype html>" in r.text.lower()
        assert "pdf.min.js" in r.text  # goruntuleyici olmadan arayuz ise yaramaz

    def test_dokuman_nesnesi_arayuzun_okudugu_alanlari_tasir(self, client, standard):
        for obj in (standard, client.get("/api/documents/").json()[0]):
            assert UI_DOC_FIELDS <= set(obj), UI_DOC_FIELDS - set(obj)

    def test_stats_arayuzun_okudugu_alanlari_tasir(self, client):
        assert UI_STATS_FIELDS <= set(client.get("/api/documents/stats").json())

    def test_arama_sonucu_arayuzun_okudugu_alanlari_tasir(self, client, standard):
        for path, payload in (
            (f"/api/documents/{standard['id']}/search", {"query": "vibration"}),
            ("/api/documents/search", {"query": "vibration"}),
        ):
            hits = client.post(path, json=payload).json()
            assert hits, path
            assert UI_RESULT_FIELDS <= set(hits[0]), UI_RESULT_FIELDS - set(hits[0])

    def test_similarity_yuzdeye_cevrilebilir(self, client, standard):
        """Arayuz `Math.round(r.similarity * 100)` yaziyor; deger 0..1 olmali."""
        hits = client.post(
            f"/api/documents/{standard['id']}/search", json={"query": "vibration"}
        ).json()
        assert all(0.0 <= h["similarity"] <= 1.0 for h in hits)

    def test_sayfa_numarasi_goruntuleyici_araliginda(self, client, standard):
        """Arayuz bu sayfaya atliyor; 1..total_pages disina cikarsa atlama kirilir."""
        hits = client.post(
            f"/api/documents/{standard['id']}/search", json={"query": "vibration"}
        ).json()
        assert all(1 <= h["page"] <= standard["total_pages"] for h in hits)

    def test_korpus_sonucu_birden_fazla_dokumandan_gelebilir(
        self, client, standard, report
    ):
        """
        goToResult, sonucun document_id'si acik dokumandan farkliysa once o
        dokumani aciyor. Bu yolun tetiklenebilmesi icin tum belgelerde
        aramanin birden fazla dokumandan sonuc dondurmesi sart.
        """
        hits = client.post(
            "/api/documents/search", json={"query": "vibration", "top_k": 30}
        ).json()
        assert len({h["document_id"] for h in hits}) >= 2

    def test_pdf_content_type_pdfjs_icin_dogru(self, client, standard):
        r = client.get(f"/api/documents/{standard['id']}/file")
        assert "pdf" in r.headers.get("content-type", "")

    def test_birim_ucu_metin_dondurur(self, client, tmp_path_factory):
        """Word ve JSON'un gosterilecek sayfasi yok; arayuz metni buradan alir."""
        doc_id = TestCokluBicim._docx_yukle(
            client, tmp_path_factory, baslik="Birim Ucu Denemesi"
        ).json()["id"]
        birimler = client.get(f"/api/documents/{doc_id}/units").json()
        assert birimler
        for b in birimler:
            assert {"number", "locator", "text"} <= set(b)
            assert b["text"].strip()

    def test_birim_numaralari_arama_sonuclariyla_eslesir(self, client, tmp_path_factory):
        """
        focusUnit, sonucun `page` degerini blogun data-unit'iyle karsilastiriyor.
        Iki taraf ayni numarayi uretmezse sonuca atlama sessizce calismaz.
        """
        doc_id = TestCokluBicim._docx_yukle(
            client, tmp_path_factory, baslik="Numara Eslesmesi"
        ).json()["id"]
        birimler = {b["number"] for b in client.get(f"/api/documents/{doc_id}/units").json()}
        hits = client.post(
            f"/api/documents/{doc_id}/search", json={"query": "kaynak"}
        ).json()
        assert hits
        assert all(h["page"] in birimler for h in hits)

    def test_desteklenen_turler_ucu(self, client):
        """Arayuz dosya secicisini bu listeden kuruyor."""
        veri = client.get("/api/documents/supported-types").json()
        assert ".pdf" in veri["extensions"]
        assert all(u.startswith(".") for u in veri["extensions"])

    def test_arayuz_yeni_alanlari_okuyor(self, client):
        """
        ui.html'in sunucunun yeni alanlarini gercekten kullandigini dogrular.

        Tarayicisiz bir kontrol: alanin gonderildigini degil, arayuzde
        adinin gectigini gosterir. Bu, API degisip arayuz geride kalirsa
        testin uyarmasi icin yeterli.
        """
        sayfa = client.get("/").text
        for parca in (
            "embed_url",           # gomulu YouTube oynaticisi
            "upload-url",          # baglantiyla video ekleme
            "media_type",          # goruntuleyici dallanmasi
            "locator",             # birim etiketi
            "/units",              # metin birimleri ucu
            "supported-types",     # yuklenebilir uzantilar
            "/api/assistant/chat", # sohbet
        ):
            assert parca in sayfa, f"arayuz '{parca}' kullanmiyor"

    def test_arayuz_pdf_disi_goruntuleyicileri_tanimliyor(self, client):
        sayfa = client.get("/").text
        for fonksiyon in ("openImage", "openVideo", "openUnits", "seekVideo", "focusUnit"):
            assert fonksiyon in sayfa, f"arayuzde {fonksiyon} yok"


# ── Rol bilgisinden once indekslenmis parcalar ──────────────────────────

class TestEskiParcalar:

    def test_rol_metadatasi_olmayan_parca_rapor_aramasinda_bulunur(self, client, report):
        """Rol ozelliginden once indekslenen parcalarin metadata'sinda role yok."""
        from src.rag import vector_store as vs

        store = vs._singleton
        store._collection.add(
            ids=["eski_parca_0"],
            documents=["Hydraulic pump pressure must be checked before every flight."],
            metadatas=[{"document_id": report["id"], "page_number": 1, "chunk_index": 999}],
        )
        store._lexical.clear()
        store._roles_backfilled = False

        hits = client.post(
            "/api/documents/search",
            json={"query": "hydraulic pump pressure", "role": "REPORT", "top_k": 5},
        ).json()
        assert "eski_parca_0" in {h["chunk_id"] for h in hits}
        assert store._collection.get(ids=["eski_parca_0"])["metadatas"][0]["role"] == "REPORT"

        store._collection.delete(ids=["eski_parca_0"])
        store._lexical.clear()


# ── Etiketler ────────────────────────────────────────────────────────────

class TestEtiketler:
    """
    Etiket rolden bagimsiz, serbest siniflandirma: yuklemede verilebilir,
    sonradan degistirilebilir, listeleme onunla suzulebilir.
    """

    @pytest.fixture
    def etiketli(self, client, pdf_path):
        r = _upload(client, pdf_path, role="REPORT", title="Etiketli Rapor",
                    tags="kaynak, 2024")
        assert r.status_code == 201, r.text
        yield r.json()
        client.delete(f"/api/documents/{r.json()['id']}")

    def test_yuklemede_verilen_etiketler_kaydedilir(self, etiketli):
        assert etiketli["tags"] == ["kaynak", "2024"]

    def test_etiketsiz_yukleme_bos_liste_doner(self, client, pdf_path):
        r = _upload(client, pdf_path, role="REPORT", title="Etiketsiz")
        try:
            assert r.json()["tags"] == []
        finally:
            client.delete(f"/api/documents/{r.json()['id']}")

    def test_etiketler_degistirilebilir(self, client, etiketli):
        r = client.put(f"/api/documents/{etiketli['id']}/tags",
                       json={"tags": ["yeni", "  Kaynak  ", "kaynak"]})
        assert r.status_code == 200, r.text
        # Normalize edilir: bosluk kirpilir, tekrar ayiklanir.
        assert r.json()["tags"] == ["yeni", "Kaynak"]

    def test_bos_liste_etiketleri_siler(self, client, etiketli):
        client.put(f"/api/documents/{etiketli['id']}/tags", json={"tags": ["x"]})
        r = client.put(f"/api/documents/{etiketli['id']}/tags", json={"tags": []})
        assert r.json()["tags"] == []

    def test_olmayan_belgeye_etiket_404(self, client):
        r = client.put("/api/documents/99999/tags", json={"tags": ["x"]})
        assert r.status_code == 404

    def test_listeleme_etikete_gore_suzulur(self, client, etiketli, report):
        client.put(f"/api/documents/{etiketli['id']}/tags", json={"tags": ["suzgec-testi"]})
        ids = [d["id"] for d in client.get("/api/documents/?tag=suzgec-testi").json()]
        assert ids == [etiketli["id"]]

    def test_etiket_suzgeci_buyuk_kucuk_harf_duyarsiz(self, client, etiketli):
        client.put(f"/api/documents/{etiketli['id']}/tags", json={"tags": ["İmalat"]})
        ids = [d["id"] for d in client.get("/api/documents/?tag=IMALAT").json()]
        assert ids == [etiketli["id"]]

    def test_etiket_ve_rol_suzgeci_birlikte(self, client, etiketli):
        client.put(f"/api/documents/{etiketli['id']}/tags", json={"tags": ["ortak"]})
        assert client.get("/api/documents/?tag=ortak&role=REPORT").json()
        assert client.get("/api/documents/?tag=ortak&role=STANDARD").json() == []

    def test_etiket_listesi_sayilarla_doner(self, client, etiketli):
        client.put(f"/api/documents/{etiketli['id']}/tags", json={"tags": ["sayim-testi"]})
        r = client.get("/api/documents/tags")
        assert r.status_code == 200
        kayit = next(t for t in r.json() if t["tag"] == "sayim-testi")
        assert kayit["document_count"] == 1

    def test_tags_yolu_id_ile_cakismiyor(self, client):
        """/tags, /{document_id} kalibindan ONCE tanimli olmali."""
        r = client.get("/api/documents/tags")
        assert r.status_code == 200
        assert isinstance(r.json(), list)


# ── Yeniden indeksleme ───────────────────────────────────────────────────

class TestYenidenIndeksleme:
    """
    Yeniden indeksleme belgeyi diskteki PDF'inden bastan okur. Parcalama ya da
    OCR kodu degistiginde belgeyi silip tekrar yuklemeye gerek birakmaz.
    """

    @pytest.fixture
    def belge(self, client, pdf_path):
        r = _upload(client, pdf_path, role="REPORT", title="Yeniden Indeks Testi")
        assert r.status_code == 201, r.text
        yield r.json()
        client.delete(f"/api/documents/{r.json()['id']}")

    def test_yeniden_indeksleme_ayni_sonucu_uretir(self, client, belge):
        r = client.post(f"/api/documents/{belge['id']}/reindex")
        assert r.status_code == 200, r.text
        guncel = r.json()
        assert guncel["status"] == "COMPLETED"
        assert guncel["total_pages"] == belge["total_pages"]
        assert guncel["chunk_count"] == belge["chunk_count"]

    def test_yeniden_indekslemeden_sonra_arama_calisir(self, client, belge):
        client.post(f"/api/documents/{belge['id']}/reindex")
        hits = client.post(f"/api/documents/{belge['id']}/search",
                           json={"query": "vibration"}).json()
        assert hits
        assert all(h["document_id"] == belge["id"] for h in hits)

    def test_yeniden_indeksleme_parcalari_cogaltmaz(self, client, belge):
        """add_chunks eski parcalari silmezse ayni metin iki kez donerdi."""
        client.post(f"/api/documents/{belge['id']}/reindex")
        hits = client.post(f"/api/documents/{belge['id']}/search",
                           json={"query": "vibration", "top_k": 30}).json()
        ids = [h["chunk_id"] for h in hits]
        assert len(ids) == len(set(ids))

    def test_etiketler_yeniden_indekslemede_korunur(self, client, belge):
        client.put(f"/api/documents/{belge['id']}/tags", json={"tags": ["kalici"]})
        r = client.post(f"/api/documents/{belge['id']}/reindex")
        assert r.json()["tags"] == ["kalici"]

    def test_rol_yeniden_indekslemede_korunur(self, client, pdf_path):
        r = _upload(client, pdf_path, role="STANDARD", title="Standart",
                    standard_code="ISO 9001")
        belge = r.json()
        try:
            yeni = client.post(f"/api/documents/{belge['id']}/reindex").json()
            assert yeni["role"] == "STANDARD"
            assert yeni["standard_code"] == "ISO 9001"
            # Rol filtresi yeniden indekslenen parcalari da bulmali.
            hits = client.post("/api/documents/search",
                               json={"query": "vibration", "role": "STANDARD",
                                     "top_k": 30}).json()
            assert belge["id"] in {h["document_id"] for h in hits}
        finally:
            client.delete(f"/api/documents/{belge['id']}")

    def test_olmayan_belge_404(self, client):
        assert client.post("/api/documents/99999/reindex").status_code == 404

    def test_pdf_diskte_yoksa_400(self, client, pdf_path):
        """
        Dosya elle silinmisse yeniden indeksleme anlasilir bir hata vermeli.

        Dosya gercekten diskten siliniyor (os.path.exists yamalamak yerine):
        yama istegin baska yerlerini de etkiliyor ve testi gerceklikten
        koparıyordu. Yuklenen dosyanin adi uuid onekli oldugu icin klasorun
        yukleme oncesi/sonrasi farki alinir.
        """
        from src.api.routes import documents_router as dr

        oncesi = set(os.listdir(dr.UPLOAD_DIR))
        belge = _upload(client, pdf_path, role="REPORT", title="Dosyasi Silinecek").json()
        try:
            yeni = set(os.listdir(dr.UPLOAD_DIR)) - oncesi
            assert len(yeni) == 1, yeni
            os.remove(os.path.join(dr.UPLOAD_DIR, yeni.pop()))

            r = client.post(f"/api/documents/{belge['id']}/reindex")
            assert r.status_code == 400
            assert "diskte bulunamadi" in r.json()["detail"]
        finally:
            client.delete(f"/api/documents/{belge['id']}")


class TestCokluBicim:
    """
    PDF disindaki bicimler: Word ve JSON.

    Buradaki asil sinav tek tek bicimler degil, hepsinin ayni vektor
    koleksiyonuna girip tek bir arama sonucunda birlikte siralanmasi.
    Arama katmani dosya turunu bilmez; bu testler o varsayimi korur.
    """

    @staticmethod
    def _docx_yukle(client, tmp_path_factory, baslik="Kaynak Talimati", **data):
        from docx import Document as WordDocument

        yol = tmp_path_factory.mktemp("docx") / "talimat.docx"
        belge = WordDocument()
        belge.add_heading("Kaynak Yontemleri", level=1)
        belge.add_paragraph("TIG kaynagi ince cidarli parcalarda tercih edilir.")
        belge.add_heading("Kabul Kriterleri", level=1)
        belge.add_paragraph("Yuzey catlagi kesinlikle kabul edilmez.")
        belge.save(yol)
        with open(yol, "rb") as f:
            return client.post(
                "/api/documents/upload",
                files={"file": ("talimat.docx", f)},
                data={"title": baslik, **data},
            )

    @staticmethod
    def _json_yukle(client, tmp_path_factory, baslik="Olcum Kayitlari", **data):
        import json as _json

        yol = tmp_path_factory.mktemp("json") / "olcum.json"
        yol.write_text(
            _json.dumps(
                {
                    "rapor_no": "TR-2026-14",
                    "olcumler": [
                        {"parca": "kanat bagi", "titresim_g_rms": 4.8, "sonuc": "RED"},
                        {"parca": "civata", "titresim_g_rms": 2.1, "sonuc": "KABUL"},
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        with open(yol, "rb") as f:
            return client.post(
                "/api/documents/upload",
                files={"file": ("olcum.json", f)},
                data={"title": baslik, **data},
            )

    def test_docx_yuklenir_ve_indekslenir(self, client, tmp_path_factory):
        r = self._docx_yukle(client, tmp_path_factory)
        assert r.status_code == 201
        j = r.json()
        assert j["media_type"] == "DOCX"
        assert j["status"] == "COMPLETED"
        assert j["chunk_count"] > 0

    def test_json_yuklenir_ve_indekslenir(self, client, tmp_path_factory):
        r = self._json_yukle(client, tmp_path_factory)
        assert r.status_code == 201
        j = r.json()
        assert j["media_type"] == "JSON"
        assert j["chunk_count"] > 0

    def test_desteklenmeyen_tur_400(self, client):
        r = client.post(
            "/api/documents/upload",
            files={"file": ("tablo.xlsx", io.BytesIO(b"veri"), "application/vnd.ms-excel")},
        )
        assert r.status_code == 400
        # Mesaj kullaniciya neyi yukleyebilecegini soylemeli.
        assert ".docx" in r.json()["detail"]

    def test_tek_arama_butun_bicimleri_kapsar(self, client, tmp_path_factory, standard):
        """Bir sorgu PDF, DOCX ve JSON sonuclarini ayni listede dondurmeli."""
        self._docx_yukle(client, tmp_path_factory, baslik="Kaynak Talimati 2")
        self._json_yukle(client, tmp_path_factory, baslik="Olcum Kayitlari 2")

        r = client.post("/api/documents/search", json={"query": "kabul kriteri", "top_k": 20})
        assert r.status_code == 200
        turler = {h["media_type"] for h in r.json()}
        assert {"PDF", "DOCX", "JSON"} <= turler, f"eksik tur: {turler}"

    def test_sonuclarda_birim_etiketi_dogru(self, client, tmp_path_factory):
        self._docx_yukle(client, tmp_path_factory, baslik="Etiket Denemesi")
        r = client.post("/api/documents/search", json={"query": "kaynak yontemi", "top_k": 20})
        docx_sonuc = [h for h in r.json() if h["media_type"] == "DOCX"]
        assert docx_sonuc, "DOCX sonucu bulunamadi"
        # PDF "Sayfa", DOCX "Blok" demeli: sayfa kavrami Word'de yok.
        assert docx_sonuc[0]["locator"].startswith("Blok ")

    def test_json_sarmalayici_alani_aranabilir(self, client, tmp_path_factory):
        """Kayit listesini saran rapor_no atlanirsa aranamaz hale gelirdi."""
        self._json_yukle(client, tmp_path_factory, baslik="Sarmalayici Denemesi")
        r = client.post("/api/documents/search", json={"query": "TR-2026-14", "top_k": 10})
        assert any("TR-2026-14" in h["text"] for h in r.json())

    def test_docx_dosyasi_dogru_mime_ile_servis_edilir(self, client, tmp_path_factory):
        """Sabit application/pdf, PDF disindaki her seyi bozardi."""
        doc_id = self._docx_yukle(client, tmp_path_factory, baslik="Mime Denemesi").json()["id"]
        r = client.get(f"/api/documents/{doc_id}/file")
        assert r.status_code == 200
        assert "wordprocessingml" in r.headers["content-type"]

    def test_docx_yeniden_indekslenebilir(self, client, tmp_path_factory):
        doc_id = self._docx_yukle(client, tmp_path_factory, baslik="Yeniden Denemesi").json()["id"]
        r = client.post(f"/api/documents/{doc_id}/reindex")
        assert r.status_code == 200
        assert r.json()["status"] == "COMPLETED"
        assert r.json()["media_type"] == "DOCX"


# ── Baglantiyla video ekleme ────────────────────────────────────────────

class TestBaglantiyla:
    """
    /upload-url ucu. Gercek bir indirme ya da model cagrisi yapilmaz;
    dogrulanan sey, hatali adreslerin kullaniciya anlasilir bir 400 ile
    donmesi ve basarili yolun belgeyi dogru alanlarla olusturmasi.
    """

    def test_desteklenmeyen_adres_400_doner(self, client):
        cevap = client.post(
            "/api/documents/upload-url", json={"url": "https://ornek.com/sayfa.html"}
        )
        assert cevap.status_code == 400
        assert "desteklenmiyor" in cevap.json()["detail"]

    def test_http_disi_sema_400_doner(self, client):
        cevap = client.post(
            "/api/documents/upload-url", json={"url": "file:///C:/gizli.mp4"}
        )
        assert cevap.status_code == 400

    def test_yerel_adres_indirilmez(self, client):
        """Sunucunun kendi agina istek attirmanin yolu olmamali."""
        cevap = client.post(
            "/api/documents/upload-url",
            json={"url": "http://127.0.0.1:8000/gizli.mp4"},
        )
        assert cevap.status_code == 400
        assert "yerel" in cevap.json()["detail"]

    def test_youtube_adresi_anahtar_yoksa_aciklanir(self, client, monkeypatch):
        """
        Anahtar yokken YouTube videosu indekslenemez. Sessizce bos bir
        belge birakmak yerine neden olmadigi soylenmeli.
        """
        from src.rag import gemini_client

        monkeypatch.setattr(gemini_client, "is_enabled", lambda: False)
        cevap = client.post(
            "/api/documents/upload-url",
            json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
        )
        assert cevap.status_code == 400
        assert "GEMINI_API_KEY" in cevap.json()["detail"]

    def test_youtube_videosu_eklenir(self, client, monkeypatch):
        """Sahte bir cozumleyiciyle uctan uca: belge, birimler ve kaynak adres."""
        from src.rag.video_extractor import VideoExtractor

        def sahte_extract_url(self, url):
            from src.rag.extraction import ExtractedDocument, PageContent

            return ExtractedDocument(
                file_path=url,
                total_pages=2,
                pages=[
                    PageContent(0, "Teknisyen turbin kapagini sokuyor.", 5),
                    PageContent(45, "Kanat yuzeyinde korozyon goruluyor.", 5),
                ],
                full_text="00:00 Teknisyen...\n00:45 Kanat...",
            )

        monkeypatch.setattr(VideoExtractor, "extract_url", sahte_extract_url)

        cevap = client.post(
            "/api/documents/upload-url",
            json={
                "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "title": "Turbin Bakim Kaydi",
                "tags": "bakim,2026",
            },
        )
        assert cevap.status_code == 201, cevap.text
        veri = cevap.json()
        assert veri["media_type"] == "VIDEO"
        assert veri["status"] == "COMPLETED"
        assert veri["source_url"].endswith("dQw4w9WgXcQ")
        assert "bakim" in veri["tags"]

        # Dosya diskte yok: goruntuleyici gomulu oynaticiyi acmali.
        assert client.get(f"/api/documents/{veri['id']}/file").status_code == 404

        # Dokum yine de aranabilir ve birim olarak okunabilir olmali.
        birimler = client.get(f"/api/documents/{veri['id']}/units").json()
        assert [b["locator"] for b in birimler] == ["00:00", "00:45"]

        sonuclar = client.post(
            f"/api/documents/{veri['id']}/search", json={"query": "korozyon"}
        ).json()
        assert sonuclar
        assert sonuclar[0]["media_type"] == "VIDEO"
        # Videoda birim numarasi saniyedir; arayuz bu degere atliyor.
        assert sonuclar[0]["page"] == 45
        assert sonuclar[0]["locator"] == "00:45"

    def test_aralik_cikariciya_iletilir(self, client, monkeypatch):
        """Arayuzden gelen saniyeler modele kadar ulasmali; ad da araligi gostermeli."""
        from src.rag.extraction import ExtractedDocument, PageContent
        from src.rag.video_extractor import VideoExtractor

        gelen = {}

        def sahte_extract_url(self, url, **aralik):
            gelen.update(aralik)
            return ExtractedDocument(
                file_path=url, total_pages=1,
                pages=[PageContent(600, "Vinc konteyneri indiriyor.", 3)],
                full_text="10:00 Vinc...",
            )

        monkeypatch.setattr(VideoExtractor, "extract_url", sahte_extract_url)
        cevap = client.post(
            "/api/documents/upload-url",
            json={
                "url": "https://youtu.be/aralikDeneme1",
                "start_seconds": 600,
                "end_seconds": 660,
            },
        )
        assert cevap.status_code == 201, cevap.text
        assert gelen == {"baslangic": 600, "bitis": 660}
        assert "(10:00-11:00)" in cevap.json()["display_name"]

    def test_hatali_aralik_400_doner(self, client):
        cevap = client.post(
            "/api/documents/upload-url",
            json={
                "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "start_seconds": 90,
                "end_seconds": 60,
            },
        )
        assert cevap.status_code == 400
        assert "başlangıçtan sonra" in cevap.json()["detail"]

    def test_indirilen_videoda_aralik_reddedilir(self, client):
        """Indirilen dosyada aralik desteklenmiyor; sessizce yok sayilmamali."""
        cevap = client.post(
            "/api/documents/upload-url",
            json={"url": "https://ornek.com/kayit.mp4", "end_seconds": 60},
        )
        assert cevap.status_code == 400
        assert "YouTube" in cevap.json()["detail"]


# ── Fotograf metni ──────────────────────────────────────────────────────

class TestFotografMetni:
    """
    Fotografin metni yuklenirken Gemini ile uretiliyor. Goruntuleyici bu
    metni her acilista yeniden uretirse hem kota harcanir hem de ekranda
    aramanin kullandigindan farkli bir metin gorunur.
    """

    def test_birimler_yeniden_uretilmez_ve_metin_tam_gelir(self, client, monkeypatch):
        from src.rag.extraction import ExtractedDocument, PageContent
        from src.rag.image_extractor import ImageExtractor

        # Parcalayicinin birden fazla parcaya bolecegi uzunlukta, kelimeleri
        # birbirinden farkli bir metin: ortusme iki kez yazilirsa yakalanir.
        uzun = " ".join(f"kelime{i}" for i in range(300))
        cagri = []

        def sahte_extract(self, file_path, **_):
            cagri.append(file_path)
            return ExtractedDocument(
                file_path=file_path, total_pages=1,
                pages=[PageContent(page_number=1, text=uzun, word_count=300)],
                full_text=uzun,
            )

        monkeypatch.setattr(ImageExtractor, "extract", sahte_extract)
        cevap = client.post(
            "/api/documents/upload",
            files={"file": ("afis.png", b"\x89PNG\r\n\x1a\n", "image/png")},
            data={"title": "Afis Denemesi"},
        )
        assert cevap.status_code == 201, cevap.text
        doc_id = cevap.json()["id"]
        assert cevap.json()["chunk_count"] > 1  # gercekten bolunmus olmali
        assert len(cagri) == 1

        for _ in range(2):
            birimler = client.get(f"/api/documents/{doc_id}/units").json()
            assert len(birimler) == 1
            assert birimler[0]["text"] == uzun
        assert len(cagri) == 1  # goruntuleme modeli yeniden cagirmadi


class TestOrtusmeBirlestirme:
    def test_ortusme_bir_kez_yazilir(self):
        from src.api.routes.documents_router import _ortusmeyi_atarak_birlestir

        assert _ortusmeyi_atarak_birlestir(["a b c d", "c d e f", "e f g"]) == "a b c d e f g"

    def test_ortusme_yoksa_duz_eklenir(self):
        from src.api.routes.documents_router import _ortusmeyi_atarak_birlestir

        assert _ortusmeyi_atarak_birlestir(["a b", "c d"]) == "a b c d"
        assert _ortusmeyi_atarak_birlestir(["tek parca"]) == "tek parca"
