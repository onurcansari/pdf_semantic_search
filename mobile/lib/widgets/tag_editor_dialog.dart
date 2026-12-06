import 'package:flutter/material.dart';

/// Belgenin etiketlerini duzenler. Kullanici vazgecerse null, kaydederse
/// yeni etiket listesi doner (bos liste = etiketleri sil).
///
/// Normalize etme (bosluk kirpma, tekrar ayiklama) sunucuda yapiliyor;
/// burada yalnizca bos girdiler atilir ki gereksiz istek gitmesin.
Future<List<String>?> showTagEditorDialog(
  BuildContext context, {
  required String documentName,
  required List<String> currentTags,
}) {
  final controller = TextEditingController(text: currentTags.join(', '));
  return showDialog<List<String>>(
    context: context,
    builder: (context) => AlertDialog(
      title: const Text('Etiketleri düzenle'),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(documentName, style: Theme.of(context).textTheme.bodySmall),
          const SizedBox(height: 12),
          TextField(
            controller: controller,
            autofocus: true,
            decoration: const InputDecoration(
              labelText: 'Etiketler',
              hintText: 'virgülle ayır, boş bırak = etiketleri sil',
              border: OutlineInputBorder(),
            ),
            onSubmitted: (_) =>
                Navigator.of(context).pop(_parse(controller.text)),
          ),
        ],
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Vazgeç'),
        ),
        FilledButton(
          onPressed: () => Navigator.of(context).pop(_parse(controller.text)),
          child: const Text('Kaydet'),
        ),
      ],
    ),
  ).whenComplete(controller.dispose);
}

List<String> _parse(String raw) {
  return raw
      .split(',')
      .map((t) => t.trim())
      .where((t) => t.isNotEmpty)
      .toList();
}
