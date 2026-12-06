import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:pdf_semantic_search_mobile/api/api_client.dart';
import 'package:pdf_semantic_search_mobile/api/models.dart';
import 'package:pdf_semantic_search_mobile/app_scope.dart';
import 'package:pdf_semantic_search_mobile/screens/viewer_screen.dart';

/// Goruntuleyicinin PDF disi bicimleri gercekten cizdigini dogrular.
///
/// Gecmis hata: birimleri yukleyen hazirlik `initState` icinde cagriliyordu.
/// Oradaki `_api` ifadesi `AppScope.of(context)` cagirir ve Flutter,
/// initState tamamlanmadan bir InheritedWidget'a bagimlilik kurulmasina
/// izin vermez. Istek hic gitmedigi icin ekran sonsuza kadar donen carkta
/// kaliyordu. Ne analiz ne de birim testleri bunu yakalar: yalnizca ekran
/// gercekten kuruldugunda ortaya cikar.
void main() {
  late List<String> istenenYollar;

  /// Istenen birimleri donduren sahte bir sunucu.
  ApiClient sahteIstemci(List<Map<String, Object>> birimler) {
    istenenYollar = [];
    return ApiClient(
      baseUrlProvider: () => 'http://test:8000',
      httpClient: MockClient((request) async {
        istenenYollar.add(request.url.path);
        if (request.url.path.endsWith('/units')) {
          return http.Response(
            jsonEncode(birimler),
            200,
            headers: {'content-type': 'application/json'},
          );
        }
        // Goruntuleyici acilista asistan durumunu da soruyor.
        return http.Response(
          jsonEncode({'enabled': false}),
          200,
          headers: {'content-type': 'application/json'},
        );
      }),
    );
  }

  Future<void> ekrandaAc(
    WidgetTester tester,
    MediaType tur,
    List<Map<String, Object>> birimler,
  ) async {
    final api = sahteIstemci(birimler);
    await tester.pumpWidget(
      AppScope(
        api: api,
        backendUrl: 'http://test:8000',
        onBackendUrlChanged: (_) async {},
        child: MaterialApp(
          home: ViewerScreen(
            document: Document(
              id: 1,
              title: 'Deneme',
              displayName: 'Deneme',
              role: DocumentRole.report,
              status: 'COMPLETED',
              totalPages: birimler.length,
              chunkCount: birimler.length,
              fileSizeKb: 10,
              tags: const [],
              mediaType: tur,
            ),
          ),
        ),
      ),
    );
    // PDF'te pdfrx'in yukleme animasyonu test ortaminda (pdfium yok) hic
    // durmaz, bu yuzden pumpAndSettle kilitlenir; orada sabit sayida kare
    // cizmek yeterli.
    if (tur == MediaType.pdf) {
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
    } else {
      await tester.pumpAndSettle();
    }
  }

  testWidgets('Word belgesinde birimler cizilir, cark donup kalmaz',
      (tester) async {
    await ekrandaAc(tester, MediaType.docx, [
      {'number': 1, 'locator': 'Blok 1', 'text': 'Kaynak agzi temizlenir.'},
      {'number': 2, 'locator': 'Blok 2', 'text': 'Isil islem uygulanir.'},
    ]);

    expect(find.byType(CircularProgressIndicator), findsNothing);
    expect(find.text('Blok 1'), findsOneWidget);
    expect(find.text('Kaynak agzi temizlenir.'), findsOneWidget);
  });

  testWidgets('JSON belgesinde kayitlar cizilir', (tester) async {
    await ekrandaAc(tester, MediaType.json, [
      {'number': 1, 'locator': 'Kayit 1', 'text': 'eksen_x: 4.8'},
    ]);

    expect(find.text('Kayit 1'), findsOneWidget);
    expect(find.text('eksen_x: 4.8'), findsOneWidget);
  });

  testWidgets('metin cikmayan belgede aciklayici mesaj gosterilir',
      (tester) async {
    await ekrandaAc(tester, MediaType.docx, const []);

    expect(find.byType(CircularProgressIndicator), findsNothing);
    expect(find.textContaining('metin çıkarılamadı'), findsOneWidget);
  });

  testWidgets('PDF goruntuleyici birim ucunu cagirmaz', (tester) async {
    // PDF'in sayfalari pdfrx tarafindan ciziliyor. Birim istegi atilsaydi
    // her PDF acilisinda sunucuda bosuna bir cikarma islemi calisirdi.
    await ekrandaAc(tester, MediaType.pdf, const []);

    expect(istenenYollar.where((y) => y.endsWith('/units')), isEmpty);
  });

  testWidgets('Word goruntuleyici birim ucunu cagirir', (tester) async {
    await ekrandaAc(tester, MediaType.docx, const []);

    expect(istenenYollar.where((y) => y.endsWith('/units')), isNotEmpty);
  });
}
