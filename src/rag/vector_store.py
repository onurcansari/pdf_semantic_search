"""
ChromaDB ile vektor veritabani islemleri.
PDF chunklari buraya kaydedilir ve anlamsal benzerlik aramasi yapilir.

Embedding modeli: local/ucretsiz sentence-transformers, coklu dil destekli
(paraphrase-multilingual-MiniLM-L12-v2). Bu sayede dokuman Ingilizce,
sorgu Turkce (veya tam tersi) olsa bile anlamsal eslesme calisir: model
ayni anlami tasiyan farkli dillerdeki cumleleri vektor uzayinda birbirine
yakin yerlestirir. API key gerektirmez, internet olmadan da calisir
(model bir kere indirilir, ~420MB).
"""
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import chromadb
import numpy as np
from chromadb.utils import embedding_functions
from loguru import logger

from src.domain.entities.document import DocumentRole
from src.rag.lexical_index import BM25Index, reciprocal_rank_fusion
from src.rag.sentence_locator import MAX_SCORE, candidate_units, locate_sentences, locate_with_vectors


def _load_embedding_function(model_name: str):
    """
    Model diskte cache'liyse HF Hub'a sormadan yukler: hub her baslangicta
    "guncel mi" diye sorup saniyeler suren bir ag cagrisi yapar, oysa model
    pratikte hic degismez. Cache yoksa (ilk calistirma) internetten indirir.

    HF_HUB_OFFLINE ortam degiskeni burada kullanilamaz: huggingface_hub onu
    import aninda bir kez okur, sonradan geri almak ayni process'te etkisizdir
    ve ilk calistirmada indirme hic yapilamaz.
    """
    try:
        return embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name=model_name, local_files_only=True
        )
    except Exception:
        logger.info("Model cache'de bulunamadi, internetten indiriliyor...")
        return embedding_functions.SentenceTransformerEmbeddingFunction(model_name=model_name)


@dataclass
class SearchResult:
    chunk_id: str
    text: str
    document_id: int
    page_number: int
    chunk_index: int
    similarity_score: float
    # Parcanin icinde sorguya anlamca en yakin cumle. Arayuz bunu vurgular.
    best_sentence: str = ""
    # Siralamada kullanilan puan (0-1). Cumle bulunduysa similarity_score ile ayni.
    sentence_score: float = 0.0
    # Parcanin ait oldugu belgenin rolu (STANDARD / REPORT).
    role: str = DocumentRole.REPORT.value


def rerank_by_sentence(
    results: List[SearchResult], query: str, embed, located: Optional[list] = None
) -> List[SearchResult]:
    """
    Her sonuca en yakin cumlesini ekler ve sonuclari o cumlenin puanina gore siralar.

    Parca duzeyindeki benzerlik, uzun bir parcanin icinde gecen tek bir kelimeyi
    gozden kacirabiliyor. Cumle puani hem anlami hem kelimenin aynen gecip
    gecmedigini olctugu icin aranan yeri iceren parcayi one alir.
    Esit puanlarda parcanin kendi sirasi korunur.

    Arayuzde gosterilen benzerlik de cumle puanindan hesaplanir (0 ile 1 arasi)
    ki yuzdeler siralamayla uyusun. Cumleye bolunemeyen parcada parcanin kendi
    benzerligi kalir.

    located verilirse (cumleler saklanmis vektorlerle onceden secildiyse)
    model yeniden cagrilmaz.
    """
    if located is None:
        located = locate_sentences(query, [r.text for r in results], embed)
    for result, (sentence, score) in zip(results, located):
        result.best_sentence = sentence
        if score is not None:
            result.similarity_score = round(min(1.0, max(0.0, score / MAX_SCORE)), 4)
        result.sentence_score = result.similarity_score
    return sorted(results, key=lambda r: r.sentence_score, reverse=True)


