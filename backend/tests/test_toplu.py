import asyncio

import pytest

from kaynak_hazirla import toplu
from tests.test_ingest import FakeDb, FakeEmbedder

METIN = "Madde 1 - Bu yönerge öğrencilerin staj başvurularını düzenler. Başvurular dönem başında alınır ve onaylanır."


@pytest.fixture
def klasor(tmp_path):
    (tmp_path / "staj-yonergesi.txt").write_text(METIN, encoding="utf-8")
    (tmp_path / "alt").mkdir()
    (tmp_path / "alt" / "burs_formu.md").write_text(METIN + " Burs ayrıntıları.", encoding="utf-8")
    (tmp_path / "kisa.txt").write_text("çok kısa", encoding="utf-8")           # metin yok sayılır
    (tmp_path / "notlar.docx").write_bytes(b"x")                                 # desteklenmeyen uzantı: taranmaz
    return tmp_path


def calis(db, emb, klasor, **kw):
    return asyncio.run(toplu.yukle(db, emb, klasor, "Strateji Geliştirme Daire Başkanlığı", **kw))


def test_baslik_ve_slug():
    from pathlib import Path
    assert toplu.baslik_uret(Path("x/staj-yonergesi_2026.pdf")) == "Staj yonergesi 2026"
    assert toplu._slug("Strateji Geliştirme Daire Başkanlığı") == "strateji-gelistirme-daire-baskanligi"


def test_kuru_mod_yazmaz(klasor):
    db = FakeDb()
    s = calis(db, FakeEmbedder(), klasor, kuru=True)
    assert s["staj-yonergesi.txt"].startswith("hazır") and "Strateji Geliştirme Daire Başkanlığı: Staj yonergesi" in s["staj-yonergesi.txt"]
    assert s["kisa.txt"].startswith("metin yok") and "notlar.docx" not in s
    assert db.docs == {}


def test_yukleme_atlama_ve_ayni_ad_cakismasi(klasor, tmp_path_factory):
    db, emb = FakeDb(), FakeEmbedder()
    s1 = calis(db, emb, klasor, tur="duyuru")
    assert s1["staj-yonergesi.txt"] == "yazildi" and s1["alt/burs_formu.md"] == "yazildi"
    assert calis(db, emb, klasor, tur="duyuru")["staj-yonergesi.txt"] == "atlandi"    # değişmeyen atlanır
    assert {d["tur"] for d in db.docs.values()} == {"duyuru"}
    # başka kurumdan aynı adlı dosya ayrı kayıt olur (kaynak_id kuruma göre ön eklenir)
    diger = tmp_path_factory.mktemp("diger")
    (diger / "staj-yonergesi.txt").write_text(METIN, encoding="utf-8")
    asyncio.run(toplu.yukle(db, emb, diger, "Personel Daire Başkanlığı", tur="yonerge"))
    assert len(db.docs) == 3


def test_csv_baslik_url_tarih(klasor):
    (klasor / "kaynaklar.csv").write_text(
        "dosya;baslik;kaynak_url;yayin_tarihi\nstaj-yonergesi.txt;Staj Yönergesi;https://sgdb.example.edu.tr/staj;2026-11-01\n",
        encoding="utf-8-sig")
    db = FakeDb()
    calis(db, FakeEmbedder(), klasor)
    doc = db.docs["https://sgdb.example.edu.tr/staj"]                 # kaynak_url varsa kaynak_id odur
    assert doc["baslik"] == "Staj Yönergesi" and doc["yayin_tarihi"] == "2026-11-01"
