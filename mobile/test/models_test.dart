import 'package:flutter_test/flutter_test.dart';
import 'package:pdf_semantic_search_mobile/api/models.dart';

/// Modeller sunucunun JSON'unu okurken savunmaci davranmali: eski bir sunucu
/// surumu bir alani gondermiyorsa uygulama cokmek yerine varsayilana dusmeli.
void main() {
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
