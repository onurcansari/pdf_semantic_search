import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import 'models.dart';

/// Sunucu anlasilir bir hata mesaji dondurdugunde ya da baglanti kurulamadiginda
/// atilir. `message` dogrudan kullaniciya gosterilebilir.
/// Herhangi bir hatayi kullaniciya gosterilebilir metne cevirir.
///
/// Ekranlar eskiden yalnizca [ApiException] yakaliyordu. Baska bir hata
/// (bir widget hatasi, beklenmedik bir null) catch blogunu atlayinca
/// `setState` hic calismiyor ve yukleme gostergesi sonsuza kadar
/// donuyordu. Artik ekranlar her hatayi yakaliyor; bu yardimci da
/// kullaniciya ham bir Dart hatasi degil, anlasilir bir mesaj gosteriyor.
String hataMesaji(Object hata) {
  if (hata is ApiException) return hata.message;
  return 'Beklenmeyen bir hata oluştu. Tekrar dene.';
}

class ApiException implements Exception {
  ApiException(this.message, {this.statusCode});

  final String message;
  final int? statusCode;

  @override
  String toString() => message;
}

/// Backend ile konusan tek nokta.
///
/// Sunucu adresi calisma aninda degisebilir (Ayarlar ekrani), bu yuzden
/// `baseUrl` kurucuda sabitlenmez; istemci her istekte guncel adresi okur.
/// Hatalar `ApiException`a cevrilir: ekranlar HTTP ayrintilariyla ugrasmaz,
/// sunucunun Turkce `detail` mesajini dogrudan gosterir.
class ApiClient {
  ApiClient({required this.baseUrlProvider, http.Client? httpClient})
      : _http = httpClient ?? http.Client();

  final String Function() baseUrlProvider;
  final http.Client _http;

  /// Yukleme ve indeksleme uzun surebilir (OCR'li taranmis PDF'ler dakikalar).
  static const Duration uploadTimeout = Duration(minutes: 10);

  /// Cevap modu once arama yapip sonra modeli bekliyor.
  static const Duration answerTimeout = Duration(seconds: 90);
  static const Duration defaultTimeout = Duration(seconds: 30);

  void close() => _http.close();

  Uri _uri(String path, [Map<String, String>? query]) {
    final base = baseUrlProvider().trim().replaceAll(RegExp(r'/+$'), '');
    final parsed = Uri.parse('$base$path');
    if (query == null || query.isEmpty) return parsed;
    return parsed
        .replace(queryParameters: {...parsed.queryParameters, ...query});
  }

  /// PDF'in sunucudaki adresi. Goruntuleyici dosyayi dogrudan bu adresten okur.
  Uri documentFileUri(int documentId) =>
      _uri('/api/documents/$documentId/file');

  // ── Belgeler ────────────────────────────────────────────────────────────

  Future<List<Document>> listDocuments(
      {DocumentRole? role, String? tag}) async {
    final query = <String, String>{
      if (role != null) 'role': role.value,
      if (tag != null && tag.isNotEmpty) 'tag': tag,
    };
    final data = await _get('/api/documents/', query: query);
    return _coz(() => (data as List<dynamic>)
        .map((d) => Document.fromJson(d as Map<String, dynamic>))
        .toList());
  }

  Future<Document> getDocument(int documentId) async {
    return Document.fromJson(
      await _get('/api/documents/$documentId') as Map<String, dynamic>,
    );
  }

  Future<CorpusStats> getStats() async {
    return CorpusStats.fromJson(
      await _get('/api/documents/stats') as Map<String, dynamic>,
    );
  }

  Future<List<TagSummary>> listTags() async {
    final data = await _get('/api/documents/tags');
    return _coz(() => (data as List<dynamic>)
        .map((t) => TagSummary.fromJson(t as Map<String, dynamic>))
        .toList());
  }

  Future<Document> uploadDocument({
    required String filePath,
    required String fileName,
    String? title,
    DocumentRole role = DocumentRole.report,
    String? standardCode,
    String? standardVersion,
    String? issuingBody,
    List<String> tags = const [],
  }) async {
    final request = http.MultipartRequest('POST', _uri('/api/documents/upload'))
      ..fields['role'] = role.value
      ..files.add(await http.MultipartFile.fromPath('file', filePath,
          filename: fileName));

    if (title != null && title.isNotEmpty) request.fields['title'] = title;
    if (standardCode != null && standardCode.isNotEmpty) {
      request.fields['standard_code'] = standardCode;
    }
    if (standardVersion != null && standardVersion.isNotEmpty) {
      request.fields['standard_version'] = standardVersion;
    }
    if (issuingBody != null && issuingBody.isNotEmpty) {
      request.fields['issuing_body'] = issuingBody;
    }
    if (tags.isNotEmpty) request.fields['tags'] = tags.join(',');

    return Document.fromJson(
      await _send(request, timeout: uploadTimeout) as Map<String, dynamic>,
    );
  }

