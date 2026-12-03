"""
Bulunan parcanin icinde sorguya anlamca en yakin cumleyi secer.

Arama parca (chunk) duzeyinde yapilir. Bir parca birkac paragraf olabildigi
icin arayuz parcanin basini vurgularsa kullanici aradigi yeri goremez. Bu modul
parcayi cumlelere boler, her cumleyi arama ile ayni modelle vektore cevirir ve
sorguya en yakin olani dondurur. Arayuz o cumleyi vurgular.

Iki ek kural var:
- Noktalama olmadigi icin cok uzun kalan "cumleler" (OCR'lanmis sinav siklari
  gibi) 12 kelimelik, yarisi ortusen pencerelere bolunur.
- Puan, anlamsal benzerlige ek olarak sorgu kelimelerinin birimde aynen
  gecip gecmedigine de bakar. Model cok kisa metinlere yapay olarak yuksek
  puan verdigi icin kisa birimlerin anlamsal puani da kisilir.
"""
import re
from typing import Callable, List, Optional, Sequence, Tuple

import numpy as np

# Yeni satir bu kaliplardan biriyle basliyorsa yeni bir birim baslar:
# "A. ...", "b) ...", "3. ...", "12) ...", "- ...", "• ...", "Soru 2) ..."
_LIST_ITEM = re.compile(r"^\s*(?:(?:[A-Za-z]|\d{1,3})[.)]\s|[-•*]\s|soru\b)", re.IGNORECASE)

# Cumle sonu: noktalama isaretinden once en az iki harf/rakam olmali.
# Boylece "A." ya da "1." gibi siklar cumleyi bolmez. "S6." ve "12." gibi soru
# etiketlerinden sonra da bolunmez, etiket asagidaki kuralla sonraki cumleye gider.
_SENTENCE_END = re.compile(
    r"(?<=[^\W_]{2}[.!?])(?<!\b[A-Z]\d\.)(?<!\b\d\d\.)(?<!\b[A-Z]\d\d\.)\s+"
)

# Parcalayici satir sonlarini sildigi icin sinav sorulari ve siklar ayni satira
# biter: "... (bundle) 6. Yolcu ucagi ...". Metnin ortasindaki madde baslarindan
# ("6. Yolcu", "S6. Bir", "B. Munasebet", "c) Test", "B)Nitelikler") once de
# bolunur. Noktali bicimde arkadan bosluk aranir ki "e.g." gibi kisaltmalar bolunmesin.
_INLINE_ITEM = re.compile(
    r"\s+(?=(?:(?:[A-Z]?\d{1,3}|[A-Ea-e])[.)]\s+|[A-Ea-e]\)\s*)[^\W\d_])"
)

MIN_UNIT_CHARS = 3
MAX_SENTENCE_CHARS = 200   # bundan uzun birim pencerelere bolunur
WINDOW_WORDS = 12
WINDOW_STEP = 6
SHORT_UNIT_CHARS = 30      # bundan kisa birimin anlamsal puani orantili kisilir
LEXICAL_WEIGHT = 0.35      # sorgu kelimelerinin tamami geciyorsa eklenen puan
MAX_SCORE = 1.0 + LEXICAL_WEIGHT  # tam anlamsal benzerlik + tum kelimeler geciyor


