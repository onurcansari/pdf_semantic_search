import 'package:flutter_test/flutter_test.dart';
import 'package:pdf_semantic_search_mobile/api/models.dart';

/// Modeller sunucunun JSON'unu okurken savunmaci davranmali: eski bir sunucu
/// surumu bir alani gondermiyorsa uygulama cokmek yerine varsayilana dusmeli.
void main() {
  mediaTypeTestleri();
  group('Document', () {
    test('tam JSON okunur', () {
      final doc = Document.fromJson({
        'id': 3,
        'title': 'Environmental Engineering',
        'display_name': 'MIL-STD-810H --- Environmental Engineering (Rev H)',
        'role': 'STANDARD',
        'status': 'COMPLETED',
        'total_pages': 120,
        'chunk_count': 540,
        'file_size_kb': 2048.5,
        'tags': ['2024', 'askeri'],
        'standard_code': 'MIL-STD-810H',
        'standard_version': 'Rev H',
        'issuing_body': 'US DoD',
      });

      expect(doc.id, 3);
      expect(doc.displayName, contains('MIL-STD-810H'));
      expect(doc.role, DocumentRole.standard);
      expect(doc.isStandard, isTrue);
      expect(doc.isReady, isTrue);
      expect(doc.tags, ['2024', 'askeri']);
      expect(doc.fileSizeKb, 2048.5);
    });

    test('eksik alanlar varsayilana duser', () {
      final doc = Document.fromJson({'id': 1});

      expect(doc.title, '');
      expect(doc.displayName, '');
      expect(doc.role, DocumentRole.report);
      expect(doc.status, 'PENDING');
      expect(doc.totalPages, 0);
      expect(doc.tags, isEmpty);
      expect(doc.isReady, isFalse);
    });

    test('display_name yoksa baslik kullanilir', () {
      final doc = Document.fromJson({'id': 1, 'title': 'Rapor'});
      expect(doc.displayName, 'Rapor');
    });

    test('bilinmeyen rol rapor sayilir', () {
      // Rol kolonundan once yuklenmis belgeler; sunucu da boyle davraniyor.
      expect(Document.fromJson({'id': 1, 'role': 'BILINMEYEN'}).role,
          DocumentRole.report);
      expect(
          Document.fromJson({'id': 1, 'role': null}).role, DocumentRole.report);
    });
  });

  group('SearchHit', () {
    test('alanlar okunur ve yuzde hesaplanir', () {
      final hit = SearchHit.fromJson({
        'chunk_id': 'doc_1_chunk_00007',
        'document_id': 1,
        'document_title': 'Titresim Raporu',
        'role': 'REPORT',
        'page': 11,
        'similarity': 0.8249,
        'text': 'uzun parca metni',
        'highlight': 'en yakin cumle',
      });

      expect(hit.page, 11);
      expect(hit.similarityPercent, 82);
      expect(hit.highlightText, 'en yakin cumle');
      expect(hit.number, isNull);
    });

    test('cumle yoksa parcanin kendisi vurgulanir', () {
      final hit = SearchHit.fromJson({
        'chunk_id': 'c1',
        'document_id': 1,
        'page': 1,
        'similarity': 0.5,
        'text': 'parca metni',
        'highlight': '',
      });
      expect(hit.highlightText, 'parca metni');
    });
  });

  group('AnswerResult', () {
    test('cevap ve kaynaklar okunur', () {
      final result = AnswerResult.fromJson({
        'query': 'bakim ne zaman',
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
      });

      expect(result.found, isTrue);
      expect(result.sources, hasLength(1));
      expect(result.sources.first.number, 1);
      expect(result.sources.first.page, 3);
    });

    test('sonuc bulunamadiginda mesaj okunur', () {
      final result = AnswerResult.fromJson({
        'query': 'x',
        'found': false,
        'message': 'Sorguyla ilgili pasaj bulunamadı.',
      });

      expect(result.found, isFalse);
      expect(result.answer, '');
      expect(result.sources, isEmpty);
      expect(result.message, contains('bulunamadı'));
    });
  });

  group('CorpusStats', () {
    test('sayilar okunur', () {
      final stats = CorpusStats.fromJson({
        'standard_count': 2,
        'report_count': 5,
        'indexed_chunk_count': 1340,
      });
      expect(stats.standardCount, 2);
      expect(stats.reportCount, 5);
      expect(stats.indexedChunkCount, 1340);
    });
  });
}

