"""Bir adres listesindeki belgeleri (PDF ya da HTML) indirip RAG'a yükler. Değişmeyenler atlanır.

Kullanım (backend klasöründen):
  python -m kaynak_hazirla.liste_yukle data/kaynak_listesi.csv --kuru     # indirir, yüklemez, ne bulduğunu gösterir
  python -m kaynak_hazirla.liste_yukle data/kaynak_listesi.csv            # gerçek yükleme

CSV sütunları (ayraç ; ya da ,):  baslik ; kaynak_url ; tur ; roller ; yayin_tarihi [; fakulte]  (fakulte isteğe bağlı: yalnız o fakültenin öğrencisi görür)
  roller: boş = herkese açık; yoksa | ile ayır (ogrenci|akademisyen|idari). yayin_tarihi isteğe bağlı (YYYY-AA-GG).
  # ile başlayan satır yok sayılır (devre dışı bırakmak için).
Kurallar: yalnızca https, robots.txt'e uyulur (izin yoksa o belge atlanır), istekler arası bekleme, kimlikli User-Agent.
"""
import argparse
import asyncio
import csv
import io
import logging
from pathlib import Path

from app.rag.ingest import ingest_source

from .web.wp import Cekici, pdf_metni, temizle

log = logging.getLogger("liste")
MAX_BAYT = 30_000_000
MIN_METIN = 400   # 265 karakterlik "belge" çoğunlukla taranmış PDF başlığıdır; indekse girmez


def satirlari_oku(yol) -> list[dict]:
    ham = Path(yol).read_text(encoding="utf-8-sig")
    satirlar = [l for l in ham.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    if not satirlar:
        return []
    ayrac = ";" if satirlar[0].count(";") > satirlar[0].count(",") else ","
    out = []
    for r in csv.DictReader(io.StringIO("\n".join(satirlar)), delimiter=ayrac):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        if r.get("kaynak_url"):
            out.append(r)
    return out


def metne_cevir(icerik: bytes, tip: str, url: str) -> str:
    tip = (tip or "").lower()
    if "pdf" in tip or icerik[:5] == b"%PDF-" or url.lower().split("?")[0].endswith(".pdf"):
        return pdf_metni(icerik)
    if "html" in tip:
        return temizle(icerik.decode("utf-8", errors="replace"))
    return ""


async def yukle(db, embedder, satirlar, cekici, kuru=False) -> dict[str, str]:
    """{kaynak_url: durum}. Durum: yazildi | atlandi | indirilemedi | cok buyuk | metin yok | desteklenmeyen | hata: ..."""
    sonuc = {}
    for s in satirlar:
        url = s["kaynak_url"]
        try:
            r = await cekici.al(url)
            if r is None:
                sonuc[url] = "indirilemedi (robots.txt izin vermiyor, HTTP hatası ya da ağ hatası)"
                continue
            if len(r.content) > MAX_BAYT:
                sonuc[url] = "cok buyuk"
                continue
            metin = metne_cevir(r.content, r.headers.get("content-type", ""), url)
            if not metin and not ("pdf" in r.headers.get("content-type", "").lower() or "html" in r.headers.get("content-type", "").lower()):
                sonuc[url] = "desteklenmeyen dosya türü"
                continue
            if len(metin.strip()) < MIN_METIN:
                sonuc[url] = "metin yok (taranmış PDF olabilir)"
                continue
            girdi = {"baslik": s.get("baslik") or url.rsplit("/", 1)[-1], "tur": s.get("tur") or "yonerge",
                     "roller": sorted(x for x in s.get("roller", "").split("|") if x), "fakulte": s.get("fakulte") or None,
                     "kaynak_url": url, "yayin_tarihi": s.get("yayin_tarihi") or None, "metin": metin}
            sonuc[url] = (f"hazır ({len(metin)} karakter) → {girdi['baslik']}" if kuru
                          else await ingest_source(db, embedder, girdi))
        except Exception as e:   # tek belge bozuksa diğerleri sürer
            sonuc[url] = f"hata: {type(e).__name__}: {e}"
    return sonuc


def main():
    from dotenv import load_dotenv

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("liste")
    ap.add_argument("--kuru", action="store_true", help="veritabanına yazma, yalnızca indir ve göster")
    ap.add_argument("--site", help="yalnızca adresinde bu metin geçen satırlar (örn. ai.eng.ankara.edu.tr); büyük listeyi parça parça yüklemek için")
    ap.add_argument("--depo", choices=["dosya", "supabase"], default="dosya", help="vektörler nereye yazılsın")
    a = ap.parse_args()
    satirlar = satirlari_oku(a.liste)
    if a.site:
        satirlar = [s for s in satirlar if a.site in s["kaynak_url"]]
    if not satirlar:
        raise SystemExit("Listede etkin (# ile başlamayan) satır yok")

    db = embedder = None
    if not a.kuru:
        from app.rag.depo import rag_deposu
        from app.rag.embeddings import make_embedder
        embedder = make_embedder()
        if not embedder:
            raise SystemExit("GEMINI_API_KEY .env içinde dolu olmalı")
        db = rag_deposu(a.depo)

    async def calis():
        async with Cekici() as c:
            return await yukle(db, embedder, satirlar, c, a.kuru)
    sonuc = asyncio.run(calis())
    if hasattr(db, "kaydet"):
        db.kaydet()
    for u, d in sonuc.items():
        print(f"{d:70} {u.rsplit('/', 1)[-1][:60]}")
    sayim = {}
    for d in sonuc.values():
        k = d.split(" ")[0].split(":")[0]
        sayim[k] = sayim.get(k, 0) + 1
    print("Özet:", sayim)


if __name__ == "__main__":
    main()
