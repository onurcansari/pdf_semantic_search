"""
Gemini'ye yapilan cagrinin tek yeri: model secimi, yedek model, zaman asimi
ve hata mesajlarinin Turkcelestirilmesi.

Bu kod once AssistantService'in icindeydi. Gorsel ve video okuyucular da
modele ihtiyac duyunca iki secenek kaldi: ya ayni yeniden deneme mantigini
ikinci kez yazmak, ya da okuma katmaninin uygulama katmanini import etmesi
-- ki bu bagimlilik yonunu tersine cevirirdi. Bunun yerine cagri, iki
tarafin da altinda duran bu module tasindi.

Ozellik istege baglidir: GEMINI_API_KEY (ya da GOOGLE_API_KEY) yoksa
`is_enabled()` False doner ve cagiran taraf modele hic gitmez.

Not: Gemini'nin ucretsiz katmaninda gonderilen icerik Google tarafindan
urunlerini gelistirmek icin kullanilabilir. Gizli belgelerle kullanilmamali.
"""
from __future__ import annotations

import os
from typing import Any, List, Optional

from loguru import logger

DEFAULT_MODEL = "gemini-3.8-flash"
# Ana model yogunken (503) ya da kotasi dolunca (429) denenen daha hafif model.
# Ucretsiz katmanda Flash modeller sik sik "high demand" hatasi veriyor.
DEFAULT_FALLBACK_MODEL = "gemini-3.5-flash-lite"
# Cevap gelmezse istek bu sureden sonra kesilir, arayuz takili kalmaz.
# SDK bu sureyi X-Server-Timeout basligiyla Google'a da bildirir; Google
# sureyi asan istegi 504 DEADLINE_EXCEEDED ile keser. 30 sn yogun saatlerde
# ana modele yetmiyordu, cevap gelecekken istek kesiliyordu.
REQUEST_TIMEOUT_MS = 90000
# Bu hatalarda yedek model denenir. 400/401/403 anahtar ya da istek hatasidir,
# 402 (kredi bitti) proje genelinde gecerlidir; yedek model de ayni cevabi verir.
NO_FALLBACK_CODES = {400, 401, 402, 403, 404}
MAX_OUTPUT_TOKENS = 4096

# Yuklenen dosyanin islenmesi beklenirken iki yoklama arasinda beklenen sure
# ve toplam bekleme siniri. Video, suresiyle orantili bir sure islenir.
DOSYA_YOKLAMA_ARALIGI_S = 2.0
DOSYA_BEKLEME_SINIRI_S = 600


class GeminiError(Exception):
    """Kullaniciya gosterilebilecek, Turkcelestirilmis yapay zeka hatasi."""


def is_enabled() -> bool:
    """Yapay zeka ozelligi acik mi (anahtar tanimli mi)?"""
    return bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))


