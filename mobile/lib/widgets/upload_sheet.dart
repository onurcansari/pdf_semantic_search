import 'package:flutter/material.dart';

import '../api/models.dart';

/// Yukleme formunun topladigi bilgiler.
class UploadForm {
  const UploadForm({
    required this.title,
    required this.role,
    required this.tags,
    this.standardCode,
    this.standardVersion,
  });

  final String title;
  final DocumentRole role;
  final List<String> tags;
  final String? standardCode;
  final String? standardVersion;
}

/// Yuklemeden once rol, baslik, kunye ve etiketleri sorar.
/// Kullanici vazgecerse null doner.
Future<UploadForm?> showUploadSheet(
  BuildContext context, {
  required String fileName,
}) {
  return showModalBottomSheet<UploadForm>(
    context: context,
    isScrollControlled: true,
    builder: (_) => _UploadSheet(fileName: fileName),
  );
}

class _UploadSheet extends StatefulWidget {
  const _UploadSheet({required this.fileName});

  final String fileName;

  @override
  State<_UploadSheet> createState() => _UploadSheetState();
}

class _UploadSheetState extends State<_UploadSheet> {
  late final TextEditingController _title = TextEditingController(
    // Sunucu da ayni varsayilani uyguluyor; burada gostermek kullanicinin
    // adi yuklemeden once degistirmesini sagliyor.
    text:
        widget.fileName.replaceAll(RegExp(r'\.pdf$', caseSensitive: false), ''),
  );
  final TextEditingController _tags = TextEditingController();
  final TextEditingController _code = TextEditingController();
  final TextEditingController _version = TextEditingController();
  DocumentRole _role = DocumentRole.report;

  @override
  void dispose() {
    _title.dispose();
    _tags.dispose();
    _code.dispose();
    _version.dispose();
    super.dispose();
  }

  void _submit() {
    Navigator.of(context).pop(
      UploadForm(
        title: _title.text.trim(),
        role: _role,
        tags: _tags.text
            .split(',')
            .map((t) => t.trim())
            .where((t) => t.isNotEmpty)
            .toList(),
        standardCode: _role == DocumentRole.standard ? _code.text.trim() : null,
        standardVersion:
            _role == DocumentRole.standard ? _version.text.trim() : null,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      // Klavye acildiginda alanlarin ustunu kapatmasin.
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
            Text('Dosya yükle', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 4),
            Text(
              widget.fileName,
              style: Theme.of(context).textTheme.bodySmall,
              overflow: TextOverflow.ellipsis,
            ),
            const SizedBox(height: 16),
            SegmentedButton<DocumentRole>(
              segments: const [
                ButtonSegment(
                  value: DocumentRole.report,
                  label: Text('Rapor'),
                  icon: Icon(Icons.description_outlined),
                ),
                ButtonSegment(
                  value: DocumentRole.standard,
                  label: Text('Standart'),
                  icon: Icon(Icons.menu_book_outlined),
                ),
              ],
              selected: {_role},
              onSelectionChanged: (s) => setState(() => _role = s.first),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _title,
              decoration: const InputDecoration(
                labelText: 'Başlık',
                border: OutlineInputBorder(),
              ),
            ),
            if (_role == DocumentRole.standard) ...[
              const SizedBox(height: 12),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _code,
                      decoration: const InputDecoration(
                        labelText: 'Kod',
                        hintText: 'ISO 9001',
                        border: OutlineInputBorder(),
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: TextField(
                      controller: _version,
                      decoration: const InputDecoration(
                        labelText: 'Sürüm',
                        hintText: '2015',
                        border: OutlineInputBorder(),
                      ),
                    ),
                  ),
                ],
              ),
            ],
            const SizedBox(height: 12),
            TextField(
              controller: _tags,
              decoration: const InputDecoration(
                labelText: 'Etiketler',
                hintText: 'virgülle ayır: 2024, tedarikçi',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 20),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: const Text('Vazgeç'),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: FilledButton.icon(
                    onPressed: _submit,
                    icon: const Icon(Icons.upload_file),
                    label: const Text('Yükle'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
