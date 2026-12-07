import 'package:flutter/material.dart';

import '../api/models.dart';

/// Dosya turlerinin rengi: tek kaynak.
///
/// Arama sonuclari artik tek listede PDF, Word, JSON, fotograf ve video
/// karisik geliyor. Hepsi ayni maviydi; tur yalnizca kucuk bir simgeden
/// anlasiliyordu. Renk burada sus degil, listeyi taranabilir yapan sey.
///
/// **Neden bes degil uc renk?** Bes ayri ton denendi ve olcum geri
/// cevirdi: renk korlugu ve normal gorus ayrim esiklerini ayni anda
/// gecen bes'li kombinasyon yok. Sekiz tonluk paletin butun dortlu ve
/// uclu alt kumeleri tarandi; aydinlik ve karanlik modu birlikte gecen
/// en genis kume uc renk. Bu yuzden turler uc gruba toplandi.
///
/// Olculen degerler (OKLab x100, tum ciftler):
///   aydinlik - renk korlugu dE 13.0, normal gorus dE 24.0
///   karanlik - renk korlugu dE 11.0, normal gorus dE 21.5
/// Her ikisi de hedefin (8 / 15) uzerinde.
///
/// Grup icindeki ayrimi simge tasiyor (PDF/Word, fotograf/video) ve
/// konum etiketi de farkli ("Sayfa 3" / "Bolum 2" / "00:45"): renk hicbir
/// zaman tek basina bilgi tasimiyor.
enum MediaGroup {
  /// Sayfalanmis metin: PDF ve Word.
  belge('Belge', Color(0xFF257DE0), Color(0xFF338CED)),

  /// Kayit listesi: JSON.
  veri('Veri', Color(0xFFF2A600), Color(0xFFD28E05)),

  /// Goruntu ve ses: fotograf ve video.
  medya('Medya', Color(0xFF00B894), Color(0xFF00A888));

  const MediaGroup(this.label, this._light, this._dark);

  final String label;
  final Color _light;
  final Color _dark;

  /// Karanlik mod ayri bir palet degil, ayni tonlarin koyu yuzey icin
  /// yeniden basamaklanmis hali; otomatik cevirme olcumu gecmiyordu.
  Color of(BuildContext context) =>
      Theme.of(context).brightness == Brightness.dark ? _dark : _light;

  static MediaGroup from(MediaType type) {
    switch (type) {
      case MediaType.pdf:
      case MediaType.docx:
        return MediaGroup.belge;
      case MediaType.json:
        return MediaGroup.veri;
      case MediaType.image:
      case MediaType.video:
        return MediaGroup.medya;
    }
  }
}

IconData mediaIcon(MediaType type) {
  switch (type) {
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

/// Turu tasiyan renkli simge kutusu.
///
/// Rengi simge tasiyor, yazi tasimiyor: renkli metin hem okunurlugu
/// dusuruyor hem de bilgiyi renge baglardi.
class MediaBadge extends StatelessWidget {
  const MediaBadge({super.key, required this.type, this.size = 38});

  final MediaType type;
  final double size;

  @override
  Widget build(BuildContext context) {
    final renk = MediaGroup.from(type).of(context);
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        // Dolgu yerine tonlu zemin: kucuk bir kutuda tam doygunluk
        // listede gurultu yapiyor, simgenin kendisi tam tonda duruyor.
        color: renk.withValues(alpha: 0.15),
        borderRadius: BorderRadius.circular(size * 0.26),
      ),
      child: Icon(mediaIcon(type), size: size * 0.52, color: renk),
    );
  }
}
