"""SQLite baglantisi ve tablo olusturma."""
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = "sqlite:///./pdf_search.db"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

# Tablo ilk kez olusturulduktan sonra eklenen kolonlar. create_all var olan
# tabloya kolon eklemedigi icin eski pdf_search.db dosyalarinda bunlar
# elle eklenir; eski kayitlar rapor sayilir.
_ADDED_DOCUMENT_COLUMNS = {
    "role": "VARCHAR DEFAULT 'REPORT'",
    "standard_code": "VARCHAR",
    "standard_version": "VARCHAR",
    "issuing_body": "VARCHAR",
    "tags": "VARCHAR",
    "media_type": "VARCHAR",
    "source_url": "VARCHAR",
}


def create_tables(bind=None):
    from src.infrastructure.models import orm_models  # noqa: F401
    bind = bind or engine
    Base.metadata.create_all(bind=bind)
    _add_missing_columns(bind)


def _add_missing_columns(bind) -> None:
    existing = {c["name"] for c in inspect(bind).get_columns("documents")}
    missing = [name for name in _ADDED_DOCUMENT_COLUMNS if name not in existing]
    if not missing:
        return
    with bind.begin() as conn:
        for name in missing:
            conn.execute(text(f"ALTER TABLE documents ADD COLUMN {name} {_ADDED_DOCUMENT_COLUMNS[name]}"))
        if "role" in missing:
            conn.execute(text("UPDATE documents SET role = 'REPORT' WHERE role IS NULL"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_documents_role ON documents (role)"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
