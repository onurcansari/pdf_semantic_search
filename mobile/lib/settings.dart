import 'package:shared_preferences/shared_preferences.dart';

/// Sunucu adresinin kalici saklanmasi.
///
/// Varsayilan `10.0.2.2`, Android emulator'un kendisini calistiran
/// bilgisayarin localhost'una ulasmak icin kullandigi ozel adrestir; gercek
/// telefonda calismaz, orada bilgisayarin yerel ag IP'si girilmeli.
class Settings {
  static const String defaultBackendUrl = 'http://10.0.2.2:8000';
  static const String _backendUrlKey = 'backend_url';

  /// Kayitli adresi okur, yoksa varsayilani dondurur.
  static Future<String> loadBackendUrl() async {
    final prefs = await SharedPreferences.getInstance();
    final saved = prefs.getString(_backendUrlKey)?.trim();
    return (saved == null || saved.isEmpty) ? defaultBackendUrl : saved;
  }

  static Future<void> saveBackendUrl(String url) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_backendUrlKey, normalizeUrl(url));
  }

  /// Kullanicinin yazdigi adresi kullanilabilir hale getirir: bastaki/sondaki
  /// bosluklari ve sondaki `/` karakterlerini atar, sema yoksa `http://` ekler.
  ///
  /// Sema eklemek sart: `Uri.parse("192.168.1.23:8000")` adresi "192.168.1.23"
  /// semali bir URI sanir ve istek hic gitmez.
  static String normalizeUrl(String raw) {
    var url = raw.trim().replaceAll(RegExp(r'/+$'), '');
    if (url.isEmpty) return defaultBackendUrl;
    if (!url.startsWith('http://') && !url.startsWith('https://')) {
      url = 'http://$url';
    }
    return url;
  }
}
