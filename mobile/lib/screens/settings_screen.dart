import 'package:flutter/material.dart';

/// Backend adresini kullaniciya sordurup geri doner (kaydetmeyi cagiran
/// ekrana birakir, bu ekran sadece URL toplar).
class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key, required this.currentUrl});

  final String currentUrl;

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  late final TextEditingController _controller =
      TextEditingController(text: widget.currentUrl);

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _save() {
    final url = _controller.text.trim();
    if (url.isEmpty) return;
    Navigator.of(context).pop(url);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Sunucu adresi')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          TextField(
            controller: _controller,
            decoration: const InputDecoration(
              labelText: 'Backend adresi',
              hintText: 'http://10.0.2.2:8000',
              border: OutlineInputBorder(),
            ),
            keyboardType: TextInputType.url,
            autofocus: true,
            onSubmitted: (_) => _save(),
          ),
          const SizedBox(height: 20),
          FilledButton.icon(
            onPressed: _save,
            icon: const Icon(Icons.save_outlined),
            label: const Text('Kaydet'),
          ),
          const SizedBox(height: 28),
          const Text(
            'Nasıl ayarlanır?',
            style: TextStyle(fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 8),
          const Text(
            '• Android emulator: http://10.0.2.2:8000 — bu adres, emulator\'un '
            'kendisini çalıştıran bilgisayarın localhost\'una karşılık gelir.\n\n'
            '• Gerçek telefon: bilgisayarının yerel ağ IP adresini yaz '
            '(örn. http://192.168.1.23:8000). Telefon ile bilgisayar aynı '
            'WiFi ağında olmalı.\n\n'
            'Backend\'i şu şekilde başlat:\n'
            'uvicorn main:app --host 0.0.0.0 --port 8000\n\n'
            '--host 0.0.0.0 şart: varsayılan 127.0.0.1 yalnızca bilgisayarın '
            'kendisinden erişime açar, telefon göremez.',
          ),
        ],
      ),
    );
  }
}
