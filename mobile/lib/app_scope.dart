import 'package:flutter/material.dart';

import 'api/api_client.dart';

/// Uygulama genelinde paylasilan nesneleri (API istemcisi, sunucu adresi)
/// agacin altina tasir.
///
/// Durum yonetimi paketi kullanmamanin nedeni: paylasilacak tek sey bir
/// istemci ve bir adres; InheritedWidget bunun icin yeterli ve bir bagimlilik
/// daha eklemiyor.
class AppScope extends InheritedWidget {
  const AppScope({
    super.key,
    required this.api,
    required this.backendUrl,
    required this.onBackendUrlChanged,
    required super.child,
  });

  final ApiClient api;
  final String backendUrl;
  final Future<void> Function(String url) onBackendUrlChanged;

  static AppScope of(BuildContext context) {
    final scope = context.dependOnInheritedWidgetOfExactType<AppScope>();
    assert(
        scope != null, 'AppScope bulunamadi: widget agacinin ustunde olmali.');
    return scope!;
  }

  @override
  bool updateShouldNotify(AppScope oldWidget) =>
      backendUrl != oldWidget.backendUrl;
}
