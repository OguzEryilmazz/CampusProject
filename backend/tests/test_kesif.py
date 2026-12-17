"""PDF keşif aracı: sahte HTTP ile (gerçek siteye gitmez)."""
import asyncio

import httpx

from kaynak_hazirla.web import kesif, wp


def medya(i, baslik, url=None, tarih="2026-03-01T10:00:00"):
    return {"id": i, "source_url": url or f"https://tto.example.edu.tr/wp-content/uploads/{i}.pdf",
            "title": {"rendered": baslik}, "date": tarih}


def sunucu(medyalar, robots="User-agent: *\nDisallow: /wp-admin/", toplam_sayfa="1", durum=200):
    def handler(req: httpx.Request):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        if req.url.path == "/wp-json/wp/v2/media":
            return httpx.Response(durum, json=medyalar, headers={"X-WP-TotalPages": toplam_sayfa})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def calistir(transport, siteler, bilinen=frozenset()):
    async def f():
        async with wp.Cekici(transport=transport, bekleme=0) as c:
            return await kesif.kesfet(c, siteler, set(bilinen))
    return asyncio.run(f())


def test_tur_tahmini_turkce_harflerle():
    assert kesif.tur_tahmin("Lisansüstü Eğitim-Öğretim YÖNETMELİĞİ") == "yonetmelik"
    assert kesif.tur_tahmin("Öğrenci Toplulukları Yönergesi") == "yonerge"
    assert kesif.tur_tahmin("Staj Kılavuzu") == "rehber"
    assert kesif.tur_tahmin("2025 Faaliyet Raporu") == "diger"


def test_aday_satirlari_etkin_ve_kapali():
    cikti, durum = calistir(sunucu([
        medya(1, "Staj Yönergesi"),
        medya(2, "İhale Şartnamesi"),
        medya(3, "Eski Yönetmelik", tarih="2015-01-01T00:00:00"),
    ]), ["https://tto.example.edu.tr"])
    metin = "\n".join(cikti)
    assert durum["https://tto.example.edu.tr"] == "3 aday"
    assert "\nStaj Yönergesi;https://tto.example.edu.tr/wp-content/uploads/1.pdf;yonerge;;2026-03-01;" in metin
    assert "\n#İhale Şartnamesi;" in metin          # tür belirsiz: kapalı
    assert "\n#Eski Yönetmelik;" in metin           # 2022'den eski: kapalı


def test_robots_yasaksa_site_atlanir_ve_medya_istenmez():
    cikti, durum = calistir(sunucu([medya(1, "X Yönergesi")], robots="User-agent: *\nDisallow: /"),
                            ["https://tto.example.edu.tr"])
    assert durum["https://tto.example.edu.tr"].startswith("atlandı")
    assert len(cikti) == 1                           # yalnızca başlık satırı


def test_bilinen_adres_tekrar_eklenmez_ve_noktalivirgul_temizlenir():
    cikti, _ = calistir(sunucu([medya(1, "A; B Yönergesi", url="https://tto.example.edu.tr/a.pdf"),
                                medya(2, "Yeni Kılavuz", url="https://tto.example.edu.tr/b.pdf")]),
                        ["https://tto.example.edu.tr"], bilinen={"https://tto.example.edu.tr/a.pdf"})
    metin = "\n".join(cikti)
    assert "a.pdf" not in metin and "b.pdf" in metin
    assert all(l.count(";") == 5 for l in cikti[2:])


def test_pdf_olmayan_ve_http_adresler_elenir():
    cikti, durum = calistir(sunucu([medya(1, "Düz", url="http://tto.example.edu.tr/x.pdf"),
                                    medya(2, "Resim", url="https://tto.example.edu.tr/x.png")]),
                            ["https://tto.example.edu.tr"])
    assert durum["https://tto.example.edu.tr"] == "0 aday"


def test_muhendislik_bolum_sitesi_fakulte_etiketi_alir():
    assert kesif.fakulte_of("https://comp.eng.ankara.edu.tr/wp-content/x.pdf") == "Mühendislik"
    assert kesif.fakulte_of("https://eee.ankara.edu.tr/x.pdf") == "Mühendislik"
    assert kesif.fakulte_of("https://tto.ankara.edu.tr/x.pdf") == ""
    assert kesif.satir({"baslik": "Staj Yönergesi", "url": "https://comp.eng.ankara.edu.tr/a.pdf", "tarih": "2026-02-01"}).endswith(";Mühendislik")


def test_genis_mod_gurultu_disindakini_acar_ve_roller_verir():
    ad = {"baslik": "Kampüs Yaşam Broşürü 2026", "url": "https://tto.example.edu.tr/a.pdf", "tarih": "2026-02-01"}
    assert kesif.satir(ad).startswith("#")                      # normal mod: tür belirsiz, kapalı
    assert not kesif.satir(ad, genis=True).startswith("#")      # geniş mod: açık
    ihale = {"baslik": "2026 Yılı İhale Şartnamesi", "url": ad["url"], "tarih": "2026-02-01"}
    assert kesif.satir(ihale, genis=True).startswith("#")       # gürültü: geniş modda da kapalı
    eski = {"baslik": "Rehber", "url": ad["url"], "tarih": "2018-01-01"}
    assert kesif.satir(eski, genis=True).startswith("#")        # 2020'den eski


def test_roller_personel_sitesi_ve_konusuna_gore():
    assert kesif.roller_of("https://ardek.ankara.edu.tr/x.pdf", "Ödül Yönergesi") == "akademisyen|idari"
    assert kesif.roller_of("https://tto.ankara.edu.tr/x.pdf", "Personel Görevlendirme Yönergesi") == "akademisyen|idari"
    assert kesif.roller_of("https://tto.ankara.edu.tr/x.pdf", "Staj Kılavuzu") == ""
