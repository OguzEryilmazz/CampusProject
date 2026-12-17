"""Supabase'teki mevcut RAG verisini (belgeler + parçalar + vektörler) yeniden vektörlemeden dosya deposuna aktarır.

Kullanım (backend klasöründen, .env dolu, venv açık):  python -m app.rag.depo_aktar
"""
import asyncio
import logging

from .depo import DosyaDepo

SAYFA = 200


async def aktar(db, depo: DosyaDepo) -> dict:
    n_belge = 0
    for offset in range(0, 10**7, 1000):
        satirlar = await db._get("documents", {"select": "*", "order": "id", "limit": 1000, "offset": offset})
        for b in satirlar:
            depo.belge_ekle(b)
        n_belge += len(satirlar)
        if len(satirlar) < 1000:
            break
    n_parca = 0
    for offset in range(0, 10**8, SAYFA):
        satirlar = await db._get("doc_chunks", {
            "select": "document_id,chunk_index,madde,icerik,embedding,roller,fakulte,baslik,kaynak_url",
            "order": "id", "limit": SAYFA, "offset": offset})
        await depo.insert_chunks(satirlar)
        n_parca += len(satirlar)
        if n_parca % 1000 < SAYFA:
            logging.getLogger("aktar").info("  %d parça aktarıldı", n_parca)
        if len(satirlar) < SAYFA:
            break
    depo.kaydet()
    return {"belge": n_belge, "parca": n_parca}


def main():
    from dotenv import load_dotenv

    from ..config import service_role_key, supabase_url
    from ..db import Db
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    load_dotenv()
    url, key = supabase_url(), service_role_key()
    if not (url and key):
        raise SystemExit("SUPABASE_URL ve SUPABASE_SERVICE_ROLE_KEY .env içinde dolu olmalı")
    depo = DosyaDepo.yukle()
    if depo.parcalar:
        raise SystemExit(f"Dosya deposu boş değil ({depo.istatistik()}): üzerine yazmamak için durdum. "
                         "Sıfırdan aktarmak istersen data/rag_indeks klasörünü yedekleyip sil.")
    print("Aktarım:", asyncio.run(aktar(Db(url, key), depo)))


if __name__ == "__main__":
    main()
