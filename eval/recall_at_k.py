"""
Recall@K olcumu.

Test setindeki her soru icin dogru sayfanin ilk K sonuc icinde cikip cikmadigina
bakar. Belge gecici bir klasorde guncel kodla yeniden indekslenir, sunucunun
veritabanina dokunulmaz.

Kullanim (repo kokunden):
    venv\\Scripts\\python.exe -m eval.recall_at_k eval/sorular.json
    venv\\Scripts\\python.exe -m eval.recall_at_k eval/sorular.json --k 5 --indeks C:/gecici/indeks

Soru dosyasinin bicimi:
    {
      "belge": "uploads/kitap.pdf",
      "aciklama": "istege bagli not",
      "sorular": [
        {"tur": "anlamsal", "soru": "...", "sayfalar": [11]},
        {"tur": "kelime", "soru": "...", "sayfalar": [42, 43]}
      ]
    }
tur raporda gruplama icin kullanilir, sayfalar dogru kabul edilen sayfalardir.

--indeks verilir ve klasor doluysa belge yeniden indekslenmez, tekrar olcum hizlanir.
Rapor iki siralamayi karsilastirir:
  ham:     sadece vektor benzerligi (kelime aramasi ve cumle puani yok)
  siralı:  arayuzun gosterdigi siralama (VectorStore.search: hibrit arama ve cumle puani)
"""
import argparse
import json
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from loguru import logger

from src.rag.chunker import TextChunker
from src.rag.pdf_extractor import PDFExtractor
from src.rag.vector_store import VectorStore

DOCUMENT_ID = 1


def build_store(pdf_path: str, index_dir: str) -> VectorStore:
    store = VectorStore(persist_dir=index_dir)
    if store.get_chunk_count() > 0:
        print(f"Var olan indeks kullaniliyor: {index_dir}")
        return store
    print("Belge indeksleniyor, bu birkac dakika surebilir...")
    pages = PDFExtractor().extract(pdf_path).pages
    chunks = TextChunker().chunk_by_pages(pages, document_id=DOCUMENT_ID)
    store.add_chunks(chunks, document_id=DOCUMENT_ID)
    return store


def raw_pages(store: VectorStore, query: str, k: int) -> list:
    """Kelime aramasi ve yeniden siralama olmadan, sadece vektor benzerligine gore ilk k sayfa."""
    res = store._collection.query(query_texts=[query], n_results=k, where={"document_id": DOCUMENT_ID})
    return [m["page_number"] for m in res["metadatas"][0]]


def first_hit(pages: list, gold: set):
    """Dogru sayfanin kacinci sirada ciktigi (1'den baslar), yoksa None."""
    return next((i + 1 for i, p in enumerate(pages) if p in gold), None)


def main() -> int:
    parser = argparse.ArgumentParser(description="Recall@K olcumu")
    parser.add_argument("test_seti", help="Soru ve dogru sayfa listesi (JSON)")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--indeks", help="Indeks klasoru (verilmezse gecici klasor)")
    args = parser.parse_args()

    logger.remove()
    logger.add(sys.stderr, level="WARNING")

    data = json.loads(Path(args.test_seti).read_text(encoding="utf-8"))
    index_dir = args.indeks or tempfile.mkdtemp(prefix="recall_indeks_")
    store = build_store(data["belge"], index_dir)

    k = args.k
    totals = defaultdict(lambda: {"n": 0, "ham": 0, "sirali": 0, "sirali_r1": 0, "mrr": 0.0})
    print(f"\n{'tur':9} {'ham':>4} {'sıralı':>6}  soru (dogru sayfa) -> sirali ilk {k} sayfa")
    for q in data["sorular"]:
        gold = set(q["sayfalar"])
        ham = first_hit(raw_pages(store, q["soru"], k), gold)
        sirali_pages = [r.page_number for r in store.search(q["soru"], document_id=DOCUMENT_ID, top_k=k)]
        sirali = first_hit(sirali_pages, gold)

        for key in (q["tur"], "TOPLAM"):
            t = totals[key]
            t["n"] += 1
            t["ham"] += ham is not None
            t["sirali"] += sirali is not None
            t["sirali_r1"] += sirali == 1
            t["mrr"] += 1 / sirali if sirali else 0.0

        print(f"{q['tur']:9} {ham or '-':>4} {sirali or '-':>6}  {q['soru']} ({q['sayfalar']}) -> {sirali_pages}")

    print(f"\n{'grup':9} {'soru':>4} {f'ham R@{k}':>9} {f'sıralı R@{k}':>12} {'sıralı R@1':>11} {'MRR':>6}")
    for key, t in sorted(totals.items(), key=lambda kv: kv[0] == "TOPLAM"):
        n = t["n"]
        print(f"{key:9} {n:>4} {t['ham'] / n:>9.0%} {t['sirali'] / n:>12.0%} {t['sirali_r1'] / n:>11.0%} {t['mrr'] / n:>6.2f}")

    hedef = totals["TOPLAM"]["sirali"] / totals["TOPLAM"]["n"]
    print(f"\nHedef Recall@{k} >= %80: {'GECTI' if hedef >= 0.8 else 'KALDI'} (%{hedef * 100:.0f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