class VectorStore:
    """
    ChromaDB uzerinde embed + arama islemlerini yonetir.

    Kullanim:
        store = VectorStore()
        store.add_chunks(chunks, document_id=1, role=DocumentRole.STANDARD)

        # Tek belge icinde (anlamsal Ctrl+F)
        results = store.search("motor bakim periyodu nedir", document_id=1, top_k=5)

        # Tum standartlarda / tum belgelerde
        store.search("motor bakim periyodu nedir", role=DocumentRole.STANDARD)
        store.search("motor bakim periyodu nedir")
    """

    COLLECTION_NAME = "pdf_chunks"
    # Parcalarin cumlelerinin (vurgu adaylarinin) vektorleri. Aramada her cumleyi
    # modelden gecirmek saniyeler surdugu icin indekslerken bir kez hesaplanir.
    SENTENCE_COLLECTION_NAME = "pdf_sentences"
    # Cumle bolme kurallari (sentence_locator) degisirse artirilir. Eski surumle
    # saklanmis cumleler kullanilmaz, ilk aramada yeniden hesaplanir.
    SENTENCE_UNITS_VERSION = 1
    # Yeniden siralama icin istenen sonuc sayisinin kac kati aday alinacagi.
    RERANK_CANDIDATE_FACTOR = 3
    # Hibrit aramada vektor siralamasindan alinacak en fazla aday. Kelime aramasi
    # belgenin tum parcalarina bakar, iki liste sonra birlestirilir.
    DENSE_CANDIDATES = 100
    EMBEDDING_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"

    def __init__(self, persist_dir: str = "./chroma_db"):
        self._client = chromadb.PersistentClient(path=persist_dir)
        self._embedding_fn = _load_embedding_function(self.EMBEDDING_MODEL)
        self._collection = self._client.get_or_create_collection(
            name=self.COLLECTION_NAME,
            embedding_function=self._embedding_fn,
            metadata={"hnsw:space": "cosine"},
        )
        self._sentences = self._client.get_or_create_collection(
            name=self.SENTENCE_COLLECTION_NAME,
            embedding_function=self._embedding_fn,
            metadata={"hnsw:space": "cosine"},
        )
        # (document_id, rol) -> (parca kimlikleri, metinler, metadata, BM25 dizini,
        # normalize edilmis parca vektorleri). Ilk aramada kurulur, belge
        # eklenince ya da silinince bosaltilir.
        self._lexical: Dict[
            Tuple[Optional[int], Optional[str]], Tuple[list, list, list, BM25Index, np.ndarray]
        ] = {}
        # Rol bilgisinden once indekslenmis parcalarin metadata'si bir kez tamamlanir.
        self._roles_backfilled = False
        logger.info(f"VectorStore hazir. Koleksiyon: {self.COLLECTION_NAME}")

    def add_chunks(
        self, chunks: list, document_id: int, role: DocumentRole = DocumentRole.REPORT
    ) -> None:
        """Chunklari ChromaDB'ye ekler. Ayni dokumana ait eski chunklari once siler."""
        if not chunks:
            logger.warning("Eklenecek chunk yok.")
            return

        self.delete_by_document(document_id)
        self._lexical.clear()

        ids = [c.chunk_id for c in chunks]
        documents = [c.text for c in chunks]
        metadatas = [
            {
                "document_id": document_id,
                "role": role.value,
                "page_number": c.page_number,
                "chunk_index": c.chunk_index,
            }
            for c in chunks
        ]

        batch_size = 100
        for i in range(0, len(chunks), batch_size):
            self._collection.add(
                ids=ids[i:i + batch_size],
                documents=documents[i:i + batch_size],
                metadatas=metadatas[i:i + batch_size],
            )

        self._store_sentences([(c.chunk_id, document_id, c.text) for c in chunks])

        logger.info(
            f"document_id={document_id} (role={role.value}): {len(chunks)} chunk ChromaDB'ye eklendi."
        )

    @staticmethod
    def _build_where(
        document_id: Optional[int],
        role: Optional[DocumentRole],
    ) -> Optional[dict]:
        """
        Chroma'nin where sozdizimi tek kosulu duz kabul eder, iki veya daha
        fazlasini $and ile sarmak zorunludur; duz sozluk ile iki anahtar
        gondermek hata verir.
        """
        clauses = []
        if document_id is not None:
            clauses.append({"document_id": document_id})
        if role is not None:
            clauses.append({"role": role.value})

        if not clauses:
            return None
        if len(clauses) == 1:
            return clauses[0]
        return {"$and": clauses}

    def _backfill_roles(self) -> None:
        """
        Rol ozelliginden once indekslenmis parcalarin metadata'sinda "role"
        yok; rol filtresi onlari hic bulamazdi. O zamanki belgelerin hepsi
        rapor oldugu icin bu parcalara REPORT yazilir. Process basina bir kez.
        """
        if self._roles_backfilled:
            return
        try:
            stored = self._collection.get(include=["metadatas"])
            ids = [i for i, m in zip(stored["ids"], stored["metadatas"]) if "role" not in (m or {})]
            metas = [
                {**(m or {}), "role": DocumentRole.REPORT.value}
                for m in stored["metadatas"] if "role" not in (m or {})
            ]
            for i in range(0, len(ids), 500):
                self._collection.update(ids=ids[i:i + 500], metadatas=metas[i:i + 500])
            if ids:
                logger.info(f"{len(ids)} eski parcaya rol bilgisi (REPORT) eklendi.")
            self._roles_backfilled = True
        except Exception as e:
            logger.warning(f"Eski parcalara rol eklenemedi (rol filtresi onlari atlayabilir): {e}")

    def _store_sentences(self, items: list) -> Dict[str, Tuple[list, list]]:
        """
        (chunk_id, document_id, metin) listesi icin cumleleri bolup vektorlerini saklar.
        chunk_id -> (cumleler, vektorler) dondurur. Cumlesi olmayan parca atlanir.
        """
        per_chunk = [(chunk_id, doc_id, candidate_units(text)) for chunk_id, doc_id, text in items]
        flat = [(chunk_id, doc_id, j, unit) for chunk_id, doc_id, units in per_chunk for j, unit in enumerate(units)]
        if not flat:
            return {}

        vectors = []
        for i in range(0, len(flat), 256):
            vectors.extend(self._embedding_fn([unit for *_, unit in flat[i:i + 256]]))

        for i in range(0, len(flat), 500):
            batch = flat[i:i + 500]
            self._sentences.upsert(
                ids=[f"{chunk_id}_s{j}" for chunk_id, _, j, _ in batch],
                documents=[unit for *_, unit in batch],
                embeddings=[list(map(float, v)) for v in vectors[i:i + 500]],
                metadatas=[
                    {"chunk_id": chunk_id, "document_id": doc_id, "position": j,
                     "version": self.SENTENCE_UNITS_VERSION}
                    for chunk_id, doc_id, j, _ in batch
                ],
            )

        result: Dict[str, Tuple[list, list]] = {}
        for (chunk_id, _, _, unit), vector in zip(flat, vectors):
            units, vecs = result.setdefault(chunk_id, ([], []))
            units.append(unit)
            vecs.append(vector)
        return result

    def _locate(self, query: str, query_vector, results: List[SearchResult]) -> list:
        """Sonuclarin en yakin cumlelerini saklanmis vektorlerle secer, eksik olanlari saklar."""
        try:
            stored = self._sentences.get(
                where={"$and": [
                    {"chunk_id": {"$in": [r.chunk_id for r in results]}},
                    {"version": self.SENTENCE_UNITS_VERSION},
                ]},
                include=["documents", "metadatas", "embeddings"],
            )
        except Exception as e:
            # Bkz. _read_chunk_vectors. Cumleler eskisi gibi o anda hesaplanir.
            logger.warning(f"Saklanan cumle vektorleri okunamadi, yeniden hesaplaniyor: {e}")
            return locate_sentences(query, [r.text for r in results], self._embedding_fn)
        rows: Dict[str, list] = {}
        for text, meta, vector in zip(stored["documents"], stored["metadatas"], stored["embeddings"]):
            rows.setdefault(meta["chunk_id"], []).append((meta["position"], text, vector))
        found = {
            chunk_id: ([t for _, t, _ in sorted(r, key=lambda x: x[0])], [v for _, _, v in sorted(r, key=lambda x: x[0])])
            for chunk_id, r in rows.items()
        }

        # Bu ozellikten once indekslenmis belgeler ya da cumlesi olmayan parcalar.
        missing = [(r.chunk_id, r.document_id, r.text) for r in results if r.chunk_id not in found]
        if missing:
            found.update(self._store_sentences(missing))

        units = [found.get(r.chunk_id, ([], []))[0] for r in results]
        vectors = [found.get(r.chunk_id, ([], []))[1] for r in results]
        return locate_with_vectors(query, query_vector, [r.text for r in results], units, vectors)

    def search(
        self,
        query: str,
        document_id: Optional[int] = None,
        top_k: int = 8,
        role: Optional[DocumentRole] = None,
    ) -> List[SearchResult]:
        """
        Sorguya en yakin chunklari bulur (Ctrl+F'in anlamsal karsiligi).

        document_id verilirse yalnizca o belgede, role verilirse yalnizca o
        roldeki belgelerde arar; hicbiri verilmezse tum belgelerde arar.

        Hibrit arama: vektor benzerligi ve kelime eslesmesi (BM25) ayri ayri
        siralanip birlestirilir, ilk adaylar cumle puanina gore yeniden siralanir.
        """
        if role is not None:
            self._backfill_roles()
        ids, texts, metadatas, lexical, chunk_vectors = self._lexical_index(document_id, role)
        if not ids:
            return []

        # Vektor benzerligi belgenin tum parcalari icin dogrudan hesaplanir.
        # Chroma'nin yaklasik dizini (HNSW) belge filtresiyle tum parcalar
        # istenince, ozellikle ayni metinli parcalarda ara sira "Error finding id"
        # hatasi veriyordu. Bir belgede en fazla birkac bin parca oldugu icin
        # kesin hesap hem dogru hem milisaniyeler surer.
        query_vector = self._embedding_fn([query])[0]
        q = np.asarray(query_vector, dtype=np.float32)
        cosine = chunk_vectors @ (q / max(float(np.linalg.norm(q)), 1e-12))
        order = np.argsort(-cosine, kind="stable")[:self.DENSE_CANDIDATES]
        dense_ids = [ids[i] for i in order]
        # Chroma'nin cosine mesafesiyle ayni olcek: 1 - mesafe/2 = (1 + cos)/2.
        dense_similarity = {ids[i]: round((1 + float(cosine[i])) / 2, 4) for i in order}
        lexical_ids = [ids[i] for i in lexical.rank(query)]

        position = {chunk_id: i for i, chunk_id in enumerate(ids)}
        candidates = reciprocal_rank_fusion([dense_ids, lexical_ids])
        candidates = candidates[:top_k * self.RERANK_CANDIDATE_FACTOR]

        search_results = []
        for chunk_id in candidates:
            i = position[chunk_id]
            metadata = metadatas[i]
            search_results.append(SearchResult(
                chunk_id=chunk_id,
                text=texts[i],
                document_id=metadata["document_id"],
                page_number=metadata["page_number"],
                chunk_index=metadata["chunk_index"],
                role=metadata.get("role", DocumentRole.REPORT.value),
                # Sadece kelime aramasinin buldugu parcanin vektor benzerligi bilinmez.
                # Cumle puani bulunursa zaten onunla degistirilir.
                similarity_score=dense_similarity.get(chunk_id, 0.0),
            ))

        try:
            located = self._locate(query, query_vector, search_results)
            search_results = rerank_by_sentence(search_results, query, self._embedding_fn, located)
        except Exception as e:
            # Cumle secimi sadece vurgulamayi ve sirayi iyilestirir, aramayi dusurmemeli.
            logger.warning(f"En yakin cumle secilemedi, parca sirasi ve basi kullanilacak: {e}")
        search_results = search_results[:top_k]

        logger.info(f"'{query[:50]}' icin {len(search_results)} sonuc bulundu.")
        return search_results

    def _lexical_index(self, document_id: Optional[int], role: Optional[DocumentRole]):
        """Kapsamdaki parcalari, BM25 dizinini ve parca vektorlerini dondurur, ilk seferde kurar."""
        key = (document_id, role.value if role is not None else None)
        if key not in self._lexical:
            where = self._build_where(document_id, role)
            stored = self._collection.get(where=where, include=["documents", "metadatas"])
            texts = stored["documents"] or []
            vectors = self._read_chunk_vectors(stored["ids"], texts, where)
            vectors = vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
            self._lexical[key] = (
                stored["ids"], texts, stored["metadatas"], BM25Index(texts), vectors
            )
        return self._lexical[key]

    def _read_chunk_vectors(self, ids: list, texts: list, where: Optional[dict]) -> np.ndarray:
        """
        Parca vektorlerini ids sirasiyla dondurur.

        Chroma (1.5.x) ara sira bir koleksiyonun vektorlerini okurken kalici
        olarak "Error finding id" hatasi veriyor, ayni okuma tekrar denense de
        duzelmiyor. Testlerde yuzde birkac oraninda goruldu. O durumda vektorler
        ayni modelle yeniden hesaplanir: arama dogru calisir, sadece o belgede
        ilk arama yavaslar.
        """
        if not ids:
            return np.zeros((0, 1), dtype=np.float32)
        try:
            stored = self._collection.get(ids=ids, include=["embeddings"])
            by_id = dict(zip(stored["ids"], stored["embeddings"]))
            return np.asarray([by_id[i] for i in ids], dtype=np.float32)
        except Exception as e:
            logger.warning(f"Parca vektorleri okunamadi, yeniden hesaplaniyor: {e}")
            vectors = []
            for i in range(0, len(texts), 256):
                vectors.extend(self._embedding_fn(texts[i:i + 256]))
            return np.asarray(vectors, dtype=np.float32)

    def delete_by_document(self, document_id: int) -> None:
        """Bir dokumana ait tum chunklari ve cumle vektorlerini siler."""
        self._lexical.clear()
        try:
            self._sentences.delete(where={"document_id": document_id})
        except Exception as e:
            logger.warning(f"Eski cumle vektorleri silinirken hata (devam ediliyor): {e}")
        try:
            existing = self._collection.get(where={"document_id": document_id})
            if existing and existing["ids"]:
                logger.info(f"document_id={document_id}: {len(existing['ids'])} eski chunk siliniyor...")
                ids = existing["ids"]
                batch_size = 100
                for i in range(0, len(ids), batch_size):
                    self._collection.delete(ids=ids[i:i + batch_size])
        except Exception as e:
            logger.warning(f"Eski chunk silerken hata (devam ediliyor): {e}")

    def get_document_chunks(self, document_id: int) -> List[dict]:
        """
        Bir belgenin indekslenmis parcalarini sira numarasina gore dondurur.

        Metin yalnizca burada saklaniyor; dosyadan yeniden okumanin pahali
        oldugu durumlarda (video dokumu) kaynak budur.
        """
        stored = self._collection.get(
            where={"document_id": document_id}, include=["documents", "metadatas"]
        )
        parcalar = [
            {
                "text": metin,
                "page_number": int((ust or {}).get("page_number", 0)),
                "chunk_index": int((ust or {}).get("chunk_index", 0)),
            }
            for metin, ust in zip(stored.get("documents") or [], stored.get("metadatas") or [])
        ]
        return sorted(parcalar, key=lambda p: (p["page_number"], p["chunk_index"]))

    def get_chunk_count(self) -> int:
        return self._collection.count()


_singleton: Optional[VectorStore] = None


def get_vector_store(persist_dir: str = "./chroma_db") -> VectorStore:
    """
    Paylasilan VectorStore ornegini dondurur (process icinde tek sefer kurulur).

    VectorStore her kurulusta embedding modelini belleğe yukler; bu islem ilk
    seferinde saniyeler surebilir (bkz. main.py startup - modeli onceden isitir).
    Her istekte yeni VectorStore olusturmak bu maliyeti tekrar tekrar odetir ve
    ChromaDB baglantisini gereksiz yere yeniden acar; bu yuzden tek instance
    process boyunca paylasilir.
    """
    global _singleton
    if _singleton is None:
        _singleton = VectorStore(persist_dir)
    return _singleton
