"""
Sentence Locator Testleri
Parcanin cumlelere dogru bolundugunu ve sorguya en yakin cumlenin secildigini test eder.
Gercek model yerine kelime ortusmesine bakan sahte bir embed kullanilir.
"""
from src.rag.sentence_locator import (
    best_sentences,
    candidate_units,
    lexical_overlap,
    locate_sentences,
    split_sentences,
)
from src.rag.vector_store import SearchResult, rerank_by_sentence


def _sahte_embed(metinler):
    """Her metni sozluk kelimelerinin var/yok vektorune cevirir."""
    sozluk = ["süt", "soya", "kahve", "ücret", "modüller", "uml", "java"]
    return [[1.0 if k in m.lower() else 0.0 for k in sozluk] + [0.01] for m in metinler]


class TestSentenceLocator:

    def test_satir_sonlari_cumleyi_bolmez(self):
        metin = "Ayrıca müşteri isteğine göre kahve miktarı\narttırılabilir, yağsız süt veya soya eklenebilir."
        assert split_sentences(metin) == [
            "Ayrıca müşteri isteğine göre kahve miktarı arttırılabilir, yağsız süt veya soya eklenebilir."
        ]

    def test_noktada_cumle_bolunur(self):
        metin = "Her içecek için ayrı ücret ödenir. Ayrıca süt eklenebilir."
        assert split_sentences(metin) == ["Her içecek için ayrı ücret ödenir.", "Ayrıca süt eklenebilir."]

    def test_siklar_ayri_birim_olur(self):
        metin = "7. Hangisi iyi bir tasarımın özelliği değildir?\nA. Modüller basit tutulur\nB. Modüller birbirine uyumludur"
        assert split_sentences(metin) == [
            "7. Hangisi iyi bir tasarımın özelliği değildir?",
            "A. Modüller basit tutulur",
            "B. Modüller birbirine uyumludur",
        ]

    def test_satir_icindeki_madde_basindan_bolunur(self):
        """Parcalayici satir sonlarini sildiginde onceki sorunun siklari yeni soruya karismamali."""
        metin = "C. Sınırlama (restrict) D. Paketleme (bundle) 6. Yolcu uçağı ile kabin ekibi arasındaki ilişki nedir?"
        assert split_sentences(metin) == [
            "C. Sınırlama (restrict)",
            "D. Paketleme (bundle)",
            "6. Yolcu uçağı ile kabin ekibi arasındaki ilişki nedir?",
        ]

    def test_soru_etiketi_ve_bitisik_siklar_bolunur(self):
        metin = "E) Nesnelerin durumlarını saklamasını S6. Bir sınıfın türetilmesi nedir? A)Metotlar B)Nitelikler"
        assert split_sentences(metin) == [
            "E) Nesnelerin durumlarını saklamasını",
            "S6. Bir sınıfın türetilmesi nedir?",
            "A)Metotlar",
            "B)Nitelikler",
        ]

    def test_sik_harfi_cumleyi_bolmez(self):
        """'A.' gibi tek harfli kisaltmadan sonra bolunmemeli."""
        assert split_sentences("A. Modüller basit tutulur") == ["A. Modüller basit tutulur"]

    def test_anlamsiz_parcalar_atilir(self):
        """Harf icermeyen parcalar (sayfa no, isaret) vurgulanacak cumle olamaz."""
        assert split_sentences("Birinci cümle. İkinci cümle. -- 12") == [
            "Birinci cümle.",
            "İkinci cümle.",
        ]

    def test_numarali_madde_numarasiyla_kalir(self):
        assert split_sentences("Birinci cümle. 12. Madde burada.") == [
            "Birinci cümle.",
            "12. Madde burada.",
        ]

    def test_en_yakin_cumle_secilir(self):
        parca = (
            "Soru 2) Bir kahve sipariş sisteminde her içecek için ayrı ücret ödenir. "
            "Ayrıca yağsız süt veya soya eklenebilir.\nSoru 3) UML diyagramını Java ile kodlayınız."
        )
        assert best_sentences("süt", [parca], _sahte_embed) == ["Ayrıca yağsız süt veya soya eklenebilir."]

    def test_her_parca_icin_ayri_secilir(self):
        parcalar = ["Kahve ücreti ödenir. Süt eklenebilir.", "UML çizin. Java ile kodlayın."]
        assert best_sentences("java", parcalar, _sahte_embed)[1] == "Java ile kodlayın."
        assert len(best_sentences("java", parcalar, _sahte_embed)) == 2

    def test_bolunemeyen_parca_aynen_doner(self):
        assert best_sentences("süt", ["--", "Süt eklenebilir."], _sahte_embed) == ["--", "Süt eklenebilir."]

    def test_uzun_cumle_pencerelere_bolunur(self):
        """Noktalamasiz uzun OCR metni tek parca vurgulanmamali."""
        kelimeler = [f"kelime{i}" for i in range(40)]
        adaylar = candidate_units(" ".join(kelimeler))
        assert all(len(a.split()) <= 12 for a in adaylar)
        assert adaylar[0].split()[0] == "kelime0"
        assert adaylar[1].split()[0] == "kelime6"  # pencereler yari yariya ortusur
        assert any("kelime39" in a for a in adaylar)

    def test_kisa_cumle_pencereye_bolunmez(self):
        assert candidate_units("Ayrıca süt eklenebilir.") == ["Ayrıca süt eklenebilir."]

    def test_kelime_eslesmesi_turkce_eklere_dayanikli(self):
        assert lexical_overlap("modüller", "Modülleri basit tutun") == 1.0
        assert lexical_overlap("ISIL işlem", "ısıl işlemde sıcaklık") == 1.0
        assert lexical_overlap("süt kahve", "Yağsız süt eklenir") == 0.5
        assert lexical_overlap("süt", "Soya eklenir") == 0.0

    def test_kelimenin_gectigi_cumle_kisa_parcayi_yener(self):
        """Model kisa parcalara yuksek puan verse de aranan kelimenin gectigi cumle secilmeli."""
        def kisa_parcayi_seven_embed(metinler):
            # Sorgu ve kisa parca ayni vektor, uzun cumle biraz uzak.
            return [[1.0, 0.0] if len(m) < 20 else [0.6, 0.8] for m in metinler]

        parca = "Dr. Betül AY. Bu derste modüller basit tutulur ve birbirine gevşek bağlanır."
        assert best_sentences("modüller", [parca], kisa_parcayi_seven_embed) == [
            "Bu derste modüller basit tutulur ve birbirine gevşek bağlanır."
        ]

    def test_puan_da_dondurulur(self):
        sonuc = locate_sentences("süt", ["Kahve ücreti ödenir. Süt eklenebilir.", "--"], _sahte_embed)
        assert sonuc[0][0] == "Süt eklenebilir."
        assert sonuc[0][1] > 0
        assert sonuc[1] == ("--", None)


