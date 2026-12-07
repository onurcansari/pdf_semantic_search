import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:pdf_semantic_search_mobile/api/api_client.dart';
import 'package:pdf_semantic_search_mobile/api/models.dart';

/// Sunucu beklenmedik bir yanit dondurdugunde ne oluyor.
///
/// Ekranlar yalnizca [ApiException] yakaliyor. Bir alan beklenmedik
/// tipte geldiginde `TypeError` firliyordu; bu ekranlarin catch
/// bloklarina dusmuyor, yukleme gostergesi hic kapanmiyor ve ekran
/// kalici olarak carkta kaliyordu. Yanlis bicim her zaman
/// [ApiException] olmali.
void main() {
  ApiClient istemci(Object govde, {int durum = 200}) => ApiClient(
        baseUrlProvider: () => 'http://test:8000',
        httpClient: MockClient((_) async => http.Response(
              govde is String ? govde : jsonEncode(govde),
              durum,
              headers: {'content-type': 'application/json'},
            )),
      );

  test('alan yanlis tipte gelirse ApiException olur', () async {
    // chunk_id sunucuda metin; sayi gelirse eskiden TypeError firliyordu.
    final api = istemci([
      {
        'chunk_id': 1,
        'document_id': 7,
        'document_title': 'Deneme',
        'role': 'REPORT',
        'page': 1,
        'similarity': 0.5,
        'text': 'metin',
      }
    ]);

    expect(
      () => api.search(query: 'x', scope: SearchScope.all),
      throwsA(isA<ApiException>()),
    );
  });

  test('liste yerine nesne gelirse ApiException olur', () async {
    final api = istemci({'beklenmedik': true});
    expect(
      () => api.listDocuments(),
      throwsA(isA<ApiException>()),
    );
  });

  test('gecersiz JSON govde ApiException olur', () async {
    final api = istemci('bu JSON degil');
    expect(
      () => api.listDocuments(),
      throwsA(isA<ApiException>()),
    );
  });

  test('hata mesaji kullaniciya gosterilebilir', () async {
    final api = istemci([
      {'chunk_id': 1, 'document_id': 1, 'page': 1, 'similarity': 0.1}
    ]);
    try {
      await api.search(query: 'x', scope: SearchScope.all);
      fail('hata bekleniyordu');
    } on ApiException catch (e) {
      // Ham Dart hatasi degil, Turkce bir aciklama ile baslamali.
      expect(e.message, startsWith('Sunucu yanıtı beklenen biçimde değil'));
    }
  });
}
