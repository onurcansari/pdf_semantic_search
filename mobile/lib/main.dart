import 'package:flutter/material.dart';
import 'package:pdfrx/pdfrx.dart';

import 'api/api_client.dart';
import 'app_scope.dart';
import 'screens/documents_screen.dart';
import 'settings.dart';

Future<void> main() async {
  // pdfium'u (PDF motoru) hazirlar. Belge acilirken kendisi de cagriliyor
  // ama burada bir kez yapmak ilk PDF'in acilisini hizlandirir.
  await pdfrxFlutterInitialize();
  runApp(const PdfSearchApp());
}

class PdfSearchApp extends StatefulWidget {
  const PdfSearchApp({super.key});

  @override
  State<PdfSearchApp> createState() => _PdfSearchAppState();
}

class _PdfSearchAppState extends State<PdfSearchApp> {
  // Adres, istemci kurulurken sabitlenmez: Ayarlar'dan degistirildiginde
  // istemcinin yeniden kurulmasi gerekmesin diye her istekte okunuyor.
  String _backendUrl = Settings.defaultBackendUrl;
  late final ApiClient _api = ApiClient(baseUrlProvider: () => _backendUrl);
  bool _loaded = false;

  @override
  void initState() {
    super.initState();
    _loadSettings();
  }

  Future<void> _loadSettings() async {
    final url = await Settings.loadBackendUrl();
    if (!mounted) return;
    setState(() {
      _backendUrl = url;
      _loaded = true;
    });
  }

  Future<void> _changeBackendUrl(String url) async {
    final normalized = Settings.normalizeUrl(url);
    await Settings.saveBackendUrl(normalized);
    if (!mounted) return;
    setState(() => _backendUrl = normalized);
  }

  @override
  void dispose() {
    _api.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    const seed = Color(0xFF2563EB);
    // AppScope, MaterialApp'in USTUNDE olmali: Navigator.push ile acilan
    // rotalar MaterialApp'in Navigator'i tarafindan kurulur ve agacta
    // MaterialApp'in altindadir. AppScope yalnizca `home`u sarsaydi,
    // acilan ekranlar (goruntuleyici, ayarlar) onu bulamaz ve
    // "AppScope bulunamadi" hatasiyla coker.
    return AppScope(
      api: _api,
      backendUrl: _backendUrl,
      onBackendUrlChanged: _changeBackendUrl,
      child: MaterialApp(
        title: 'PDF Anlamsal Arama',
        debugShowCheckedModeBanner: false,
        theme: ThemeData(useMaterial3: true, colorSchemeSeed: seed),
        darkTheme: ThemeData(
          useMaterial3: true,
          colorSchemeSeed: seed,
          brightness: Brightness.dark,
        ),
        // Ayarlar okunmadan liste istenirse istek varsayilan adrese gider ve
        // kullanici kendi kaydettigi sunucu yerine hata gorur.
        home: _loaded
            ? const DocumentsScreen()
            : const Scaffold(body: Center(child: CircularProgressIndicator())),
      ),
    );
  }
}
