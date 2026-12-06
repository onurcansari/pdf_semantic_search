import 'package:flutter/material.dart';
import 'package:pdfrx/pdfrx.dart';

import '../api/api_client.dart';
import '../api/models.dart';
import '../app_scope.dart';
import '../widgets/answer_view.dart';
import '../widgets/ask_sheet.dart';

/// PDF goruntuleyici + anlamsal arama + cevap modu.
///
/// Arama sonuclari ve cevabin kaynaklari ayni listede tutulur; bir sonuca
/// dokunulunca PDF o sayfaya gider ve sunucunun sectigi cumle vurgulanir.
/// Sonuc baska bir belgedense o belge icin yeni bir goruntuleyici acilir.
class ViewerScreen extends StatefulWidget {
  const ViewerScreen({
    super.key,
    required this.document,
    this.initialHit,
  });

  final Document document;

  /// Baska bir belgeden gelen sonuca dokunuldugunda, acilista gidilecek pasaj.
  final SearchHit? initialHit;

  @override
  State<ViewerScreen> createState() => _ViewerScreenState();
}

class _ViewerScreenState extends State<ViewerScreen> {
  final PdfViewerController _pdf = PdfViewerController();
  late final PdfTextSearcher _searcher = PdfTextSearcher(_pdf)
    ..addListener(_onSearcherChanged);
  final TextEditingController _query = TextEditingController();
  final DraggableScrollableController _sheet = DraggableScrollableController();

  SearchScope _scope = SearchScope.document;
  List<SearchHit> _hits = const [];
  AnswerResult? _answer;
  int _activeHit = -1;
  int _page = 1;
  int _pageCount = 0;
  bool _searching = false;
  bool _answering = false;
  bool _assistantEnabled = false;
  String? _searchError;

  ApiClient get _api => AppScope.of(context).api;

  @override
  void initState() {
    super.initState();
    _page = widget.initialHit?.page ?? 1;
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _api.assistantEnabled().then((enabled) {
      if (mounted) setState(() => _assistantEnabled = enabled);
    });
  }

  @override
  void dispose() {
    _searcher.removeListener(_onSearcherChanged);
    _searcher.dispose();
    _query.dispose();
    _sheet.dispose();
    super.dispose();
  }

  void _onSearcherChanged() {
    // Vurgular boyanirken ekranin yenilenmesi gerekiyor.
    if (mounted) setState(() {});
  }

  // ── Vurgulama ───────────────────────────────────────────────────────────

  /// Pasajin cumlesini PDF sayfasinda bulup vurgular.
  ///
  /// Duz metin yerine esnek bir desen kullaniliyor: parcalayici satir
  /// sonlarini bosluga cevirdigi icin cumle, PDF'teki haliyle birebir
  /// eslesmeyebiliyor. Kelimeler arasi bosluk serbest birakilir ve cumlenin
  /// yalnizca bas kismi aranir; uzun desenler kirpilmis/OCR'li metinde hic
  /// tutmuyor.
  void _highlight(String sentence) {
    final words = sentence
        .replaceAll(RegExp(r'\s+'), ' ')
        .trim()
        .split(' ')
        .where((w) => w.isNotEmpty)
        .take(_highlightWordCount)
        .toList();

    if (words.length < 2) {
      _searcher.resetTextSearch();
      return;
    }
    final pattern = words.map(RegExp.escape).join(r'\s+');
    _searcher.startTextSearch(
      RegExp(pattern, caseSensitive: false),
      // Sayfaya biz gidiyoruz; eslesmeye atlamak sayfayi kaydirip sonucun
      // bulundugu yere getiriyor, bu istenen davranis.
      goToFirstMatch: true,
      searchImmediately: true,
    );
  }

  static const int _highlightWordCount = 8;

  // ── Arama ───────────────────────────────────────────────────────────────

