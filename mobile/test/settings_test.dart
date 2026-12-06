import 'package:flutter_test/flutter_test.dart';
import 'package:pdf_semantic_search_mobile/settings.dart';

void main() {
  group('normalizeUrl', () {
    test('sondaki slash atilir', () {
      expect(Settings.normalizeUrl('http://10.0.2.2:8000/'),
          'http://10.0.2.2:8000');
      expect(Settings.normalizeUrl('http://10.0.2.2:8000///'),
          'http://10.0.2.2:8000');
    });

    test('bosluklar kirpilir', () {
      expect(Settings.normalizeUrl('  http://a:8000  '), 'http://a:8000');
    });

    test('sema yoksa http eklenir', () {
      // Sema olmadan Uri.parse adresi yanlis cozer ve istek hic gitmez.
      expect(Settings.normalizeUrl('192.168.1.23:8000'),
          'http://192.168.1.23:8000');
    });

    test('https korunur', () {
      expect(Settings.normalizeUrl('https://ornek.com'), 'https://ornek.com');
    });

    test('bos deger varsayilana duser', () {
      expect(Settings.normalizeUrl('   '), Settings.defaultBackendUrl);
    });
  });
}
