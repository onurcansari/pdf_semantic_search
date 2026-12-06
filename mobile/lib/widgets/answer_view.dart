import 'package:flutter/material.dart';

import '../api/models.dart';

/// Cevap modunun sonucunu gosterir: tek cevap + tiklanabilir kaynak numaralari.
///
/// Cevaptaki `[1]`, `[2]` numaralari kaynak listesinin siralariyla eslesir;
/// birine dokununca goruntuleyici o pasajin sayfasina gider.
class AnswerView extends StatelessWidget {
  const AnswerView({
    super.key,
    required this.answer,
    required this.onCitationTap,
    required this.onClose,
  });

  final AnswerResult answer;

  /// Kaynak numarasina dokunuldu: parametre 0'dan baslayan liste sirasi.
  final void Function(int index) onCitationTap;
  final VoidCallback onClose;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.fromLTRB(12, 8, 8, 12),
      decoration: BoxDecoration(
        color: scheme.primaryContainer,
        border: Border.all(color: scheme.primary.withValues(alpha: 0.4)),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(Icons.auto_awesome, size: 15, color: scheme.primary),
              const SizedBox(width: 6),
              Text(
                'Cevap',
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.bold,
                  color: scheme.primary,
                ),
              ),
              const Spacer(),
              IconButton(
                onPressed: onClose,
                icon: const Icon(Icons.close, size: 16),
                visualDensity: VisualDensity.compact,
                tooltip: 'Cevabı kapat',
              ),
            ],
          ),
          if (!answer.found)
            Text(answer.message,
                style: const TextStyle(fontSize: 13, height: 1.4))
          else ...[
            AnswerBody(
              text: answer.answer,
              sourceCount: answer.sources.length,
              onCitationTap: onCitationTap,
            ),
            const SizedBox(height: 8),
            Text(
              '${answer.sources.length} pasaja dayanıyor. Numaralara dokunarak '
              'kaynağa gidebilirsin. Soru ve pasajlar yapay zekâ servisine '
              '(Gemini) gönderilir.',
              style: TextStyle(fontSize: 10.5, color: scheme.onSurfaceVariant),
            ),
          ],
        ],
      ),
    );
  }
}

/// Cevabin govdesi: paragraflar, "- " maddeleri, **kalin** yazi ve [n] kaynaklari.
///
/// Hem cevap modu hem sohbet bu govdeyi kullanir: ikisinde de model ayni
/// bicimde yaziyor ve [n] atiflari ayni sekilde kaynaga baglaniyor.
///
/// Tam bir Markdown ayristiricisi degil; modelin sistem talimatinda yalnizca
/// bu uc bicim isteniyor, bu yuzden bir bagimlilik eklemek yerine kucuk bir
/// ayristirici yeterli. Model baska bir bicim gonderse metin olarak gorunur.
class AnswerBody extends StatelessWidget {
  const AnswerBody({
    super.key,
    required this.text,
    required this.sourceCount,
    required this.onCitationTap,
  });

  final String text;
  final int sourceCount;
  final void Function(int index) onCitationTap;

  static final RegExp _blankLine = RegExp(r'\n\s*\n');
  static final RegExp _bullet = RegExp(r'^[-*•]\s+');

  @override
  Widget build(BuildContext context) {
    final blocks = text.trim().split(_blankLine);
    final widgets = <Widget>[];

    for (final block in blocks) {
      final lines = block
          .split('\n')
          .map((l) => l.trim())
          .where((l) => l.isNotEmpty)
          .toList();
      if (lines.isEmpty) continue;

      if (lines.every((l) => _bullet.hasMatch(l))) {
        for (final line in lines) {
          widgets.add(
            Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('•  ',
                      style: TextStyle(fontSize: 13, height: 1.45)),
                  Expanded(
                      child: _line(context, line.replaceFirst(_bullet, ''))),
                ],
              ),
            ),
          );
        }
      } else {
        widgets.add(
          Padding(
            padding: const EdgeInsets.only(bottom: 6),
            child: _line(context, lines.join(' ')),
          ),
        );
      }
    }

    return Column(
        crossAxisAlignment: CrossAxisAlignment.start, children: widgets);
  }

  Widget _line(BuildContext context, String line) {
    return Text.rich(
      TextSpan(children: _spans(context, line)),
      style: const TextStyle(fontSize: 13, height: 1.45),
    );
  }

  /// Satiri **kalin** ve [n] parcalarina ayirip span listesi uretir.
  List<InlineSpan> _spans(BuildContext context, String line) {
    final pattern = RegExp(r'\*\*(.+?)\*\*|\[(\d{1,2})\]');
    final spans = <InlineSpan>[];
    var index = 0;

    for (final match in pattern.allMatches(line)) {
      if (match.start > index) {
        spans.add(TextSpan(text: line.substring(index, match.start)));
      }
      final bold = match.group(1);
      final citation = match.group(2);

      if (bold != null) {
        spans.add(
          TextSpan(
              text: bold, style: const TextStyle(fontWeight: FontWeight.bold)),
        );
      } else if (citation != null) {
        final number = int.parse(citation);
        // Olmayan bir kaynaga isaret ediyorsa tiklanabilir yapilmaz,
        // metin oldugu gibi kalir.
        if (number >= 1 && number <= sourceCount) {
          spans.add(_citationSpan(context, number));
        } else {
          spans.add(TextSpan(text: match.group(0)));
        }
      }
      index = match.end;
    }
    if (index < line.length) spans.add(TextSpan(text: line.substring(index)));
    return spans;
  }

  InlineSpan _citationSpan(BuildContext context, int number) {
    final scheme = Theme.of(context).colorScheme;
    return WidgetSpan(
      alignment: PlaceholderAlignment.middle,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 2),
        child: InkWell(
          onTap: () => onCitationTap(number - 1),
          borderRadius: BorderRadius.circular(4),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1),
            decoration: BoxDecoration(
              color: scheme.surface,
              border: Border.all(color: scheme.primary),
              borderRadius: BorderRadius.circular(4),
            ),
            child: Text(
              '$number',
              style: TextStyle(
                fontSize: 10.5,
                fontWeight: FontWeight.bold,
                color: scheme.primary,
              ),
            ),
          ),
        ),
      ),
    );
  }
}
