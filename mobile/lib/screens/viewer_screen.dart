import 'package:flutter/material.dart';
import 'package:pdfrx/pdfrx.dart';
import 'package:video_player/video_player.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:webview_flutter/webview_flutter.dart';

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

  // PDF disindaki bicimler icin. PDF'te pdfrx kendi icinde tutuyor.
  List<DocumentUnit> _units = const [];
  bool _unitsLoading = false;
  String? _unitsError;
  int _activeUnit = -1;
  final ScrollController _unitScroll = ScrollController();
  final Map<int, GlobalKey> _unitKeys = {};
  VideoPlayerController? _video;
  // Baglantiyla eklenen (YouTube) videolar icin: dosya sunucuda olmadigi
  // icin video_player oynatamaz, gomulu oynatici gerekiyor.
  WebViewController? _embed;
  bool _prepared = false;

  bool get _isEmbedded => widget.document.isEmbedded;

  MediaType get _type => widget.document.mediaType;
  bool get _isPdf => _type == MediaType.pdf;

  ApiClient get _api => AppScope.of(context).api;

  @override
  void initState() {
    super.initState();
    _page = widget.initialHit?.page ?? 1;
    // Hazirlik initState'te YAPILAMAZ: _api, AppScope.of(context) cagirir ve
    // InheritedWidget'a initState tamamlanmadan bagimlilik kurulamaz.
    // didChangeDependencies'e birakiliyor.
  }

  /// PDF disindaki belgeler icin gereken veriyi hazirlar.
  ///
  /// Gorselde dosya dogrudan gosterilir ama altinda indekslenen metni de
  /// gostermek icin birimler aliniyor: kullanici neyin arandigini gormeli.
  Future<void> _prepareNonPdf() async {
    if (_type == MediaType.video && _isEmbedded) {
      _embed = WebViewController()
        ..setJavaScriptMode(JavaScriptMode.unrestricted)
        ..setBackgroundColor(Colors.black);
      _gomuluYukle(0);
    } else if (_type == MediaType.video) {
      final controller = VideoPlayerController.networkUrl(
        _api.documentFileUri(widget.document.id),
      );
      _video = controller;
      controller.initialize().then((_) {
        if (!mounted) return;
        setState(() {});
        final hit = widget.initialHit;
        // Baska bir belgeden gelen sonuc, acilista o ana atlasin.
        if (hit != null) _seekVideo(hit.page);
      }).catchError((Object e) {
        if (mounted) setState(() => _unitsError = 'Video açılamadı: $e');
      });
    }

    setState(() => _unitsLoading = true);
    try {
      final units = await _api.listUnits(widget.document.id);
      if (!mounted) return;
      setState(() {
        _units = units;
        _unitsLoading = false;
      });
      final hit = widget.initialHit;
      if (hit != null && _type != MediaType.image) {
        WidgetsBinding.instance
            .addPostFrameCallback((_) => _focusUnit(hit.page));
      }
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _unitsLoading = false;
        _unitsError = e.message;
      });
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _api.assistantEnabled().then((enabled) {
      if (mounted) setState(() => _assistantEnabled = enabled);
    });
    // didChangeDependencies birden fazla kez cagrilabilir; hazirlik bir kez.
    if (!_isPdf && !_prepared) {
      _prepared = true;
      _prepareNonPdf();
    }
  }

  @override
  void dispose() {
    _searcher.removeListener(_onSearcherChanged);
    _searcher.dispose();
    _query.dispose();
    _sheet.dispose();
    _unitScroll.dispose();
    _video?.dispose();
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

    // Hedefin ne oldugu belgenin turune gore degisir: PDF'te sayfa,
    // Word/JSON'da blok, videoda bir an. Sunucudan gelen `page` alani
    // hepsinde birim numarasidir (videoda saniye).
    switch (_type) {
      case MediaType.pdf:
        await _pdf.goToPage(pageNumber: hit.page);
        _highlight(hit.highlightText);
      case MediaType.video:
        _seekVideo(hit.page);
        _focusUnit(hit.page);
      case MediaType.image:
        break; // Tek birim var, gidilecek bir yer yok.
      case MediaType.docx:
      case MediaType.json:
        _focusUnit(hit.page);
    }
  }

  /// Videoyu YouTube uygulamasinda (ya da tarayicida) acar.
  Future<void> _openSourceUrl() async {
    final adres = widget.document.sourceUrl;
    if (adres == null || adres.isEmpty) return;
    final acildi = await launchUrl(
      Uri.parse(adres),
      mode: LaunchMode.externalApplication,
    );
    if (!acildi && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Bağlantı açılamadı.')),
      );
    }
  }

  /// Gomulu oynaticiyi verilen saniyeden baslatir.
  ///
  /// Adres dogrudan `loadRequest` ile acilsaydi WebView'in bir kaynagi
  /// (origin) olmaz, YouTube gommeyi reddederdi ("Error 153"). Bu yuzden
  /// iframe, `baseUrl` verilmis kucuk bir HTML sayfasinin icine konuyor:
  /// istek artik gecerli bir kaynaktan gidiyor.
  void _gomuluYukle(int saniye) {
    final gomulu = _embed;
    final adres = widget.document.embedUrl;
    if (gomulu == null || adres == null) return;

    final an = saniye < 0 ? 0 : saniye;
    final otomatik = saniye > 0 ? 1 : 0;
    final html = '''
<!DOCTYPE html>
<html><head><meta name="viewport" content="width=device-width, initial-scale=1">
<style>html,body{margin:0;height:100%;background:#000;overflow:hidden}
iframe{border:0;width:100%;height:100%}</style></head>
<body><iframe src="$adres?start=$an&autoplay=$otomatik&playsinline=1"
  allow="accelerometer; encrypted-media; picture-in-picture"
  allowfullscreen></iframe></body></html>''';

    gomulu.loadHtmlString(html, baseUrl: 'https://www.youtube.com');
  }

  /// Videoyu verilen saniyeye alir ve oynatir.
  void _seekVideo(int seconds) {
    if (_embed != null) {
      // Sayfa baslangic saniyesiyle yeniden kuruluyor. IFrame API'sini
      // surmek icin sayfaya betik enjekte etmek gerekirdi; tek islevi
      // atlamak olan bir sey icin degmez.
      _gomuluYukle(seconds);
      return;
    }

    final video = _video;
    if (video == null || !video.value.isInitialized) return;
    video.seekTo(Duration(seconds: seconds < 0 ? 0 : seconds));
    video.play();
  }

  /// Metin birimini one cikarir ve gorus alanina kaydirir.
  void _focusUnit(int unitNumber) {
    setState(() => _activeUnit = unitNumber);
    final key = _unitKeys[unitNumber];
    final ctx = key?.currentContext;
    if (ctx == null) return;
    Scrollable.ensureVisible(
      ctx,
      duration: const Duration(milliseconds: 300),
      alignment: 0.1,
    );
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
              _subtitle(),
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ),
        ),
        actions: [
          // "Bu sayfa hakkinda sor" PDF'in sayfa metnine dayaniyor;
          // diger turlerde karsiligi yok.
          if (_assistantEnabled && _isPdf)
            IconButton(
              onPressed: _askAboutPage,
              icon: const Icon(Icons.auto_awesome_outlined),
              tooltip: 'Bu sayfa hakkında sor',
            ),
        ],
      ),
      body: Stack(
        children: [
          Positioned.fill(child: _buildBody()),
          _buildSearchSheet(),
        ],
      ),
    );
  }

  String _subtitle() {
    switch (_type) {
      case MediaType.pdf:
        return _pageCount == 0 ? '' : 'Sayfa $_page / $_pageCount';
      case MediaType.image:
        return 'Görsel';
      case MediaType.video:
      case MediaType.docx:
      case MediaType.json:
        if (_units.isEmpty) return _type.label;
        return '${_type.label} · ${_units.length} ${_type.unitName}';
    }
  }

  /// Belgenin turune gore govdeyi secer.
  Widget _buildBody() {
    switch (_type) {
      case MediaType.pdf:
        return _buildPdf();
      case MediaType.image:
        return _buildImage();
      case MediaType.video:
        return _buildVideo();
      case MediaType.docx:
      case MediaType.json:
        return _buildUnits();
    }
  }

  Widget _buildImage() {
    return ListView(
      padding: const EdgeInsets.fromLTRB(12, 12, 12, 320),
      children: [
        ClipRRect(
          borderRadius: BorderRadius.circular(8),
          child: InteractiveViewer(
            maxScale: 5,
            child: Image.network(
              _api.documentFileUri(widget.document.id).toString(),
              errorBuilder: (_, __, ___) => const Padding(
                padding: EdgeInsets.all(24),
                child: Text('Görsel yüklenemedi.'),
              ),
            ),
          ),
        ),
        // Gorselin aranabilir metni: kullanici neyin indekslendigini gormeli.
        if (_units.isNotEmpty && _units.first.text.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: Card(
              margin: EdgeInsets.zero,
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('Aranabilir metin',
                        style: Theme.of(context).textTheme.labelMedium),
                    const SizedBox(height: 6),
                    Text(_units.first.text),
                  ],
                ),
              ),
            ),
          ),
      ],
    );
  }

  Widget _buildVideo() {
    final gomulu = _embed;
    if (gomulu != null) {
      return Column(
        children: [
          AspectRatio(
              aspectRatio: 16 / 9, child: WebViewWidget(controller: gomulu)),
          // Gomulu oynatici her zaman calismaz: videonun sahibi gommeyi
          // kapatmis olabilir ya da cihazda YouTube'un bekledigi oynatma
          // bilesenleri bulunmayabilir (emulatorde boyle). Dokum ve arama
          // yine calisir; izlemek icin garantili bir cikis yolu birakiliyor.
          Align(
            alignment: Alignment.centerRight,
            child: TextButton.icon(
              onPressed: _openSourceUrl,
              icon: const Icon(Icons.open_in_new, size: 18),
              label: const Text("YouTube'da aç"),
            ),
          ),
          Expanded(child: _buildUnits(onTapUnit: _seekVideo)),
        ],
      );
    }

    final video = _video;
    return Column(
      children: [
        if (video != null && video.value.isInitialized)
          AspectRatio(
            aspectRatio: video.value.aspectRatio,
            child: Stack(
              alignment: Alignment.bottomCenter,
              children: [
                VideoPlayer(video),
                VideoProgressIndicator(video, allowScrubbing: true),
                Positioned(
                  bottom: 8,
                  child: IconButton.filledTonal(
                    onPressed: () => setState(() {
                      video.value.isPlaying ? video.pause() : video.play();
                    }),
                    icon: Icon(
                        video.value.isPlaying ? Icons.pause : Icons.play_arrow),
                  ),
                ),
              ],
            ),
          )
        else
          const AspectRatio(
            aspectRatio: 16 / 9,
            child: Center(child: CircularProgressIndicator()),
          ),
        // Dokum: bir bolume dokununca videonun o anina atlanir.
        Expanded(child: _buildUnits(onTapUnit: _seekVideo)),
      ],
    );
  }

  /// Metin birimlerini listeler (Word blogu, JSON kaydi, video dokumu).
  Widget _buildUnits({void Function(int seconds)? onTapUnit}) {
    if (_unitsLoading) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_unitsError != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text('Belge okunamadı: $_unitsError',
              textAlign: TextAlign.center),
        ),
      );
    }
    if (_units.isEmpty) {
      return const Center(child: Text('Bu belgeden metin çıkarılamadı.'));
    }

    final scheme = Theme.of(context).colorScheme;
    return ListView.builder(
      controller: _unitScroll,
      padding: const EdgeInsets.fromLTRB(12, 12, 12, 320),
      itemCount: _units.length,
      itemBuilder: (context, i) {
        final unit = _units[i];
        final key = _unitKeys.putIfAbsent(unit.number, GlobalKey.new);
        final active = unit.number == _activeUnit;
        return Card(
          key: key,
          margin: const EdgeInsets.only(bottom: 8),
          color: active ? scheme.primaryContainer : null,
          child: InkWell(
            onTap: onTapUnit == null ? null : () => onTapUnit(unit.number),
            borderRadius: BorderRadius.circular(12),
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    unit.locator,
                    style: Theme.of(context).textTheme.labelSmall?.copyWith(
                          color: scheme.primary,
                          fontWeight: FontWeight.bold,
                        ),
                  ),
                  const SizedBox(height: 4),
                  Text(unit.text),
                ],
              ),
            ),
          ),
        );
      },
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
                  // "Sayfa 2" bir Word belgesinde yanlis olurdu; etiketi
                  // sunucu belgenin turune gore uretiyor.
                  Text(hit.locatorLabel, style: const TextStyle(fontSize: 12)),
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
