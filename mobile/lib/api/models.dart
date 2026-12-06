/// Backend'in dondurdugu JSON nesnelerinin Dart karsiliklari.
///
/// Alanlar `fromJson` icinde savunmaci okunur: eski bir sunucu surumu bir
/// alani hic gondermiyorsa uygulama coker yerine makul bir varsayilana
/// duser (ornegin `tags` yoksa bos liste). Boylece telefondaki uygulama,
/// guncellenmemis bir sunucuyla da calismaya devam eder.
library;

/// Belgenin sistemdeki islevi. Sunucudaki DocumentRole ile ayni degerler.
enum DocumentRole {
  standard('STANDARD', 'Standart'),
  report('REPORT', 'Rapor');

  const DocumentRole(this.value, this.label);

  final String value;
  final String label;

  static DocumentRole fromValue(String? raw) {
    return DocumentRole.values.firstWhere(
      (r) => r.value == raw,
      // Rol bilgisinden once yuklenmis belgeler rapor sayilir (sunucu da boyle yapiyor).
      orElse: () => DocumentRole.report,
    );
  }
}

class Document {
  const Document({
    required this.id,
    required this.title,
    required this.displayName,
    required this.role,
    required this.status,
    required this.totalPages,
    required this.chunkCount,
    required this.fileSizeKb,
    required this.tags,
    this.standardCode,
    this.standardVersion,
    this.issuingBody,
  });

  final int id;
  final String title;
  final String displayName;
  final DocumentRole role;
  final String status;
  final int totalPages;
  final int chunkCount;
  final double fileSizeKb;
  final List<String> tags;
  final String? standardCode;
  final String? standardVersion;
  final String? issuingBody;

  bool get isReady => status == 'COMPLETED';
  bool get isStandard => role == DocumentRole.standard;

  factory Document.fromJson(Map<String, dynamic> json) {
    return Document(
      id: json['id'] as int,
      title: (json['title'] ?? '') as String,
      // display_name standartlarda kunyeli ad; yoksa sade basliga duser.
      displayName: (json['display_name'] ?? json['title'] ?? '') as String,
      role: DocumentRole.fromValue(json['role'] as String?),
      status: (json['status'] ?? 'PENDING') as String,
      totalPages: (json['total_pages'] ?? 0) as int,
      chunkCount: (json['chunk_count'] ?? 0) as int,
      fileSizeKb: ((json['file_size_kb'] ?? 0) as num).toDouble(),
      tags: ((json['tags'] ?? const <dynamic>[]) as List<dynamic>)
          .map((t) => t.toString())
          .toList(growable: false),
      standardCode: json['standard_code'] as String?,
      standardVersion: json['standard_version'] as String?,
      issuingBody: json['issuing_body'] as String?,
    );
  }
}

/// Bir arama sonucu ya da cevabin dayandigi bir pasaj.
class SearchHit {
  const SearchHit({
    required this.chunkId,
    required this.documentId,
    required this.documentTitle,
    required this.role,
    required this.page,
    required this.similarity,
    required this.text,
    required this.highlight,
    this.number,
  });

  final String chunkId;
  final int documentId;
  final String documentTitle;
  final DocumentRole role;
  final int page;
  final double similarity;
  final String text;

  /// Parcanin icinde sorguya en yakin cumle; goruntuleyicide bu vurgulanir.
  final String highlight;

  /// Cevap modunda kaynak numarasi ([1], [2]); aramada null.
  final int? number;

  /// Vurgulanacak metin: cumle yoksa parcanin kendisi.
  String get highlightText => highlight.isNotEmpty ? highlight : text;

  int get similarityPercent => (similarity * 100).round();

  factory SearchHit.fromJson(Map<String, dynamic> json) {
    return SearchHit(
      chunkId: (json['chunk_id'] ?? '') as String,
      documentId: (json['document_id'] ?? 0) as int,
      documentTitle: (json['document_title'] ?? '') as String,
      role: DocumentRole.fromValue(json['role'] as String?),
      page: (json['page'] ?? 1) as int,
      similarity: ((json['similarity'] ?? 0) as num).toDouble(),
      text: (json['text'] ?? '') as String,
      highlight: (json['highlight'] ?? '') as String,
      number: json['number'] as int?,
    );
  }
}

/// Cevap modunun sonucu: tek cevap + dayandigi pasajlar.
class AnswerResult {
  const AnswerResult({
    required this.query,
    required this.found,
    required this.answer,
    required this.sources,
    required this.message,
  });

  final String query;
  final bool found;
  final String answer;
  final List<SearchHit> sources;

  /// found=false oldugunda kullaniciya gosterilecek aciklama.
  final String message;

  factory AnswerResult.fromJson(Map<String, dynamic> json) {
    return AnswerResult(
      query: (json['query'] ?? '') as String,
      found: (json['found'] ?? false) as bool,
      answer: (json['answer'] ?? '') as String,
      sources: ((json['sources'] ?? const <dynamic>[]) as List<dynamic>)
          .map((s) => SearchHit.fromJson(s as Map<String, dynamic>))
          .toList(growable: false),
      message: (json['message'] ?? '') as String,
    );
  }
}

class TagSummary {
  const TagSummary({required this.tag, required this.documentCount});

  final String tag;
  final int documentCount;

  factory TagSummary.fromJson(Map<String, dynamic> json) {
    return TagSummary(
      tag: (json['tag'] ?? '') as String,
      documentCount: (json['document_count'] ?? 0) as int,
    );
  }
}

class CorpusStats {
  const CorpusStats({
    required this.standardCount,
    required this.reportCount,
    required this.indexedChunkCount,
  });

  final int standardCount;
  final int reportCount;
  final int indexedChunkCount;

  factory CorpusStats.fromJson(Map<String, dynamic> json) {
    return CorpusStats(
      standardCount: (json['standard_count'] ?? 0) as int,
      reportCount: (json['report_count'] ?? 0) as int,
      indexedChunkCount: (json['indexed_chunk_count'] ?? 0) as int,
    );
  }
}

/// Aramanin hangi belgeleri kapsayacagi. Sunucudaki uc kapsamin karsiligi.
enum SearchScope {
  document('Açık dokümanda'),
  standards('Tüm standartlarda'),
  all('Tüm dokümanlarda');

  const SearchScope(this.label);

  final String label;
}
