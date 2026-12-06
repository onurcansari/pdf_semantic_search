import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../api/models.dart';
import '../app_scope.dart';
import '../widgets/answer_view.dart';
import 'viewer_screen.dart';

/// Belgelerle konusan asistan.
///
/// Cevap modundan farki, aramayi modelin kendisinin yapmasi: soruyu anlayip
/// gerekirse role, etikete ya da dosya turune gore daraltarak birden fazla
/// arama yapabiliyor.
///
/// Sohbet gecmisi sunucuda tutulmaz; her istekte buradan gonderilir.
class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key});

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  final TextEditingController _input = TextEditingController();
  final ScrollController _scroll = ScrollController();
  final List<ChatMessage> _messages = [];
  bool _busy = false;

  ApiClient get _api => AppScope.of(context).api;

  static const List<String> _ornekler = [
    'Hangi belgeler yüklü?',
    'Standartlarda titreşim eşiği kaç?',
  ];

  @override
  void dispose() {
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  Future<void> _send([String? preset]) async {
    final soru = (preset ?? _input.text).trim();
    if (soru.isEmpty || _busy) return;

    setState(() {
      _messages.add(ChatMessage(role: 'user', content: soru));
      _busy = true;
      _input.clear();
    });
    _scrollToEnd();

    try {
      // Gecmis her istekte gonderiliyor; sunucu durum tutmuyor.
      final sonuc = await _api.chat(_messages);
      if (!mounted) return;
      setState(() {
        _messages.add(ChatMessage(
          role: 'assistant',
          content: sonuc.reply,
          sources: sonuc.sources,
          toolCalls: sonuc.toolCalls,
        ));
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _messages.add(ChatMessage(
          role: 'assistant',
          content: e.message,
          isError: true,
        ));
      });
    } finally {
      if (mounted) setState(() => _busy = false);
      _scrollToEnd();
    }
  }

  void _scrollToEnd() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scroll.hasClients) return;
      _scroll.animateTo(
        _scroll.position.maxScrollExtent,
        duration: const Duration(milliseconds: 250),
        curve: Curves.easeOut,
      );
    });
  }

  /// Bir kaynaga dokunuldugunda o belgeyi acar ve ilgili yere gider.
  Future<void> _openSource(SearchHit hit) async {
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

  @override
  Widget build(BuildContext context) {
    // AppBar yok: baslik kabukta (HomeShell). Temizleme dugmesi giris
    // satirinin yanina tasindi.
    return Scaffold(
      body: Column(
        children: [
          Expanded(
            child: _messages.isEmpty && !_busy
                ? _buildEmpty()
                : ListView.builder(
                    controller: _scroll,
                    padding: const EdgeInsets.all(12),
                    itemCount: _messages.length + (_busy ? 1 : 0),
                    itemBuilder: (context, i) {
                      if (i >= _messages.length) {
                        return const _PendingBubble();
                      }
                      return _buildMessage(_messages[i]);
                    },
                  ),
          ),
          const Divider(height: 1),
          _buildInput(),
        ],
      ),
    );
  }

  Widget _buildEmpty() {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(28),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.forum_outlined, size: 56),
            const SizedBox(height: 12),
            Text(
              'Belgelerin hakkında soru sor. Asistan aramayı kendisi yapar; '
              'gerekirse role, etikete veya dosya türüne göre daraltır.',
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodyMedium,
            ),
            const SizedBox(height: 16),
            for (final ornek in _ornekler)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: OutlinedButton(
                  onPressed: () => _send(ornek),
                  child: Text(ornek),
                ),
              ),
          ],
        ),
      ),
    );
  }

  Widget _buildMessage(ChatMessage message) {
    final scheme = Theme.of(context).colorScheme;
    final kullanici = message.isUser;

    return Align(
      alignment: kullanici ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(12),
        constraints: const BoxConstraints(maxWidth: 520),
        decoration: BoxDecoration(
          color: message.isError
              ? scheme.errorContainer
              : kullanici
                  ? scheme.primaryContainer
                  : scheme.surfaceContainerHighest,
          borderRadius: BorderRadius.circular(12),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // Modelin hangi araclari cagirdigini gostermek, cevabin nereden
            // geldigini anlasilir kiliyor.
            if (message.toolCalls.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Text(
                  message.toolCalls.map((t) => t.summary).join(' · '),
                  style: Theme.of(context).textTheme.labelSmall,
                ),
              ),
            if (kullanici || message.isError)
              Text(message.content)
            else
              // Kaynaklar arama sonuclariyla ayni bicimde geldigi icin
              // cevap modundaki gorunum oldugu gibi kullaniliyor.
              AnswerBody(
                text: message.content,
                sourceCount: message.sources.length,
                onCitationTap: (i) {
                  if (i >= 0 && i < message.sources.length) {
                    _openSource(message.sources[i]);
                  }
                },
              ),
          ],
        ),
      ),
    );
  }

  Widget _buildInput() {
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 8, 12, 12),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          Expanded(
            child: TextField(
              controller: _input,
              minLines: 1,
              maxLines: 4,
              textInputAction: TextInputAction.send,
              onSubmitted: (_) => _send(),
              decoration: const InputDecoration(
                border: OutlineInputBorder(),
                hintText: 'Sorunu yaz',
                isDense: true,
              ),
            ),
          ),
          const SizedBox(width: 8),
          if (_messages.isNotEmpty)
            IconButton(
              tooltip: 'Sohbeti temizle',
              onPressed: _busy ? null : () => setState(_messages.clear),
              icon: const Icon(Icons.delete_sweep_outlined),
            ),
          FilledButton(
            onPressed: _busy ? null : () => _send(),
            child: const Icon(Icons.send),
          ),
        ],
      ),
    );
  }
}

class _PendingBubble extends StatelessWidget {
  const _PendingBubble();

  @override
  Widget build(BuildContext context) {
    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: Theme.of(context).colorScheme.surfaceContainerHighest,
          borderRadius: BorderRadius.circular(12),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            const SizedBox(
              width: 14,
              height: 14,
              child: CircularProgressIndicator(strokeWidth: 2),
            ),
            const SizedBox(width: 10),
            Text('Arıyor…', style: Theme.of(context).textTheme.bodyMedium),
          ],
        ),
      ),
    );
  }
}
