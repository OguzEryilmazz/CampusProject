"""Dosya tabanlı RAG deposu: Supabase match_chunks kuralıyla aynı davranmalı."""
import numpy as np
import pytest

from app.rag.depo import DosyaDepo, gorunur
from app.rag.depo_aktar import aktar
from app.rag.ingest import _vec, ingest_source
from tests.test_ingest import FakeEmbedder


async def belge(depo, kaynak_id, baslik, vektor, roller=None, fakulte=None, tur="yonerge", tarih=None, metin="metin"):
    i = await depo.upsert_document({"kaynak_id": kaynak_id, "baslik": baslik, "tur": tur, "roller": roller or [],
                                    "fakulte": fakulte, "yayin_tarihi": tarih, "icerik_hash": "h"})
    await depo.insert_chunks([{"document_id": i, "chunk_index": 0, "madde": None, "icerik": metin, "embedding": _vec(vektor),
                               "roller": roller or [], "fakulte": fakulte, "baslik": baslik, "kaynak_url": f"https://x/{kaynak_id}"}])
    return i


def test_erisim_kurali_supabase_ile_ayni():
    assert gorunur([], None, None, None)                       # herkese açık
    assert not gorunur(["akademisyen"], None, "ogrenci", None)
    assert gorunur(["akademisyen", "idari"], None, "idari", None)
    assert not gorunur([], "Hukuk", "ogrenci", "Mühendislik")
    assert gorunur([], "Mühendislik", "ogrenci", "Mühendislik")
    assert not gorunur([], "Mühendislik", None, None)          # profil yoksa yalnızca herkese açık


async def test_arama_filtreler_ve_siralar():
    d = DosyaDepo()
    await belge(d, "a", "Herkese", [1, 0, 0])
    await belge(d, "b", "Hocalara", [0.9, 0.1, 0], roller=["akademisyen"])
    await belge(d, "c", "Hukuk", [0.8, 0.2, 0], fakulte="Hukuk")
    await belge(d, "d", "Mühendislik", [0.5, 0.5, 0], fakulte="Mühendislik")
    ogr = await d.match_chunks([1, 0, 0], 5, "ogrenci", "Mühendislik")
    assert [r["baslik"] for r in ogr] == ["Herkese", "Mühendislik"]
    assert ogr[0]["score"] == pytest.approx(1.0, abs=1e-6)
    hoca = await d.match_chunks([1, 0, 0], 5, "akademisyen", "Mühendislik")
    assert [r["baslik"] for r in hoca] == ["Herkese", "Hocalara", "Mühendislik"]
    assert [r["baslik"] for r in await d.match_chunks([1, 0, 0], 5, None, None)] == ["Herkese"]   # profil yok
    assert len(await d.match_chunks([1, 0, 0], 1, "ogrenci", "Mühendislik")) == 1


async def test_bos_depo_ve_boyut_uyusmazligi():
    d = DosyaDepo()
    assert await d.match_chunks([1, 0], 5, "ogrenci", None) == []
    await belge(d, "a", "A", [1, 0, 0])
    with pytest.raises(ValueError):
        await d.match_chunks([1, 0], 5, "ogrenci", None)


async def test_kaydet_ve_yukle_ayni_sonucu_verir(tmp_path):
    d = DosyaDepo(tmp_path / "idx")
    await belge(d, "a", "Türkçe Başlık İğ", [0.3, 0.9, 0.1], metin="Madde 1 – İçerik şöğüç")
    await belge(d, "b", "İkinci", [0.9, 0.1, 0.1], roller=["idari"])
    onceki = await d.match_chunks([0.3, 0.9, 0.1], 5, "idari", None)
    d.kaydet()
    y = DosyaDepo.yukle(tmp_path / "idx")
    sonra = await y.match_chunks([0.3, 0.9, 0.1], 5, "idari", None)
    assert [r["baslik"] for r in sonra] == [r["baslik"] for r in onceki]
    assert sonra[0]["icerik"] == "Madde 1 – İçerik şöğüç"
    assert sonra[0]["score"] == pytest.approx(onceki[0]["score"], abs=2e-3)   # float16 payı
    assert (await y.get_document("b"))["icerik_hash"] == "h"
    assert y.istatistik() == {"belge": 2, "parca": 2}
    # yüklenen depoda yeni belge eski kimlikleri bozmaz
    assert await belge(y, "c", "C", [0, 0, 1]) == 3


def test_olmayan_klasorden_bos_yuklenir(tmp_path):
    assert DosyaDepo.yukle(tmp_path / "yok").istatistik() == {"belge": 0, "parca": 0}


async def test_ingest_guncelleme_eski_parcalari_siler_ve_degismeyeni_atlar():
    d, emb = DosyaDepo(), FakeEmbedder()
    e = {"baslik": "T", "tur": "rehber", "roller": [], "kaynak_url": "https://x/t", "metin": "Madde 1 – Bir.\n\nMadde 2 – İki."}
    assert await ingest_source(d, emb, e) == "yazildi"
    n = len(d.parcalar)
    assert await ingest_source(d, emb, e) == "atlandi"
    assert await ingest_source(d, emb, {**e, "metin": "Madde 1 – Tamamen yeni."}) == "yazildi"
    assert len(d.parcalar) < n + 1 and all("yeni" in p["icerik"] for p in d.parcalar)    # eskiler silindi
    assert len(d.belgeler) == 1


