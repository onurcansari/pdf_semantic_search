"""DocumentRepository: ORM model <-> domain entity cevirisi."""
from typing import List, Optional

from loguru import logger
from sqlalchemy.orm import Session

from src.domain.entities.document import (
    TAG_SEPARATOR,
    Document,
    DocumentRole,
    DocumentStatus,
    MediaType,
)
from src.domain.interfaces.document_repository import IDocumentRepository
from src.infrastructure.models.orm_models import DocumentModel


class DocumentRepository(IDocumentRepository):

    def __init__(self, db: Session):
        self._db = db

    def save(self, document: Document) -> Document:
        model = DocumentModel(
            title=document.title,
            original_filename=document.original_filename,
            file_path=document.file_path,
            file_size_bytes=document.file_size_bytes,
            total_pages=document.total_pages,
            chunk_count=document.chunk_count,
            role=document.role.value,
            media_type=document.media_type.value,
            source_url=document.source_url,
            status=document.status.value,
            standard_code=document.standard_code,
            standard_version=document.standard_version,
            issuing_body=document.issuing_body,
            tags=_tags_to_column(document.tags),
        )
        self._db.add(model)
        self._db.commit()
        self._db.refresh(model)
        return self._to_entity(model)

    def get_by_id(self, document_id: int) -> Optional[Document]:
        model = self._db.query(DocumentModel).filter(DocumentModel.id == document_id).first()
        return self._to_entity(model) if model else None

    def get_all(
        self, role: Optional[DocumentRole] = None, tag: Optional[str] = None
    ) -> List[Document]:
        query = self._db.query(DocumentModel)
        if role is not None:
            query = query.filter(DocumentModel.role == role.value)
        models = query.order_by(DocumentModel.created_at.desc()).all()
        entities = [self._to_entity(m) for m in models]
        if tag:
            # Suzme SQL'de LIKE ile degil entity uzerinden yapilir: LIKE
            # "kaynak" ararken "kaynak-yontemi" etiketini de yakalardi ve
            # Turkce buyuk/kucuk harf farkini (I/i) gozetmezdi.
            entities = [e for e in entities if e.has_tag(tag)]
        return entities

    def update_status(
        self,
        document_id: int,
        status: DocumentStatus,
        total_pages: Optional[int] = None,
        chunk_count: Optional[int] = None,
    ) -> None:
        model = self._db.query(DocumentModel).filter(DocumentModel.id == document_id).first()
        if not model:
            return
        model.status = status.value
        if total_pages is not None:
            model.total_pages = total_pages
        if chunk_count is not None:
            model.chunk_count = chunk_count
        self._db.commit()

    def update_tags(self, document_id: int, tags: List[str]) -> Optional[Document]:
        """Etiketleri degistirir ve belgenin guncel halini dondurur."""
        model = self._db.query(DocumentModel).filter(DocumentModel.id == document_id).first()
        if not model:
            return None
        model.tags = _tags_to_column(Document.normalize_tags(tags))
        self._db.commit()
        self._db.refresh(model)
        return self._to_entity(model)

    def set_source_url(self, document_id: int, url: str) -> Optional[Document]:
        """Belgenin nereden geldigini kaydeder (baglantiyla eklenenler icin)."""
        model = self._db.query(DocumentModel).filter(DocumentModel.id == document_id).first()
        if not model:
            return None
        model.source_url = url
        self._db.commit()
        self._db.refresh(model)
        return self._to_entity(model)

    def update_index_result(
        self, document_id: int, status: DocumentStatus, total_pages: int, chunk_count: int
    ) -> None:
        """Yeniden indeksleme sonucunu yazar (sayfa ve parca sayisi dahil)."""
        self.update_status(
            document_id, status, total_pages=total_pages, chunk_count=chunk_count
        )

    def delete(self, document_id: int) -> None:
        model = self._db.query(DocumentModel).filter(DocumentModel.id == document_id).first()
        if model:
            self._db.delete(model)
            self._db.commit()

    @staticmethod
    def _to_entity(model: DocumentModel) -> Document:
        return Document(
            id=model.id,
            title=model.title,
            original_filename=model.original_filename,
            file_path=model.file_path,
            file_size_bytes=model.file_size_bytes,
            total_pages=model.total_pages,
            chunk_count=model.chunk_count,
            # Rol kolonundan once eklenmis kayitlarda deger bos olabilir: rapor sayilir.
            role=DocumentRole(model.role or DocumentRole.REPORT.value),
            media_type=_media_type(model),
            source_url=model.source_url,
            status=DocumentStatus(model.status),
            standard_code=model.standard_code,
            standard_version=model.standard_version,
            issuing_body=model.issuing_body,
            tags=_column_to_tags(model.tags),
            created_at=model.created_at,
        )


def _media_type(model: DocumentModel) -> MediaType:
    """
    Kaydin dosya turunu dondurur.

    media_type kolonu bu alan eklenmeden once olusturulmus kayitlarda
    bostur; o kayitlar dosya adindan siniflandirilir. Boylece eski bir
    veritabani yeniden indekslenmeden dogru turu gosterir.
    """
    if model.media_type:
        try:
            return MediaType(model.media_type)
        except ValueError:
            # Elle duzenlenmis ya da ileri surumden gelmis bilinmeyen deger.
            logger.warning(
                f"Taninmayan media_type '{model.media_type}' "
                f"(document_id={model.id}); dosya adindan cikariliyor."
            )
    return MediaType.from_filename(model.original_filename or model.file_path or "")


def _tags_to_column(tags: List[str]) -> Optional[str]:
    """Etiket listesini tek kolona yazilacak metne cevirir. Bos liste NULL olur."""
    return TAG_SEPARATOR.join(tags) if tags else None


def _column_to_tags(value: Optional[str]) -> List[str]:
    """Kolondaki metni etiket listesine cevirir; etiket kolonundan onceki kayitlarda bostur."""
    return Document.normalize_tags(value or "")
