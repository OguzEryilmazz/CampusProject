import asyncio
import json
from datetime import date, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import duyuru_izleyici as di
from app.auth import get_current_user
from app.db import Db
from app.fakulteler import router_olustur
from app.push import PushError

BUGUN = datetime(2026, 12, 25, 10, 0, tzinfo=di.TZ)
TABAN = "https://ai.eng.ankara.edu.tr"
KAYNAK = {"kod": "yapay-zeka-muh", "ad": "Yapay Zekâ Mühendisliği", "taban": TABAN, "fakulte_kodu": "muhendislik"}
GENEL = {"kod": "kurumsal", "ad": "Kurumsal İletişim", "taban": "https://kurumsaliletisim.ankara.edu.tr", "fakulte_kodu": None}


def yazi(i, baslik="Duyuru", link=None, tarih="2026-12-24T09:00:00", taban=TABAN):
    return {"id": i, "link": link or f"{taban}/{i}/", "title": {"rendered": baslik}, "date": tarih}


def getirici(yazilar_of, robots="User-agent: *\nAllow: /", durum=200):
    """yazilar_of: taban -> yazı listesi."""
    def handler(req: httpx.Request):
        taban = f"{req.url.scheme}://{req.url.host}"
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        if req.url.path.endswith("/wp-json/wp/v2/posts"):
            return httpx.Response(durum, json=yazilar_of.get(taban, []))
        return httpx.Response(404)
    return di.Getirici(transport=httpx.MockTransport(handler), bekleme=0)


class Db_:
    def __init__(self, takipci=(), profiller=None, tokenlar=None):
        self.akis = {}                      # url -> satır
        self.takipci = list(takipci)
        self.profiller = profiller or {}
        self.tokenlar = tokenlar or {}
        self.silinen = []

    async def duyuru_kaynagi_var_mi(self, kod):
        return any(r["kaynak_kodu"] == kod for r in self.akis.values())

    async def duyurulari_ekle(self, satirlar):
        yeni = [s for s in satirlar if s["url"] not in self.akis]
        for s in yeni:
            self.akis[s["url"]] = s
        return yeni

    async def fakulte_takipcileri(self, kod):
        return self.takipci

    async def profiles(self, ids):
        return {i: self.profiller.get(i, {"bildirim_acik": True}) for i in ids}

    async def tokens_of(self, uid):
        return self.tokenlar.get(uid, [])

    async def delete_device(self, t, user_id=None):
        self.silinen.append(t)


class Push:
    def __init__(self, sonuc="ok"):
        self.gonderilen, self.sonuc = [], sonuc

    async def send(self, token, title, body, data=None):
        if isinstance(self.sonuc, Exception):
            raise self.sonuc
        self.gonderilen.append((token, title, body, data))
        return self.sonuc


def calistir(db, push, g, kaynaklar=(KAYNAK,)):
    return asyncio.run(di.izle(db, push, g, simdi=BUGUN, kaynak_listesi=list(kaynaklar)))


def test_ilk_calisma_sessiz_sonraki_yeni_duyuru_bildirilir():
    db, push = Db_(takipci=["u1"], tokenlar={"u1": ["tok"]}), Push()
    eski = [yazi(1, "Eski"), yazi(2, "Eski 2")]
    assert calistir(db, push, getirici({TABAN: eski})) == 2 and push.gonderilen == []      # ilk tur: sessiz
    assert calistir(db, push, getirici({TABAN: eski + [yazi(3, "Yeni &amp; <b>önemli</b> duyuru")]})) == 1
    assert len(push.gonderilen) == 1
    tok, baslik, govde, veri = push.gonderilen[0]
    assert (tok, baslik, govde) == ("tok", "Yapay Zekâ Mühendisliği", "Yeni & önemli duyuru")      # etiket temizlendi
    assert veri == {"tur": "duyuru", "url": f"{TABAN}/3/"}
    assert calistir(db, push, getirici({TABAN: eski + [yazi(3)]})) == 0 and len(push.gonderilen) == 1   # tekrar bildirilmez


def test_eski_tarihli_duyuru_kaydedilir_ama_bildirilmez():
    db, push = Db_(takipci=["u1"], tokenlar={"u1": ["tok"]}), Push()
    calistir(db, push, getirici({TABAN: [yazi(1)]}))
    eski = yazi(2, "Çok eski", tarih=(BUGUN - timedelta(days=40)).date().isoformat() + "T09:00:00")
    assert calistir(db, push, getirici({TABAN: [yazi(1), eski]})) == 1 and push.gonderilen == []


def test_yabanci_site_baglantisi_ve_bos_baslik_atilir():
    db, push = Db_(takipci=["u1"], tokenlar={"u1": ["t"]}), Push()
    calistir(db, push, getirici({TABAN: [yazi(1)]}))
    yazilar = [yazi(1), yazi(2, link="https://kotu.example.com/tuzak"), yazi(3, link="http://ai.eng.ankara.edu.tr/3/"),
               yazi(4, baslik="   "), yazi(5, "Geçerli")]
    assert calistir(db, push, getirici({TABAN: yazilar})) == 1 and [g[2] for g in push.gonderilen] == ["Geçerli"]