def _sonuc(no, metin, benzerlik):
    return SearchResult(
        chunk_id=f"doc_1_chunk_{no}", text=metin, document_id=1,
        page_number=1, chunk_index=no, similarity_score=benzerlik,
    )


class TestRerank:

    def test_kelimenin_gectigi_parca_one_gecer(self):
        """Parca benzerligi dusuk olsa da aranan yeri iceren parca ilk sirada olmali."""
        sonuclar = [
            _sonuc(0, "UML diyagramını Java ile kodlayınız.", 0.70),
            _sonuc(1, "Kahve ücreti ödenir. Yağsız süt veya soya eklenebilir.", 0.55),
        ]

        sirali = rerank_by_sentence(sonuclar, "süt", _sahte_embed)

        assert [r.chunk_index for r in sirali] == [1, 0]
        assert sirali[0].best_sentence == "Yağsız süt veya soya eklenebilir."
        # Gosterilen yuzde de cumle puanindan gelir, siralamayla ayni yonde azalir.
        assert sirali[0].similarity_score > sirali[1].similarity_score
        assert 0.0 <= sirali[1].similarity_score <= sirali[0].similarity_score <= 1.0

    def test_bolunemeyen_parcada_parca_benzerligi_kalir(self):
        sonuclar = [_sonuc(0, "--", 0.42)]

        sirali = rerank_by_sentence(sonuclar, "süt", _sahte_embed)

        assert sirali[0].similarity_score == 0.42
        assert sirali[0].best_sentence == "--"

    def test_esit_puanda_eski_sira_korunur(self):
        sonuclar = [_sonuc(i, "Hiç ilgisi olmayan bir cümle.", 0.5 - i / 10) for i in range(3)]

        sirali = rerank_by_sentence(sonuclar, "süt", _sahte_embed)

        assert [r.chunk_index for r in sirali] == [0, 1, 2]