void mediaTypeTestleri() {
  group('MediaType', () {
    test('sunucu degerlerinden okunur', () {
      expect(MediaType.fromValue('DOCX'), MediaType.docx);
      expect(MediaType.fromValue('VIDEO'), MediaType.video);
    });

    test('bilinmeyen deger PDF sayilir', () {
      // Tur alanindan once yuklenmis belgelerin hepsi PDF'ti.
      expect(MediaType.fromValue(null), MediaType.pdf);
      expect(MediaType.fromValue('BILINMEYEN'), MediaType.pdf);
    });

    test('her turun birim adi var', () {
      for (final t in MediaType.values) {
        expect(t.unitName, isNotEmpty);
        expect(t.label, isNotEmpty);
      }
    });
  });

  group('Baglantiyla eklenen video', () {
    Document belge(Map<String, Object?> ek) => Document.fromJson({
          'id': 1,
          'title': 'Saha kaydi',
          'media_type': 'VIDEO',
          ...ek,
        });

    test('gomme adresi sunucudan okunur', () {
      final d = belge({
        'source_url': 'https://youtu.be/abc123',
        'embed_url': 'https://www.youtube-nocookie.com/embed/abc123',
      });
      expect(d.isEmbedded, isTrue);
      expect(d.embedUrl, contains('abc123'));
    });

    test('yuklenen videoda gomme yok, oynatici dosyayi calar', () {
      // embed_url bos oldugunda video_player kullanilmali; aksi halde
      // sunucudaki dosya hic oynatilmazdi.
      expect(belge(const {}).isEmbedded, isFalse);
      expect(belge(const {'embed_url': ''}).isEmbedded, isFalse);
    });
  });

  group('DocumentUnit', () {
    test('json okunur', () {
      final u = DocumentUnit.fromJson(
        {'number': 45, 'locator': '00:45', 'text': 'Korozyon görülüyor.'},
      );
      expect(u.number, 45);
      expect(u.locator, '00:45');
    });

    test('eksik alanlar varsayilana duser', () {
      final u = DocumentUnit.fromJson(const {});
      expect(u.number, 0);
      expect(u.text, '');
    });
  });

  group('SearchHit coklu bicim', () {
    test('locator ve media_type okunur', () {
      final hit = SearchHit.fromJson({
        'chunk_id': 'c1',
        'document_id': 2,
        'page': 135,
        'locator': '02:15',
        'media_type': 'VIDEO',
        'similarity': 0.8,
        'text': 'metin',
      });
      expect(hit.locator, '02:15');
      expect(hit.mediaType, MediaType.video);
      // Videoda page saniyedir; goruntuleyici bu degere atlar.
      expect(hit.page, 135);
    });

    test('eski sunucu bu alanlari gondermese de cokmez', () {
      final hit = SearchHit.fromJson({'chunk_id': 'c', 'document_id': 1});
      expect(hit.locator, '');
      expect(hit.mediaType, MediaType.pdf);
    });

    test('etiket sunucudan gelir, yoksa sayfaya duser', () {
      // Sonuc kartinda "Sayfa 2" yazmasi bir Word belgesinde yanlis olurdu.
      final video = SearchHit.fromJson(
        {'chunk_id': 'c', 'document_id': 1, 'page': 135, 'locator': '02:15'},
      );
      expect(video.locatorLabel, '02:15');

      final eski = SearchHit.fromJson(
        {'chunk_id': 'c', 'document_id': 1, 'page': 4},
      );
      expect(eski.locatorLabel, 'Sayfa 4');
    });
  });

  group('ChatResult', () {
    test('cevap, kaynaklar ve arac cagrilari okunur', () {
      final r = ChatResult.fromJson({
        'reply': 'Eşik 4.5 g RMS [1].',
        'sources': [
          {'chunk_id': 'c1', 'document_id': 1, 'page': 3, 'text': 'x'}
        ],
        'tool_calls': [
          {
            'name': 'belge_ara',
            'args': {'sorgu': 'titreşim eşiği'}
          }
        ],
      });
      expect(r.reply, contains('4.5'));
      expect(r.sources, hasLength(1));
      expect(r.toolCalls.first.summary, 'belge_ara("titreşim eşiği")');
    });

    test('bos cevap cokmez', () {
      final r = ChatResult.fromJson(const {});
      expect(r.reply, '');
      expect(r.sources, isEmpty);
    });

    test('argumansiz arac cagrisi okunur', () {
      final t =
          ChatToolCall.fromJson({'name': 'belgeleri_listele', 'args': {}});
      expect(t.summary, 'belgeleri_listele()');
    });
  });

  group('ChatMessage', () {
    test('sunucuya yalnizca rol ve icerik gonderilir', () {
      const m = ChatMessage(role: 'user', content: 'soru');
      expect(m.toJson(), {'role': 'user', 'content': 'soru'});
    });
  });
}
