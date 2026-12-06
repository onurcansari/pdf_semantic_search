"""
AnswerService
"Cevap modu": aramanin buldugu pasajlara dayanarak soruyu tek bir cevapta
ozetler ve her bilginin hangi belgenin hangi sayfasindan geldigini gosterir.

Neden ayri bir servis: arama (SearchService) hangi pasajlarin ilgili oldugunu
bulur, asistan (AssistantService) metinden cevap uretir. Cevap modu ikisinin
sirayla calismasidir; bu sirayi route icine koymak is mantigini API katmanina
tasirdi.

Akis:
    1. Sorgu, secilen kapsamda (tek belge / tek rol / tum belgeler) aranir.
    2. En iyi pasajlar numaralandirilip modele verilir.
    3. Model cevabi [1], [2] seklinde kaynak gosterir; arayuz bu numaralari
       altta listelenen pasajlara baglar, tiklayinca o sayfaya gidilir.

Sonuc `found=False` ise model hic cagrilmamistir: dayanak metni olmadan
cevap uretmek uydurma riski tasir.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from loguru import logger

from src.application.services.assistant_service import AssistantService, Passage
from src.application.services.search_service import SearchService
from src.domain.entities.document import DocumentRole
from src.rag.vector_store import SearchResult

# Cevap uretirken kullanilan pasaj sayisi. Aramada varsayilan 8; cevap modunda
# daha az pasaj daha derli toplam bir cevap veriyor ve istek daha hizli doner.
DEFAULT_PASSAGE_COUNT = 6
MAX_PASSAGE_COUNT = 12


@dataclass
class AnswerResult:
    query: str
    answer: str = ""
    # Modelin kaynak gosterdigi pasajlar, [1] = sources[0] olacak sirada.
    sources: List[SearchResult] = field(default_factory=list)
    # document_id -> gosterim adi. Pasajlar birden fazla belgeden gelebildigi
    # icin arayuz kaynagin hangi belge oldugunu yazar; adlar burada bir kez
    # toplanir ki API katmani ayni sorguyu tekrar yapmasin.
    titles: Dict[int, str] = field(default_factory=dict)
    found: bool = True


class AnswerService:

    def __init__(self, search_service: SearchService, assistant: Optional[AssistantService] = None):
        self._search = search_service
        self._assistant = assistant or AssistantService()

    def answer(
        self,
        query: str,
        document_id: Optional[int] = None,
        role: Optional[DocumentRole] = None,
        top_k: int = DEFAULT_PASSAGE_COUNT,
    ) -> AnswerResult:
        """
        Sorguyu arar ve bulunan pasajlardan kaynak gosteren tek bir cevap uretir.

        document_id verilirse yalnizca o belgede, role verilirse o roldeki
        belgelerde, hicbiri verilmezse tum belgelerde aranir.
        """
        top_k = max(1, min(int(top_k), MAX_PASSAGE_COUNT))

        if document_id is not None:
            results = self._search.search(document_id=document_id, query=query, top_k=top_k)
        else:
            results = self._search.search_corpus(query=query, role=role, top_k=top_k)

        if not results:
            logger.info(f"Cevap modu: '{query[:50]}' icin pasaj bulunamadi.")
            return AnswerResult(query=query, found=False)

        titles = self._document_titles(results)
        passages = [
            Passage(
                number=i + 1,
                document_title=titles[r.document_id],
                page=r.page_number,
                text=r.text,
            )
            for i, r in enumerate(results)
        ]

        answer = self._assistant.answer(question=query, passages=passages)
        logger.info(f"Cevap modu: '{query[:50]}' icin {len(passages)} pasajdan cevap uretildi.")
        return AnswerResult(
            query=query, answer=answer, sources=results, titles=titles, found=True
        )

    def _document_titles(self, results: List[SearchResult]) -> Dict[int, str]:
        """Pasajlarin geldigi belgelerin gosterim adlari; belge basina bir sorgu."""
        titles: Dict[int, str] = {}
        for result in results:
            if result.document_id not in titles:
                document = self._search.get_document(result.document_id)
                titles[result.document_id] = (
                    document.display_name if document else "(silinmis dokuman)"
                )
        return titles