def test_robots_engeli_ve_api_hatasi_bildirim_uretmez():
    db, push = Db_(takipci=["u1"], tokenlar={"u1": ["t"]}), Push()
    assert calistir(db, push, getirici({TABAN: [yazi(1)]}, robots="User-agent: *\nDisallow: /")) == 0 and db.akis == {}
    assert calistir(db, push, getirici({TABAN: [yazi(1)]}, durum=403)) == 0


def test_bildirimi_kapali_kullanici_ve_cihazsiz_kullanici_atlanir_gecersiz_token_silinir():
    db = Db_(takipci=["acik", "kapali", "cihazsiz"], profiller={"kapali": {"bildirim_acik": False}},
             tokenlar={"acik": ["iyi", "olu"], "kapali": ["x"]})

    class P(Push):
        async def send(self, token, *a, **k):
            return "invalid" if token == "olu" else await super().send(token, *a, **k)

    push = P()
    calistir(db, push, getirici({TABAN: [yazi(1)]}))
    calistir(db, push, getirici({TABAN: [yazi(1), yazi(2, "Yeni")]}))
    assert [g[0] for g in push.gonderilen] == ["iyi"] and db.silinen == ["olu"]


def test_kullanici_basina_push_sinirli_fazlasi_ozetlenir():
    db, push = Db_(takipci=["u1"], tokenlar={"u1": ["t"]}), Push()
    calistir(db, push, getirici({TABAN: [yazi(1)]}))
    yeni = [yazi(i, f"D{i}") for i in range(2, 8)]                       # 6 yeni duyuru
    calistir(db, push, getirici({TABAN: [yazi(1)] + yeni}))
    govdeler = [g[2] for g in push.gonderilen]
    assert len(govdeler) == di.KULLANICI_BASINA_PUSH + 1 and govdeler[-1] == "3 duyuru daha"


def test_push_hatasi_ve_bir_kaynagin_cokmesi_digerlerini_etkilemez():
    db = Db_(takipci=["u1"], tokenlar={"u1": ["t"]})
    push = Push(PushError("fcm yok"))
    g = getirici({TABAN: [yazi(1)], GENEL["taban"]: [yazi(1, taban=GENEL["taban"])]})
    calistir(db, push, g, [KAYNAK, GENEL])
    g2 = getirici({TABAN: [yazi(1), yazi(2)], GENEL["taban"]: [yazi(1, taban=GENEL["taban"]), yazi(2, taban=GENEL["taban"])]})
    assert calistir(db, push, g2, [KAYNAK, GENEL]) == 2                  # push patlasa da kayıtlar yazıldı


def test_push_kapaliysa_yalnizca_kaydeder():
    db = Db_(takipci=["u1"], tokenlar={"u1": ["t"]})
    calistir(db, None, getirici({TABAN: [yazi(1)]}))
    assert calistir(db, None, getirici({TABAN: [yazi(1), yazi(2)]})) == 1


def test_baslik_temizleme_ve_kaynak_dosyasi_tutarli():
    assert di.temiz_baslik("  A&nbsp;&amp;  B\n<script>x</script> ") == "A & B x"
    assert len(di.temiz_baslik("x" * 500)) == di.BASLIK_MAX
    from app import fakulteler
    for k in di.kaynaklar():
        assert k["taban"].startswith("https://") and (k["fakulte_kodu"] is None or k["fakulte_kodu"] in fakulteler.kodlar())
    assert "genel" in fakulteler.kodlar()


def test_db_sorgulari_kullaniciya_bagli_ve_ignore_duplicates():
    istekler = []

    def handler(req):
        istekler.append(req)
        return httpx.Response(200, json=[{"url": "u"}])

    db = Db("http://sb.test", "k", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    asyncio.run(db.duyurulari_ekle([{"url": "u", "kaynak_kodu": "k", "kaynak_ad": "K", "baslik": "b"}]))
    assert "ignore-duplicates" in istekler[-1].headers["prefer"] and dict(istekler[-1].url.params)["on_conflict"] == "url"
    asyncio.run(db.duyuru_akisi_of(["muhendislik", "genel"]))
    q = dict(istekler[-1].url.params)["or"]
    assert 'fakulte_kodu.in.("muhendislik")' in q and "fakulte_kodu.is.null" in q
    assert asyncio.run(db.duyuru_akisi_of([])) == []


def test_duyuru_akisi_ucu_yalniz_takip_edilenleri_ister():
    class AkisDb:
        async def fakulteler_of(self, uid):
            return ["muhendislik"]

        async def duyuru_akisi_of(self, kodlar, limit):
            self.kodlar, self.limit = kodlar, limit
            return [{"url": "https://x.test/1", "kaynak_ad": "K", "fakulte_kodu": "muhendislik", "baslik": "B",
                     "tarih": "2026-12-24", "eklendi": "2026-12-24T10:00:00+00:00"}]

    db = AkisDb()
    app = FastAPI()
    app.include_router(router_olustur(lambda: db, get_current_user))
    app.dependency_overrides[get_current_user] = lambda: {"id": "u", "email": None}
    c = TestClient(app)
    r = c.get("/me/duyuru-akisi", params={"limit": 5})
    assert r.status_code == 200 and r.json()[0]["baslik"] == "B" and db.kodlar == ["muhendislik"] and db.limit == 5
    assert c.get("/me/duyuru-akisi", params={"limit": 1000}).status_code == 422
