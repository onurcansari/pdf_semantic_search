import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:pdf_semantic_search_mobile/api/api_client.dart';
import 'package:pdf_semantic_search_mobile/screens/home_shell.dart';
import 'package:pdf_semantic_search_mobile/app_scope.dart';

/// Ana gezinme: arama belge acmadan ulasilabilir olmali.
///
/// Gecmis durum: ana ekran belge listesiydi ve arama yalnizca bir belge
/// acildiktan sonra, goruntuleyicinin icindeki panelden yapilabiliyordu.
/// Yani uygulamanin asil isi iki dokunus geridey di ve "tum belgelerde
/// ara" icin once rastgele bir belge acmak gerekiyordu. Bu testler o
/// yapinin geri gelmedigini dogruluyor.
void main() {
  late List<String> istenenYollar;
  late List<Map<String, Object?>> gonderilenGovdeler;

  ApiClient sahteIstemci({
    bool cevapDusur = false,
    bool bozukArama = false,
  }) {
    istenenYollar = [];
    gonderilenGovdeler = [];
    return ApiClient(
      baseUrlProvider: () => 'http://test:8000',
      httpClient: MockClient((request) async {
        istenenYollar.add(request.url.path);
        if (request.body.isNotEmpty) {
          gonderilenGovdeler.add(
            jsonDecode(request.body) as Map<String, Object?>,
          );
        }
        if (cevapDusur && request.url.path.endsWith('/answer')) {
          return http.Response(
            jsonEncode({'detail': 'Gemini projesinin kredisi bitmiş.'}),
            502,
            headers: {'content-type': 'application/json'},
          );
        }
        Object govde;
        if (request.url.path.endsWith('/search')) {
          govde = [
            {
              // Bozuk senaryoda chunk_id sayi geliyor: sunucuda metin.
              'chunk_id': bozukArama ? 1 : 'belge7_parca1',
              'document_id': 7,
              'document_title': 'Saha Kaydi',
              'role': 'REPORT',
              'page': 45,
              'similarity': 0.71,
              'text': 'Kanat yuzeyinde korozyon goruluyor.',
              'highlight': 'Kanat yuzeyinde korozyon goruluyor.',
              'locator': '00:45',
              'media_type': 'VIDEO',
            },
          ];
        } else if (request.url.path.endsWith('/stats')) {
          govde = {
            'standard_count': 0,
            'report_count': 0,
            'indexed_chunk_count': 0,
          };
        } else if (request.url.path.endsWith('/assistant/status')) {
          // Cevap dugmesi yalnizca asistan acikken gorunur.
          govde = {'enabled': cevapDusur};
        } else if (request.url.path.endsWith('/supported-types')) {
          govde = {
            'extensions': ['.pdf', '.docx', '.json', '.png', '.mp4'],
          };
        } else {
          govde = [];
        }
        return http.Response(
          jsonEncode(govde),
          200,
          headers: {'content-type': 'application/json'},
        );
      }),
    );
  }

  Future<void> kabuguAc(
    WidgetTester tester, {
    bool cevapDusur = false,
    bool bozukArama = false,
  }) async {
    await tester.pumpWidget(
      AppScope(
        api: sahteIstemci(cevapDusur: cevapDusur, bozukArama: bozukArama),
        backendUrl: 'http://test:8000',
        onBackendUrlChanged: (_) async {},
        child: const MaterialApp(home: HomeShell()),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
  }

  testWidgets('acilista arama ekrani gelir', (tester) async {
    await kabuguAc(tester);

    // Arama kutusu ilk ekranda, hicbir belge acilmadan gorunur olmali.
    expect(find.text('Ne arıyorsun?'), findsOneWidget);
  });

  testWidgets('uc bolum de alt gezinmede var', (tester) async {
    await kabuguAc(tester);

    expect(find.byType(NavigationBar), findsOneWidget);
    for (final ad in ['Ara', 'Belgeler', 'Sohbet']) {
      expect(find.text(ad), findsWidgets, reason: '$ad bolumu yok');
    }
  });

  testWidgets('belge acmadan tum belgelerde arama yapilir', (tester) async {
    await kabuguAc(tester);

    await tester.enterText(find.byType(TextField).first, 'korozyon');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));

    // Belgeye ozel uc degil, koleksiyon ucu cagrilmali.
    expect(
      istenenYollar.any((y) => y == '/api/documents/search'),
      isTrue,
      reason: 'genel arama ucu cagrilmadi: $istenenYollar',
    );

    // Sonuc videodan geliyor: etiket "Sayfa 45" degil "00:45" olmali.
    expect(find.text('00:45'), findsOneWidget);
    expect(find.textContaining('Sayfa'), findsNothing);
  });

  testWidgets('cevap uretme dusunce arama sonuclari durur', (tester) async {
    // Gecmis hata: hata mesaji butun govdenin yerine geciyordu. Yapay zeka
    // kotasi bitince gecerli arama sonuclari da ekrandan siliniyordu;
    // kullanici isteğe bagli bir ozellik yuzunden elindekini kaybediyordu.
    await kabuguAc(tester, cevapDusur: true);

    await tester.enterText(find.byType(TextField).first, 'korozyon');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('00:45'), findsOneWidget, reason: 'arama calismadi');

    await tester.tap(find.text('Bunun yerine cevap üret'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));

    // Hata gorunur olmali ama sonuclar da yerinde kalmali.
    expect(find.textContaining('kredisi'), findsOneWidget);
    expect(find.text('00:45'), findsOneWidget, reason: 'sonuclar silindi');
  });

  testWidgets('bozuk yanit sonsuz carka birakmaz', (tester) async {
    // Gecmis hata: ekranlar yalnizca ApiException yakaliyordu. Sunucu bir
    // alani beklenmedik tipte dondurunce TypeError firliyor, catch blogu
    // atlaniyor ve yukleme gostergesi hic kapanmiyordu.
    await kabuguAc(tester, bozukArama: true);

    await tester.enterText(find.byType(TextField).first, 'korozyon');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.byType(CircularProgressIndicator), findsNothing);
    expect(find.textContaining('beklenen biçimde değil'), findsOneWidget);
  });

  testWidgets('suzgec secilmeden gonderilmez', (tester) async {
    await kabuguAc(tester);

    await tester.enterText(find.byType(TextField).first, 'korozyon');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));

    // Bos suzgec gondermek sunucuda "hicbir seye uyma" anlamina gelebilirdi.
    final govde = gonderilenGovdeler.last;
    expect(govde.containsKey('tag'), isFalse);
    expect(govde.containsKey('media_type'), isFalse);
  });
}
