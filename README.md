# Belgelerde Anlamsal Arama Yapabilen Doküman Yönetim Sistemi

Fırat Üniversitesi Bilgisayar Mühendisliği Tasarım dersi kapsamında geliştirilen takım projesi — kısaca, **Ctrl+F'in anlamsal hali**.

> **Durum:** Çalışan prototip tamamlandı: embedding, vektör indeksleme, hibrit arama, web arayüzü ve Android istemcisi. Arama artık yalnızca PDF'te değil; Word, JSON, fotoğraf ve videolarda da çalışıyor. Ayrıca aramayı kendisi yapan bir sohbet asistanı var.

## Proje Hakkında

Klasik arama yöntemleri yalnızca sorgudaki kelimelerin belgede birebir geçip geçmediğine bakar. Kullanıcı aradığı bilgiyi farklı kelimelerle, eş anlamlı ya da farklı çekimlenmiş sözcüklerle ifade ettiğinde ilgili sonuçlar gözden kaçar. Türkçe gibi eklemeli dillerde bu sorun daha da belirgindir.

Bu proje, belgelerin yüklenip yönetilebildiği ve bu belgelerde **anlama dayalı arama** yapılabilen bir sistem geliştirmeyi amaçlar. Kullanıcı sorusunu doğal bir cümleyle yazar, sistem anlamca en ilgili pasajları belge adı, konum ve benzerlik puanıyla birlikte listeler.

Arama tek bir dosya türüyle sınırlı değil: PDF'in yanında Word, JSON, fotoğraf ve video da aranabilir. Hepsi aynı listede, aynı puanlamayla sıralanır.

## Hedefler

- [x] PDF dosyalarından sayfa bilgisi korunarak metin çıkarma, taranmış sayfalar için OCR desteği
- [x] Word, JSON, fotoğraf ve videoda da anlamsal arama
- [x] Aramayı kendisi yapan sohbet asistanı
- [x] Türkçeyi destekleyen bir embedding modeliyle anlamsal arama — ayrıca çapraz dil (cross-lingual) çalışır: doküman İngilizce, sorgu Türkçe olabilir, veya tam tersi
- Test kümesinde doğru pasajın ilk 5 sonuç içinde yer alma oranının (Recall@5) en az %80 olması
- İndekslenmiş yaklaşık 1000 sayfalık koleksiyonda sorgu yanıt süresinin ortalama 1 saniyenin altında olması
- [x] Belge listeleme, etiketleme, silme ve yeniden indeksleme
- [x] Sonuçların pasaj vurgulanarak gösterildiği web arayüzü

## Nasıl Çalışıyor

```mermaid
flowchart LR
    A[PDF yükleme] --> B[Metin çıkarma<br/>PyMuPDF + Tesseract OCR]
    B --> C[Parçalara bölme]
    C --> D[Embedding üretme]
    D --> E[(ChromaDB)]
    Q[Kullanıcı sorgusu] --> F[Sorgu embedding]
    F --> G[Benzerlik araması]
    E --> G
    G --> H[Sonuçlar<br/>belge, sayfa, pasaj, puan]
```

1. **Metin çıkarma:** Yüklenen PDF'lerden metin sayfa sayfa çıkarılır (PyMuPDF). Metin katmanı olmayan (taranmış) sayfalar Tesseract OCR ile okunur. Tesseract kurulu değilse bu sayfalar atlanır ve uyarı loglanır.
2. **Parçalara bölme:** Metin, birbiriyle kısmen örtüşen küçük parçalara ayrılır. Her parça belge ve sayfa bilgisiyle saklanır.
3. **Embedding:** Her parça, çok dilli bir `sentence-transformers` modeliyle anlamını temsil eden bir vektöre dönüştürülür.
4. **İndeksleme:** Vektörler ChromaDB'ye kaydedilir.
5. **Arama:** Sorgu da vektöre çevrilir ve kosinüs benzerliğiyle en yakın parçalar bulunur. Aynı sorgu kelime tabanlı BM25 aramasıyla da sıralanır ve iki sıralama Reciprocal Rank Fusion ile birleştirilir. Öne çıkan parçalar, içlerindeki sorguya en yakın cümlenin puanına göre yeniden sıralanır.
6. **Arayüz:** En alakalı sonuca tıklandığında PDF o sayfaya gider ve eşleşen metin vurgulanır (pdf.js).
7. **Cevap modu (isteğe bağlı):** Sonuç listesi yerine doğrudan cevap isteyebilirsin. Aramanın bulduğu en iyi pasajlar Gemini'ye verilir, model yalnızca o pasajlara dayanarak tek bir cevap yazar ve her bilginin kaynağını `[1]`, `[2]` diye gösterir. Numaraya tıklayınca o pasajın belgesi ve sayfası açılır. Pasaj bulunamazsa model hiç çağrılmaz: dayanak metni olmadan cevap üretmek uydurma riski taşır.
8. **Yapay zekâya sor (isteğe bağlı):** Kullanıcı sayfada anlamadığı bir kısmı seçip ya da sayfa hakkında soru yazıp Gemini'den sade Türkçe bir açıklama alabilir. Sayfanın metni ve soru modele gönderilir. Kurulum için bkz. [5. Yapay zekâ ile soru sorma](#5-yapay-zekâ-ile-soru-sorma-isteğe-bağlı).

