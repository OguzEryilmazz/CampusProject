"""Siteler için ön kontrol: robots.txt ne diyor, WordPress API'si ve RSS akışı açık mı? (veritabanına yazmaz)

Kullanım (backend klasöründen):
  python -m kaynak_hazirla.web.kontrol https://oidb.ankara.edu.tr https://tto.ankara.edu.tr ...
robots.txt izin vermiyorsa ya da site otomatik istemciyi (403) engelliyorsa o siteye başka yoldan girilmez;
sonuç "izin yok" ya da "engelli" görünür ve site sahibinden izin istenir.
"""
import asyncio
import sys
from urllib.parse import urlparse

from .wp import Cekici


async def kontrol(cekici: Cekici, taban: str) -> dict:
    taban = taban.rstrip("/")
    o = {"site": taban}
    if urlparse(taban).scheme != "https":
        return {**o, "sonuc": "yalnızca https adresi kontrol edilir"}
    izin = {y: await cekici.izinli_mi(f"{taban}{y}") for y in ("/", "/wp-json/wp/v2/posts", "/feed/")}
    if taban in cekici.ulasilamayan:
        return {**o, "sonuc": "siteye ulaşılamadı (adres yanlış olabilir ya da site kapalı); robots.txt okunamadı"}
    o["robots"] = {"ana sayfa": izin["/"], "wp-json": izin["/wp-json/wp/v2/posts"], "rss": izin["/feed/"]}
    if not izin["/wp-json/wp/v2/posts"]:
        o["wp_api"] = "robots.txt izin vermiyor (denenmedi)"
    else:
        await cekici._sirala()
        try:
            r = await cekici._c.get(f"{taban}/wp-json/wp/v2/posts", params={"per_page": 1, "_fields": "id,link"})
            if r.status_code in (401, 403):
                o["wp_api"] = f"engelli (HTTP {r.status_code}); site otomatik istemcileri kabul etmiyor"
            elif r.status_code != 200:
                o["wp_api"] = f"yok (HTTP {r.status_code})"
            else:
                try:
                    j = r.json()
                    o["wp_api"] = "AÇIK (WordPress)" if isinstance(j, list) else "JSON ama WordPress değil"
                except ValueError:
                    o["wp_api"] = "JSON değil (WordPress olmayabilir)"
        except Exception as e:
            o["wp_api"] = f"ulaşılamadı ({type(e).__name__})"
    return o


async def main_async(siteler):
    async with Cekici() as c:
        return [await kontrol(c, s) for s in siteler]


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    for o in asyncio.run(main_async(sys.argv[1:])):
        print(o["site"])
        if "sonuc" in o:
            print("   ", o["sonuc"])
            continue
        r = o["robots"]
        print("    robots.txt  ana sayfa:", "izinli" if r["ana sayfa"] else "YASAK",
              "| wp-json:", "izinli" if r["wp-json"] else "YASAK", "| rss:", "izinli" if r["rss"] else "YASAK")
        print("    WordPress API:", o["wp_api"])


if __name__ == "__main__":
    main()
