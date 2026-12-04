"""
SearchService
PDF yukleme, indeksleme ve anlamsal arama ("semantic Ctrl+F") is mantigi.

Uc arama kapsami var: tek belge icinde, tek roldeki belgelerde (ornegin tum
standartlar) ve tum belgelerde.
"""
import os
from typing import List, Optional

from loguru import logger
from sqlalchemy.orm import Session

from src.domain.entities.document import Document, DocumentRole, DocumentStatus
from src.infrastructure.repositories.document_repository import DocumentRepository
from src.rag.chunker import TextChunker
from src.rag.pdf_extractor import PDFExtractor
from src.rag.vector_store import SearchResult, get_vector_store


class SearchService:

    def __init__(self, db: Session):
        self._repo = DocumentRepository(db)
        self._extractor = PDFExtractor()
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
        )
        saved = self._repo.save(document)

        try:
            self._repo.update_status(saved.id, DocumentStatus.PROCESSING)

            # Taranmis sayfa varsa dosya, metin katmani eklenmis haliyle degistirilir
            # ki arayuz bu sayfalarda da vurgulama yapabilsin.
            extracted = self._extractor.extract(file_path, searchable_output_path=file_path)
            chunks = self._chunker.chunk_by_pages(extracted.pages, document_id=saved.id)
            self._vector_store.add_chunks(chunks, document_id=saved.id, role=role)

            if self._repo.get_by_id(saved.id) is None:
                # Belge islenirken silindi. Parcalari geride birakma.
                self._vector_store.delete_by_document(saved.id)
                raise ValueError("Belge islenirken silindi.")

            self._repo.update_status(
                saved.id,
                DocumentStatus.COMPLETED,
                total_pages=extracted.total_pages,
                chunk_count=len(chunks),
            )
            logger.info(
                f"Dokuman indekslendi: '{title}' (id={saved.id}, role={role.value}, {len(chunks)} chunk)"
            )
        except Exception as e:
            self._repo.update_status(saved.id, DocumentStatus.FAILED)
            logger.error(f"Dokuman islenirken hata: {e}")
            raise

        return self._repo.get_by_id(saved.id)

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

    @staticmethod
    def _validate_query(query: str) -> None:
        if not query or not query.strip():
            raise ValueError("Arama sorgusu bos olamaz.")

    def list_documents(self, role: Optional[DocumentRole] = None) -> List[Document]:
        return self._repo.get_all(role=role)

    def get_stats(self) -> dict:
        """Arayuzdeki ozet satiri icin belge ve parca sayilari."""
        documents = self._repo.get_all()
        standard_count = sum(1 for d in documents if d.is_standard)
        return {
            "standard_count": standard_count,
            "report_count": len(documents) - standard_count,
            "indexed_chunk_count": self._vector_store.get_chunk_count(),
        }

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
