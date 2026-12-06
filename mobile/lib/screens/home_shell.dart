import 'package:flutter/material.dart';

import '../app_scope.dart';
import 'chat_screen.dart';
import 'documents_screen.dart';
import 'search_screen.dart';
import 'settings_screen.dart';

/// Uygulamanin kokü: alt gezinme ve uc ana bolum.
///
/// Arama ilk sirada, cunku uygulamanin asil isi o. Daha once belge listesi
/// ana ekrandi ve arama yalnizca bir belge acildiktan sonra ulasilabiliyordu.
///
/// Bolumler `IndexedStack` icinde duruyor: sekme degistiginde ekranlar
/// yeniden kurulmuyor, yani arama sonuclari ya da sohbet gecmisi
/// belgelere bakip donunce kaybolmuyor.
class HomeShell extends StatefulWidget {
  const HomeShell({super.key});

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _index = 0;

  static const _basliklar = ['Ara', 'Belgeler', 'Sohbet'];

  Future<void> _openSettings() async {
    final scope = AppScope.of(context);
    final url = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (_) => SettingsScreen(currentUrl: scope.backendUrl),
      ),
    );
    if (url != null) await scope.onBackendUrlChanged(url);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(_basliklar[_index]),
        actions: [
          IconButton(
            tooltip: 'Sunucu adresi',
            icon: const Icon(Icons.settings_outlined),
            onPressed: _openSettings,
          ),
        ],
      ),
      body: IndexedStack(
        index: _index,
        children: const [
          SearchScreen(),
          DocumentsScreen(),
          ChatScreen(),
        ],
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _index,
        onDestinationSelected: (i) => setState(() => _index = i),
        destinations: const [
          NavigationDestination(
            icon: Icon(Icons.search_outlined),
            selectedIcon: Icon(Icons.search),
            label: 'Ara',
          ),
          NavigationDestination(
            icon: Icon(Icons.folder_outlined),
            selectedIcon: Icon(Icons.folder),
            label: 'Belgeler',
          ),
          NavigationDestination(
            icon: Icon(Icons.forum_outlined),
            selectedIcon: Icon(Icons.forum),
            label: 'Sohbet',
          ),
        ],
      ),
    );
  }
}