  Future<Document> setTags(int documentId, List<String> tags) async {
    final data = await _post('/api/documents/$documentId/tags', {'tags': tags},
        method: 'PUT');
    return _coz(() => Document.fromJson(data as Map<String, dynamic>));
  }

  /// Belgeyi diskteki PDF'inden bastan okur. Parcalama kodu degistiginde kullanilir.
  Future<Document> reindexDocument(int documentId) async {
    final data = await _post(
      '/api/documents/$documentId/reindex',
      null,
      timeout: uploadTimeout,
    );
    return _coz(() => Document.fromJson(data as Map<String, dynamic>));
  }

  Future<void> deleteDocument(int documentId) async {
    await _post('/api/documents/$documentId', null, method: 'DELETE');
  }

  // ── Arama ───────────────────────────────────────────────────────────────

  /// Kapsama gore dogru uc noktayi secer: tek belge icinde ya da korpusta.
  Future<List<SearchHit>> search({
    required String query,
    required SearchScope scope,
    int? documentId,
    String? tag,
    MediaType? mediaType,
    int topK = 8,
  }) async {
    final Object? data;
    if (scope == SearchScope.document) {
      if (documentId == null) {
        throw ApiException('Bu kapsam için önce bir doküman açmalısın.');
      }
      data = await _post('/api/documents/$documentId/search', {
        'query': query,
        'top_k': topK,
      });
    } else {
      data = await _post('/api/documents/search', {
        'query': query,
        'role':
            scope == SearchScope.standards ? DocumentRole.standard.value : null,
        // Suzgecler yalnizca secildiginde gonderiliyor; null gondermek
        // sunucuda "suzme" anlamina geliyor.
        if (tag != null && tag.isNotEmpty) 'tag': tag,
        if (mediaType != null) 'media_type': mediaType.value,
        'top_k': topK,
      });
    }
    return _coz(() => (data as List<dynamic>)
        .map((h) => SearchHit.fromJson(h as Map<String, dynamic>))
        .toList());
  }

  // ── Yapay zeka ──────────────────────────────────────────────────────────

  /// Ozellik sunucuda acik mi (GEMINI_API_KEY tanimli mi).
  /// Eski bir sunucuda bu uc nokta hic yok; o durumda kapali sayilir.
  Future<bool> assistantEnabled() async {
    try {
      final data = await _get('/api/assistant/status') as Map<String, dynamic>;
      return (data['enabled'] ?? false) as bool;
    } on ApiException {
      return false;
    }
  }

  /// Cevap modu: sorguyu arar ve bulunan pasajlardan kaynak gosteren cevap uretir.
  Future<AnswerResult> answer({
    required String query,
    required SearchScope scope,
    int? documentId,
  }) async {
    final data = await _post(
      '/api/assistant/answer',
      {
        'query': query,
        'document_id': scope == SearchScope.document ? documentId : null,
        'role':
            scope == SearchScope.standards ? DocumentRole.standard.value : null,
      },
      timeout: answerTimeout,
    );
    return _coz(() => AnswerResult.fromJson(data as Map<String, dynamic>));
  }

  /// Acik sayfa (ve varsa secilen kisim) hakkinda soru sorar.
  Future<String> ask({
    required int documentId,
    required int page,
    String question = '',
    String selection = '',
  }) async {
    final data = await _post(
      '/api/assistant/ask',
      {
        'document_id': documentId,
        'page': page,
        'question': question,
        'selection': selection,
      },
      timeout: answerTimeout,
    ) as Map<String, dynamic>;
    return (data['answer'] ?? '') as String;
  }

  /// Belgeden cikarilan metin birimlerini getirir.
  ///
  /// Word, JSON ve videoda gosterilecek bir "sayfa" yok; goruntuleyici
  /// metni buradan alir. PDF ve gorsellerde cagrilmasi gerekmez.
  Future<List<DocumentUnit>> listUnits(int documentId) async {
    final data = await _get('/api/documents/$documentId/units');
    return _coz(() => (data as List<dynamic>)
        .map((u) => DocumentUnit.fromJson(u as Map<String, dynamic>))
        .toList(growable: false));
  }

  /// Baglantiyla video ekler.
  ///
  /// YouTube adresleri indirilmez; sunucu adresi dogrudan modele verir.
  /// Dogrudan bir video adresi ise sunucu indirir. Her iki durumda da
  /// indeksleme bitene kadar beklenir, bu yuzden uzun zaman asimi.
  Future<Document> uploadFromUrl({
    required String url,
    String? title,
    DocumentRole role = DocumentRole.report,
    String? tags,
  }) async {
    final data = await _post(
      '/api/documents/upload-url',
      {
        'url': url,
        if (title != null && title.isNotEmpty) 'title': title,
        'role': role.value,
        if (tags != null && tags.isNotEmpty) 'tags': tags,
      },
      timeout: uploadTimeout,
    );
    return _coz(() => Document.fromJson(data as Map<String, dynamic>));
  }

