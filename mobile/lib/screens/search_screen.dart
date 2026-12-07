import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../api/models.dart';
import '../app_scope.dart';
import '../widgets/answer_view.dart';
import '../widgets/result_card.dart';
import 'viewer_screen.dart';

/// Uygulamanin ana ekrani: butun belgelerde anlamsal arama.
///
/// Daha once arama yalnizca goruntuleyicinin icinde vardi; "tum
/// belgelerde" aramak icin once rastgele bir belge acmak gerekiyordu.
/// Uygulamanin asil isi arama oldugu icin artik ilk ekran bu.
///
/// Sonuca dokununca ilgili belge acilir ve dogru yere gidilir -- sayfaya,
/// bloga ya da videonun o anina.
class SearchScreen extends StatefulWidget {
  const SearchScreen({super.key});

  @override
  State<SearchScreen> createState() => _SearchScreenState();
}

class _SearchScreenState extends State<SearchScreen> {
  final TextEditingController _query = TextEditingController();
  final FocusNode _focus = FocusNode();

  SearchScope _scope = SearchScope.all;
  String _tag = '';
  MediaType? _type;

  List<TagSummary> _tags = const [];
  List<SearchHit> _hits = const [];
  AnswerResult? _answer;
  final List<String> _recent = [];

  bool _searching = false;
  bool _answering = false;
  bool _assistantEnabled = false;
  bool _searched = false;
  String? _error;

  /// Ayni sorgu gecmiste kac kez durursa dursun liste kisa kalsin.
  static const int _maxRecent = 6;

