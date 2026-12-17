"""Web duyurularını çekip RAG veritabanını günceller (değişmeyenler atlanır).

Kullanım (backend klasöründen):
  python -m kaynak_hazirla.web.guncelle                 # data/kaynaklar_web.json içindeki tüm siteler
  python -m kaynak_hazirla.web.guncelle --kuru          # yalnızca çek ve listele, veritabanına yazma
  python -m kaynak_hazirla.web.guncelle --site "Öğrenci İşleri"

Günlük çalışma: .github/workflows/web-guncelle.yml. Çıkış kodu: en az bir site başarısızsa 1.
"""
import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

from app.rag.ingest import ingest_source

from .wp import Cekici, duyurular

log = logging.getLogger("web")


async def calistir(siteler: list[dict], db=None, embedder=None, kuru=False, cekici_fabrikasi=Cekici) -> dict:
    """{'siteler': {ad: 'ok' | 'hata: ...'}, 'durum': {'yazildi': n, 'atlandi': n, 'bos': n, 'hata': n}}"""
    sonuc = {"siteler": {}, "durum": {"yazildi": 0, "atlandi": 0, "bos": 0, "hata": 0}}
    async with cekici_fabrikasi() as c:
        for site in siteler:
            try:
                girdiler = await duyurular(c, site)
            except Exception as e:
                log.error("%s: %s", site["ad"], e)
                sonuc["siteler"][site["ad"]] = f"hata: {e}"
                continue
            sonuc["siteler"][site["ad"]] = f"ok ({len(girdiler)} duyuru)"
            for g in girdiler:
                if kuru:
                    print(f"  {g['yayin_tarihi']}  {g['baslik']}  ({len(g['metin'])} karakter)")
                    continue
                try:
                    sonuc["durum"][await ingest_source(db, embedder, g)] += 1
                except Exception as e:   # tek duyuru bozuksa diğerleri sürer
                    log.error("  %s: %s", g["baslik"], e)
                    sonuc["durum"]["hata"] += 1
    return sonuc


def main():
    from dotenv import load_dotenv

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="data/kaynaklar_web.json")
    ap.add_argument("--site", help="yalnızca bu ada sahip site")
    ap.add_argument("--kuru", action="store_true", help="veritabanına yazma, yalnızca listele")
    ap.add_argument("--depo", choices=["dosya", "supabase"], default="dosya", help="vektörler nereye yazılsın")
    args = ap.parse_args()
    siteler = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if args.site:
        siteler = [s for s in siteler if s["ad"] == args.site]
        if not siteler:
            raise SystemExit(f"Config içinde '{args.site}' adlı site yok")

    if not siteler:
        print("Config'te etkin site yok (izinli site eklenmedi); yapılacak bir şey yok.")
        return
    db = embedder = None
    if not args.kuru:
        from app.rag.depo import rag_deposu
        from app.rag.embeddings import make_embedder
        embedder = make_embedder()
        if not embedder:
            raise SystemExit("GEMINI_API_KEY dolu olmalı")
        db = rag_deposu(args.depo)

    sonuc = asyncio.run(calistir(siteler, db, embedder, args.kuru))
    if hasattr(db, "kaydet"):
        db.kaydet()
    for ad, d in sonuc["siteler"].items():
        print(f"{d:24} {ad}")
    if not args.kuru:
        print("Veritabanı:", sonuc["durum"])
    sys.exit(1 if any(d.startswith("hata") for d in sonuc["siteler"].values()) or sonuc["durum"]["hata"] else 0)


if __name__ == "__main__":
    main()
