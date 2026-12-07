"""WordPress sitelerinden duyuruları REST API ile çeker (Ankara Üniversitesi birim siteleri WordPress çoklu sitesidir).

Kurallar: yalnızca https, robots.txt'e uyulur, istekler arası bekleme vardır, kimlikli User-Agent gönderilir,
PDF eklentileri yalnızca aynı siteden, boyut ve adet sınırıyla alınır. Çekilen metin güvenilmez veridir:
RAG'a bilgi olarak girer, talimat olarak kullanılmaz (sistem talimatı bunu zaten söyler).
"""
import asyncio
import html
import io
import logging
import re
import time
from urllib import robotparser
from urllib.parse import urljoin, urlparse

import httpx

from app.rag.ingest import html_to_text

log = logging.getLogger("web")
UA = "AkilliKampusAsistani/1.0 (universite bitirme projesi; duyuru okuma)"
PDF_MAX_BAYT = 8_000_000
PDF_MAX_ADET = 3
BEKLEME_SN = 1.0
_PDF = re.compile(r'href=["\']([^"\']+?\.pdf)(?:\?[^"\']*)?["\']', re.I)


def temizle(metin_html: str) -> str:
    t = html.unescape(html_to_text(metin_html))
    t = re.sub(r"[ \t ]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n\n", t).strip()


def pdf_linkleri(metin_html: str, sayfa_url: str) -> list[str]:
    """Aynı siteye ait PDF bağlantıları (sırayla, yinelenmeden, PDF_MAX_ADET kadar)."""
    host = urlparse(sayfa_url).netloc
    out: list[str] = []
    for m in _PDF.finditer(metin_html):
        u = urljoin(sayfa_url, html.unescape(m.group(1)))
        if urlparse(u).scheme == "https" and urlparse(u).netloc == host and u not in out:
            out.append(u)
    return out[:PDF_MAX_ADET]


def pdf_metni(veri: bytes) -> str:
    from pypdf import PdfReader
    try:
        return "\n".join((s.extract_text() or "") for s in PdfReader(io.BytesIO(veri)).pages).strip()
    except Exception:  # bozuk ya da şifreli PDF duyuruyu düşürmesin
        return ""


class Cekici:
    def __init__(self, transport=None, bekleme=BEKLEME_SN):
        self._c = httpx.AsyncClient(headers={"User-Agent": UA}, timeout=20, follow_redirects=True, transport=transport)
        self._bekleme, self._son, self._robots = bekleme, 0.0, {}
        self.ulasilamayan: set[str] = set()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        await self._c.aclose()

    async def _sirala(self):
        gecen = time.monotonic() - self._son
        if gecen < self._bekleme:
            await asyncio.sleep(self._bekleme - gecen)
        self._son = time.monotonic()

    async def izinli_mi(self, url: str) -> bool:
        p = urlparse(url)
        taban = f"{p.scheme}://{p.netloc}"
        if taban not in self._robots:
            rp = robotparser.RobotFileParser()
            try:
                r = await self._c.get(taban + "/robots.txt")
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
            except httpx.HTTPError:
                rp.parse([])
                self.ulasilamayan.add(taban)     # site hiç cevap vermedi: "izinli" demek yanıltıcı olur
            self._robots[taban] = rp
        return self._robots[taban].can_fetch(UA, url)

    async def al(self, url: str, **kw) -> httpx.Response | None:
        if urlparse(url).scheme != "https":
            log.warning("  https olmayan adres atlandı: %s", url)
            return None
        if not await self.izinli_mi(url):
            log.warning("  robots.txt izin vermiyor: %s", url)
            return None
        await self._sirala()
        try:
            r = await self._c.get(url, **kw)
        except httpx.HTTPError as e:
            log.warning("  istek başarısız (%s): %s", type(e).__name__, url)
            return None
        return r if r.status_code == 200 else None


async def duyurular(cekici: Cekici, site: dict) -> list[dict]:
    """Bir sitenin son duyurularını ingest girdisi olarak döndürür. site: {ad, taban, en_fazla, pdf}."""
    taban = site["taban"].rstrip("/")
    r = await cekici.al(f"{taban}/wp-json/wp/v2/posts", params={
        "per_page": min(int(site.get("en_fazla", 30)), 100), "orderby": "date", "order": "desc",
        "_fields": "id,link,title,date,content"})
    if r is None:
        raise RuntimeError(f"{taban}: WordPress API'sine ulaşılamadı (kapalı, engelli ya da WordPress değil)")
    try:
        yazilar = r.json()
    except ValueError:
        raise RuntimeError(f"{taban}: API JSON döndürmedi")
    if not isinstance(yazilar, list):
        raise RuntimeError(f"{taban}: beklenmeyen API yanıtı")

    girdiler = []
    for y in yazilar:
        link, baslik = y.get("link"), temizle((y.get("title") or {}).get("rendered", ""))
        ham = (y.get("content") or {}).get("rendered", "")
        if not link or not baslik:
            continue
        tarih = (y.get("date") or "")[:10] or None
        govde = temizle(ham)
        parcalar = [f"{baslik}\nYayın tarihi: {tarih}" if tarih else baslik, govde]
        if site.get("pdf"):
            for pdf_url in pdf_linkleri(ham, link):
                pr = await cekici.al(pdf_url)
                if pr is None or len(pr.content) > PDF_MAX_BAYT:
                    continue
                pm = pdf_metni(pr.content)
                if pm:
                    parcalar.append(f"[Ek belge: {pdf_url.rsplit('/', 1)[-1]}]\n{pm}")
        metin = "\n\n".join(p for p in parcalar if p)
        if len(govde) < 20 and len(parcalar) < 3:   # içeriksiz duyuru (yalnızca başlık) indekse girmez
            continue
        girdiler.append({"baslik": f"{site['ad']}: {baslik}", "tur": "duyuru", "roller": [], "fakulte": None,
                         "kaynak_url": link, "yayin_tarihi": tarih, "metin": metin})
    return girdiler