class GeminiClient:
    """
    Gemini'ye istek atar. Ana model basarisiz olursa yedegi dener.

    `client` verilmezse ilk istekte olusturulur; testler sahte istemci verir.
    """

    def __init__(
        self,
        client=None,
        model: Optional[str] = None,
        fallback_model: Optional[str] = None,
        timeout_ms: int = REQUEST_TIMEOUT_MS,
    ):
        self._client = client
        self._model = model or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
        self._fallback_model = (
            fallback_model or os.getenv("GEMINI_FALLBACK_MODEL") or DEFAULT_FALLBACK_MODEL
        )
        self._timeout_ms = timeout_ms

    def _get_client(self):
        if self._client is None:
            # Paket yalnizca ozellik kullanilinca gerekir.
            from google import genai
            from google.genai import types

            self._client = genai.Client(
                http_options=types.HttpOptions(timeout=self._timeout_ms)
            )
        return self._client

    def _models(self) -> List[str]:
        if self._fallback_model == self._model:
            return [self._model]
        return [self._model, self._fallback_model]

    def upload_file(self, path: str, timeout_s: int = DOSYA_BEKLEME_SINIRI_S):
        """
        Dosyayi Gemini'ye yukler ve islenmesini bekler.

        Video ve buyuk dosyalar istegin govdesine sigmaz; once Files API'ye
        yuklenir, sonra uretim isteginde referansla kullanilir. Yuklenen
        dosya sunucuda ISLENIYOR durumunda baslar; ACTIVE olmadan
        kullanilirsa model hata verir, bu yuzden burada bekleniyor.

        Dosya Google tarafinda birkac gun sonra kendiliginden silinir;
        cagiran taraf isi bitince `delete_file` ile hemen silebilir.
        """
        import time

        istemci = self._get_client()
        try:
            dosya = istemci.files.upload(file=path)
        except Exception as e:
            raise GeminiError(user_message(e)) from e

        son = time.monotonic() + timeout_s
        while getattr(getattr(dosya, "state", None), "name", str(getattr(dosya, "state", ""))) == "PROCESSING":
            if time.monotonic() > son:
                self.delete_file(dosya)
                raise GeminiError(
                    "Dosya yapay zeka tarafindan zamaninda islenemedi. "
                    "Daha kisa bir kayit deneyin."
                )
            time.sleep(DOSYA_YOKLAMA_ARALIGI_S)
            try:
                dosya = istemci.files.get(name=dosya.name)
            except Exception as e:
                raise GeminiError(user_message(e)) from e

        durum = getattr(getattr(dosya, "state", None), "name", str(getattr(dosya, "state", "")))
        if durum == "FAILED":
            self.delete_file(dosya)
            raise GeminiError("Dosya yapay zeka tarafindan islenemedi; bicimi desteklenmiyor olabilir.")
        return dosya

    def delete_file(self, dosya) -> None:
        """Yuklenen dosyayi siler. Basarisiz olursa yalnizca loglanir."""
        try:
            self._get_client().files.delete(name=dosya.name)
        except Exception as e:
            # Google dosyayi zaten birkac gun sonra siliyor; bu kritik degil.
            logger.warning(f"Yuklenen dosya silinemedi: {e}")

    def call(self, contents: Any, config: Any):
        """
        Modeli cagirir ve ham cevabi dondurur; ana model basarisiz olursa
        yedegi dener.

        `generate` metin bekleyen isler icindir. Sohbet gibi cevabi arac
        cagrisi olabilen isler, cevabin yapisina kendileri bakmak zorunda
        oldugu icin bu metodu kullanir.
        """
        models = self._models()
        for i, model in enumerate(models):
            try:
                return self._get_client().models.generate_content(
                    model=model, contents=contents, config=config,
                )
            except Exception as e:
                code = getattr(e, "code", None)
                logger.warning(
                    f"Yapay zeka istegi basarisiz (model={model}, kod={code}): {e}"
                )
                if i == len(models) - 1 or code in NO_FALLBACK_CODES:
                    raise GeminiError(user_message(e)) from e

    def generate(
        self,
        contents: Any,
        system_instruction: str,
        max_output_tokens: int = MAX_OUTPUT_TOKENS,
    ) -> str:
        """
        Modeli cagirir ve metin cevabi dondurur.

        `contents` duz metin olabilecegi gibi, gorsel/video gibi parcalarin
        listesi de olabilir; SDK ikisini de kabul eder.
        """
        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            max_output_tokens=max_output_tokens,
            # Flash modellerde dusunme varsayilan olarak orta seviyede.
            # Bu islerde dusuk seviye yeterli ve cevap daha hizli gelir.
            thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW),
        )

        response = self.call(contents, config)
        answer = (getattr(response, "text", None) or "").strip()
        if not answer:
            raise GeminiError(
                "Yapay zekâ bir cevap üretmedi. Soruyu farklı sorup tekrar deneyin."
            )
        return answer


def user_message(error: Exception) -> str:
    """Teknik hatayi kullanicinin ne yapmasi gerektigini soyleyen cumleye cevirir."""
    code = getattr(error, "code", None)
    if code == 402:
        # Gercek bir anahtarla denerken ortaya cikti: kredisi bitmis bir
        # projede istek 402 ile donuyordu ve kullaniciya "internet
        # baglantinizi kontrol edin" yaziliyordu. Yanlis yere baktiriyor.
        return (
            "Gemini projesinin kredisi bitmiş. ai.studio/projects adresinden "
            "faturalandırmayı açın; anahtar geçerli, sorun bakiyede."
        )
    if code == 429:
        return "Ücretsiz kullanım sınırı doldu. Biraz bekleyip tekrar deneyin."
    if code in (400, 401, 403):
        return "Yapay zekâ isteği reddedildi. API anahtarını ve model adını kontrol edin."
    if code in (500, 502, 503, 504):
        return "Yapay zekâ servisi şu an yanıt vermiyor. Biraz sonra tekrar deneyin."
    if "timeout" in type(error).__name__.lower():
        return "Yapay zekâ zamanında cevap vermedi. Biraz sonra tekrar deneyin."
    return "Yapay zekâya ulaşılamadı. İnternet bağlantısını kontrol edip tekrar deneyin."
