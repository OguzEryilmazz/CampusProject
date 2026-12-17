"""Bir klasördeki belgeleri (PDF, TXT, MD, HTML) toplu olarak RAG'a yükler. Değişmeyenler atlanır.

Kullanım (backend klasöründen):
  python -m kaynak_hazirla.toplu data/toplu/strateji --kurum "Strateji Geliştirme Daire Başkanlığı" --tur yonerge --kuru
  python -m kaynak_hazirla.toplu data/toplu/strateji --kurum "Strateji Geliştirme Daire Başkanlığı" --tur yonerge

--tur: yonetmelik | yonerge | duyuru | ... (uygulamadaki Duyurular listesi yalnızca "duyuru" türünü gösterir).
Klasörde isteğe bağlı bir kaynaklar.csv olabilir (sütunlar: dosya, baslik, kaynak_url, yayin_tarihi). kaynak_url doluysa asistan
cevapta o bağlantıyı kaynak olarak gösterir; dosya adları klasöre göre göreli yazılır. CSV'de olmayan dosya adından başlık alır.
Taranmış (metni olmayan) PDF'ler atlanır ve raporda belirtilir.
"""
import argparse
import asyncio
import csv
import logging
import re
from pathlib import Path

from app.rag.ingest import ingest_source, read_source

log = logging.getLogger("toplu")
UZANTILAR = {".pdf", ".txt", ".md", ".html", ".htm"}
MIN_METIN = 40   # bundan kısa metin "metin yok" sayılır (taranmış PDF)


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower().translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU"))).strip("-")


def baslik_uret(dosya: Path) -> str:
    ad = re.sub(r"[-_.]+", " ", dosya.stem).strip()
    return ad[:1].upper() + ad[1:]


def csv_oku(klasor: Path) -> dict[str, dict]:
    yol = klasor / "kaynaklar.csv"
    if not yol.exists():
        return {}
    ham = yol.read_text(encoding="utf-8-sig")
    ayrac = ";" if ham.splitlines()[0].count(";") > ham.splitlines()[0].count(",") else ","
    return {(r.get("dosya") or "").strip().replace("\\", "/"): r for r in csv.DictReader(ham.splitlines(), delimiter=ayrac)}


async def yukle(db, embedder, klasor, kurum, tur="yonerge", roller=(), kuru=False) -> dict[str, str]:
    """{dosya: durum}. Durum: yazildi | atlandi | metin yok | hata: ... (kuru modda: 'hazır (N karakter)')."""
    klasor = Path(klasor)
    if not klasor.is_dir():
        raise SystemExit(f"Klasör yok: {klasor}")
    meta = csv_oku(klasor)
    sonuc = {}
    for yol in sorted(p for p in klasor.rglob("*") if p.is_file() and p.suffix.lower() in UZANTILAR):
        goreli = yol.relative_to(klasor).as_posix()
        satir = meta.get(goreli) or meta.get(yol.name) or {}
        try:
            metin = read_source(yol)
            if len((metin or "").strip()) < MIN_METIN:
                sonuc[goreli] = "metin yok (taranmış PDF olabilir)"
                continue
            url = (satir.get("kaynak_url") or "").strip() or None
            girdi = {
                "baslik": (satir.get("baslik") or "").strip() or f"{kurum}: {baslik_uret(yol)}",
                "tur": tur, "roller": sorted(roller), "fakulte": None, "kaynak_url": url,
                "yayin_tarihi": (satir.get("yayin_tarihi") or "").strip() or None,
                "kaynak_id": url or f"toplu:{_slug(kurum)}/{goreli}", "metin": metin,
            }
            if kuru:
                sonuc[goreli] = f"hazır ({len(metin)} karakter) → {girdi['baslik']}"
            else:
                sonuc[goreli] = await ingest_source(db, embedder, girdi)
        except Exception as e:   # bozuk bir dosya diğerlerini durdurmasın
            sonuc[goreli] = f"hata: {type(e).__name__}: {e}"
    return sonuc


def main():
    from dotenv import load_dotenv

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("klasor")
    ap.add_argument("--kurum", required=True, help="başlığa önek olur, örn. 'Strateji Geliştirme Daire Başkanlığı'")
    ap.add_argument("--tur", default="yonerge")
    ap.add_argument("--roller", default="", help="virgülle ayrılmış; boş = herkese açık (ogrenci,akademisyen,idari ...)")
    ap.add_argument("--kuru", action="store_true", help="veritabanına yazma, yalnızca listele")
    ap.add_argument("--depo", choices=["dosya", "supabase"], default="dosya", help="vektörler nereye yazılsın")
    a = ap.parse_args()
    roller = [r.strip() for r in a.roller.split(",") if r.strip()]

    db = embedder = None
    if not a.kuru:
        from app.rag.depo import rag_deposu
        from app.rag.embeddings import make_embedder
        embedder = make_embedder()
        if not embedder:
            raise SystemExit("GEMINI_API_KEY .env içinde dolu olmalı")
        db = rag_deposu(a.depo)
    sonuc = asyncio.run(yukle(db, embedder, a.klasor, a.kurum, a.tur, roller, a.kuru))
    if hasattr(db, "kaydet"):
        db.kaydet()
    for d, durum in sonuc.items():
        print(f"{durum:48} {d}")
    sayim = {}
    for durum in sonuc.values():
        k = durum.split(" ")[0].split(":")[0]
        sayim[k] = sayim.get(k, 0) + 1
    print("Özet:", sayim)


if __name__ == "__main__":
    main()
