"""Web duyuru çekici: sahte HTTP ile (gerçek siteye gitmez)."""
import asyncio
import io

import httpx
import pytest

from app.rag.ingest import ingest_source
from kaynak_hazirla.web import guncelle, wp
from tests.test_ingest import FakeDb, FakeEmbedder

SITE = {"ad": "Öğrenci İşleri", "taban": "https://oidb.example.edu.tr", "en_fazla": 10, "pdf": True}


def yazi(i, baslik="Mazeret Sınavı Duyurusu", icerik="<p>Mazeret sınavları 12 Ocak'ta yapılacaktır.</p>", tarih="2026-12-01T10:00:00"):
    return {"id": i, "link": f"https://oidb.example.edu.tr/{i}/", "title": {"rendered": baslik},
            "date": tarih, "content": {"rendered": icerik}}


def sunucu(yazilar, robots="User-agent: *\nDisallow: /wp-admin/", ekler=None, durum=200):
    ekler = ekler or {}
    istekler = []

    def handler(req: httpx.Request):
        istekler.append(str(req.url))
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        if req.url.path == "/wp-json/wp/v2/posts":
            return httpx.Response(durum, json=yazilar)
        if req.url.path in ekler:
            return httpx.Response(200, content=ekler[req.url.path])
        return httpx.Response(404)
    return httpx.MockTransport(handler), istekler


def cekici(transport):
    return lambda: wp.Cekici(transport=transport, bekleme=0)


def test_temizle_ve_pdf_linkleri():
    assert wp.temizle("<p>Merhaba&nbsp;&amp;   dünya</p><p></p><p>İkinci</p>") == "Merhaba & dünya\n\nİkinci"
    h = '<a href="/wp-content/a.pdf">a</a><a href="https://baska.com/b.pdf">b</a><a href="http://oidb.example.edu.tr/c.pdf">c</a><a href="/wp-content/a.pdf?x=1">a2</a>'
    assert wp.pdf_linkleri(h, "https://oidb.example.edu.tr/1/") == ["https://oidb.example.edu.tr/wp-content/a.pdf"]


def test_duyuru_girdiye_donusur_ve_tarih_metne_girer():
    tr, _ = sunucu([yazi(1)])

    async def go():
        async with wp.Cekici(transport=tr, bekleme=0) as c:
            return await wp.duyurular(c, SITE)
    (g,) = asyncio.run(go())
    assert g["baslik"] == "Öğrenci İşleri: Mazeret Sınavı Duyurusu" and g["tur"] == "duyuru"
    assert g["roller"] == [] and g["fakulte"] is None            # herkese açık
    assert g["kaynak_url"] == "https://oidb.example.edu.tr/1/" and g["yayin_tarihi"] == "2026-12-01"
    assert "Yayın tarihi: 2026-12-01" in g["metin"] and "12 Ocak" in g["metin"]


def test_pdf_eki_metne_eklenir(monkeypatch):
    monkeypatch.setattr(wp, "pdf_metni", lambda b: "Sınav takvimi: 12 Ocak 09:00")
    html = "<p>Takvim ektedir, ayrıntılar için dosyaya bakınız.</p><a href='/wp-content/takvim.pdf'>takvim</a>"
    tr, istekler = sunucu([yazi(1, icerik=html)], ekler={"/wp-content/takvim.pdf": b"%PDF"})

    async def go():
        async with wp.Cekici(transport=tr, bekleme=0) as c:
            return await wp.duyurular(c, SITE)
    (g,) = asyncio.run(go())
    assert "[Ek belge: takvim.pdf]" in g["metin"] and "12 Ocak 09:00" in g["metin"]


def test_robots_engeli_ve_site_hatasi():
    tr, istekler = sunucu([yazi(1)], robots="User-agent: *\nDisallow: /wp-json/")
    sonuc = asyncio.run(guncelle.calistir([SITE], kuru=True, cekici_fabrikasi=cekici(tr)))
    assert sonuc["siteler"][SITE["ad"]].startswith("hata")
    assert not any("/wp-json/" in u for u in istekler)           # yasaklı yola istek atılmadı
    tr2, _ = sunucu({"code": "rest_no_route"}, durum=200)
    assert asyncio.run(guncelle.calistir([SITE], kuru=True, cekici_fabrikasi=cekici(tr2)))["siteler"][SITE["ad"]].startswith("hata")


def test_iceriksiz_duyuru_atlanir():
    tr, _ = sunucu([yazi(1, icerik=""), yazi(2)])
    sonuc = asyncio.run(guncelle.calistir([SITE], kuru=True, cekici_fabrikasi=cekici(tr)))
    assert sonuc["siteler"][SITE["ad"]] == "ok (1 duyuru)"


def test_ingest_degismeyen_atlanir_degisen_yenilenir():
    db, emb = FakeDb(), FakeEmbedder()

    async def tur(yazilar):
        tr, _ = sunucu(yazilar)
        return await guncelle.calistir([SITE], db, emb, cekici_fabrikasi=cekici(tr))
    s1 = asyncio.run(tur([yazi(1)]))
    assert s1["durum"]["yazildi"] == 1
    assert asyncio.run(tur([yazi(1)]))["durum"] == {"yazildi": 0, "atlandi": 1, "bos": 0, "hata": 0}
    s3 = asyncio.run(tur([yazi(1, icerik="<p>Mazeret sınavları 19 Ocak'a ertelenmiştir.</p>")]))
    assert s3["durum"]["yazildi"] == 1 and len(db.docs) == 1      # aynı kaynak güncellendi, çoğalmadı
    assert any("19 Ocak" in c["icerik"] for c in db.chunks)


def test_kontrol_robots_ve_api_durumlari():
    from kaynak_hazirla.web import kontrol as k

    def hizmet(robots, api_durum, api_json=None):
        def h(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(200, text=robots)
            return httpx.Response(api_durum, json=api_json if api_json is not None else [])
        return httpx.MockTransport(h)

    async def calis(tr):
        async with wp.Cekici(transport=tr, bekleme=0) as c:
            return await k.kontrol(c, "https://site.example.edu.tr/")
    acik = asyncio.run(calis(hizmet("User-agent: *\nDisallow:", 200, [{"id": 1, "link": "x"}])))
    assert acik["wp_api"] == "AÇIK (WordPress)" and acik["robots"]["wp-json"] is True
    yasak = asyncio.run(calis(hizmet("User-agent: *\nDisallow: /", 200)))
    assert yasak["robots"]["ana sayfa"] is False and "izin vermiyor" in yasak["wp_api"]
    engel = asyncio.run(calis(hizmet("User-agent: *\nDisallow:", 403)))
    assert "engelli" in engel["wp_api"]
    spa = asyncio.run(calis(hizmet("User-agent: *\nDisallow:", 200, {"x": 1})))
    assert "WordPress değil" in spa["wp_api"]


def test_kontrol_ulasilamayan_site_izinli_demez():
    from kaynak_hazirla.web import kontrol as k

    def h(req):
        raise httpx.ConnectError("yok")

    async def calis():
        async with wp.Cekici(transport=httpx.MockTransport(h), bekleme=0) as c:
            return await k.kontrol(c, "https://olmayan.example.edu.tr")
    o = asyncio.run(calis())
    assert "ulaşılamadı" in o["sonuc"] and "robots" not in o
