import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../api/models.dart';
import '../app_scope.dart';
import '../widgets/result_card.dart';
import '../widgets/tag_editor_dialog.dart';
import '../widgets/upload_sheet.dart';
import 'settings_screen.dart';
import 'viewer_screen.dart';

/// Ana ekran: yuklenen belgeler, etiket suzgeci, yukleme ve belge islemleri.
class DocumentsScreen extends StatefulWidget {
  const DocumentsScreen({super.key});

  @override
  State<DocumentsScreen> createState() => _DocumentsScreenState();
}

class _DocumentsScreenState extends State<DocumentsScreen> {
  List<Document> _documents = const [];
  List<TagSummary> _tags = const [];
  CorpusStats? _stats;
  String _tagFilter = '';
  // Sunucunun kabul ettigi uzantilar; dosya secicisini bu kisitlar.
  List<String> _supportedExtensions = const [];
  bool _loading = true;
  String? _error;
  // Yukleme/yeniden indeksleme surerken gosterilen aciklama.
  String? _busyMessage;

  ApiClient get _api => AppScope.of(context).api;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    // Sunucu adresi degistiginde liste yeniden cekilir.
    _reload();
  }

  Future<void> _reload() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final documents = await _api.listDocuments(
        tag: _tagFilter.isEmpty ? null : _tagFilter,
      );
      final tags = await _api.listTags();
      final stats = await _api.getStats();
      final extensions = await _api.supportedExtensions();
      if (!mounted) return;
      setState(() {
        _documents = documents;
        _tags = tags;
        _stats = stats;
        _supportedExtensions = extensions;
        _loading = false;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.message;
        _loading = false;
      });
    }
  }

  void _showMessage(String message, {bool error = false}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(message),
        backgroundColor: error ? Theme.of(context).colorScheme.error : null,
      ),
    );
  }

  Future<void> _openSettings() async {
    final scope = AppScope.of(context);
    final url = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (_) => SettingsScreen(currentUrl: scope.backendUrl),
      ),
    );
    if (url == null) return;
    await scope.onBackendUrlChanged(url);
    // didChangeDependencies yeniden cagrilacagi icin ayrica _reload gerekmez,
    // ama adres ayni kalirsa bildirim gelmez: garanti olsun diye cagiriyoruz.
    await _reload();
  }

  /// Baglantiyla video ekler.
  ///
  /// YouTube adresleri sunucuda indirilmez; model adresi dogrudan okur.
  /// Dogrudan bir video adresi ise sunucu indirir.
  Future<void> _addFromUrl() async {
    final denetleyici = TextEditingController();
    final url = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Video bağlantısı'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            TextField(
              controller: denetleyici,
              autofocus: true,
              keyboardType: TextInputType.url,
              decoration: const InputDecoration(
                hintText: 'https://youtube.com/watch?v=...',
                border: OutlineInputBorder(),
              ),
              onSubmitted: (v) => Navigator.of(context).pop(v.trim()),
            ),
            const SizedBox(height: 10),
            Text(
              'YouTube adresi ya da doğrudan bir video dosyası (.mp4) '
              'bağlantısı verebilirsin.',
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: const Text('Vazgeç'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(denetleyici.text.trim()),
            child: const Text('Ekle'),
          ),
        ],
      ),
    );
    denetleyici.dispose();
    if (url == null || url.isEmpty || !mounted) return;

    setState(() => _busyMessage = 'Bağlantıdaki video işleniyor...');
    try {
      final doc = await _api.uploadFromUrl(url: url);
      if (!mounted) return;
      setState(() => _busyMessage = null);
      await _reload();
      if (!mounted) return;
      await _openDocument(doc);
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _busyMessage = null);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(e.message)),
      );
    }
  }

  Future<void> _pickAndUpload() async {
    // Izinli uzantilar sunucudan geliyor; uygulama kendi listesini tutsaydi
    // sunucuya yeni bir bicim eklendiginde telefon guncellenene kadar o
    // bicim yuklenemezdi. Liste alinamazsa secici kisitlanmaz ve dogrulama
    // sunucuya birakilir.
    final uzantilar = _supportedExtensions
        .map((e) => e.startsWith('.') ? e.substring(1) : e)
        .toList(growable: false);

    // file_picker 13'te pickFiles statik ve dogrudan secilen dosyalarin
    // listesini donduruyor (eski surumlerdeki FilePickerResult kaldirildi).
    final picked = await FilePicker.pickFiles(
      type: uzantilar.isEmpty ? FileType.any : FileType.custom,
      allowedExtensions: uzantilar.isEmpty ? null : uzantilar,
    );
    if (picked.isEmpty) return;
    final file = picked.first;
    // Yol yalnizca web'de bos olur; Android'de dosya diske kopyalanir.
    if (file.path == null) return;

    if (!mounted) return;
    final form = await showUploadSheet(context, fileName: file.name);
    if (form == null) return;

    setState(() => _busyMessage = 'Yükleniyor ve indeksleniyor...');
    try {
      final document = await _api.uploadDocument(
        filePath: file.path!,
        fileName: file.name,
        title: form.title,
        role: form.role,
        standardCode: form.standardCode,
        standardVersion: form.standardVersion,
        tags: form.tags,
      );
      if (!mounted) return;
      setState(() => _busyMessage = null);
      _showMessage('"${document.displayName}" indekslendi.');
      await _reload();
      if (!mounted) return;
      await _openDocument(document);
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _busyMessage = null);
      _showMessage(e.message, error: true);
    }
  }

  Future<void> _openDocument(Document document) async {
    if (!document.isReady) {
      _showMessage('Belge henüz hazır değil (durum: ${document.status}).',
          error: true);
      return;
    }
    await Navigator.of(context).push(
      MaterialPageRoute(builder: (_) => ViewerScreen(document: document)),
    );
  }

  Future<void> _editTags(Document document) async {
    final tags = await showTagEditorDialog(
      context,
      documentName: document.displayName,
      currentTags: document.tags,
    );
    if (tags == null) return;
    try {
      await _api.setTags(document.id, tags);
      await _reload();
    } on ApiException catch (e) {
      _showMessage(e.message, error: true);
    }
  }

  Future<void> _reindex(Document document) async {
    final onay = await _confirm(
      title: 'Yeniden indekslensin mi?',
      message: '"${document.displayName}" diskteki PDF\'inden baştan okunacak. '
          'Parçaları yeniden üretilir, bu biraz sürebilir.',
      actionLabel: 'Yeniden indeksle',
    );
    if (!onay) return;

    setState(() => _busyMessage = 'Yeniden indeksleniyor...');
    try {
      await _api.reindexDocument(document.id);
      if (!mounted) return;
      setState(() => _busyMessage = null);
      _showMessage('Yeniden indeksleme tamamlandı.');
      await _reload();
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _busyMessage = null);
      _showMessage(e.message, error: true);
    }
  }

  Future<void> _delete(Document document) async {
    final onay = await _confirm(
      title: 'Belge silinsin mi?',
      message: '"${document.displayName}" ve indekslenmiş parçaları silinecek. '
          'Bu işlem geri alınamaz.',
      actionLabel: 'Sil',
      destructive: true,
    );
    if (!onay) return;
    try {
      await _api.deleteDocument(document.id);
      _showMessage('Belge silindi.');
      await _reload();
    } on ApiException catch (e) {
      _showMessage(e.message, error: true);
    }
  }

  Future<bool> _confirm({
    required String title,
    required String message,
    required String actionLabel,
    bool destructive = false,
  }) async {
    final result = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(title),
        content: Text(message),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Vazgeç'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            style: destructive
                ? FilledButton.styleFrom(
                    backgroundColor: Theme.of(context).colorScheme.error,
                  )
                : null,
            child: Text(actionLabel),
          ),
        ],
      ),
    );
    return result ?? false;
  }

  @override
  Widget build(BuildContext context) {
    final stats = _stats;
    // AppBar yok: baslik ve ayarlar kabukta (HomeShell). Bu ekran artik
    // bir sekme icerigi, kendi basina bir sayfa degil.
    return Scaffold(
      body: Stack(
        children: [
          Column(
            children: [
              if (stats != null) _buildStatsRow(stats),
              if (_tags.isNotEmpty) _buildTagFilter(),
              Expanded(child: _buildBody()),
            ],
          ),
          if (_busyMessage != null) _buildBusyOverlay(),
        ],
      ),
      floatingActionButton: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          FloatingActionButton.small(
            heroTag: 'linkEkle',
            onPressed: _busyMessage == null ? _addFromUrl : null,
            tooltip: 'Video bağlantısı ekle',
            child: const Icon(Icons.link),
          ),
          const SizedBox(height: 10),
          FloatingActionButton.extended(
            heroTag: 'dosyaYukle',
            onPressed: _busyMessage == null ? _pickAndUpload : null,
            icon: const Icon(Icons.upload_file),
            label: const Text('Dosya yükle'),
          ),
        ],
      ),
    );
  }

  /// Koleksiyonun ozeti ve yenileme. AppBar kalktigi icin buraya tasindi.
  Widget _buildStatsRow(CorpusStats stats) {
    final scheme = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 10, 6, 0),
      child: Row(
        children: [
          Expanded(
            child: Text(
              '${stats.standardCount} standart · ${stats.reportCount} rapor · '
              '${stats.indexedChunkCount} indeksli parça',
              style: Theme.of(context)
                  .textTheme
                  .bodySmall
                  ?.copyWith(color: scheme.onSurfaceVariant),
            ),
          ),
          IconButton(
            onPressed: _loading ? null : _reload,
            icon: const Icon(Icons.refresh, size: 20),
            tooltip: 'Yenile',
            visualDensity: VisualDensity.compact,
          ),
        ],
      ),
    );
  }

  Widget _buildBusyOverlay() {
    return Positioned.fill(
      child: ColoredBox(
        color: Colors.black54,
        child: Center(
          child: Card(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const CircularProgressIndicator(),
                  const SizedBox(height: 16),
                  Text(_busyMessage!),
                  const SizedBox(height: 4),
                  Text(
                    'Taranmış PDF\'lerde OCR dakikalar sürebilir.',
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildTagFilter() {
    return SizedBox(
      height: 48,
      child: ListView(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.symmetric(horizontal: 12),
        children: [
          Padding(
            padding: const EdgeInsets.only(right: 6),
            child: FilterChip(
              label: const Text('Tümü'),
              selected: _tagFilter.isEmpty,
              onSelected: (_) {
                setState(() => _tagFilter = '');
                _reload();
              },
            ),
          ),
          for (final tag in _tags)
            Padding(
              padding: const EdgeInsets.only(right: 6),
              child: FilterChip(
                label: Text('${tag.tag} (${tag.documentCount})'),
                selected: _tagFilter == tag.tag,
                onSelected: (selected) {
                  setState(() => _tagFilter = selected ? tag.tag : '');
                  _reload();
                },
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildBody() {
    if (_loading) return const Center(child: CircularProgressIndicator());
    if (_error != null) return _buildError(_error!);
    if (_documents.isEmpty) return _buildEmpty();

    // Standartlar (referans korpusu) ustte, raporlar altta.
    final groups = <(String, List<Document>)>[
      ('Standartlar', _documents.where((d) => d.isStandard).toList()),
      ('Raporlar', _documents.where((d) => !d.isStandard).toList()),
    ];

    return RefreshIndicator(
      onRefresh: _reload,
      child: ListView(
        // Iki yuzen dugme ust uste duruyor: son kart altlarinda
        // kalmasin diye liste asagidan bosluk birakiyor.
        padding: const EdgeInsets.only(bottom: 150),
        children: [
          for (final (label, docs) in groups)
            if (docs.isNotEmpty) ...[
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 16, 16, 4),
                child: Text(
                  '$label (${docs.length})',
                  style: Theme.of(context).textTheme.labelLarge?.copyWith(
                        color: Theme.of(context).colorScheme.primary,
                      ),
                ),
              ),
              for (final doc in docs) _buildDocumentTile(doc),
            ],
        ],
      ),
    );
  }

  /// Belge turune gore ikon. Listeye bakan kullanici neyin video, neyin
  /// Word oldugunu ayirt edebilmeli.
  IconData _typeIcon(Document document) {
    switch (document.mediaType) {
      case MediaType.image:
        return Icons.image_outlined;
      case MediaType.video:
        return Icons.movie_outlined;
      case MediaType.docx:
        return Icons.article_outlined;
      case MediaType.json:
        return Icons.data_object;
      case MediaType.pdf:
        return document.isStandard
            ? Icons.menu_book_outlined
            : Icons.picture_as_pdf_outlined;
    }
  }

  /// "4 sayfa" demek bir Word dosyasinda yanlis olurdu: Word'de sayfa
  /// yoktur, blok vardir.
  String _unitSummary(Document document) {
    if (document.mediaType == MediaType.image) return 'görsel';
    return '${document.totalPages} ${document.mediaType.unitName}';
  }

  /// Dosya boyutu.
  ///
  /// Iki ayri durum "0 KB" yaziyordu ve ikisi de yanlis bilgiydi:
  /// baglantiyla eklenen videonun diskte dosyasi yok, kucuk bir JSON ise
  /// yuvarlanip sifir gorunuyordu. Birincisi kaynaga, ikincisi esige gore
  /// ayriliyor.
  String _boyutMetni(Document document) {
    if (document.isEmbedded || document.fileSizeKb <= 0) return 'bağlantı';
    if (document.fileSizeKb < 1) return '<1 KB';
    return '${document.fileSizeKb.toStringAsFixed(0)} KB';
  }

  Widget _buildDocumentTile(Document document) {
    final scheme = Theme.of(context).colorScheme;
    final metinler = Theme.of(context).textTheme;

    return Card(
      margin: const EdgeInsets.fromLTRB(12, 0, 12, 8),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => _openDocument(document),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(12, 10, 4, 10),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // Tur rozeti: listeye bakan kullanici neyin video, neyin
              // Word oldugunu bir bakista ayirt edebilmeli.
              Container(
                width: 38,
                height: 38,
                decoration: BoxDecoration(
                  color: document.isStandard
                      ? scheme.tertiaryContainer
                      : scheme.primaryContainer,
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Icon(
                  _typeIcon(document),
                  size: 20,
                  color: document.isStandard
                      ? scheme.onTertiaryContainer
                      : scheme.onPrimaryContainer,
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      document.displayName,
                      style: metinler.titleSmall,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                    const SizedBox(height: 2),
                    Row(
                      children: [
                        Text(
                          '${_unitSummary(document)} · '
                          '${_boyutMetni(document)}',
                          style: metinler.bodySmall
                              ?.copyWith(color: scheme.onSurfaceVariant),
                        ),
                        if (!document.isReady) ...[
                          const SizedBox(width: 6),
                          // Hazir olmayan belge aramada cikmaz; durumu
                          // gorunur olmali.
                          Text(
                            document.status,
                            style: metinler.bodySmall
                                ?.copyWith(color: scheme.error),
                          ),
                        ],
                      ],
                    ),
                    if (document.tags.isNotEmpty)
                      Padding(
                        padding: const EdgeInsets.only(top: 6),
                        child: Wrap(
                          spacing: 6,
                          runSpacing: 4,
                          children: [
                            for (final tag in document.tags)
                              // Etikete dokunmak o etikete gore suzer.
                              TagPill(
                                tag: tag,
                                onTap: () {
                                  setState(() => _tagFilter = tag);
                                  _reload();
                                },
                              ),
                          ],
                        ),
                      ),
                  ],
                ),
              ),
              PopupMenuButton<String>(
                onSelected: (action) {
                  switch (action) {
                    case 'tags':
                      _editTags(document);
                    case 'reindex':
                      _reindex(document);
                    case 'delete':
                      _delete(document);
                  }
                },
                itemBuilder: (_) => const [
                  PopupMenuItem(
                    value: 'tags',
                    child: ListTile(
                      leading: Icon(Icons.label_outline),
                      title: Text('Etiketleri düzenle'),
                      contentPadding: EdgeInsets.zero,
                    ),
                  ),
                  PopupMenuItem(
                    value: 'reindex',
                    child: ListTile(
                      leading: Icon(Icons.refresh),
                      title: Text('Yeniden indeksle'),
                      contentPadding: EdgeInsets.zero,
                    ),
                  ),
                  PopupMenuItem(
                    value: 'delete',
                    child: ListTile(
                      leading: Icon(Icons.delete_outline),
                      title: Text('Sil'),
                      contentPadding: EdgeInsets.zero,
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildEmpty() {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(32),
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(
              _tagFilter.isEmpty ? Icons.folder_open : Icons.label_off_outlined,
              size: 56,
              color: Theme.of(context).colorScheme.outline,
            ),
            const SizedBox(height: 14),
            Text(
              _tagFilter.isEmpty
                  ? 'Henüz belge yok'
                  : '"$_tagFilter" etiketli belge yok',
              style: Theme.of(context).textTheme.titleMedium,
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: 8),
            Text(
              _tagFilter.isEmpty
                  ? 'PDF, Word, JSON, fotoğraf ya da video yükle. '
                      'Video için bağlantı da verebilirsin.'
                  : 'Süzgeci kaldırıp tüm belgelere bakabilirsin.',
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                    color: Theme.of(context).colorScheme.onSurfaceVariant,
                  ),
            ),
            if (_tagFilter.isNotEmpty) ...[
              const SizedBox(height: 14),
              OutlinedButton(
                onPressed: () {
                  setState(() => _tagFilter = '');
                  _reload();
                },
                child: const Text('Süzgeci kaldır'),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildError(String message) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(32),
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(Icons.cloud_off,
                size: 56, color: Theme.of(context).colorScheme.error),
            const SizedBox(height: 12),
            Text(message, textAlign: TextAlign.center),
            const SizedBox(height: 8),
            Text(
              'Sunucu: ${AppScope.of(context).backendUrl}',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            const SizedBox(height: 16),
            Wrap(
              spacing: 8,
              children: [
                OutlinedButton.icon(
                  onPressed: _reload,
                  icon: const Icon(Icons.refresh),
                  label: const Text('Tekrar dene'),
                ),
                FilledButton.icon(
                  onPressed: _openSettings,
                  icon: const Icon(Icons.settings_outlined),
                  label: const Text('Sunucu adresi'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