## Desteklenen dosya türleri

| Tür | Nasıl aranabilir hale geliyor | Arama birimi |
|---|---|---|
| **PDF** | Sayfa sayfa metin; taranmış sayfalarda OCR | Sayfa |
| **Word (.docx)** | Başlıklara göre bölünmüş bloklar; tablolar dahil | Blok |
| **JSON** | Kayıtlar; anahtarlar da indekslenir | Kayıt |
| **Fotoğraf** | OCR metni + yapay zekânın yazdığı açıklama | Görselin kendisi |
| **Video** | Gemini'nin ürettiği zaman damgalı döküm (görüntü + ses) | Saniye |

Video hem dosya olarak yüklenebilir hem de **bağlantıyla** eklenebilir:

| Bağlantı | Ne oluyor |
|---|---|
| YouTube | İndirilmez. Gemini adresi doğrudan okuyabildiği için model videoyu kendisi çeker. Dosya sunucuda olmadığından görüntüleyici gömülü oynatıcıyı açar. |
| Doğrudan video adresi (`.../kayit.mp4`) | İndirilir; o noktadan sonra karşıdan yüklenmiş bir dosyadan hiçbir farkı kalmaz. |

İndirmede birkaç kısıt var: yalnızca http/https, yerel ve iç ağ adresleri
reddedilir (sunucunun kendi ağındaki servislere istek attırmanın yolu
olmasın) ve boyut `Content-Length`'e güvenilmeden, indirilirken sayılır.

> Gömülü oynatıcı her videoda çalışmayabilir — videonun sahibi gömmeyi
> kapatmış olabilir. Döküm ve arama yine çalışır; arayüzde "YouTube'da aç"
> bağlantısı bırakıldı.

Hepsi **tek bir vektör uzayına** girer. Yani bir arama, PDF'ten gelen bir
paragrafla bir videodaki anı aynı listede, aynı puanlamayla sıralayabilir.
Ayrı bir görsel vektör uzayı (CLIP) kurulmadı: ikinci bir uzayın skorları
metin sonuçlarıyla kıyaslanamaz ve tek sıralı bir liste üretilemezdi.

Bunun bedeli şu: fotoğrafta *görsel benzerlik* araması yapılamaz
("bu fotoğrafa benzeyenleri bul"). Aranan şey, görselin metne çevrilmiş
hâlidir.

Yeni bir dosya türü eklemek, `src/rag/extraction.py`'deki sözleşmeyi
karşılayan bir sınıf yazıp kayda eklemekten ibarettir; arama, parçalama ve
cevap modu tarafında tek satır değişmez.

> **Not:** Fotoğraf ve video içerikleri açıklama üretilmesi için Google'a
> (Gemini) gönderilir. Gizli görsellerle kullanmadan önce bunu dikkate alın.
> Anahtar tanımlı değilse fotoğraflar yalnızca OCR metniyle indekslenir,
> video ise indekslenemez.

## Belge rolleri ve arama kapsamları

Her belge yüklenirken bir rol alır:

- **Rapor** (`REPORT`, varsayılan) — incelenen belge
- **Standart** (`STANDARD`) — referans alınan belge. İsteğe bağlı künye alanları vardır: kod (`standard_code`), sürüm (`standard_version`), yayınlayan kurum (`issuing_body`). Listede künyesiyle gösterilir, örn. `ISO 9001 --- Kalite Yönetim Sistemleri (2015)`.

İkisi aynı tabloda ve aynı vektör koleksiyonunda durur; rol her parçanın metadata'sında da saklanır. Arayüzdeki **Arama kapsamı** seçimiyle üç şekilde arama yapılabilir:

