"""İzinli WordPress sitelerindeki PDF'leri keşfeder ve ADAY listesi (CSV) yazar. Veritabanına yazmaz.

Kullanım (backend klasöründen):
  python -m kaynak_hazirla.web.kesif                       # data/izinli_siteler.txt içindeki siteler
  python -m kaynak_hazirla.web.kesif https://tto.ankara.edu.tr https://veri.ankara.edu.tr

Çıktı data/kesif_adaylari.csv, liste_yukle ile aynı biçimdedir. Yönetmelik/yönerge/rehber görünenler etkin,
diğerleri ve eski tarihli olanlar `#` ile kapalı yazılır; dosyayı gözden geçirip istediğin satırları aç/kapat,
sonra: python -m kaynak_hazirla.liste_yukle data/kesif_adaylari.csv --kuru

Yalnızca robots.txt'in izin verdiği sitelerde, herkese açık WordPress medya listesi (wp-json) okunur; izin yoksa
ya da site otomatik istemciyi engelliyorsa o site atlanır, başka yoldan girilmez.
"""
import asyncio
import html
import re
import sys
from pathlib import Path

from .wp import Cekici

SAYFA_MAX = 3          # site başına en çok 3 sayfa x 100 dosya
ESKI_YIL = 2022        # bundan eski tarihli adaylar kapalı gelir
_TR = str.maketrans("İIıÖöÜüŞşÇçĞğ", "iiioouussccgg")


def sade(s: str) -> str:
    return s.translate(_TR).lower()


def tur_tahmin(baslik: str) -> str:
    b = sade(baslik)
    if "yonetmeli" in b:
        return "yonetmelik"
    if "yonerge" in b or "usul ve esas" in b or "ilke" in b:
        return "yonerge"
    if any(k in b for k in ("kilavuz", "kitapcik", "rehber", "el kitabi", "yol haritasi", "bilgilendirme")):
        return "rehber"
    return "diger"


async def pdf_adaylari(cekici: Cekici, taban: str) -> list[dict]:
    taban = taban.rstrip("/")
    out: list[dict] = []
    for sayfa in range(1, SAYFA_MAX + 1):
        r = await cekici.al(f"{taban}/wp-json/wp/v2/media", params={
            "mime_type": "application/pdf", "per_page": 100, "page": sayfa, "orderby": "date", "order": "desc",
            "_fields": "id,source_url,title,date"})
        if r is None:
            if sayfa == 1:
                raise RuntimeError("medya listesine ulaşılamadı (robots.txt izin vermiyor, kapalı ya da WordPress değil)")
            break
        try:
            veri = r.json()
        except ValueError:
            raise RuntimeError("medya listesi JSON değil")
        if not isinstance(veri, list):
            raise RuntimeError("beklenmeyen medya yanıtı")
        for m in veri:
            url = m.get("source_url") or ""
            if not url.startswith("https://") or not url.lower().split("?")[0].endswith(".pdf"):
                continue
            baslik = html.unescape(re.sub(r"<[^>]+>", "", (m.get("title") or {}).get("rendered", ""))).strip()
            out.append({"baslik": baslik or url.rsplit("/", 1)[-1], "url": url, "tarih": (m.get("date") or "")[:10]})
        try:
            if sayfa >= int(r.headers.get("X-WP-TotalPages", "1")):
                break
        except ValueError:
            break
    return out


def fakulte_of(url: str) -> str:
    """Mühendislik bölüm siteleri (*.eng.ankara.edu.tr, eee.ankara.edu.tr) belgeleri yalnız Mühendislik öğrencisine görünür."""
    host = url.split("/")[2] if url.count("/") >= 2 else ""
    return "Mühendislik" if host.endswith(".eng.ankara.edu.tr") or host == "eee.ankara.edu.tr" else ""


def satir(a: dict) -> str:
    tur = tur_tahmin(a["baslik"])
    yil = int(a["tarih"][:4]) if a["tarih"][:4].isdigit() else 0
    acik = tur != "diger" and yil >= ESKI_YIL
    baslik = a["baslik"].replace(";", ",")
    return f"{'' if acik else '#'}{baslik};{a['url']};{tur};;{a['tarih']};{fakulte_of(a['url'])}"


def bilinen_adresler(yol: Path) -> set[str]:
    if not yol.exists():
        return set()
    return set(re.findall(r"https://[^;\s]+", yol.read_text(encoding="utf-8")))


async def kesfet(cekici: Cekici, siteler: list[str], bilinen: set[str]) -> tuple[list[str], dict]:
    cikti = ["baslik;kaynak_url;tur;roller;yayin_tarihi;fakulte"]
    durum: dict[str, str] = {}
    for s in siteler:
        try:
            adaylar = [a for a in await pdf_adaylari(cekici, s) if a["url"] not in bilinen]
        except Exception as e:
            durum[s] = f"atlandı: {e}"
            continue
        durum[s] = f"{len(adaylar)} aday"
        cikti.append(f"\n# ============ {s} ============")
        cikti += [satir(a) for a in adaylar]
    return cikti, durum


def siteleri_oku(yol: Path) -> list[str]:
    return [s.strip() for s in yol.read_text(encoding="utf-8").splitlines() if s.strip() and not s.startswith("#")]


def main():
    args = sys.argv[1:]
    siteler = args if args else siteleri_oku(Path("data/izinli_siteler.txt"))
    bilinen = set()
    for dosya in ("data/kaynak_listesi.csv", "data/kaynak_listesi_ek.csv"):   # zaten listede olanlar tekrar aday olmasın
        bilinen |= bilinen_adresler(Path(dosya))

    async def calis():
        async with Cekici() as c:
            return await kesfet(c, siteler, bilinen)
    cikti, durum = asyncio.run(calis())
    Path("data/kesif_adaylari.csv").write_text("\n".join(cikti) + "\n", encoding="utf-8")
    for s, d in durum.items():
        print(f"{d:44} {s}")
    acik = sum(1 for l in cikti if l and not l.startswith(("#", "baslik", "\n#")))
    print(f"\nYazıldı: data/kesif_adaylari.csv ({acik} etkin satır). Gözden geçirip liste_yukle ile --kuru dene.")


if __name__ == "__main__":
    main()