  ApiClient get _api => AppScope.of(context).api;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _api.listTags().then((t) {
      if (mounted) setState(() => _tags = t);
    }).catchError((_) {
      // Etiketler suslu bir ayrinti; alinamazsa arama yine calisir.
    });
    _api.assistantEnabled().then((e) {
      if (mounted) setState(() => _assistantEnabled = e);
    });
  }

  @override
  void dispose() {
    _query.dispose();
    _focus.dispose();
    super.dispose();
  }

  // ── Arama ───────────────────────────────────────────────────────────────

  Future<void> _search([String? preset]) async {
    final soru = (preset ?? _query.text).trim();
    if (soru.isEmpty) return;
    if (preset != null) _query.text = preset;

    _focus.unfocus();
    setState(() {
      _searching = true;
      _error = null;
      _answer = null;
      _searched = true;
    });

    try {
      final hits = await _api.search(
        query: soru,
        scope: _scope,
        tag: _tag.isEmpty ? null : _tag,
        mediaType: _type,
      );
      if (!mounted) return;
      setState(() {
        _hits = hits;
        _searching = false;
        _remember(soru);
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _searching = false;
        _hits = const [];
        _error = e.message;
      });
    }
  }

  void _remember(String soru) {
    _recent.remove(soru);
    _recent.insert(0, soru);
    if (_recent.length > _maxRecent) _recent.removeLast();
  }

  Future<void> _answerQuery() async {
    final soru = _query.text.trim();
    if (soru.isEmpty) return;

    _focus.unfocus();
    setState(() {
      _answering = true;
      _error = null;
      _searched = true;
    });
    try {
      final sonuc = await _api.answer(query: soru, scope: _scope);
      if (!mounted) return;
      setState(() {
        _answer = sonuc;
        _hits = sonuc.sources;
        _answering = false;
        _remember(soru);
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _answering = false;
        _error = e.message;
      });
    }
  }

  Future<void> _openHit(SearchHit hit) async {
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
        SnackBar(content: Text('Belge açılamadı: ${e.message}')),
      );
    }
  }

  void _clear() {
    setState(() {
      _query.clear();
      _hits = const [];
      _answer = null;
      _error = null;
      _searched = false;
    });
    _focus.requestFocus();
  }

  // ── Gorunum ─────────────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    final mesgul = _searching || _answering;
    return Scaffold(
      body: SafeArea(
        child: Column(
          children: [
            _buildSearchBar(mesgul),
            _buildFilters(),
            if (mesgul) const LinearProgressIndicator(minHeight: 2),
            Expanded(child: _buildBody()),
          ],
        ),
      ),
    );
  }

  Widget _buildSearchBar(bool mesgul) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          TextField(
            controller: _query,
            focusNode: _focus,
            textInputAction: TextInputAction.search,
            onSubmitted: (_) => _search(),
            decoration: InputDecoration(
              hintText: 'Ne arıyorsun?',
              prefixIcon: const Icon(Icons.search),
              suffixIcon: _query.text.isEmpty
                  ? null
                  : IconButton(
                      icon: const Icon(Icons.close),
                      onPressed: _clear,
                      tooltip: 'Temizle',
                    ),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(28),
              ),
              filled: true,
            ),
            // Temizle dugmesi yaziya gore gorunup kayboluyor.
            onChanged: (_) => setState(() {}),
          ),
          if (_assistantEnabled)
            Align(
              alignment: Alignment.centerRight,
              child: TextButton.icon(
                onPressed: mesgul ? null : _answerQuery,
                icon: const Icon(Icons.auto_awesome, size: 18),
                label: const Text('Bunun yerine cevap üret'),
              ),
            ),
        ],
      ),
    );
  }

  /// Kapsam, etiket ve dosya turu suzgecleri.
  Widget _buildFilters() {
    return SizedBox(
      height: 42,
      child: ListView(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.symmetric(horizontal: 12),
        children: [
          _chip(
            label: _scope == SearchScope.standards
                ? 'Standartlar'
                : 'Tüm belgeler',
            selected: _scope == SearchScope.standards,
            icon: Icons.menu_book_outlined,
            onTap: () => setState(() {
              _scope = _scope == SearchScope.standards
                  ? SearchScope.all
                  : SearchScope.standards;
            }),
          ),
          _chip(
            label: _type?.label ?? 'Tür',
            selected: _type != null,
            icon: Icons.filter_alt_outlined,
            onTap: _pickType,
          ),
          if (_tags.isNotEmpty)
            _chip(
              label: _tag.isEmpty ? 'Etiket' : _tag,
              selected: _tag.isNotEmpty,
              icon: Icons.label_outline,
              onTap: _pickTag,
            ),
        ],
      ),
    );
  }

  Widget _chip({
    required String label,
    required bool selected,
    required IconData icon,
    required VoidCallback onTap,
  }) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4),
      child: FilterChip(
        avatar: Icon(icon, size: 17),
        label: Text(label),
        selected: selected,
        onSelected: (_) => onTap(),
      ),
    );
  }

  Future<void> _pickType() async {
    final secim = await showModalBottomSheet<Object>(
      context: context,
      builder: (context) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(
              leading: const Icon(Icons.clear_all),
              title: const Text('Tüm türler'),
              onTap: () => Navigator.of(context).pop('hepsi'),
            ),
            for (final t in MediaType.values)
              ListTile(
                leading: Icon(_typeIcon(t)),
                title: Text(t.label),
                selected: _type == t,
                onTap: () => Navigator.of(context).pop(t),
              ),
          ],
        ),
      ),
    );
    if (secim == null || !mounted) return;
    setState(() => _type = secim is MediaType ? secim : null);
    if (_searched) _search();
  }

  Future<void> _pickTag() async {
    final secim = await showModalBottomSheet<String>(
      context: context,
      builder: (context) => SafeArea(
        child: ListView(
          shrinkWrap: true,
          children: [
            ListTile(
              leading: const Icon(Icons.clear_all),
              title: const Text('Tüm etiketler'),
              onTap: () => Navigator.of(context).pop(''),
            ),
            for (final t in _tags)
              ListTile(
                leading: const Icon(Icons.label_outline),
                title: Text(t.tag),
                trailing: Text('${t.documentCount}'),
                selected: _tag == t.tag,
                onTap: () => Navigator.of(context).pop(t.tag),
              ),
          ],
        ),
      ),
    );
    if (secim == null || !mounted) return;
    setState(() => _tag = secim);
    if (_searched) _search();
  }

  static IconData _typeIcon(MediaType t) {
    switch (t) {
      case MediaType.pdf:
        return Icons.picture_as_pdf_outlined;
      case MediaType.docx:
        return Icons.article_outlined;
      case MediaType.json:
        return Icons.data_object;
      case MediaType.image:
        return Icons.image_outlined;
      case MediaType.video:
        return Icons.movie_outlined;
    }
  }

  /// Sonuclarin ustunde duran hata seridi.
  Widget _buildErrorBanner(String mesaj) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: scheme.errorContainer,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.error_outline, size: 18, color: scheme.onErrorContainer),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              mesaj,
              style: TextStyle(color: scheme.onErrorContainer, fontSize: 13),
            ),
          ),
          IconButton(
            onPressed: () => setState(() => _error = null),
            icon: Icon(Icons.close, size: 18, color: scheme.onErrorContainer),
            visualDensity: VisualDensity.compact,
            tooltip: 'Kapat',
          ),
        ],
      ),
    );
  }

  Widget _buildBody() {
    // Hata varken elde sonuc da varsa sonuclar durur, hata ustte serit
    // olarak cikar. Onceden hata butun govdenin yerine geciyordu: cevap
    // uretme basarisiz olunca (ornegin yapay zeka kotasi bitince) gecerli
    // arama sonuclari da ekrandan siliniyordu.
    if (_error != null && _hits.isEmpty) {
      return _buildMessage(Icons.error_outline, _error!);
    }
    if (!_searched) {
      return _buildIntro();
    }
    if (_searching || _answering) {
      return const SizedBox.shrink();
    }
    if (_hits.isEmpty && _answer == null) {
      return _buildMessage(
        Icons.search_off,
        'Sonuç bulunamadı.\nFarklı kelimelerle dene ya da süzgeçleri kaldır.',
      );
    }

    return ListView(
      padding: const EdgeInsets.fromLTRB(12, 4, 12, 24),
      children: [
        if (_error != null) _buildErrorBanner(_error!),
        if (_answer != null) ...[
          AnswerView(
            answer: _answer!,
            onCitationTap: (i) {
              if (i >= 0 && i < _answer!.sources.length) {
                _openHit(_answer!.sources[i]);
              }
            },
            onClose: () => setState(() => _answer = null),
          ),
          const SizedBox(height: 12),
        ],
        for (final hit in _hits)
          ResultCard(hit: hit, onTap: () => _openHit(hit)),
      ],
    );
  }

  /// Ilk acilista: ne yapilacagini soyleyen ekran ve son aramalar.
  Widget _buildIntro() {
    final scheme = Theme.of(context).colorScheme;
    return ListView(
      padding: const EdgeInsets.fromLTRB(24, 24, 24, 24),
      children: [
        if (_recent.isNotEmpty) ...[
          Text('Son aramalar', style: Theme.of(context).textTheme.labelLarge),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final r in _recent)
                ActionChip(
                  avatar: const Icon(Icons.history, size: 17),
                  label: Text(r),
                  onPressed: () => _search(r),
                ),
            ],
          ),
          const SizedBox(height: 28),
        ],
        Icon(Icons.search, size: 52, color: scheme.outline),
        const SizedBox(height: 12),
        Text(
          'Belgelerinde anlamca ara',
          textAlign: TextAlign.center,
          style: Theme.of(context).textTheme.titleMedium,
        ),
        const SizedBox(height: 8),
        Text(
          'Aradığın kelimenin birebir geçmesi gerekmez. PDF, Word, JSON, '
          'fotoğraf ve videolarda aynı anda arar; sonuca dokununca belgenin '
          'tam o yerine gider.',
          textAlign: TextAlign.center,
          style: Theme.of(context)
              .textTheme
              .bodyMedium
              ?.copyWith(color: scheme.onSurfaceVariant),
        ),
      ],
    );
  }

  Widget _buildMessage(IconData icon, String text) {
    final scheme = Theme.of(context).colorScheme;
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(32),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 48, color: scheme.outline),
            const SizedBox(height: 12),
            Text(
              text,
              textAlign: TextAlign.center,
              style: Theme.of(context)
                  .textTheme
                  .bodyMedium
                  ?.copyWith(color: scheme.onSurfaceVariant),
            ),
          ],
        ),
      ),
    );
  }
}