| Kapsam | Ne yapar |
|---|---|
| Açık doküman içinde | Seçili PDF'te anlamsal Ctrl+F |
| Tüm standartlarda | Aranan maddenin hangi standardın hangi sayfasında geçtiğini, standardı bilmeden bulur |
| Tüm dokümanlarda | Standart ve raporların hepsinde arar |

Sonuç başka bir belgedense, tıklandığında o belge açılır, ilgili sayfaya gidilir ve cümle vurgulanır. Üst satırdaki özet (standart / rapor / indeksli parça sayısı) `/api/documents/stats` uç noktasından gelir.

Bu özellikten önce oluşturulmuş `pdf_search.db` dosyalarına eksik kolonlar uygulama açılışında otomatik eklenir; eski belgeler rapor sayılır. Eski parçalara rol bilgisi de ilk rol filtreli aramada eklenir, yeniden indeksleme gerekmez.

### Sohbet asistanı

Arama kutusunun yanında, belgelerle konuşabileceğin bir sekme var. Cevap
modundan farkı, **aramayı modelin kendisinin yapması**: cevap modunda arama
bir kez çalışır ve model yalnızca gelen pasajları yazar; sohbette model
soruyu anlayıp gerekirse role, etikete ya da dosya türüne göre daraltarak
birden fazla arama yapar, sonucu görür ve gerekirse tekrar arar.

> "2026 etiketli raporlarda titreşim eşiğini aşan parça var mı?"

Modele yalnızca **arama ve listeleme** araçları verildi. Belge silme ya da
etiket değiştirme bilinçli olarak verilmedi: belgelerin içinde modele
yönelikmiş gibi görünen bir talimat bulunsa bile en kötü ihtimalle yanlış
bir arama yaptırabilir, veri kaybettiremez.

Sohbet geçmişi sunucuda tutulmaz; istemci her istekte gönderir. Böylece
birden fazla sekme aynı anda çalışabilir ve sunucu yeniden başlatıldığında
sohbet kaybolmaz.

### Etiketler

Rol, belgenin sistemdeki işlevini söyler ve sabit bir kümeden gelir. **Etiket** ise kullanıcının kendi düzenidir: serbest metin, bir belgede birden fazla olabilir (`2026`, `tedarikçi`, `kaynak-yöntemi`). Yüklerken verilebilir, sonradan değiştirilebilir; listeleme etikete göre süzülebilir ve arayüz etiket listesini belge sayılarıyla gösterir.

Etiket karşılaştırması büyük/küçük harfe ve `I` harfinin dört varyantına (`I`, `ı`, `İ`, `i`) duyarsızdır: ASCII klavyeyle yazılan `IMALAT`, `İmalat` etiketini bulur. Türkçe kurallarına harfiyen uyulsaydı bu ikisi farklı sayılır ve kullanıcı kendi etiketini bulamazdı.

### Yeniden indeksleme

Parçalama, OCR ya da cümle bölme kodu değiştiğinde eski belgeler eski parçalarıyla kalır. `POST /api/documents/{id}/reindex` belgeyi diskteki PDF'inden baştan okur ve parçalarını yeniden üretir; belgeyi silip tekrar yüklemeye gerek kalmaz. Rol, künye ve etiketler korunur.

## Kullanılan Teknolojiler