  Future<void> _runSearch() async {
    final query = _query.text.trim();
    if (query.isEmpty) return;

    setState(() {
      _searching = true;
      _searchError = null;
      _answer = null;
    });
    try {
      final hits = await _api.search(
        query: query,
        scope: _scope,
        documentId: widget.document.id,
      );
      if (!mounted) return;
      setState(() {
        _hits = hits;
        _activeHit = -1;
        _searching = false;
      });
      if (hits.isEmpty) {
        setState(() => _searchError = 'Sonuç bulunamadı.');
      } else {
        await _goToHit(0);
      }
      _expandSheet();
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _searching = false;
        _searchError = e.message;
      });
    }
  }

  Future<void> _runAnswer() async {
    final query = _query.text.trim();
    if (query.isEmpty) return;

    setState(() {
      _answering = true;
      _searchError = null;
      _answer = null;
    });
    try {
      final result = await _api.answer(
        query: query,
        scope: _scope,
        documentId: widget.document.id,
      );
      if (!mounted) return;
      setState(() {
        _answering = false;
        _answer = result;
        _hits = result.sources;
        _activeHit = -1;
      });
      _expandSheet();
      if (result.sources.isNotEmpty) await _goToHit(0);
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _answering = false;
        _searchError = e.message;
      });
    }
  }

  void _expandSheet() {
    if (!_sheet.isAttached) return;
    if (_sheet.size < 0.4) {
      _sheet.animateTo(
        0.55,
        duration: const Duration(milliseconds: 200),
        curve: Curves.easeOut,
      );
    }
  }

  Future<void> _goToHit(int index) async {
    if (index < 0 || index >= _hits.length) return;
    final hit = _hits[index];

    // Sonuc baska bir belgedeyse o belge icin yeni goruntuleyici acilir:
    // bu ekran tek bir belgenin PDF'ini tutuyor.
    if (hit.documentId != widget.document.id) {
      await _openOtherDocument(hit);
      return;
    }

    setState(() => _activeHit = index);
    await _pdf.goToPage(pageNumber: hit.page);
    _highlight(hit.highlightText);
  }

  Future<void> _openOtherDocument(SearchHit hit) async {
    try {
      final document = await _api.getDocument(hit.documentId);
      if (!mounted) return;
      await Navigator.of(context).push(
        MaterialPageRoute(
          builder: (_) => ViewerScreen(document: document, initialHit: hit),
        ),
      );
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Doküman açılamadı: ${e.message}')),
      );
    }
  }

  Future<void> _askAboutPage() async {
    await showAskSheet(
      context,
      api: _api,
      documentId: widget.document.id,
      documentName: widget.document.displayName,
      page: _page,
    );
  }

  // ── Arayuz ──────────────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title:
            Text(widget.document.displayName, overflow: TextOverflow.ellipsis),
        bottom: PreferredSize(
          preferredSize: const Size.fromHeight(22),
          child: Padding(
            padding: const EdgeInsets.only(bottom: 6),
            child: Text(
              _pageCount == 0 ? '' : 'Sayfa $_page / $_pageCount',
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ),
        ),
        actions: [
          if (_assistantEnabled)
            IconButton(
              onPressed: _askAboutPage,
              icon: const Icon(Icons.auto_awesome_outlined),
              tooltip: 'Bu sayfa hakkında sor',
            ),
        ],
      ),
      body: Stack(
        children: [
          Positioned.fill(child: _buildPdf()),
          _buildSearchSheet(),
        ],
      ),
    );
  }

  Widget _buildPdf() {
    return PdfViewer.uri(
      _api.documentFileUri(widget.document.id),
      controller: _pdf,
      initialPageNumber: widget.initialHit?.page ?? 1,
      params: PdfViewerParams(
        // pdfrx 3.x'te metin secimi ayri bir parametre nesnesiyle veriliyor
        // (1.x'teki enableTextSelection kaldirildi). enabled varsayilan true.
        textSelectionParams: const PdfTextSelectionParams(),
        // Vurgulari cizen geri cagri: searcher'in buldugu eslesmeler
        // sayfanin uzerine boyanir.
        pagePaintCallbacks: [_searcher.pageTextMatchPaintCallback],
        onViewerReady: (document, controller) {
          if (!mounted) return;
          setState(() => _pageCount = document.pages.length);
          final hit = widget.initialHit;
          if (hit != null) _highlight(hit.highlightText);
        },
        onPageChanged: (pageNumber) {
          if (pageNumber != null && mounted) setState(() => _page = pageNumber);
        },
        loadingBannerBuilder: (context, bytesDownloaded, totalBytes) {
          return Center(
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                CircularProgressIndicator(
                  value: totalBytes == null || totalBytes == 0
                      ? null
                      : bytesDownloaded / totalBytes,
                ),
                const SizedBox(height: 12),
                const Text('PDF indiriliyor...'),
              ],
            ),
          );
        },
        errorBannerBuilder: (context, error, stackTrace, documentRef) {
          return Center(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  Icon(
                    Icons.error_outline,
                    size: 48,
                    color: Theme.of(context).colorScheme.error,
                  ),
                  const SizedBox(height: 12),
                  const Text('PDF açılamadı.', textAlign: TextAlign.center),
                  const SizedBox(height: 4),
                  Text(
                    '$error',
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }

  Widget _buildSearchSheet() {
    return DraggableScrollableSheet(
      controller: _sheet,
      initialChildSize: 0.26,
      minChildSize: 0.12,
      maxChildSize: 0.85,
      snap: true,
      snapSizes: const [0.26, 0.55],
      builder: (context, scrollController) {
        final scheme = Theme.of(context).colorScheme;
        return DecoratedBox(
          decoration: BoxDecoration(
            color: scheme.surface,
            borderRadius: const BorderRadius.vertical(top: Radius.circular(16)),
            boxShadow: const [BoxShadow(color: Colors.black26, blurRadius: 8)],
          ),
          child: ListView(
            controller: scrollController,
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
            children: [
              Center(
                child: Container(
                  width: 36,
                  height: 4,
                  margin: const EdgeInsets.only(bottom: 10),
                  decoration: BoxDecoration(
                    color: scheme.outlineVariant,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
              ),
              _buildScopeSelector(),
              const SizedBox(height: 8),
              _buildQueryRow(),
              if (_searchError != null) ...[
                const SizedBox(height: 10),
                Text(
                  _searchError!,
                  style: TextStyle(color: scheme.error, fontSize: 13),
                ),
              ],
              if (_answer != null) ...[
                const SizedBox(height: 12),
                AnswerView(
                  answer: _answer!,
                  onCitationTap: _goToHit,
                  onClose: () => setState(() => _answer = null),
                ),
              ],
              const SizedBox(height: 12),
              ..._buildResults(),
            ],
          ),
        );
      },
    );
  }

  Widget _buildScopeSelector() {
    return DropdownButtonFormField<SearchScope>(
      initialValue: _scope,
      isDense: true,
      decoration: const InputDecoration(
        labelText: 'Arama kapsamı',
        border: OutlineInputBorder(),
        contentPadding: EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      ),
      items: [
        for (final scope in SearchScope.values)
          DropdownMenuItem(value: scope, child: Text(scope.label)),
      ],
      onChanged: (scope) {
        if (scope == null) return;
        setState(() {
          _scope = scope;
          // Kapsam degisince eski cevap gecersiz: kaynaklari artik uyusmuyor.
          _answer = null;
        });
      },
    );
  }

  Widget _buildQueryRow() {
    final busy = _searching || _answering;
    return Column(
      children: [
        TextField(
          controller: _query,
          textInputAction: TextInputAction.search,
          onSubmitted: (_) => _runSearch(),
          decoration: InputDecoration(
            hintText: 'Ne arıyorsun? (örn. motor bakım periyodu)',
            border: const OutlineInputBorder(),
            isDense: true,
            suffixIcon: _query.text.isEmpty
                ? null
                : IconButton(
                    icon: const Icon(Icons.clear),
                    onPressed: () => setState(_query.clear),
                  ),
          ),
          onChanged: (_) => setState(() {}),
        ),
        const SizedBox(height: 8),
        Row(
          children: [
            Expanded(
              child: FilledButton.icon(
                onPressed: busy ? null : _runSearch,
                icon: _searching
                    ? const SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.search),
                label: const Text('Ara'),
              ),
            ),
            if (_assistantEnabled) ...[
              const SizedBox(width: 8),
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: busy ? null : _runAnswer,
                  icon: _answering
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.auto_awesome),
                  label: const Text('Cevapla'),
                ),
              ),
            ],
          ],
        ),
      ],
    );
  }

  List<Widget> _buildResults() {
    if (_hits.isEmpty) {
      return [
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 12),
          child: Text(
            'Henüz arama yapılmadı.',
            style: Theme.of(context).textTheme.bodySmall,
          ),
        ),
      ];
    }

    // Tek belge kapsaminda kaynak satiri gurultu olurdu: hepsi ayni belge.
    final showSource = _scope != SearchScope.document;
    return [
      for (var i = 0; i < _hits.length; i++)
        _buildResultTile(i, _hits[i], showSource),
    ];
  }

  Widget _buildResultTile(int index, SearchHit hit, bool showSource) {
    final scheme = Theme.of(context).colorScheme;
    final active = index == _activeHit;
    final snippet = hit.highlightText;
    return Card(
      elevation: 0,
      color: active ? scheme.primaryContainer : scheme.surfaceContainerHighest,
      margin: const EdgeInsets.only(bottom: 8),
      child: InkWell(
        onTap: () => _goToHit(index),
        borderRadius: BorderRadius.circular(12),
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  // Cevap modunda bu numara cevaptaki [n] ile ayni.
                  if (_answer != null)
                    Container(
                      margin: const EdgeInsets.only(right: 6),
                      padding: const EdgeInsets.symmetric(
                          horizontal: 6, vertical: 1),
                      decoration: BoxDecoration(
                        color: scheme.primary,
                        borderRadius: BorderRadius.circular(4),
                      ),
                      child: Text(
                        '${index + 1}',
                        style: TextStyle(
                          color: scheme.onPrimary,
                          fontSize: 11,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ),
                  Text('Sayfa ${hit.page}',
                      style: const TextStyle(fontSize: 12)),
                  const Spacer(),
                  Text(
                    '%${hit.similarityPercent}',
                    style: TextStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.bold,
                      color: scheme.primary,
                    ),
                  ),
                ],
              ),
              if (showSource)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Row(
                    children: [
                      Icon(
                        hit.role == DocumentRole.standard
                            ? Icons.menu_book_outlined
                            : Icons.description_outlined,
                        size: 13,
                        color: scheme.outline,
                      ),
                      const SizedBox(width: 4),
                      Expanded(
                        child: Text(
                          hit.documentTitle,
                          style: TextStyle(fontSize: 11, color: scheme.outline),
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                    ],
                  ),
                ),
              const SizedBox(height: 6),
              Text(
                snippet.length > 220
                    ? '${snippet.substring(0, 220)}…'
                    : snippet,
                style: const TextStyle(fontSize: 13, height: 1.35),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
