import 'package:flutter/material.dart';

import '../api/api_client.dart';

/// Acik sayfa hakkinda yapay zekaya soru sorma panelini acar.
///
/// Cevap modundan farki: burada baglam aramanin bulduklari degil, o anda
/// acik olan sayfanin metnidir. "Bu sayfada anlamadigim yer" sorulari icin.
Future<void> showAskSheet(
  BuildContext context, {
  required ApiClient api,
  required int documentId,
  required String documentName,
  required int page,
}) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    builder: (_) => _AskSheet(
      api: api,
      documentId: documentId,
      documentName: documentName,
      page: page,
    ),
  );
}

class _AskSheet extends StatefulWidget {
  const _AskSheet({
    required this.api,
    required this.documentId,
    required this.documentName,
    required this.page,
  });

  final ApiClient api;
  final int documentId;
  final String documentName;
  final int page;

  @override
  State<_AskSheet> createState() => _AskSheetState();
}

class _AskSheetState extends State<_AskSheet> {
  final TextEditingController _question = TextEditingController();
  String? _answer;
  String? _error;
  bool _asking = false;

  @override
  void dispose() {
    _question.dispose();
    super.dispose();
  }

  Future<void> _ask() async {
    final question = _question.text.trim();
    if (question.isEmpty || _asking) return;

    setState(() {
      _asking = true;
      _answer = null;
      _error = null;
    });
    try {
      final answer = await widget.api.ask(
        documentId: widget.documentId,
        page: widget.page,
        question: question,
      );
      if (!mounted) return;
      setState(() {
        _answer = answer;
        _asking = false;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.message;
        _asking = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Padding(
      padding: EdgeInsets.fromLTRB(
        16,
        16,
        16,
        16 + MediaQuery.of(context).viewInsets.bottom,
      ),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(Icons.auto_awesome_outlined,
                    size: 18, color: scheme.primary),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'Sayfa ${widget.page} hakkında sor',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 4),
            Text(
              widget.documentName,
              style: Theme.of(context).textTheme.bodySmall,
              overflow: TextOverflow.ellipsis,
            ),
            const SizedBox(height: 14),
            TextField(
              controller: _question,
              autofocus: true,
              minLines: 2,
              maxLines: 4,
              textInputAction: TextInputAction.newline,
              decoration: const InputDecoration(
                hintText: 'Anlamadığın yeri sor (örn. bu bölüm ne anlatıyor?)',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 10),
            FilledButton.icon(
              onPressed: _asking ? null : _ask,
              icon: _asking
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.send),
              label: Text(_asking ? 'Soruluyor...' : 'Sor'),
            ),
            if (_error != null) ...[
              const SizedBox(height: 12),
              Text(_error!,
                  style: TextStyle(color: scheme.error, fontSize: 13)),
            ],
            if (_answer != null) ...[
              const SizedBox(height: 14),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: scheme.surfaceContainerHighest,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Text(
                  _answer!,
                  style: const TextStyle(fontSize: 13, height: 1.45),
                ),
              ),
            ],
            const SizedBox(height: 10),
            Text(
              'Soru ve sayfa metni yapay zekâ servisine (Gemini) gönderilir. '
              'Gizli belgelerde kullanmayın.',
              style: TextStyle(fontSize: 10.5, color: scheme.onSurfaceVariant),
            ),
          ],
        ),
      ),
    );
  }
}
