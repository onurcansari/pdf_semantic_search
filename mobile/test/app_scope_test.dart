import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:pdf_semantic_search_mobile/app_scope.dart';
import 'package:pdf_semantic_search_mobile/main.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// AppScope'un agactaki yeri icin regresyon testi.
///
/// Gecmis hata: AppScope yalnizca MaterialApp'in `home`unu sariyordu.
/// Navigator.push ile acilan rotalar MaterialApp'in Navigator'i tarafindan
/// kuruldugu ve agacta `home`un kardesi oldugu icin AppScope'u goremiyor,
/// goruntuleyici ekrani acilir acilmaz "AppScope bulunamadi" diye cokuyordu.
/// Statik analiz ve birim testleri bunu yakalayamaz; yalnizca bir rota
/// acildiginda ortaya cikar.
void main() {
  setUp(() {
    // Settings.loadBackendUrl gercek depolamaya gitmesin.
    SharedPreferences.setMockInitialValues({});
  });

  testWidgets('Navigator ile acilan rota AppScope\'a erisebilir',
      (tester) async {
    await tester.pumpWidget(const PdfSearchApp());
    // Ayarlarin okunmasini ve ilk ekranin kurulmasini bekle.
    await tester.pumpAndSettle();

    final navigator = tester.state<NavigatorState>(find.byType(Navigator));
    AppScope? bulunan;

    unawaited(
      navigator.push(
        MaterialPageRoute<void>(
          builder: (context) {
            bulunan = AppScope.of(context);
            return const SizedBox.shrink();
          },
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(
      bulunan,
      isNotNull,
      reason: 'Acilan rota AppScope\'u bulamadi: AppScope MaterialApp\'in '
          'ustunde olmali, yalnizca home\'u sarmamali.',
    );
    expect(bulunan!.backendUrl, isNotEmpty);
  });
}
