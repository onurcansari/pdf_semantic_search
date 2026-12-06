"""SQLAlchemy ORM modelleri."""
from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String

from src.infrastructure.database.connection import Base


class DocumentModel(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, nullable=False)
    original_filename = Column(String, nullable=False)
    file_path = Column(String, nullable=False)
    file_size_bytes = Column(Integer, default=0)
    total_pages = Column(Integer, default=0)
    chunk_count = Column(Integer, default=0)
    # Standartlar ve raporlar ayni tabloda, bu kolonla ayrilir.
    role = Column(String, default="REPORT", index=True)

    # Dosya turu (PDF / DOCX / JSON / IMAGE / VIDEO). Arama turu bilmez;
    # bu alan arayuzun sonucu nasil adlandiracagini ve acacagini belirler.
    media_type = Column(String, default="PDF", index=True)
    # Baglantiyla eklenen videolarda kaynak adres. YouTube videolari
    # diske inmedigi icin goruntuleyici gomulu oynaticiyi buradan kurar.
    source_url = Column(String, nullable=True)
    status = Column(String, default="PENDING")

    # Standarda ozgu kunye (raporlarda NULL kalir)
    standard_code = Column(String, nullable=True)
    standard_version = Column(String, nullable=True)
    issuing_body = Column(String, nullable=True)

    # Serbest etiketler, virgulle ayrilmis tek metin olarak. Ayri bir tablo
    # yerine tek kolon: etiketler yalnizca listeleme ve filtrelemede kullaniliyor,
    # birkac tane oluyor ve SQLite tarafinda tek kolon LIKE ile yetiyor.
    tags = Column(String, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
