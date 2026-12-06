# Semantic Search — Android (Flutter)

Ana projenin backend'ini kullanan **native bir Flutter uygulamasi**. Web
arayuzunun (`ui.html`) yaptigi her seyi telefonda yapar: belge listeleme ve
etiketleme, dosya yukleme, anlamsal arama, arama sonucuna dokununca ilgili
yere gitme, cevap modu, sohbet ve sayfa hakkinda yapay zekaya soru sorma.

WebView degil: PDF `pdfrx` (pdfium) ile dogrudan render edilir, arayuz
Material 3 widget'laridir. Uygulama backend ile yalnizca HTTP/JSON uzerinden
konusur, yani sunucu tarafinda mobile ozel bir kod yoktur.

## Desteklenen dosya turleri

Goruntuleyici belgenin turune gore dallanir:

| Tur | Nasil gosterilir | Sonuca dokununca |
|---|---|---|
| **PDF** | pdfrx (pdfium) | Sayfaya gider, cumleyi vurgular |
| **Word / JSON** | Sunucudan gelen metin birimleri listesi | Ilgili blok one cikar |
| **Fotograf** | `InteractiveViewer` (yakinlastirilabilir) + aranabilir metni | Tek birim var, gidilecek yer yok |
| **Video (yuklenen)** | `video_player` + zaman damgali dokum | Videonun o anina atlar |
| **Video (baglanti)** | Gomulu YouTube oynaticisi (WebView) + dokum | Oynaticiyi o saniyeden baslatir |

Birim etiketi ("Sayfa 4", "Blok 2", "02:15") sunucuda uretilir; uygulama
hesaplamaz, yoksa ayni mantik web ve mobilde iki kez yazilmis olurdu. Ayni
sekilde yuklenebilir uzantilar da sunucudan (`/supported-types`) gelir:
uygulama kendi listesini tutsaydi sunucuya yeni bir bicim eklendiginde
telefon guncellenene kadar o bicim yuklenemezdi.

Sunucudan gelen `page` alani her turde **birim numarasidir**: PDF'te sayfa,
Word'de blok, videoda baslangic saniyesi. Bu yuzden "sonuca git" tek bir
alanla butun turlerde calisir.

## Hizli baslangic (emulator)

```bash
# 1) Backend'i baslat (ana proje klasorunde, mobile/ degil)
venv\Scripts\python.exe -m uvicorn main:app --port 8000

# 2) Uygulamayi calistir (bu klasorde)
flutter pub get
flutter run
```

Emulator icin backend'i `0.0.0.0`'a acmaya **gerek yok**: uygulamanin
varsayilan adresi olan `10.0.2.2`, emulator'un kendisini calistiran
bilgisayarin `127.0.0.1`'ine ulasmak icin kullandigi ozel adrestir.

## Gercek telefonda

`10.0.2.2` yalnizca emulator'de gecerlidir. Telefonda:

1. Backend'i ag uzerinden erisilebilir baslat:
   `venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000`
   (`--host 0.0.0.0` sunucuyu yerel agindaki herkese acar; guvendigin bir
   agda yap, is bitince kapat.)
2. Bilgisayarinin yerel IP'sini ogren (`ipconfig` → IPv4 Address, orn.
   `192.168.1.23`); telefon ve bilgisayar ayni WiFi'de olmali.
3. Uygulamada sag ustteki disli ikonuna dokun, adresi
   `http://192.168.1.23:8000` yap ve kaydet. Adres cihazda saklanir.

Windows'ta ilk denemede baglanti kurulmazsa engel genellikle Windows
Guvenlik Duvari'dir: Python'a ozel aglarda gelen baglanti izni ver.

## Gereksinimler

| | |
|---|---|
| Flutter | 3.47+ (gelistirilip test edildigi surum 3.47.9, Dart 3.13.7) |
| Android | minSdk 21, compileSdk 36 |
| Backend | Ayni makinede ya da ayni agda calisiyor olmali |

`compileSdk = 36` `android/app/build.gradle.kts` icinde **acikca** yazilidir:
Flutter'in varsayilani 34, ancak `flutter_plugin_android_lifecycle` en az 36
ister ve AAR metadata kontrolu derlemeyi durdurur.

## Yapi

```
lib/
├── main.dart                     # Uygulama kokü, backend adresi durumu
├── app_scope.dart                # ApiClient'i agacta paylasan InheritedWidget
├── settings.dart                 # Backend adresini oku/yaz, adresi normalize et
├── api/
│   ├── api_client.dart           # Tum HTTP cagrilari, hata ve zaman asimi yonetimi
│   └── models.dart               # Document, SearchHit, AnswerResult, TagSummary...
├── screens/
│   ├── documents_screen.dart     # Role gore grupli liste, etiket suzgeci, yukleme
│   ├── chat_screen.dart          # Aramayi kendisi yapan asistanla sohbet
│   └── viewer_screen.dart        # Tur bazli goruntuleyici + arama paneli
└── widgets/
    ├── upload_sheet.dart         # Rol, baslik, kunye ve etiket girisi
    ├── tag_editor_dialog.dart    # Etiket duzenleme
    ├── answer_view.dart          # Cevap karti + AnswerBody (sohbet de kullanir)
    └── ask_sheet.dart            # Acik sayfa hakkinda soru sor
```

`AppScope` widget agacinda `MaterialApp`'in **ustunde** durur. Altinda
dursaydi `Navigator.push` ile acilan ekranlar (goruntuleyici, ayarlar) onu
goremez ve coker; `test/app_scope_test.dart` bu durumu test eder.

## Testler

```bash
flutter test      # 55 test
dart analyze      # uyari birikmesin diye temiz tutuluyor
```

Testler agi gercekten kullanmaz: `api_client_test.dart`, `package:http`'nin
`MockClient`'i ile sahte yanitlar verir. Boylece CI'da backend calistirmaya
gerek kalmaz. Ayni testler GitHub Actions'taki `mobil` isinde kosar.

## Bilinen sinirlar

- Yalnizca Android hedefi uretildi. iOS icin `flutter create --platforms=ios .`
  yeterli olur, ancak denenmedi.
- Backend HTTP konusur, bu yuzden manifest'te `usesCleartextTraffic="true"`
  var. Sunucu bir gun HTTPS'e gecerse bu satir kaldirilmalidir.
- Cevap modu, sohbet ve "yapay zekaya sor" yalnizca sunucuda
  `GEMINI_API_KEY` tanimliysa gorunur; tanimli degilse uygulama ilgili
  dugmeleri gizler. Video indeksleme de ayni anahtara bagli.
- Word, JSON ve video icin belgenin **bicimli** hali degil, cikarilan metin
  gosterilir: tablolar " | " ile ayrilmis satirlara, JSON ise
  `anahtar: deger` satirlarina doner. Amac okuma degil, arananin nerede
  gectigini gostermek.
- Videoda dokum bolum bolum listelenir; alt yazi olarak video uzerine
  bindirilmez.
- Baglantiyla eklenen videolarda gomulu oynatici her zaman calismaz:
  videonun sahibi gommeyi kapatmis olabilir, ya da cihazda YouTube'un
  bekledigi oynatma bilesenleri bulunmayabilir (Android emulatorunde
  boyle: "Error 152/153"). Dokum ve arama yine calisir; "YouTube'da ac"
  dugmesi videoyu uygulamada acar. Gercek bir cihazda denenmedi.
