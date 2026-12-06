"""JSON cikaricisi testleri."""
import json

import pytest

from src.rag.json_extractor import DUZ_KAYIT_SATIR, MAKS_DEGER_UZUNLUK, JsonExtractor


@pytest.fixture
def cikarici():
    return JsonExtractor()


def _yaz(tmp_path, veri, ad="veri.json") -> str:
    yol = tmp_path / ad
    yol.write_text(json.dumps(veri, ensure_ascii=False), encoding="utf-8")
    return str(yol)


class TestKayitBulma:
    def test_liste_her_eleman_bir_kayit(self, cikarici, tmp_path):
        yol = _yaz(tmp_path, [{"a": 1}, {"a": 2}, {"a": 3}])
        assert cikarici.extract(yol).total_pages == 3

    def test_tek_listeli_sozluk_o_listeyi_kullanir(self, cikarici, tmp_path):
        yol = _yaz(tmp_path, {"sonuclar": [{"a": 1}, {"a": 2}]})
        # 2 kayit + sarmalayici alan olmadigi icin baslik kaydi yok.
        assert cikarici.extract(yol).total_pages == 2

    def test_sarmalayici_alanlar_baslik_kaydi_olur(self, cikarici, tmp_path):
        """Listeyi saran alanlar atlanirsa rapor numarasi aranamaz hale gelir."""
        yol = _yaz(tmp_path, {"rapor_no": "TR-2026-14", "sonuclar": [{"a": 1}]})
        sonuc = cikarici.extract(yol)
        assert sonuc.total_pages == 2
        assert "TR-2026-14" in sonuc.pages[0].text

    def test_birden_cok_liste_varsa_duz_moda_duser(self, cikarici, tmp_path):
        """Hangisinin asil liste oldugu tahmin edilemez; hicbir alan kaybolmamali."""
        yol = _yaz(tmp_path, {"girdiler": [{"a": 1}], "ciktilar": [{"b": 2}]})
        metin = cikarici.extract(yol).full_text
        assert "girdiler[0].a: 1" in metin
        assert "ciktilar[0].b: 2" in metin

    def test_duz_sozluk_satirlara_bolunur(self, cikarici, tmp_path):
        yol = _yaz(tmp_path, {f"anahtar{i}": i for i in range(DUZ_KAYIT_SATIR * 2 + 1)})
        assert cikarici.extract(yol).total_pages == 3


class TestMetneCevirme:
    def test_anahtarlar_metne_dahil(self, cikarici, tmp_path):
        """Degerin ne oldugunu soyleyen sey anahtardir; aranabilir olmali."""
        yol = _yaz(tmp_path, [{"titresim_g_rms": 4.8}])
        assert "titresim_g_rms: 4.8" in cikarici.extract(yol).full_text

    def test_ic_ice_yapi_nokta_ile_duzlesir(self, cikarici, tmp_path):
        yol = _yaz(tmp_path, [{"olcum": {"titresim": {"eksen_x": 4.8}}}])
        assert "olcum.titresim.eksen_x: 4.8" in cikarici.extract(yol).full_text

    def test_dizi_elemanlari_numaralanir(self, cikarici, tmp_path):
        yol = _yaz(tmp_path, {"veri": {"olcumler": [10, 20]}})
        metin = cikarici.extract(yol).full_text
        assert "veri.olcumler[0]: 10" in metin
        assert "veri.olcumler[1]: 20" in metin

    def test_json_yazimi_korunur(self, cikarici, tmp_path):
        """Dosyada 'true' yaziyorsa metinde de oyle gorunmeli, Python'un True'su degil."""
        yol = _yaz(tmp_path, [{"acik": True, "kapali": False, "bos": None}])
        metin = cikarici.extract(yol).full_text
        assert "acik: true" in metin and "kapali: false" in metin and "bos: null" in metin

    def test_bos_dizi_kaybolmaz(self, cikarici, tmp_path):
        yol = _yaz(tmp_path, [{"notlar": []}])
        assert "notlar: []" in cikarici.extract(yol).full_text

    def test_cok_uzun_deger_kirpilir(self, cikarici, tmp_path):
        """Gomulu base64 gorseller indeksi sisirir, aramaya bir sey katmaz."""
        yol = _yaz(tmp_path, [{"gorsel": "A" * (MAKS_DEGER_UZUNLUK + 500)}])
        metin = cikarici.extract(yol).full_text
        assert metin.endswith("...")
        assert len(metin) < MAKS_DEGER_UZUNLUK + 100

    def test_turkce_karakterler_korunur(self, cikarici, tmp_path):
        yol = _yaz(tmp_path, [{"aciklama": "Çatlak görüldü, işlem durduruldu."}])
        assert "Çatlak görüldü" in cikarici.extract(yol).full_text


class TestHatalar:
    def test_bozuk_json_anlasilir_hata(self, cikarici, tmp_path):
        yol = tmp_path / "bozuk.json"
        yol.write_text('{"a": 1,,}', encoding="utf-8")
        with pytest.raises(ValueError) as e:
            cikarici.extract(str(yol))
        # Kullaniciya nerede bozuldugu soylenmeli.
        assert "satir" in str(e.value)

    def test_olmayan_dosya(self, cikarici):
        with pytest.raises(FileNotFoundError):
            cikarici.extract("yok.json")

    def test_bos_liste_cokmez(self, cikarici, tmp_path):
        sonuc = cikarici.extract(_yaz(tmp_path, []))
        assert sonuc.total_pages == 0