def split_sentences(text: str) -> List[str]:
    """Parcayi cumlelere ve liste maddelerine boler. Satir sonlari bosluga cevrilir."""
    blocks: List[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if blocks and not _LIST_ITEM.match(line):
            blocks[-1] += " " + line
        else:
            blocks.append(line)

    units: List[str] = []
    for block in blocks:
        parts = (p for sentence in _SENTENCE_END.split(block) for p in _INLINE_ITEM.split(sentence))
        for part in parts:
            part = re.sub(r"\s+", " ", part).strip()
            if len(part) >= MIN_UNIT_CHARS and re.search(r"[^\W\d_]", part):
                units.append(part)
    return units


def candidate_units(text: str) -> List[str]:
    """Vurgulanabilecek adaylar: cumleler, uzun cumleler icin kelime pencereleri."""
    units: List[str] = []
    for sentence in split_sentences(text):
        if len(sentence) <= MAX_SENTENCE_CHARS:
            units.append(sentence)
            continue
        words = sentence.split()
        for i in range(0, max(1, len(words) - WINDOW_STEP), WINDOW_STEP):
            units.append(" ".join(words[i:i + WINDOW_WORDS]))
    return units


def _turkish_lower(text: str) -> str:
    return text.replace("I", "ı").replace("İ", "i").lower()


def lexical_overlap(query: str, unit: str) -> float:
    """
    Sorgu kelimelerinin kacta kaci birimde geciyor (0 ile 1 arasi).

    Turkce ekler icin kelimenin son iki harfi atilarak (en az 3 harf kalacak
    sekilde) kelime basi eslesmesine bakilir: "modüller" -> "modüll...".
    """
    terms = re.findall(r"[^\W_]+", _turkish_lower(query))
    if not terms:
        return 0.0
    words = re.findall(r"[^\W_]+", _turkish_lower(unit))
    found = sum(any(w.startswith(t[:max(3, len(t) - 2)]) for w in words) for t in terms)
    return found / len(terms)


def locate_sentences(
    query: str,
    texts: Sequence[str],
    embed: Callable[[List[str]], Sequence[Sequence[float]]],
) -> List[Tuple[str, Optional[float]]]:
    """
    Her metin icin sorguya en yakin cumleyi (ya da pencereyi) ve puanini dondurur.

    Tum adaylar tek seferde vektore cevrilir. Bolunemeyen metin icin metnin
    kendisi ve None dondurulur, arayuz o zaman eskisi gibi parcanin basini
    vurgular. Puanlar arama sonuclarini yeniden siralamak icin de kullanilir,
    en fazla MAX_SCORE olabilir.
    """
    per_text = [candidate_units(t) for t in texts]
    flat = [u for units in per_text for u in units]
    if not flat:
        return [(t, None) for t in texts]

    vectors = np.asarray(embed([query] + flat), dtype=np.float32)
    per_vectors, pos = [], 1
    for units in per_text:
        per_vectors.append(vectors[pos:pos + len(units)])
        pos += len(units)
    return locate_with_vectors(query, vectors[0], texts, per_text, per_vectors)


def _normalize(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=-1, keepdims=True)
    return vectors / np.maximum(norms, 1e-12)


def locate_with_vectors(
    query: str,
    query_vector: Sequence[float],
    texts: Sequence[str],
    per_text_units: Sequence[Sequence[str]],
    per_text_vectors: Sequence[Sequence[Sequence[float]]],
) -> List[Tuple[str, Optional[float]]]:
    """
    locate_sentences ile ayni secim, ama birim vektorleri onceden hesaplanmis.

    Arama sirasinda her cumleyi modelden gecirmek yavas oldugu icin vektorler
    indekslerken saklanir ve burada yalnizca puanlanir.
    """
    q = _normalize(np.asarray(query_vector, dtype=np.float32))
    result = []
    for text, units, vectors in zip(texts, per_text_units, per_text_vectors):
        if not units:
            result.append((text, None))
            continue
        semantic = _normalize(np.asarray(vectors, dtype=np.float32)) @ q
        scores = [
            float(semantic[i]) * min(1.0, len(unit) / SHORT_UNIT_CHARS)
            + LEXICAL_WEIGHT * lexical_overlap(query, unit)
            for i, unit in enumerate(units)
        ]
        best = int(np.argmax(scores))
        result.append((units[best], scores[best]))
    return result


def best_sentences(
    query: str,
    texts: Sequence[str],
    embed: Callable[[List[str]], Sequence[Sequence[float]]],
) -> List[str]:
    """Her metin icin sorguya en yakin cumleyi dondurur (puansiz)."""
    return [sentence for sentence, _ in locate_sentences(query, texts, embed)]
