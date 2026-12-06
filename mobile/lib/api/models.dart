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

/// Belgenin dosya turu. Hangi goruntuleyicinin acilacagini bu belirler.
///
/// Birim adlandirmasi sunucuda yapiliyor (arama sonuclarindaki `locator`);
/// burada yalnizca listede gosterilen kisa ad ve rozet rengi var.
enum MediaType {
  pdf('PDF', 'PDF', 'sayfa'),
  docx('DOCX', 'Word', 'bölüm'),
  json('JSON', 'JSON', 'kayıt'),
  image('IMAGE', 'Görsel', 'görsel'),
  video('VIDEO', 'Video', 'bölüm');

  const MediaType(this.value, this.label, this.unitName);

  final String value;
  final String label;
  final String unitName;

  static MediaType fromValue(String? raw) {
    return MediaType.values.firstWhere(
      (t) => t.value == raw,
      // Tur alanindan once yuklenmis belgelerin hepsi PDF'ti.
      orElse: () => MediaType.pdf,
    );
  }
}

/// Belgeden cikarilmis tek bir metin birimi (Word blogu, JSON kaydi,
/// video dokumunun bir parcasi).
class DocumentUnit {
  const DocumentUnit({
    required this.number,
    required this.locator,
    required this.text,
  });

  /// Birim numarasi. Videoda bu deger baslangic saniyesidir.
  final int number;

  /// Kullaniciya gosterilecek ad: "Blok 2", "Kayit 7", "02:15".
  final String locator;
  final String text;

  factory DocumentUnit.fromJson(Map<String, dynamic> json) {
    return DocumentUnit(
      number: (json['number'] ?? 0) as int,
      locator: (json['locator'] ?? '') as String,
      text: (json['text'] ?? '') as String,
    );
  }
}

class Document {
  const Document({
    required this.id,
    this.mediaType = MediaType.pdf,
    this.sourceUrl,
    this.embedUrl,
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
  final MediaType mediaType;

  /// Baglantiyla eklendiyse kaynak adres; yuklenen dosyalarda null.
  final String? sourceUrl;

  /// YouTube videolarinda gomulu oynatici adresi. Sunucuda uretiliyor;
  /// istemci ayristirsaydi ayni kural web ve mobilde iki kez dururdu.
  final String? embedUrl;

  /// Dosya sunucuda yok: gomulu oynatici acilmali.
  bool get isEmbedded => (embedUrl ?? '').isNotEmpty;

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
      mediaType: MediaType.fromValue(json['media_type'] as String?),
      sourceUrl: json['source_url'] as String?,
      embedUrl: json['embed_url'] as String?,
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
    this.locator = '',
    this.mediaType = MediaType.pdf,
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

  /// Sonucun yerinin kullaniciya gosterilecek adi ("Sayfa 4", "02:15").
  /// Sunucuda uretiliyor; istemci hesaplasaydi ayni mantik web ve mobilde
  /// iki kez yazilmis olurdu.
  final String locator;

  /// Sonucun geldigi belgenin turu: "sonuca git" buna gore davranir.
  final MediaType mediaType;

  /// Ayni sonucun kaynak numarasi verilmis kopyasi.
  ///
  /// Cevap modunda sunucu sonuclari numaralandiriyor ama goruntuleyicinin
  /// kendi aramasinda numara yok; cevabin [n] atiflariyla listedeki
  /// sirayi eslestirmek icin kullaniliyor.
  SearchHit numbered(int n) => SearchHit(
        chunkId: chunkId,
        documentId: documentId,
        documentTitle: documentTitle,
        role: role,
        page: page,
        similarity: similarity,
        text: text,
        highlight: highlight,
        locator: locator,
        mediaType: mediaType,
        number: n,
      );

  /// Vurgulanacak metin: cumle yoksa parcanin kendisi.
  String get highlightText => highlight.isNotEmpty ? highlight : text;

  /// Sonucun yeri icin gosterilecek etiket.
  ///
  /// Sunucu `locator` gonderiyorsa o kullanilir ("Blok 2", "02:15").
  /// Eski bir sunucu gondermiyorsa PDF varsayimiyla "Sayfa N"e dusulur.
  String get locatorLabel => locator.isNotEmpty ? locator : 'Sayfa $page';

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
      locator: (json['locator'] ?? '') as String,
      mediaType: MediaType.fromValue(json['media_type'] as String?),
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

/// Sohbetteki tek bir mesaj.
///
/// `role` sunucunun beklediği değerleri alır: "user" ya da "assistant".
/// Geçmiş sunucuda tutulmaz, her istekte gönderilir.
class ChatMessage {
  const ChatMessage({
    required this.role,
    required this.content,
    this.sources = const [],
    this.toolCalls = const [],
    this.isError = false,
    this.isPending = false,
  });

  final String role;
  final String content;

  /// Cevaptaki [1], [2] numaralarıyla aynı sırada.
  final List<SearchHit> sources;

  /// Modelin çağırdığı araçlar; arayüzde "ne yaptı" satırı için.
  final List<ChatToolCall> toolCalls;

  final bool isError;
  final bool isPending;

  bool get isUser => role == 'user';

  Map<String, dynamic> toJson() => {'role': role, 'content': content};
}

/// Modelin çağırdığı bir araç ve argümanları.
class ChatToolCall {
  const ChatToolCall({required this.name, required this.args});

  final String name;
  final Map<String, dynamic> args;

  /// Arayüzde gösterilen kısa özet: `belge_ara("titreşim eşiği")`.
  String get summary {
    final sorgu = args['sorgu'];
    return sorgu == null ? '$name()' : '$name("$sorgu")';
  }

  factory ChatToolCall.fromJson(Map<String, dynamic> json) {
    return ChatToolCall(
      name: (json['name'] ?? '') as String,
      args: ((json['args'] ?? const <String, dynamic>{}) as Map)
          .map((k, v) => MapEntry(k.toString(), v)),
    );
  }
}

/// Bir sohbet turunun sunucudan dönen sonucu.
class ChatResult {
  const ChatResult({
    required this.reply,
    this.sources = const [],
    this.toolCalls = const [],
  });

  final String reply;
  final List<SearchHit> sources;
  final List<ChatToolCall> toolCalls;

  factory ChatResult.fromJson(Map<String, dynamic> json) {
    return ChatResult(
      reply: (json['reply'] ?? '') as String,
      sources: ((json['sources'] ?? const <dynamic>[]) as List<dynamic>)
          .map((s) => SearchHit.fromJson(s as Map<String, dynamic>))
          .toList(growable: false),
      toolCalls: ((json['tool_calls'] ?? const <dynamic>[]) as List<dynamic>)
          .map((t) => ChatToolCall.fromJson(t as Map<String, dynamic>))
          .toList(growable: false),
    );
  }
}
