import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:pdf_semantic_search_mobile/api/api_client.dart';
import 'package:pdf_semantic_search_mobile/api/models.dart';

/// Gercek ag kullanilmaz: sahte bir http istemcisiyle istegin dogru yola,
/// dogru govdeyle gittigi ve hatalarin kullaniciya gosterilebilir mesaja
/// cevrildigi dogrulanir.
void main() {
  late List<http.Request> istekler;

  ApiClient clientWith(
    Future<http.Response> Function(http.Request request) handler, {
    String baseUrl = 'http://test:8000',
  }) {
    istekler = [];
    return ApiClient(
      baseUrlProvider: () => baseUrl,
      httpClient: MockClient((request) {
        istekler.add(request);
        return handler(request);
      }),
    );
  }

  http.Response json(Object body, {int status = 200}) {
    return http.Response(
      jsonEncode(body),
      status,
      headers: {'content-type': 'application/json'},
    );
  }

  group('adres kurma', () {
    test('sondaki slash yinelenmez', () async {
      final api =
          clientWith((_) async => json([]), baseUrl: 'http://test:8000/');
      await api.listDocuments();
      expect(istekler.single.url.toString(), 'http://test:8000/api/documents/');
    });

    test('PDF adresi belge numarasini icerir', () {
      final api = clientWith((_) async => json([]));
      expect(
        api.documentFileUri(7).toString(),
        'http://test:8000/api/documents/7/file',
      );
    });
  });

  group('listeleme', () {
    test('etiket ve rol sorgu parametresi olarak gider', () async {
      final api = clientWith((_) async => json([]));
      await api.listDocuments(role: DocumentRole.standard, tag: 'kaynak');

      final url = istekler.single.url;
      expect(url.queryParameters['role'], 'STANDARD');
      expect(url.queryParameters['tag'], 'kaynak');
    });

    test('bos etiket parametre olarak gonderilmez', () async {
      final api = clientWith((_) async => json([]));
      await api.listDocuments(tag: '');
      expect(istekler.single.url.queryParameters, isEmpty);
    });

    test('belgeler cozulur', () async {
      final api = clientWith((_) async => json([
            {
              'id': 1,
              'title': 'Rapor',
              'role': 'REPORT',
              'tags': ['a']
            },
          ]));
      final docs = await api.listDocuments();

      expect(docs, hasLength(1));
      expect(docs.single.tags, ['a']);
    });
  });

  group('arama', () {
    test('belge kapsami belge ucuna gider', () async {
      final api = clientWith((_) async => json([]));
      await api.search(
          query: 'bakim', scope: SearchScope.document, documentId: 4);

      expect(istekler.single.url.path, '/api/documents/4/search');
      expect(jsonDecode(istekler.single.body)['query'], 'bakim');
    });

    test('standart kapsami korpus ucuna rol ile gider', () async {
      final api = clientWith((_) async => json([]));
      await api.search(query: 'bakim', scope: SearchScope.standards);

      expect(istekler.single.url.path, '/api/documents/search');
      expect(jsonDecode(istekler.single.body)['role'], 'STANDARD');
    });

    test('tum belgeler kapsaminda rol bos gider', () async {
      final api = clientWith((_) async => json([]));
      await api.search(query: 'bakim', scope: SearchScope.all);

      expect(jsonDecode(istekler.single.body)['role'], isNull);
    });

    test('belge kapsaminda belge yoksa anlasilir hata', () async {
      final api = clientWith((_) async => json([]));
      expect(
        () => api.search(query: 'x', scope: SearchScope.document),
        throwsA(isA<ApiException>()),
      );
    });
  });

  group('cevap modu', () {
    test('cevap ve kaynaklar cozulur', () async {
      final api = clientWith((_) async => json({
            'query': 'bakim',
            'found': true,
            'answer': 'Her 500 saatte bir [1].',
            'sources': [
              {
                'number': 1,
                'chunk_id': 'c1',
                'document_id': 1,
                'document_title': 'Rapor',
                'role': 'REPORT',
                'page': 3,
                'similarity': 0.9,
                'text': 'metin',
                'highlight': 'cumle',
              },
            ],
          }));
      final sonuc = await api.answer(query: 'bakim', scope: SearchScope.all);

      expect(sonuc.found, isTrue);
      expect(sonuc.sources.single.page, 3);
    });

    test('yapay zeka kapaliysa sunucunun mesaji gosterilir', () async {
      final api = clientWith(
        (_) async =>
            json({'detail': 'Yapay zekâ özelliği kapalı.'}, status: 503),
      );

      expect(
        () => api.answer(query: 'x', scope: SearchScope.all),
        throwsA(
          isA<ApiException>()
              .having((e) => e.message, 'message', contains('kapalı'))
              .having((e) => e.statusCode, 'statusCode', 503),
        ),
      );
    });

    test('durum ucu yoksa ozellik kapali sayilir', () async {
      // Eski bir sunucuda /api/assistant/status hic yok.
      final api =
          clientWith((_) async => json({'detail': 'Not Found'}, status: 404));
      expect(await api.assistantEnabled(), isFalse);
    });
  });

  group('belge islemleri', () {
    test('etiketler PUT ile gonderilir', () async {
      final api = clientWith((_) async => json({
            'id': 1,
            'tags': ['x']
          }));
      await api.setTags(1, ['x']);

      expect(istekler.single.method, 'PUT');
      expect(istekler.single.url.path, '/api/documents/1/tags');
      expect(jsonDecode(istekler.single.body)['tags'], ['x']);
    });

    test('yeniden indeksleme POST ile gonderilir', () async {
      final api = clientWith((_) async => json({'id': 1}));
      await api.reindexDocument(1);

      expect(istekler.single.method, 'POST');
      expect(istekler.single.url.path, '/api/documents/1/reindex');
    });

    test('silme DELETE ile gonderilir', () async {
      final api = clientWith((_) async => http.Response('', 204));
      await api.deleteDocument(2);

      expect(istekler.single.method, 'DELETE');
      expect(istekler.single.url.path, '/api/documents/2');
    });
  });

  group('hatalar', () {
    test('sunucunun detail mesaji kullaniciya gecer', () async {
      final api = clientWith(
        (_) async => json({'detail': 'Dokuman bulunamadi.'}, status: 404),
      );

      expect(
        () => api.getDocument(9),
        throwsA(isA<ApiException>()
            .having((e) => e.message, 'message', 'Dokuman bulunamadi.')),
      );
    });

    test('detail yoksa durum kodlu genel mesaj', () async {
      final api = clientWith((_) async => http.Response('bozuk', 500));

      expect(
        () => api.getStats(),
        throwsA(isA<ApiException>()
            .having((e) => e.message, 'message', contains('500'))),
      );
    });

    test('Turkce karakterler UTF-8 olarak cozulur', () async {
      // http paketi content-type'da charset yoksa latin-1 varsayar; istemci
      // bunu elle UTF-8 cozdugu icin "ı", "ş" gibi harfler bozulmamali.
      final api = clientWith(
        (_) async => http.Response.bytes(
          utf8.encode(
              jsonEncode({'detail': 'Sayfa bulunamadı. İşlem başarısız.'})),
          400,
        ),
      );

      expect(
        () => api.getStats(),
        throwsA(isA<ApiException>().having(
            (e) => e.message, 'message', 'Sayfa bulunamadı. İşlem başarısız.')),
      );
    });
  });

  group('uploadFromUrl', () {
    test('adres ve etiketler govdede gider', () async {
      final api = clientWith((_) async => json({
            'id': 7,
            'title': 'Saha kaydi',
            'media_type': 'VIDEO',
            'source_url': 'https://youtu.be/abc123',
            'embed_url': 'https://www.youtube-nocookie.com/embed/abc123',
          }));

      final doc = await api.uploadFromUrl(
        url: 'https://youtu.be/abc123',
        title: 'Saha kaydi',
        tags: 'bakim,2026',
      );

      expect(istekler.single.url.path, '/api/documents/upload-url');
      final govde = jsonDecode(istekler.single.body) as Map<String, dynamic>;
      expect(govde['url'], 'https://youtu.be/abc123');
      expect(govde['tags'], 'bakim,2026');
      expect(doc.isEmbedded, isTrue);
    });

    test('bos baslik gonderilmez', () async {
      // Sunucu baslik gelmezse kendisi uretiyor; bos dize onu bozardi.
      final api = clientWith((_) async => json({'id': 1, 'title': 'x'}));
      await api.uploadFromUrl(url: 'https://youtu.be/abc');
      final govde = jsonDecode(istekler.single.body) as Map<String, dynamic>;
      expect(govde.containsKey('title'), isFalse);
    });

    test('sunucu hatasi mesaja cevrilir', () async {
      final api = clientWith(
        (_) async =>
            json({'detail': 'Bu bağlantı desteklenmiyor.'}, status: 400),
      );
      expect(
        () => api.uploadFromUrl(url: 'https://ornek.com/a.html'),
        throwsA(isA<ApiException>()
            .having((e) => e.message, 'message', contains('desteklenmiyor'))),
      );
    });
  });
}
