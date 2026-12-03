"""
Kelime eslesmesine dayali arama (BM25) ve vektor sonuclariyla birlestirme.

Kucuk embedding modeli, metinde kelimesi kelimesine gecen ifadeleri bile
kacirabiliyor ("kontun kahyaligini yaptim" 903 parca icinde 302. siraya
dusuyordu). Bu modul ayni parcalarda klasik kelime aramasi yapar. Iki siralama
Reciprocal Rank Fusion ile birlestirilir: her parca, iki listedeki sirasina
gore 1 / (60 + sira) puan alir. Boylece hem anlamca yakin hem kelimesi gecen
parcalar one cikar.

Turkce ekler icin kelimenin ilk 5 harfi kok kabul edilir:
"kahyaligini" ve "kahyasi" ikisi de "kahya" olur.
"""
import math
import re
from collections import Counter
from typing import Dict, Hashable, List, Sequence

STEM_CHARS = 5
BM25_K1 = 1.2
BM25_B = 0.75
RRF_K = 60


def _turkish_lower(text: str) -> str:
    return text.replace("I", "ı").replace("İ", "i").lower()


def tokenize(text: str) -> List[str]:
    """Kucuk harfe cevirip kelimelerin ilk STEM_CHARS harfini dondurur, tek harflileri atar."""
    return [w[:STEM_CHARS] for w in re.findall(r"[^\W_]+", _turkish_lower(text)) if len(w) > 1]


class BM25Index:
    """Bir belgenin parcalari uzerinde BM25 puanlamasi."""

    def __init__(self, texts: Sequence[str]):
        self._docs = [Counter(tokenize(t)) for t in texts]
        self._lengths = [sum(c.values()) for c in self._docs]
        self._avg_length = (sum(self._lengths) / len(self._lengths)) if self._docs else 0.0
        self._df = Counter(term for doc in self._docs for term in doc)

    def __len__(self) -> int:
        return len(self._docs)

    def scores(self, query: str) -> List[float]:
        n = len(self._docs)
        terms = set(tokenize(query))
        idf = {t: math.log(1 + (n - self._df[t] + 0.5) / (self._df[t] + 0.5)) for t in terms if self._df[t]}
        result = []
        for doc, length in zip(self._docs, self._lengths):
            norm = BM25_K1 * (1 - BM25_B + BM25_B * length / (self._avg_length or 1))
            result.append(sum(
                w * doc[t] * (BM25_K1 + 1) / (doc[t] + norm)
                for t, w in idf.items() if t in doc
            ))
        return result

    def rank(self, query: str) -> List[int]:
        """Puani sifirdan buyuk parcalarin sira numaralari, en iyiden kotuye."""
        scores = self.scores(query)
        return sorted((i for i, s in enumerate(scores) if s > 0), key=lambda i: -scores[i])


def reciprocal_rank_fusion(rankings: Sequence[Sequence[Hashable]], k: int = RRF_K) -> List[Hashable]:
    """Birden fazla siralamayi birlestirir. Esit puanda ilk listedeki sira korunur."""
    scores: Dict[Hashable, float] = {}
    for ranking in rankings:
        for position, item in enumerate(ranking):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + position)
    # Python'da sozluk eklenme sirasini korur, sorted da kararlidir.
    return sorted(scores, key=lambda item: -scores[item])
