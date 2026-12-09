"""
SearchService
PDF yukleme, indeksleme ve anlamsal arama ("semantic Ctrl+F") is mantigi.

Uc arama kapsami var: tek belge icinde, tek roldeki belgelerde (ornegin tum
standartlar) ve tum belgelerde.

Belgeler ayrica etiketlenebilir ve parcalama/okuma kodu degistiginde yeniden
indekslenebilir; ikisi de belgeyi silip tekrar yuklemeye gerek birakmaz.
"""
import os
from typing import Dict, List, Optional

from loguru import logger
from sqlalchemy.orm import Session

from src.domain.entities.document import (
    Document,
    DocumentRole,
    DocumentStatus,
    MediaType,
    fold_tag,
)
from src.infrastructure.repositories.document_repository import DocumentRepository
from src.rag.chunker import TextChunker
from src.rag import link_source
from src.rag.extraction import get_extractor
from src.rag.vector_store import SearchResult, get_vector_store


def _sure(saniye: int) -> str:
    """Saniyeyi belge adinda gosterilecek dk:sn bicimine cevirir."""
    dakika, kalan = divmod(max(0, int(saniye)), 60)
    return f"{dakika:02d}:{kalan:02d}"


class SearchService:

    def __init__(self, db: Session):
        self._repo = DocumentRepository(db)
        self._chunker = TextChunker()
        self._vector_store = get_vector_store()

    def upload_document(
        self,
        title: str,
        file_path: str,
        original_filename: str,
        file_size_bytes: int,
        role: DocumentRole = DocumentRole.REPORT,
        standard_code: Optional[str] = None,
        standard_version: Optional[str] = None,
        issuing_body: Optional[str] = None,
        tags: Optional[List[str]] = None,
    ) -> Document:
        """PDF'i kaydeder, metnini cikarir, parcalar ve vektor veritabanina indeksler."""
        document = Document(
            title=title,
            original_filename=original_filename,
            file_path=file_path,
            file_size_bytes=file_size_bytes,
            role=role,
            status=DocumentStatus.PENDING,
            standard_code=standard_code,
            standard_version=standard_version,
            issuing_body=issuing_body,
            tags=tags or [],
            media_type=MediaType.from_filename(original_filename),
        )
        saved = self._repo.save(document)

        self._index(saved.id, file_path, role, title)
        return self._repo.get_by_id(saved.id)

    def upload_from_url(
        self,
        url: str,
        title: Optional[str] = None,
        role: DocumentRole = DocumentRole.REPORT,
        tags: Optional[List[str]] = None,
        upload_dir: str = "uploads",
        baslangic: Optional[int] = None,
        bitis: Optional[int] = None,
    ) -> Document:
        """
        Baglantiyla verilen bir videoyu ekler.

        `baslangic` ve `bitis` (saniye) yalnizca YouTube'da kullanilir: model
        videonun o araligini isler. Indirilen videolarda dosyanin tamami
        isleniyor; araligi oraya tasimak yukleme yolunu da degistirmeyi
        gerektirdigi icin simdilik acikca reddediliyor.

        Iki yol var ve ayrim bilerek burada yapiliyor, asagisinda degil:

        * **Dogrudan video adresi** indirilir ve o noktadan sonra karsidan
          yuklenmis bir dosyadan hicbir farki kalmaz -- ayni `upload_document`
          cagrilir. Boylece indirme disinda tek satir ozel kod olusmuyor.
        * **YouTube** indirilmez; adres modele oldugu gibi verilir. Diskte
          dosya olmadigi icin ayri bir indeksleme yolu gerekiyor.
        """
        from src.rag.video_extractor import aralik_dogrula

        kaynak = link_source.cozumle(url)
        aralik_var = baslangic is not None or bitis is not None
        if aralik_var:
            aralik_dogrula(baslangic, bitis)

        if kaynak.tur is link_source.LinkTuru.DOGRUDAN:
            if aralik_var:
                raise ValueError(
                    "Aralık seçimi şimdilik yalnızca YouTube bağlantılarında kullanılabilir."
                )
            os.makedirs(upload_dir, exist_ok=True)
            hedef = os.path.join(upload_dir, kaynak.onerilen_ad)
            boyut = link_source.indir(kaynak, hedef)
            belge = self.upload_document(
                title=title or os.path.splitext(kaynak.onerilen_ad)[0],
                file_path=hedef,
                original_filename=kaynak.onerilen_ad,
                file_size_bytes=boyut,
                role=role,
                tags=tags,
            )
            # Nereden geldigini kaybetmeyelim: ayni adres ikinci kez
            # verildiginde kullanici zaten ekledigini gorebilsin.
            return self._repo.set_source_url(belge.id, url) or belge

        return self._index_url(
            kaynak, title=title, role=role, tags=tags, baslangic=baslangic, bitis=bitis
        )

    def _index_url(
        self,
        kaynak: "link_source.LinkKaynagi",
        title: Optional[str],
        role: DocumentRole,
        tags: Optional[List[str]],
        baslangic: Optional[int] = None,
        bitis: Optional[int] = None,
    ) -> Document:
        """Diske inmeyen (YouTube) videoyu indeksler."""
        from src.rag.video_extractor import VideoExtractor

        # Aralik yalnizca verildiyse gecirilir; verilmediyse cagri eskisiyle ayni.
        aralik = {}
        if baslangic is not None:
            aralik["baslangic"] = baslangic
        if bitis is not None:
            aralik["bitis"] = bitis

        varsayilan_ad = f"YouTube videosu {kaynak.video_id}"
        if aralik:
            # Ayni videonun farkli kesitleri listede ayirt edilebilsin.
            varsayilan_ad += f" ({_sure(baslangic or 0)}-{_sure(bitis) if bitis is not None else 'son'})"

        document = Document(
            title=title or varsayilan_ad,
            original_filename=kaynak.onerilen_ad,
            # Dosya yok: /file ucu 404 dondurur, goruntuleyici gomulu
            # oynaticiyi acar.
            file_path="",
            file_size_bytes=0,
            role=role,
            status=DocumentStatus.PENDING,
            tags=tags or [],
            media_type=MediaType.VIDEO,
            source_url=kaynak.url,
        )
        saved = self._repo.save(document)

        try:
            self._repo.update_status(saved.id, DocumentStatus.PROCESSING)
            extracted = VideoExtractor().extract_url(kaynak.url, **aralik)
            chunks = self._chunker.chunk_by_pages(extracted.pages, document_id=saved.id)
            self._vector_store.add_chunks(chunks, document_id=saved.id, role=role)

            if self._repo.get_by_id(saved.id) is None:
                self._vector_store.delete_by_document(saved.id)
                raise ValueError("Belge islenirken silindi.")

            self._repo.update_index_result(
                saved.id,
                DocumentStatus.COMPLETED,
                total_pages=extracted.total_pages,
                chunk_count=len(chunks),
            )
        except Exception as e:
            logger.error(f"Baglantidan indeksleme basarisiz ({kaynak.url}): {e}")
            self._repo.update_status(saved.id, DocumentStatus.FAILED)
            raise

        return self._repo.get_by_id(saved.id)

    def reindex_document(self, document_id: int) -> Document:
        """
        Belgeyi diskteki PDF'inden yeniden okur ve parcalarini bastan uretir.

        Parcalama ya da metin okuma kodu degistiginde (chunk boyutu, OCR,
        cumle bolme) eski belgeler eski parcalarla kalir; bu onlari silip
        tekrar yuklemeye gerek birakmadan guncelleme yoludur. Vektor
        koleksiyonundaki eski parcalar add_chunks icinde silinir.
        """
        document = self._repo.get_by_id(document_id)
        if not document:
            raise ValueError(f"Dokuman bulunamadi: id={document_id}")
        if not document.file_path or not os.path.exists(document.file_path):
            raise ValueError("Belgenin dosyasi diskte bulunamadi, yeniden indekslenemez.")

        self._index(document.id, document.file_path, document.role, document.title)
        return self._repo.get_by_id(document_id)

    def _index(self, document_id: int, file_path: str, role: DocumentRole, title: str) -> None:
        """
        Dosyayi okur, parcalar ve vektor veritabanina yazar; durumu gunceller.

        Hangi okuyucunun kullanilacagini dosya uzantisi belirler. Buradan
        sonrasi -- parcalama, embedding, indeksleme -- dosyanin turunu
        bilmez: her tur ayni metin birimleri sozlesmesine cevrilir.
        """
        try:
            self._repo.update_status(document_id, DocumentStatus.PROCESSING)

            extractor = get_extractor(file_path)
            # Taranmis sayfa varsa dosya, metin katmani eklenmis haliyle degistirilir
            # ki arayuz bu sayfalarda da vurgulama yapabilsin. PDF disindaki
            # okuyucular bu parametreyi yoksayar.
            extracted = extractor.extract(file_path, searchable_output_path=file_path)
            chunks = self._chunker.chunk_by_pages(extracted.pages, document_id=document_id)
            self._vector_store.add_chunks(chunks, document_id=document_id, role=role)

            if self._repo.get_by_id(document_id) is None:
                # Belge islenirken silindi. Parcalari geride birakma.
                self._vector_store.delete_by_document(document_id)
                raise ValueError("Belge islenirken silindi.")

            self._repo.update_index_result(
                document_id,
                DocumentStatus.COMPLETED,
                total_pages=extracted.total_pages,
                chunk_count=len(chunks),
            )
            logger.info(
                f"Dokuman indekslendi: '{title}' (id={document_id}, role={role.value}, "
                f"{len(chunks)} chunk)"
            )
        except Exception as e:
            self._repo.update_status(document_id, DocumentStatus.FAILED)
            logger.error(f"Dokuman islenirken hata: {e}")
            raise

    def search(self, document_id: int, query: str, top_k: int = 8) -> List[SearchResult]:
        """Dokuman icinde anlamsal arama yapar (Ctrl+F'in anlamsal karsiligi)."""
        document = self._repo.get_by_id(document_id)
        if not document:
            raise ValueError(f"Dokuman bulunamadi: id={document_id}")
        if not document.is_searchable:
            raise ValueError(f"Dokuman henuz hazir degil (durum={document.status.value}).")

        self._validate_query(query)
        return self._vector_store.search(query=query, document_id=document_id, top_k=top_k)

    def search_corpus(
        self, query: str, role: Optional[DocumentRole] = None, top_k: int = 8
    ) -> List[SearchResult]:
        """
        Tum belgelerde ya da yalnizca bir roldeki belgelerde arar.

        role=STANDARD ile tum standartlar taranir: aranan maddenin hangi
        standardin hangi sayfasinda gectigi, standardi bilmeden bulunur.
        """
        self._validate_query(query)
        return self._vector_store.search(query=query, role=role, top_k=top_k)

    # Suzgecli aramada, suzgec sonrasi yeterli sonuc kalsin diye vektor
    # katmanindan bu katsayi kadar fazla sonuc istenir. Etiket ve dosya turu
    # parca metadatasinda tutulmuyor (belge duzeyinde bilgiler), bu yuzden
    # suzme sonuclar geldikten sonra yapiliyor.
    FILTRE_BUYUTME = 6
    FILTRE_UST_SINIR = 200

    def search_filtered(
        self,
        query: str,
        role: Optional[DocumentRole] = None,
        tag: Optional[str] = None,
        media_type: Optional[MediaType] = None,
        top_k: int = 8,
    ) -> List[SearchResult]:
        """
        Korpus aramasini belge ozelliklerine gore daraltir.

        Rol, parca metadatasinda oldugu icin vektor katmaninda suzuluyor;
        etiket ve dosya turu belge duzeyinde bilgiler oldugundan sonuclar
        geldikten sonra suzuluyor. Suzgec sonrasi liste bosalmasin diye
        katmandan daha fazla sonuc isteniyor.
        """
        self._validate_query(query)
        if tag is None and media_type is None:
            return self._vector_store.search(query=query, role=role, top_k=top_k)

        genis = min(top_k * self.FILTRE_BUYUTME, self.FILTRE_UST_SINIR)
        aday = self._vector_store.search(query=query, role=role, top_k=genis)

        aranan = fold_tag(tag) if tag else None
        belgeler: Dict[int, Optional[Document]] = {}
        sonuc: List[SearchResult] = []
        for r in aday:
            if r.document_id not in belgeler:
                belgeler[r.document_id] = self._repo.get_by_id(r.document_id)
            belge = belgeler[r.document_id]
            if belge is None:
                continue
            if media_type is not None and belge.media_type is not media_type:
                continue
            if aranan is not None and not any(fold_tag(t) == aranan for t in belge.tags):
                continue
            sonuc.append(r)
            if len(sonuc) >= top_k:
                break
        return sonuc

    @staticmethod
    def _validate_query(query: str) -> None:
        if not query or not query.strip():
            raise ValueError("Arama sorgusu bos olamaz.")

    def list_documents(
        self, role: Optional[DocumentRole] = None, tag: Optional[str] = None
    ) -> List[Document]:
        return self._repo.get_all(role=role, tag=tag)

    def set_tags(self, document_id: int, tags: List[str]) -> Document:
        """Belgenin etiketlerini degistirir (verilen liste eskisinin yerine gecer)."""
        document = self._repo.update_tags(document_id, tags)
        if document is None:
            raise ValueError(f"Dokuman bulunamadi: id={document_id}")
        return document

    def list_tags(self) -> List[Dict[str, object]]:
        """
        Kullanilan tum etiketleri belge sayisiyla dondurur, cok kullanilan once.

        Arayuz etiket suzgecini bu listeden kurar; boylece kullanici etiketin
        yazimini hatirlamak zorunda kalmaz.
        """
        counts: Dict[str, Dict[str, object]] = {}
        for document in self._repo.get_all():
            for tag in document.tags:
                entry = counts.setdefault(fold_tag(tag), {"tag": tag, "document_count": 0})
                entry["document_count"] = int(entry["document_count"]) + 1
        return sorted(
            counts.values(),
            key=lambda e: (-int(e["document_count"]), str(e["tag"]).lower()),
        )

    def get_stats(self) -> dict:
        """Arayuzdeki ozet satiri icin belge ve parca sayilari."""
        documents = self._repo.get_all()
        standard_count = sum(1 for d in documents if d.is_standard)
        return {
            "standard_count": standard_count,
            "report_count": len(documents) - standard_count,
            "indexed_chunk_count": self._vector_store.get_chunk_count(),
        }

    def get_document_chunks(self, document_id: int) -> List[dict]:
        """Belgenin indekslenmis parcalari (metin + birim numarasi), sirali."""
        return self._vector_store.get_document_chunks(document_id)

    def get_document(self, document_id: int) -> Optional[Document]:
        return self._repo.get_by_id(document_id)

    def delete_document(self, document_id: int) -> None:
        """Belgeyi, parcalarini ve (baska kayit kullanmiyorsa) PDF dosyasini siler."""
        document = self._repo.get_by_id(document_id)
        self._vector_store.delete_by_document(document_id)
        self._repo.delete(document_id)
        if document is None or not document.file_path:
            return
        # Eski surumde ayni adli yuklemeler ayni dosyayi paylasiyordu.
        if any(d.file_path == document.file_path for d in self._repo.get_all()):
            return
        try:
            os.remove(document.file_path)
        except FileNotFoundError:
            pass
        except OSError as e:
            logger.warning(f"PDF dosyasi silinemedi, kayit yine de silindi: {e}")
