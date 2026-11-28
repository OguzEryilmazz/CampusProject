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


async def search(db, embedder, query, rol, fakulte, k=5, min_skor=None):
    """Kullanıcının rolüne ve fakültesine uygun parçaları arar.

    rol/fakulte, istemciden değil giriş yapmış kullanıcının profilinden gelir; filtre
    veritabanı fonksiyonunda (match_chunks) uygulanır. Profil yoksa yalnızca herkese açık içerik döner.

    min_skor: bunun altındaki parçalar atılır. None ise modele özel ölçülmüş eşik kullanılır
    (bkz. SKOR_ESIKLERI); 0 verilirse süzme yapılmaz (rag_eval ham skorları ölçmek için bunu kullanır).
    Hiçbir parça eşiği geçmezse boş liste döner: çağıran "kaynakta bulamadım" demelidir.
    """
    query = (query or "").strip()
    if not query:
        return []
    vec = (await embedder.embed([query], kind="query"))[0]
    rows = await db.match_chunks(vec, k, rol, fakulte)
    out = [{
        "icerik": r["icerik"], "baslik": r["baslik"], "madde": r.get("madde"),
        "kaynak_url": r.get("kaynak_url"), "score": round(float(r["score"]), 4),
    } for r in rows]
    esik = esik_for(embedder) if min_skor is None else min_skor
    if esik:
        out = [h for h in out if h["score"] >= esik]
    return out
