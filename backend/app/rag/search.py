import logging

log = logging.getLogger("rag.search")

# "Kaynakta yok" eşiği: kosinüs benzerliği (1 - mesafe), yüksek = iyi. Eşik gömme modeline ÖZELDİR;
# sağlayıcı, model, boyut, parçalama ya da kaynak seti değişince rag_eval ile yeniden ölçülmeli
# (rag_eval/README.md). Değer rag_eval raporundaki "güvenli eşik"tir (alakasız soruların hiçbiri geçmez):
#   29 Kasım 2026, gemini-embedding-001@1536, 30 ilgili + 15 alakasız soru: güvenli eşik 0.726,
#   alakasızların en yükseği 0.707. Ayrı doğrulama setinde (10 ilgili + 5 alakasız) ilgililerin en düşüğü
#   0.731, alakasızların en yükseği 0.676: eşik bu sette de ayırıyor.
SKOR_ESIKLERI = {
    "gemini:gemini-embedding-001@1536": 0.726,
}
# Gri bölge alt sınırı: kesin eşiğin altında ama buna eşit/üstü parçalar "düşük güven" işaretiyle döner
# (çağıran "emin değilim, en yakın kaynak şu" diyebilir); bunun altı atılır. Gerçek kullanıcı dilinde yazılmış
# 18 ilgili soruda doğru parçalar 0.662'ye kadar indi (medyan 0.732), yani kesin eşik günlük dilin yaklaşık
# yarısını reddediyordu. Alakasızlar: tamamen alakasız en çok 0.640, alan içinde olup kaynakta olmayan
# sorular en çok 0.707: bunlar gri bölgeye düşer ve düşük güvenle sunulur, kesin cevap gibi sunulmaz.
GRI_BOLGE_ALT = {
    "gemini:gemini-embedding-001@1536": 0.65,
}
_uyarildi = set()


def esik_for(embedder):
    """Bu gömme modeli için ölçülmüş eşik; ölçülmemiş modelde None (süzme yapılmaz, bir kez uyarılır)."""
    model = getattr(embedder, "model_id", "")
    esik = SKOR_ESIKLERI.get(model)
    if esik is None and model not in _uyarildi:
        _uyarildi.add(model)
        log.warning("'%s' için ölçülmüş skor eşiği yok: sonuçlar süzülmüyor. rag_eval çalıştırıp "
                    "SKOR_ESIKLERI'ne ekleyin.", model)
    return esik


def gri_alt_for(embedder):
    return GRI_BOLGE_ALT.get(getattr(embedder, "model_id", ""))


async def search(db, embedder, query, rol, fakulte, k=5, min_skor=None):
    """Kullanıcının rolüne ve fakültesine uygun parçaları arar.

    rol/fakulte, istemciden değil giriş yapmış kullanıcının profilinden gelir; filtre
    veritabanı fonksiyonunda (match_chunks) uygulanır. Profil yoksa yalnızca herkese açık içerik döner.

    min_skor: bunun altındaki parçalar atılır. None ise modele özel ölçülmüş eşik kullanılır
    (bkz. SKOR_ESIKLERI); 0 verilirse süzme yapılmaz (rag_eval ham skorları ölçmek için bunu kullanır).
    Her parçada "dusuk_guven" alanı vardır: skor kesin eşiğin (SKOR_ESIKLERI) altında ama gri bölge alt
    sınırının (GRI_BOLGE_ALT) üstündeyse True; çağıran bunu "emin değilim, en yakın kaynak" diye sunmalıdır.
    Alt sınırın altındaki parçalar atılır; hiçbiri kalmazsa boş liste döner: çağıran "kaynakta bulamadım" demelidir.
    min_skor verilirse tek eşik uygulanır ve gri bölge yoktur (dusuk_guven hep False).
    """
    query = (query or "").strip()
    if not query:
        return []
    vec = (await embedder.embed([query], kind="query"))[0]
    rows = await db.match_chunks(vec, k, rol, fakulte)
    out = [{
        "icerik": r["icerik"], "baslik": r["baslik"], "madde": r.get("madde"),
        "kaynak_url": r.get("kaynak_url"), "score": round(float(r["score"]), 4), "dusuk_guven": False,
    } for r in rows]
    if min_skor is not None:
        return [h for h in out if h["score"] >= min_skor] if min_skor else out
    esik = esik_for(embedder)
    if not esik:
        return out
    alt = min(gri_alt_for(embedder) or esik, esik)
    out = [h for h in out if h["score"] >= alt]
    for h in out:
        h["dusuk_guven"] = h["score"] < esik
    return out
