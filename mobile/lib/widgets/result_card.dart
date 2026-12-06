import 'package:flutter/material.dart';

import '../api/models.dart';

/// Tek bir arama sonucu.
///
/// Hem ana ekrandaki genel arama hem goruntuleyicinin "bu belgede ara"
/// paneli bunu kullanir: iki yerde de sonuc ayni bilgileri tasiyor ve
/// ayni sekilde davranıyor.
///
/// Belge adi genel aramada gerekli (sonuclar farkli belgelerden gelir),
/// tek belgede gereksiz; `showDocument` bunu ayiriyor.
class ResultCard extends StatelessWidget {
  const ResultCard({
    super.key,
    required this.hit,
    required this.onTap,
    this.showDocument = true,
    this.active = false,
  });

  final SearchHit hit;
  final VoidCallback onTap;
  final bool showDocument;

  /// Goruntuleyicide su an gidilen sonuc.
  final bool active;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final metinler = Theme.of(context).textTheme;

    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      color: active ? scheme.primaryContainer : null,
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(12, 10, 12, 12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  if (hit.number != null) ...[
                    // Cevap modunda kaynak numarasi: metindeki [1] ile esler.
                    _Rozet(
                      text: '${hit.number}',
                      bg: scheme.primary,
                      fg: scheme.onPrimary,
                    ),
                    const SizedBox(width: 6),
                  ],
                  Icon(_icon(hit.mediaType), size: 15, color: scheme.primary),
                  const SizedBox(width: 5),
                  Text(
                    hit.locatorLabel,
                    style: metinler.labelMedium?.copyWith(
                      color: scheme.primary,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  const Spacer(),
                  // Benzerlik puani: kullanici sonucun ne kadar guvenilir
                  // oldugunu gorebilsin.
                  Text(
                    '%${hit.similarityPercent}',
                    style: metinler.labelMedium?.copyWith(
                      color: scheme.onSurfaceVariant,
                    ),
                  ),
                ],
              ),
              if (showDocument) ...[
                const SizedBox(height: 4),
                Text(
                  hit.documentTitle,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: metinler.labelSmall
                      ?.copyWith(color: scheme.onSurfaceVariant),
                ),
              ],
              const SizedBox(height: 6),
              Text(
                hit.text,
                maxLines: 4,
                overflow: TextOverflow.ellipsis,
                style: metinler.bodyMedium,
              ),
            ],
          ),
        ),
      ),
    );
  }

  static IconData _icon(MediaType t) {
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
}

class _Rozet extends StatelessWidget {
  const _Rozet({required this.text, required this.bg, required this.fg});

  final String text;
  final Color bg;
  final Color fg;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 1),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(8),
      ),
      child: Text(
        text,
        style: TextStyle(color: fg, fontSize: 11, fontWeight: FontWeight.bold),
      ),
    );
  }
}

/// Belge kartlarindaki kucuk etiket. Dokununca o etikete gore suzer.
class TagPill extends StatelessWidget {
  const TagPill({super.key, required this.tag, required this.onTap});

  final String tag;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(20),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
        decoration: BoxDecoration(
          color: scheme.surfaceContainerHighest,
          borderRadius: BorderRadius.circular(20),
        ),
        child: Text(
          tag,
          style: Theme.of(context)
              .textTheme
              .labelSmall
              ?.copyWith(color: scheme.onSurfaceVariant),
        ),
      ),
    );
  }
}