async def test_duyuru_listesi_tarihe_gore_ve_ilk_parca():
    d = DosyaDepo()
    a = await belge(d, "1", "Eski", [1, 0], tur="duyuru", tarih="2026-01-01", metin="eski metin")
    b = await belge(d, "2", "Yeni", [1, 0], tur="duyuru", tarih="2026-12-01", metin="yeni metin")
    await belge(d, "3", "Yönerge", [1, 0], tur="yonerge", tarih="2026-12-05")
    await belge(d, "4", "Hocalara", [1, 0], tur="duyuru", tarih="2026-12-10", roller=["akademisyen"])
    liste = await d.list_documents("duyuru", "ogrenci", None, 10, 0)
    assert [x["baslik"] for x in liste] == ["Yeni", "Eski"]
    assert [x["baslik"] for x in await d.list_documents("duyuru", "akademisyen", None, 10, 0)] == ["Hocalara", "Yeni", "Eski"]
    assert [x["baslik"] for x in await d.list_documents("duyuru", "ogrenci", None, 1, 1)] == ["Eski"]
    assert await d.first_chunks([a, b]) == {a: "eski metin", b: "yeni metin"}


class SahteSupabase:
    def __init__(self):
        self.belgeler = [{"id": 7, "kaynak_id": "k7", "baslik": "B7", "tur": "yonerge", "roller": [], "fakulte": None,
                          "yayin_tarihi": None, "icerik_hash": "h7", "kaynak_url": "https://x/7"}]
        self.parcalar = [{"document_id": 7, "chunk_index": i, "madde": f"Madde {i}", "icerik": f"icerik {i}",
                          "embedding": "[" + ",".join(str(x) for x in ([1, 0, 0] if i == 0 else [0, 1, 0])) + "]",
                          "roller": [], "fakulte": None, "baslik": "B7", "kaynak_url": "https://x/7"} for i in range(3)]

    async def _get(self, tablo, p):
        kaynak = self.belgeler if tablo == "documents" else self.parcalar
        return kaynak[p["offset"]:p["offset"] + p["limit"]]


async def test_supabase_aktarimi_vektorleri_yeniden_hesaplamadan_tasir(tmp_path):
    d = DosyaDepo(tmp_path / "idx")
    assert await aktar(SahteSupabase(), d) == {"belge": 1, "parca": 3}
    assert (await d.get_document("k7")) == {"id": 7, "icerik_hash": "h7"}
    assert (await d.match_chunks([1, 0, 0], 1, "ogrenci", None))[0]["madde"] == "Madde 0"
    assert DosyaDepo.yukle(tmp_path / "idx").istatistik() == {"belge": 1, "parca": 3}
    assert await DosyaDepo.yukle(tmp_path / "idx").upsert_document({"kaynak_id": "yeni", "baslik": "Y"}) == 8   # kimlik çakışmaz


# ---- uç noktalar dosya deposunu kullanır (profil Supabase'ten, parçalar dosyadan) ----
class ProfilDb:
    def __init__(self, rol, fakulte):
        self.kapsam = (rol, fakulte)

    async def user_scope(self, uid):
        return self.kapsam


class SabitEmbedder:
    model_id = "test:sabit"

    async def embed(self, metinler, kind="query"):
        return [[1.0, 0.0, 0.0] for _ in metinler]


@pytest.fixture
def uc_nokta(monkeypatch):
    import httpx
    from fastapi.testclient import TestClient

    from app import auth, main
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "k")
    auth._CACHE.clear()
    monkeypatch.setattr(auth, "_http", httpx.AsyncClient(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, json={"id": "u1", "email": "a@b.c"}))))
    monkeypatch.setitem(main.state, "embedder", SabitEmbedder())
    return main, TestClient(main.app)


async def test_rag_search_ve_duyurular_dosya_deposundan_okur(uc_nokta, monkeypatch):
    main, c = uc_nokta
    d = DosyaDepo()
    await belge(d, "a", "Mazeret Yönergesi", [1, 0, 0], metin="Mazeret sınavı 5 iş günü içinde başvurulur.")
    await belge(d, "b", "Hocalara Özel", [1, 0, 0], roller=["akademisyen"])
    await belge(d, "c", "Mazeret Sınavı Duyurusu", [0.9, 0.1, 0], tur="duyuru", tarih="2026-12-01", metin="Mazeret sınavı 12 Ocak'ta.")
    monkeypatch.setitem(main.state, "rag", d)
    monkeypatch.setitem(main.state, "db", ProfilDb("ogrenci", "Mühendislik"))
    h = {"Authorization": "Bearer t"}
    r = c.get("/rag/search", params={"q": "mazeret sınavı"}, headers=h)
    assert r.status_code == 200
    basliklar = [s["baslik"] for s in r.json()["sonuclar"]]
    assert basliklar[0] == "Mazeret Yönergesi" and "Hocalara Özel" not in basliklar        # rol süzgeci
    duyuru = c.get("/duyurular", headers=h).json()
    assert [x["baslik"] for x in duyuru] == ["Mazeret Sınavı Duyurusu"] and "12 Ocak" in duyuru[0]["ozet"]
    monkeypatch.setitem(main.state, "db", ProfilDb("akademisyen", "Mühendislik"))
    assert "Hocalara Özel" in [s["baslik"] for s in c.get("/rag/search", params={"q": "mazeret"}, headers=h).json()["sonuclar"]]
