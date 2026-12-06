"""Document repository interface (soyutlama)."""
from abc import ABC, abstractmethod
from typing import List, Optional

from src.domain.entities.document import Document, DocumentRole, DocumentStatus


class IDocumentRepository(ABC):

    @abstractmethod
    def save(self, document: Document) -> Document:
        ...

    @abstractmethod
    def get_by_id(self, document_id: int) -> Optional[Document]:
        ...

    @abstractmethod
    def get_all(
        self, role: Optional[DocumentRole] = None, tag: Optional[str] = None
    ) -> List[Document]:
        ...

    @abstractmethod
    def update_status(
        self,
        document_id: int,
        status: DocumentStatus,
        total_pages: Optional[int] = None,
        chunk_count: Optional[int] = None,
    ) -> None:
        ...

    @abstractmethod
    def update_tags(self, document_id: int, tags: List[str]) -> Optional[Document]:
        ...

    @abstractmethod
    def update_index_result(
        self, document_id: int, status: DocumentStatus, total_pages: int, chunk_count: int
    ) -> None:
        ...

    @abstractmethod
    def delete(self, document_id: int) -> None:
        ...
