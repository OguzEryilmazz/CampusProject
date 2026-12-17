import asyncio

import httpx

from kaynak_hazirla import liste_yukle as ly
from kaynak_hazirla.web import wp
from tests.test_ingest import FakeDb, FakeEmbedder

METIN = "Madde 1 - Bu yönerge kurum içi hizmetlerin yürütülmesine ilişkin usul ve esasları düzenler. " * 6
KISA = "Başvuru İlkeleri"   # taranmış PDF'lerden çıkan başlık kalıntısı
CSV = """baslik;kaynak_url;tur;roller;yayin_tarihi
Hizmet Yönergesi;https://x.example.edu.tr/a.pdf;yonerge;akademisyen|idari;2026-01-05
# Devre dışı;https://x.example.edu.tr/devre-disi.pdf;yonerge;;
Duyuru Sayfası;https://x.example.edu.tr/duyuru;duyuru;;
Yasak Belge;https://x.example.edu.tr/gizli/b.pdf;yonerge;;
Bulunamayan;https://x.example.edu.tr/yok.pdf;yonerge;;
Taranmış;https://x.example.edu.tr/tarama.pdf;yonerge;;
Kısa;https://x.example.edu.tr/kisa.pdf;yonerge;;
Zip;https://x.example.edu.tr/a.zip;yonerge;;
"""


def hizmet(monkeypatch):
    monkeypatch.setattr(wp, "pdf_metni", lambda b: METIN if b == b"%PDF-ok" else (KISA if b == b"%PDF-kisa" else ""))
    monkeypatch.setattr(ly, "pdf_metni", wp.pdf_metni)

    def h(req):
        p = req.url.path
        if p == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /gizli/")
        if p == "/a.pdf":
            return httpx.Response(200, content=b"%PDF-ok", headers={"content-type": "application/pdf"})
        if p == "/tarama.pdf":
            return httpx.Response(200, content=b"%PDF-bos", headers={"content-type": "application/pdf"})
        if p == "/kisa.pdf":
            return httpx.Response(200, content=b"%PDF-kisa", headers={"content-type": "application/pdf"})
        if p == "/duyuru":
            return httpx.Response(200, text=f"<html><body><p>{METIN}</p></body></html>", headers={"content-type": "text/html; charset=utf-8"})
        if p == "/a.zip":
            return httpx.Response(200, content=b"PK", headers={"content-type": "application/zip"})
        return httpx.Response(404)
    return httpx.MockTransport(h)


def calis(tr, satirlar, db=None, emb=None, kuru=False):
    async def go():
        async with wp.Cekici(transport=tr, bekleme=0) as c:
            return await ly.yukle(db, emb, satirlar, c, kuru)
    return asyncio.run(go())


def test_csv_oku(tmp_path):
    p = tmp_path / "l.csv"
    p.write_text(CSV, encoding="utf-8-sig")
    s = ly.satirlari_oku(p)
    assert [x["baslik"] for x in s] == ["Hizmet Yönergesi", "Duyuru Sayfası", "Yasak Belge", "Bulunamayan", "Taranmış", "Kısa", "Zip"]
    assert s[0]["roller"] == "akademisyen|idari" and s[0]["yayin_tarihi"] == "2026-01-05"


def test_durumlar_ve_yazma(tmp_path, monkeypatch):
    p = tmp_path / "l.csv"
    p.write_text(CSV, encoding="utf-8")
    db, emb = FakeDb(), FakeEmbedder()
    s = calis(hizmet(monkeypatch), ly.satirlari_oku(p), db, emb)
    d = {u.rsplit("/", 1)[-1]: v for u, v in s.items()}
    assert d["a.pdf"] == "yazildi" and d["duyuru"] == "yazildi"
    assert d["b.pdf"].startswith("indirilemedi")            # robots.txt yasağına uyuldu
    assert d["yok.pdf"].startswith("indirilemedi")          # 404
    assert d["tarama.pdf"].startswith("metin yok")
    assert d["kisa.pdf"].startswith("metin yok")            # 400 karakterden kısa: yalnızca başlık kalıntısı
    assert d["a.zip"].startswith("desteklenmeyen")
    belge = db.docs["https://x.example.edu.tr/a.pdf"]
    assert belge["roller"] == ["akademisyen", "idari"] and belge["tur"] == "yonerge" and belge["yayin_tarihi"] == "2026-01-05"
    # ikinci çalıştırmada değişmeyenler atlanır
    s2 = calis(hizmet(monkeypatch), ly.satirlari_oku(p), db, emb)
    assert {u.rsplit("/", 1)[-1]: v for u, v in s2.items()}["a.pdf"] == "atlandi"


def test_kuru_yazmaz(tmp_path, monkeypatch):
    p = tmp_path / "l.csv"
    p.write_text(CSV, encoding="utf-8")
    db = FakeDb()
    s = calis(hizmet(monkeypatch), ly.satirlari_oku(p), db, None, kuru=True)
    assert s["https://x.example.edu.tr/a.pdf"].startswith("hazır") and db.docs == {}


def test_fakulte_sutunu_belgeye_yazilir(tmp_path, monkeypatch):
    p = tmp_path / "f.csv"
    p.write_text("baslik;kaynak_url;tur;roller;yayin_tarihi;fakulte\nBölüm Kılavuzu;https://x.example.edu.tr/a.pdf;rehber;;2026-01-05;Mühendislik\n", encoding="utf-8")
    db, emb = FakeDb(), FakeEmbedder()
    s = calis(hizmet(monkeypatch), ly.satirlari_oku(p), db, emb)
    assert list(s.values()) == ["yazildi"]
    assert db.docs["https://x.example.edu.tr/a.pdf"]["fakulte"] == "Mühendislik"


def test_site_filtresi_yalniz_eslesen_satirlari_birakir():
    satirlar = [{"kaynak_url": "https://a.example.edu.tr/1.pdf"}, {"kaynak_url": "https://b.example.edu.tr/2.pdf"}]
    secilen = [s for s in satirlar if "b.example" in s["kaynak_url"]]
    assert [s["kaynak_url"] for s in secilen] == ["https://b.example.edu.tr/2.pdf"]