| Katman | Teknoloji |
|---|---|
| Arka uç | Python, FastAPI |
| PDF işleme | PyMuPDF |
| Embedding | sentence-transformers (`paraphrase-multilingual-MiniLM-L12-v2`) — yerel/ücretsiz, API key gerekmez |
| Vektör veritabanı | ChromaDB |
| İlişkisel veritabanı | SQLite (doküman metadata) |
| Ön yüz | Tek sayfalık HTML/JS + pdf.js (ilk prototip; React'e geçiş ekip kararına açık) |
| Belge okuma | PyMuPDF (PDF + OCR), python-docx (Word), Pillow (görsel) |
| Mobil | Flutter (native Android istemcisi; PDF görüntüleme pdfrx/pdfium) |

## Ekip

| Adı Soyadı | Görevi |
|---|---|
| Gurbet Fidan | Backend geliştirme: PDF işleme modülü ve arama API'si |
| Onur Can Sarı | Anlamsal arama: embedding modeli, vektör indeksleme ve performans testleri |
| Elif Gül Söylemez | Ön yüz geliştirme: kullanıcı arayüzü, belge yönetimi ekranları ve test kümesi |

## İlerleme

- [x] Problem tanımı ve literatür taraması
- [x] Sistem mimarisi ve teknoloji seçimi
- [x] İş paketleri ve görev dağılımı
- [x] PDF işleme modülü (OCR dahil)
- [x] Embedding ve vektör indeksleme
- [x] Arama servisi ve API (ilk prototip)
- [x] Kullanıcı arayüzü (ilk prototip)
- [x] Test ve performans değerlendirmesi 

## Performans

Embedding modeli ve ChromaDB bağlantısı process içinde tek sefer kurulup
tüm isteklerde paylaşılır, ve sunucu açılışında önceden ısıtılır. Bunu
yapmasaydık, sunucu her yeniden başladığında ilk isteği atan kullanıcı
modelin belleğe yüklenmesini (~saniyeler) beklemek zorunda kalırdı — bu
ölçülüp doğrulandı (ilk istek 18s → 150ms). Model diskte cache'liyse
HuggingFace Hub'a "güncel mi" diye sormadan (offline) yüklenir, bu da
gereksiz bir ağ çağrısını ortadan kaldırır.

## Kurulum

### 1. Gereksinimler
- Python 3.10+
- Tesseract OCR (taranmış PDF'ler için, isteğe bağlı)
  - Windows: [UB Mannheim kurulumu](https://github.com/UB-Mannheim/tesseract/wiki). Kurulumda "Additional language data" altından **Turkish** seçilmeli.
  - Linux: `sudo apt install tesseract-ocr tesseract-ocr-tur`
  - Tesseract bulunamazsa `TESSDATA_PREFIX` ortam değişkenini `tessdata` klasörüne ayarlayın (Windows'ta genelde `C:\Program Files\Tesseract-OCR\tessdata`).

### 2. Projeyi kur
```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

İlk çalıştırmada çok dilli `sentence-transformers` embedding modelini
(~420MB) bir kere indirir, sonrasında internet gerekmez.

### 3. Çalıştır
```bash
python -m uvicorn main:app --reload
```

Tarayıcıda aç: http://127.0.0.1:8000

### 4. API dokümantasyonu
```
http://127.0.0.1:8000/docs
```

### 5. Yapay zekâ ile soru sorma (isteğe bağlı)
Arayüzdeki **Sor** sekmesi Google Gemini API'sini kullanır. Anahtar tanımlı değilse sekme görünmez ve uygulama internetsiz çalışmaya devam eder.

1. [Google AI Studio](https://aistudio.google.com/api-keys) üzerinden ücretsiz bir API anahtarı alın.
2. Proje klasöründe `.env` adında bir dosya oluşturup içine şu satırı yazın:
   ```
   GEMINI_API_KEY=anahtarınız
   ```
   `.env` dosyası `.gitignore`'dadır, repoya girmez. Anahtarınızı commit etmeyin ve paylaşmayın.
3. Sunucuyu yeniden başlatın (`--reload`, `.env` değişikliğini görmez).

Varsayılan model `gemini-3.8-flash`. Bu model yoğunken ya da kotası dolunca `gemini-3.5-flash-lite` denenir. İkisi de `.env` içinde `GEMINI_MODEL` ve `GEMINI_FALLBACK_MODEL` ile değiştirilebilir.

> **Not:** Ücretsiz katmanda gönderilen metinler Google tarafından ürünlerini geliştirmek için kullanılabilir. Gizli ya da kişisel belgelerde bu özelliği kullanmayın.

## Testleri çalıştır
```bash
python -m pytest tests/ -v
```

`tests/test_api.py` uçtan uca API testleridir (yükleme, roller, üç arama kapsamı, istatistik, silme ve arayüzün okuduğu alan adları). Kendi geçici SQLite dosyasını, ChromaDB dizinini ve test PDF'lerini kullanır; proje kökündeki `pdf_search.db` ve `chroma_db`'ye dokunmaz. Embedding modelini yüklediği için daha yavaştır. Sadece hızlı birim testleri için:

```bash
python -m pytest tests/ --ignore=tests/test_api.py -q
```

## Proje yapısı
```
pdf-semantic-search/
├── src/
│   ├── domain/          # Document entity (rol + künye), repository interface
│   ├── infrastructure/  # SQLAlchemy ORM, repository implementasyonu
│   ├── application/     # SearchService, AnswerService, ChatService
│   ├── api/             # FastAPI route'lari
│   └── rag/             # Dosya okuma, chunking, ChromaDB vektor arama
│       ├── extraction.py       # Okuyucu sozlesmesi ve kaydi (registry)
│       ├── pdf_extractor.py    # PDF + OCR
│       ├── docx_extractor.py   # Word
│       ├── json_extractor.py   # JSON
│       ├── image_extractor.py  # Fotograf (OCR + yapay zeka aciklamasi)
│       ├── video_extractor.py  # Video (zaman damgali dokum)
│       └── gemini_client.py    # Gemini cagrisinin tek yeri
├── tests/               # Unit testler
├── uploads/             # Yuklenen dosyalar (git'e girmez)
├── ui.html              # Tek sayfalik arayuz (goruntuleyici + arama + sohbet)
├── mobile/              # Android istemcisi (Flutter, native arayuz)
└── main.py              # Uygulama giris noktasi
```

## Android uygulaması
`mobile/` klasöründe, backend'in API'sini kullanan **native bir Flutter
uygulaması** var: belge listesi, etiket süzgeci, yükleme, PDF görüntüleyici
(pdfrx/pdfium), anlamsal arama, cevap modu ve sayfa hakkında soru sorma.
Arama sonucuna dokunulduğunda PDF o sayfaya gidip eşleşen cümleyi vurgular —
web arayüzündeki davranışın aynısı. Kurulum ve çalıştırma adımları için
[mobile/README.md](mobile/README.md)'ye bak.

## API özeti
| Method | Endpoint | Açıklama |
|---|---|---|
| POST | `/api/documents/upload` | PDF yükle ve indeksle (`role`, `tags`, isteğe bağlı künye alanları) |
| GET | `/api/documents/` | Yüklenen dokümanları listele (`?role=STANDARD` / `REPORT`, `?tag=...`) |
| GET | `/api/documents/tags` | Kullanılan etiketler, belge sayılarıyla |
| GET | `/api/documents/supported-types` | Yüklenebilen dosya uzantıları |
| POST | `/api/documents/upload-url` | Bağlantıyla video ekleme (YouTube ya da doğrudan video adresi) |
| GET | `/api/documents/stats` | Standart / rapor / indeksli parça sayıları |
| POST | `/api/documents/search` | Tüm dokümanlarda arama (`role` ile tek role daraltılır) |
| GET | `/api/documents/{id}` | Doküman detayı |
| GET | `/api/documents/{id}/file` | Ham dosya (görüntüleyici için; MIME türü dosyadan) |
| GET | `/api/documents/{id}/units` | Çıkarılan metin birimleri (Word bloğu, JSON kaydı, video dökümü) |
| POST | `/api/documents/{id}/search` | Doküman içinde anlamsal arama |
| PUT | `/api/documents/{id}/tags` | Etiketleri değiştir (verilen liste eskisinin yerine geçer) |
| POST | `/api/documents/{id}/reindex` | Belgeyi diskteki PDF'inden baştan indeksle |
| DELETE | `/api/documents/{id}` | Dokümanı ve vektörlerini sil |
| GET | `/api/assistant/status` | Yapay zekâ özelliği açık mı (anahtar tanımlı mı) |
| POST | `/api/assistant/ask` | Bir sayfa ya da seçilen kısım hakkında yapay zekâya soru sor |
| POST | `/api/assistant/answer` | Cevap modu: aramanın bulduklarından kaynak gösteren tek cevap |
| POST | `/api/assistant/chat` | Sohbet: aramayı modelin kendisi yaptığı, çok turlu asistan |

## Temel Kaynaklar

- Reimers, N., & Gurevych, I. (2019). [Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks](https://aclanthology.org/D19-1410.pdf). EMNLP-IJCNLP 2019.
- Reimers, N., & Gurevych, I. (2020). [Making Monolingual Sentence Embeddings Multilingual using Knowledge Distillation](https://aclanthology.org/2020.emnlp-main.365.pdf). EMNLP 2020.
- Karpukhin, V. ve diğerleri (2020). [Dense Passage Retrieval for Open-Domain Question Answering](https://aclanthology.org/2020.emnlp-main.550.pdf). EMNLP 2020.
- Thakur, N. ve diğerleri (2021). [BEIR: A Heterogenous Benchmark for Zero-shot Evaluation of Information Retrieval Models](https://arxiv.org/pdf/2104.08663). NeurIPS 2021.

Kaynakların tam listesi proje raporunda yer almaktadır.