  /// Yuklenebilen dosya uzantilari.
  ///
  /// Uygulama kendi listesini tutsaydi, sunucuya yeni bir bicim eklendiginde
  /// telefon guncellenene kadar o bicim yuklenemezdi. Eski bir sunucu bu
  /// ucu tanimiyorsa bos liste doner ve dogrulama sunucuya birakilir.
  Future<List<String>> supportedExtensions() async {
    try {
      final data =
          await _get('/api/documents/supported-types') as Map<String, dynamic>;
      return ((data['extensions'] ?? const <dynamic>[]) as List<dynamic>)
          .map((e) => e.toString())
          .toList(growable: false);
    } on ApiException {
      return const <String>[];
    }
  }

  /// Sohbet: aramayi modelin kendisi yaptigi, cok turlu asistan.
  ///
  /// Gecmis her istekte gonderilir; sunucu sohbet durumu tutmaz.
  Future<ChatResult> chat(List<ChatMessage> messages) async {
    final data = await _post(
      '/api/assistant/chat',
      {'messages': messages.map((m) => m.toJson()).toList()},
      timeout: answerTimeout,
    );
    return _coz(() => ChatResult.fromJson(data as Map<String, dynamic>));
  }

  // ── Alt seviye ──────────────────────────────────────────────────────────

  Future<Object?> _get(String path, {Map<String, String>? query}) async {
    return _run(() => _http.get(_uri(path, query)), defaultTimeout);
  }

  Future<Object?> _post(
    String path,
    Object? body, {
    String method = 'POST',
    Duration timeout = defaultTimeout,
  }) async {
    final request = http.Request(method, _uri(path))
      ..headers['Content-Type'] = 'application/json';
    if (body != null) request.body = jsonEncode(body);
    return _send(request, timeout: timeout);
  }

  Future<Object?> _send(http.BaseRequest request,
      {required Duration timeout}) async {
    return _run(() async {
      final streamed = await _http.send(request);
      return http.Response.fromStream(streamed);
    }, timeout);
  }

  /// Ag hatalarini ve sunucu hatalarini tek yerde kullaniciya gosterilebilir
  /// mesaja cevirir.
  Future<Object?> _run(
    Future<http.Response> Function() call,
    Duration timeout,
  ) async {
    final http.Response response;
    try {
      response = await call().timeout(timeout);
    } on SocketException {
      throw ApiException(
        'Sunucuya ulaşılamadı. Adresi Ayarlar\'dan kontrol et ve '
        'backend\'in "--host 0.0.0.0" ile çalıştığından emin ol.',
      );
    } on http.ClientException catch (e) {
      throw ApiException('Bağlantı hatası: ${e.message}');
    } catch (e) {
      if (e.toString().contains('TimeoutException')) {
        throw ApiException('Sunucu zamanında yanıt vermedi.');
      }
      throw ApiException('Beklenmeyen hata: $e');
    }

    if (response.statusCode == 204) return null;

    final decoded = _decode(response);
    if (response.statusCode >= 400) {
      final detail = decoded is Map<String, dynamic> ? decoded['detail'] : null;
      throw ApiException(
        detail?.toString() ?? 'Sunucu hatası (${response.statusCode}).',
        statusCode: response.statusCode,
      );
    }
    return decoded;
  }

  /// Sunucu yanitini modele cevirirken olusan hatayi kullaniciya
  /// gosterilebilir bir mesaja cevirir.
  ///
  /// Ekranlar yalnizca [ApiException] yakaliyor. Sunucu bir alani
  /// beklenmedik tipte dondurdugunde (ornegin sayi yerine metin) burada
  /// `TypeError` firliyordu; bu ekranlarin catch bloklarina dusmedigi
  /// icin yukleme gostergesi hic kapanmiyor, ekran kalici olarak carkta
  /// kaliyordu. Sessizce yutmuyoruz: hata gorunur, ama ekran yasiyor.
  T _coz<T>(T Function() ayristir) {
    try {
      return ayristir();
    } catch (e) {
      throw ApiException('Sunucu yanıtı beklenen biçimde değil: $e');
    }
  }

  Object? _decode(http.Response response) {
    if (response.bodyBytes.isEmpty) return null;
    try {
      // Turkce karakterler icin gövde her zaman UTF-8 olarak cozulur;
      // http paketi content-type'da charset yoksa latin-1 varsayiyor.
      return jsonDecode(utf8.decode(response.bodyBytes));
    } on FormatException {
      return null;
    }
  }
}
