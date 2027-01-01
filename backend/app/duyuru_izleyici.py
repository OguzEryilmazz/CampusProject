"""Fakülte/birim duyurularını izler ve takip eden kullanıcılara bildirim gönderir.

- Yalnızca https ve robots.txt'in izin verdiği sitelerden, WordPress API'siyle, YALNIZCA başlık/bağlantı/tarih alınır.
- Bir kaynağı ilk izlediğimizde mevcut duyurular sessizce "görüldü" sayılır (herkese eski duyuru yağmaz).
- Başlık dış sitenin yazdığı güvenilmez metindir: etiketi temizlenir, kısaltılır; bağlantı kaynak sitenin kendi adresi değilse atılır.
"""
import asyncio
import html
import json
import logging
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib import robotparser
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx

from .push import PushError

log = logging.getLogger("duyuru")
TZ = ZoneInfo("Europe/Istanbul")
UA = "AkilliKampusAsistani/1.0 (universite bitirme projesi; duyuru okuma)"
DOSYA = Path(__file__).resolve().parent.parent / "data" / "duyuru_kaynaklari.json"
SON_GUN = 14            # bundan eski duyuru için bildirim gitmez (yalnızca kaydedilir)
KULLANICI_BASINA_PUSH = 3
BASLIK_MAX = 140
_ETIKET = re.compile(r"<[^>]+>")
_BOSLUK = re.compile(r"\s+")


def kaynaklar() -> list[dict]:
    return json.loads(DOSYA.read_text(encoding="utf-8"))["kaynaklar"]


def temiz_baslik(ham: str) -> str:
    b = _BOSLUK.sub(" ", html.unescape(_ETIKET.sub(" ", ham or ""))).strip()
    return b if len(b) <= BASLIK_MAX else b[:BASLIK_MAX - 1].rstrip() + "…"


def ayni_site_mi(link: str, taban: str) -> bool:
    l, t = urlparse(link), urlparse(taban)
    return l.scheme == "https" and bool(l.netloc) and l.netloc == t.netloc


class Getirici:
    """Robots.txt'e uyan, istekler arasında bekleyen küçük HTTP istemcisi."""

    def __init__(self, transport=None, bekleme=2.0):
        self._c = httpx.AsyncClient(headers={"User-Agent": UA}, timeout=20, follow_redirects=False, transport=transport)
        self._bekleme, self._son, self._robots = bekleme, 0.0, {}

    async def kapat(self):
        await self._c.aclose()

    async def _izinli(self, url: str) -> bool:
        p = urlparse(url)
        taban = f"{p.scheme}://{p.netloc}"
        if taban not in self._robots:
            rp = robotparser.RobotFileParser()
            try:
                r = await self._c.get(taban + "/robots.txt")
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
            except httpx.HTTPError:
                return False          # robots.txt okunamadıysa izinli saymayız
            self._robots[taban] = rp
        return self._robots[taban].can_fetch(UA, url)

    async def json_al(self, url: str, params: dict):
        if not url.startswith("https://") or not await self._izinli(url):
            return None
        gecen = time.monotonic() - self._son
        if gecen < self._bekleme:
            await asyncio.sleep(self._bekleme - gecen)
        self._son = time.monotonic()
        try:
            r = await self._c.get(url, params=params)
            return r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None


async def son_duyurular(getirici: Getirici, kaynak: dict) -> list[dict]:
    """Kaynağın son duyuruları: [{url, baslik, tarih(date|None)}]. Sitenin dışına giden bağlantılar atılır."""
    veri = await getirici.json_al(kaynak["taban"].rstrip("/") + "/wp-json/wp/v2/posts",
                                  {"per_page": 10, "orderby": "date", "order": "desc", "_fields": "id,link,title,date"})
    if not isinstance(veri, list):
        return []
    cikti = []
    for y in veri:
        if not isinstance(y, dict):
            continue
        link, baslik = y.get("link"), temiz_baslik((y.get("title") or {}).get("rendered", ""))
        if not link or not baslik or not ayni_site_mi(link, kaynak["taban"]):
            continue
        try:
            tarih = date.fromisoformat((y.get("date") or "")[:10])
        except ValueError:
            tarih = None
        cikti.append({"url": link, "baslik": baslik, "tarih": tarih})
    return cikti


async def _bildir(db, push, alicilar, kaynak, yeniler, profiller):
    """alicilar: kullanıcı kimlikleri. Kullanıcı başına en fazla KULLANICI_BASINA_PUSH bildirim, fazlası özetlenir."""
    for uid in alicilar:
        if not profiller.get(uid, {}).get("bildirim_acik", True):
            continue
        tokens = await db.tokens_of(uid)
        if not tokens:
            continue
        mesajlar = [(kaynak["ad"], d["baslik"], d["url"]) for d in yeniler[:KULLANICI_BASINA_PUSH]]
        if len(yeniler) > KULLANICI_BASINA_PUSH:
            mesajlar.append((kaynak["ad"], f"{len(yeniler) - KULLANICI_BASINA_PUSH} duyuru daha", yeniler[KULLANICI_BASINA_PUSH]["url"]))
        for baslik, govde, url in mesajlar:
            for t in tokens:
                try:
                    sonuc = await push.send(t, baslik, govde, {"tur": "duyuru", "url": url})
                except PushError as e:
                    log.warning("  duyuru push gönderilemedi: %s", e)
                    continue
                if sonuc != "ok":
                    await db.delete_device(t)


async def izle(db, push, getirici, simdi=None, kaynak_listesi=None):
    """Bir tur: her kaynağın son duyurularına bakar, yenileri kaydeder ve takipçilere bildirir. Eklenen duyuru sayısını döndürür."""
    simdi = simdi or datetime.now(TZ)
    sinir = simdi.date() - timedelta(days=SON_GUN)
    toplam = 0
    for k in (kaynak_listesi if kaynak_listesi is not None else kaynaklar()):
        try:
            duyurular = await son_duyurular(getirici, k)
            if not duyurular:
                continue
            ilk_kez = not await db.duyuru_kaynagi_var_mi(k["kod"])
            eklenen = await db.duyurulari_ekle([
                {"url": d["url"], "kaynak_kodu": k["kod"], "kaynak_ad": k["ad"], "fakulte_kodu": k.get("fakulte_kodu"),
                 "baslik": d["baslik"], "tarih": d["tarih"].isoformat() if d["tarih"] else None} for d in duyurular])
            toplam += len(eklenen)
            if ilk_kez:
                log.info("Duyuru kaynağı ilk kez görüldü (%s): %d duyuru sessizce kaydedildi", k["kod"], len(eklenen))
                continue
            tarihler = {d["url"]: d["tarih"] for d in duyurular}
            yeniler = [e for e in eklenen if not tarihler.get(e["url"]) or tarihler[e["url"]] >= sinir]
            if not yeniler or push is None:
                continue
            alicilar = await db.fakulte_takipcileri(k.get("fakulte_kodu") or "genel")
            if not alicilar:
                continue
            profiller = await db.profiles(alicilar)
            await _bildir(db, push, alicilar, k, yeniler, profiller)
            log.info("Duyuru bildirimi (%s): %d yeni duyuru, %d takipçi", k["kod"], len(yeniler), len(alicilar))
        except Exception:
            log.exception("Duyuru kaynağı işlenemedi: %s", k.get("kod"))
    return toplam


async def guvenli_izle(db, push):
    getirici = Getirici()
    try:
        await izle(db, push, getirici)
    except Exception:
        log.exception("Duyuru izleme turu başarısız")
    finally:
        await getirici.kapat()
