"""
Baglantiyla video ekleme: adres cozumleme ve indirme kisitlari.

Ag kullanilmaz; indirme testleri httpx'in akisini sahte bir aktarimla
degistirir. Amac indirmenin kendisini degil, sinirlarin (boyut, yerel
adres, bos yanit) gercekten uygulandigini dogrulamak.
"""
import os

import httpx
import pytest

from src.rag import link_source
from src.rag.link_source import LinkError, LinkKaynagi, LinkTuru


# ── Adres cozumleme ──────────────────────────────────────────────────────

class TestCozumle:
    @pytest.mark.parametrize(
        "url,beklenen_id",
        [
            ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
            ("https://youtube.com/watch?v=abc123DEF45&t=30s", "abc123DEF45"),
            ("https://youtu.be/xyz987UVW65", "xyz987UVW65"),
            ("https://www.youtube.com/shorts/short_vid01", "short_vid01"),
            ("https://m.youtube.com/watch?v=mobil_vid1", "mobil_vid1"),
        ],
    )
    def test_youtube_bicimleri_taninir(self, url, beklenen_id):
        kaynak = link_source.cozumle(url)
        assert kaynak.tur is LinkTuru.YOUTUBE
        assert kaynak.video_id == beklenen_id

    def test_dogrudan_video_adresi_taninir(self):
        kaynak = link_source.cozumle("https://ornek.com/saha/kayit.mp4")
        assert kaynak.tur is LinkTuru.DOGRUDAN
        assert kaynak.onerilen_ad == "kayit.mp4"

    def test_youtube_adi_uzantili_uretilir(self):
        """media_type uzantiya bakarak VIDEO seciyor; uzantisiz ad PDF sayilirdi."""
        kaynak = link_source.cozumle("https://youtu.be/abc123DEF45")
        assert kaynak.onerilen_ad.endswith(".mp4")
        assert "abc123DEF45" in kaynak.onerilen_ad

    def test_bos_adres_reddedilir(self):
        with pytest.raises(LinkError, match="boş"):
            link_source.cozumle("   ")

    @pytest.mark.parametrize("url", ["ftp://ornek.com/a.mp4", "file:///C:/a.mp4"])
    def test_http_disi_semalar_reddedilir(self, url):
        with pytest.raises(LinkError, match="http"):
            link_source.cozumle(url)

    def test_video_olmayan_adres_reddedilir(self):
        with pytest.raises(LinkError, match="desteklenmiyor"):
            link_source.cozumle("https://ornek.com/sayfa.html")

    def test_kimliksiz_youtube_adresi_reddedilir(self):
        with pytest.raises(LinkError, match="kimliği"):
            link_source.cozumle("https://www.youtube.com/feed/subscriptions")


# ── Indirme ──────────────────────────────────────────────────────────────

def _sahte_akis(monkeypatch, parcalar, status=200):
    """httpx.stream'i, verilen parcalari donduren bir sahteyle degistirir."""

    class SahteCevap:
        status_code = status

        def iter_bytes(self, n=None):
            yield from parcalar

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(httpx, "stream", lambda *a, **k: SahteCevap())


@pytest.fixture
def guvenli_adres(monkeypatch):
    """Ag cozumlemesini atla: testler DNS'e gitmesin."""
    monkeypatch.setattr(link_source, "_adres_guvenli_mi", lambda sunucu: None)


class TestIndirme:
    def test_dosya_diske_yazilir(self, tmp_path, monkeypatch, guvenli_adres):
        _sahte_akis(monkeypatch, [b"abc", b"def"])
        hedef = str(tmp_path / "kayit.mp4")
        kaynak = LinkKaynagi(tur=LinkTuru.DOGRUDAN, url="https://ornek.com/kayit.mp4")

        yazilan = link_source.indir(kaynak, hedef)

        assert yazilan == 6
        assert open(hedef, "rb").read() == b"abcdef"

    def test_boyut_siniri_indirirken_uygulanir(self, tmp_path, monkeypatch, guvenli_adres):
        """
        Content-Length'e guvenilemez: yalan soyleyebilir ya da hic gelmeyebilir.
        Sinir gercekten yazilan bayt uzerinden kontrol edilmeli.
        """
        monkeypatch.setattr(link_source, "MAKS_BOYUT_MB", 0.000001)
        _sahte_akis(monkeypatch, [b"x" * 500, b"y" * 500])
        hedef = str(tmp_path / "buyuk.mp4")
        kaynak = LinkKaynagi(tur=LinkTuru.DOGRUDAN, url="https://ornek.com/buyuk.mp4")

        with pytest.raises(LinkError, match="çok büyük"):
            link_source.indir(kaynak, hedef)

        # Yarim dosya geride kalmamali: sonradan okunamayan bir belge olurdu.
        assert not os.path.exists(hedef)

    def test_hata_kodu_mesaja_cevrilir(self, tmp_path, monkeypatch, guvenli_adres):
        _sahte_akis(monkeypatch, [], status=403)
        kaynak = LinkKaynagi(tur=LinkTuru.DOGRUDAN, url="https://ornek.com/gizli.mp4")

        with pytest.raises(LinkError, match="403"):
            link_source.indir(kaynak, str(tmp_path / "a.mp4"))

    def test_bos_yanit_reddedilir(self, tmp_path, monkeypatch, guvenli_adres):
        _sahte_akis(monkeypatch, [])
        hedef = str(tmp_path / "bos.mp4")
        kaynak = LinkKaynagi(tur=LinkTuru.DOGRUDAN, url="https://ornek.com/bos.mp4")

        with pytest.raises(LinkError, match="boş"):
            link_source.indir(kaynak, hedef)
        assert not os.path.exists(hedef)

    def test_youtube_indirilmez(self, tmp_path):
        kaynak = LinkKaynagi(
            tur=LinkTuru.YOUTUBE, url="https://youtu.be/abc", video_id="abc"
        )
        with pytest.raises(LinkError):
            link_source.indir(kaynak, str(tmp_path / "a.mp4"))


class TestAdresGuvenligi:
    """
    Kullanicinin yazdigi bir adrese istek atiliyor. Engel olmasa sunucunun
    kendi agindaki servislere istek attirmanin yolu olurdu.
    """

    @pytest.mark.parametrize(
        "sunucu", ["localhost", "127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254"]
    )
    def test_yerel_ve_ic_ag_reddedilir(self, sunucu):
        with pytest.raises(LinkError, match="yerel ya da iç ağa"):
            link_source._adres_guvenli_mi(sunucu)

    def test_cozulemeyen_ad_reddedilir(self):
        with pytest.raises(LinkError, match="çözülemedi"):
            link_source._adres_guvenli_mi("bu-sunucu-gercekten-yok.gecersiz")

    def test_sunucusuz_adres_reddedilir(self):
        with pytest.raises(LinkError, match="sunucu adı yok"):
            link_source._adres_guvenli_mi(None)
