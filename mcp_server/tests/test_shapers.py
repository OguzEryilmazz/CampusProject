from kampus_mcp import config, shapers


def arac(no, dk, hat="114-1"):
    return {"hat_no": hat, "hat_ad": "H", "arac_no": no, "dakika": dk, "geliyor": dk == 0}


def test_araclar_yakin_olan_once_ve_bilinmeyen_sonda():
    cikti = shapers._arac_listesi([arac("a", None), arac("b", 9), arac("c", 2)])
    assert [a["arac_no"] for a in cikti["araclar"]] == ["c", "b", "a"]
    assert cikti["toplam_arac"] == 3 and cikti["kesildi"] is False


def test_arac_listesi_ust_sinira_kirpilir_ve_bildirir():
    cikti = shapers._arac_listesi([arac(str(i), i) for i in range(config.MAX_ARAC + 5)])
    assert len(cikti["araclar"]) == config.MAX_ARAC
    assert cikti["toplam_arac"] == config.MAX_ARAC + 5 and cikti["kesildi"] is True


def test_bos_sonuc_alanlari_atlamaz():
    cikti = shapers.favori_duraklar([])
    assert cikti == {"toplam_durak": 0, "duraklar": []}
    d = shapers.favori_duraklar([{"durak_no": "1", "ad": "x", "bildirim_dk": 10}])["duraklar"][0]
    assert d["araclar"] == [] and d["toplam_arac"] == 0 and d["veri_alinamadi"] is False


def test_favori_duraklar_gereksiz_alan_dondurmez():
    d = shapers.favori_duraklar([{"id": 7, "durak_no": "1", "ad": "x", "bildirim_dk": 10,
                                  "canli": [{**arac("a", 3), "sure_ham": "3 dk", "detay": "Körüklü"}]}])["duraklar"][0]
    assert "id" not in d and "sure_ham" not in d["araclar"][0] and "detay" not in d["araclar"][0]


def test_bildirimler_limit_ve_push_durumu():
    liste = [{"mesaj": f"m{i}", "durak_no": "1", "created_at": "t", "sent_at": "s" if i == 0 else None} for i in range(30)]
    c = shapers.bildirimler(liste, 3)
    assert len(c["bildirimler"]) == 3 and c["kesildi"] is True and c["toplam_kayit"] == 30
    assert c["bildirimler"][0]["push_gonderildi"] is True and c["bildirimler"][1]["push_gonderildi"] is False
    assert len(shapers.bildirimler(liste, 999)["bildirimler"]) == config.MAX_BILDIRIM


def test_arama_uzun_metni_kirpar_ve_isaretler():
    uzun = "a" * (config.ICERIK_MAX_KARAKTER + 50)
    c = shapers.arama({"sonuclar": [{"icerik": uzun, "baslik": "Yönetmelik", "madde": "Madde 5", "score": 0.81234}]}, 5)
    s = c["sonuclar"][0]
    assert s["icerik_kirpildi"] is True and s["icerik"].endswith("…") and s["benzerlik"] == 0.812
    assert s["madde"] == "Madde 5"


def test_arama_bos_sonuc():
    c = shapers.arama({"sonuclar": []}, 5)
    assert c["toplam_kayit"] == 0 and c["sonuclar"] == []
    assert "bulunamadı" in c["not"]


def test_arama_dusuk_guven_iletilir_ve_nota_yansir():
    kesin = {"icerik": "a", "baslik": "Y", "madde": "Madde 1", "score": 0.8, "dusuk_guven": False}
    zayif = {"icerik": "b", "baslik": "Y", "madde": "Madde 2", "score": 0.7, "dusuk_guven": True}
    c = shapers.arama({"sonuclar": [kesin, zayif]}, 5)
    assert [s["dusuk_guven"] for s in c["sonuclar"]] == [False, True]
    assert "Kesin bir kaynak bulamadım" not in c["not"]
    c2 = shapers.arama({"sonuclar": [zayif]}, 5)
    assert "Kesin bir kaynak bulamadım" in c2["not"]
    assert shapers.arama({"sonuclar": [{"icerik": "x", "score": 0.8}]}, 5)["sonuclar"][0]["dusuk_guven"] is False   # alan yoksa kesin


# ---- ders programı ----
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Istanbul")
PROGRAM = [
    {"gun": 1, "baslangic": "13:00:00", "bitis": "14:50:00", "baslik": "Veritabanı", "yer": "B-204"},
    {"gun": 1, "baslangic": "09:00:00", "bitis": "10:50:00", "baslik": "Algoritma", "yer": None},
    {"gun": 3, "baslangic": "10:00:00", "bitis": "11:50:00", "baslik": "Ağlar", "yer": "A-1"},
]


def test_bugun_dersleri_saate_gore_siralar_ve_saati_kisaltir():
    c = shapers.ders_programi(PROGRAM, "bugun", datetime(2026, 11, 23, 8, 0, tzinfo=TZ))  # Pazartesi
    assert c["gun_no"] == 1 and c["gun_adi"] == "Pazartesi" and c["tarih"] == "2026-11-23"
    assert [d["baslik"] for d in c["dersler"]] == ["Algoritma", "Veritabanı"]
    assert c["ilk_ders_baslangic"] == "09:00" and c["dersler"][0]["bitis"] == "10:50"
    assert c["dersler"][0]["yer"] is None and c["toplam_ders"] == 2


def test_dersi_olmayan_gun_bos_liste_ve_null_doner():
    c = shapers.ders_programi(PROGRAM, "bugun", datetime(2026, 11, 24, 8, 0, tzinfo=TZ))  # Salı
    assert c["dersler"] == [] and c["toplam_ders"] == 0 and c["ilk_ders_baslangic"] is None


def test_yarin_pazardan_pazartesiye_sarar():
    now = datetime(2026, 11, 29, 20, 0, tzinfo=TZ)  # Pazar
    assert shapers.hedef_gun("bugun", now) == (7, "2026-11-29")
    assert shapers.hedef_gun("yarin", now) == (1, "2026-11-30")
    assert shapers.ders_programi(PROGRAM, "yarin", now)["toplam_ders"] == 2


def test_hafta_yalniz_dersi_olan_gunleri_listeler():
    c = shapers.ders_programi(PROGRAM, "hafta", datetime(2026, 11, 23, 8, 0, tzinfo=TZ))
    assert [g["gun_no"] for g in c["gunler"]] == [1, 3] and c["toplam_ders"] == 3
    assert c["gunler"][0]["dersler"][0]["baslik"] == "Algoritma"


def test_kampus_hatti_yoksa_ipucu_verir_veri_yoksa_vermez():
    d = {"durak_no": "1", "ad": "x", "bildirim_dk": 10, "filtre_aktif": True}
    assert "durak_yaklasan_araclar" in shapers.favori_duraklar([{**d, "canli": []}])["duraklar"][0]["ipucu"]
    assert "ipucu" not in shapers.favori_duraklar([{**d, "canli": [arac("a", 3)]}])["duraklar"][0]
    assert "ipucu" not in shapers.favori_duraklar([{**d, "canli": [], "veri_alinamadi": True}])["duraklar"][0]
    assert "ipucu" not in shapers.favori_duraklar([{**d, "filtre_aktif": False, "canli": []}])["duraklar"][0]


# ---- sıradaki ders ----
def _t(gun, saat, **kw):
    return datetime(2026, 11, 23 + (gun - 1), *saat, tzinfo=TZ)  # 23 Kasım 2026 = Pazartesi


def test_siradaki_ders_bugun_sonraki_ders_ve_devam_eden():
    now = datetime(2026, 11, 23, 10, 0, tzinfo=TZ)  # Pazartesi 10:00; Algoritma 09:00-10:50 sürüyor
    c = shapers.siradaki_ders(PROGRAM, now)
    assert c["devam_eden_ders"]["baslik"] == "Algoritma" and c["devam_eden_ders"]["bitise_kalan_dakika"] == 50
    s = c["siradaki_ders"]
    assert s["baslik"] == "Veritabanı" and s["gun_etiketi"] == "bugun" and s["kac_dakika_sonra"] == 180


def test_siradaki_ders_gun_bitince_ertesi_derse_gecer():
    now = datetime(2026, 11, 23, 16, 0, tzinfo=TZ)  # Pazartesi dersleri bitti
    s = shapers.siradaki_ders(PROGRAM, now)["siradaki_ders"]
    assert s["baslik"] == "Ağlar" and s["gun_adi"] == "Çarşamba" and s["gun_etiketi"] == "Çarşamba"
    assert s["tarih"] == "2026-11-25" and s["kac_dakika_sonra"] == 2 * 1440 + 600 - 960


def test_siradaki_ders_yarin_etiketi_ve_pazardan_pazartesiye_sarar():
    now = datetime(2026, 11, 29, 20, 0, tzinfo=TZ)  # Pazar akşamı
    s = shapers.siradaki_ders(PROGRAM, now)["siradaki_ders"]
    assert s["baslik"] == "Algoritma" and s["gun_etiketi"] == "yarin" and s["kac_dakika_sonra"] == 13 * 60


def test_siradaki_ders_ayni_gun_gelecek_hafta():
    only = [PROGRAM[1]]  # yalnızca Pazartesi 09:00
    now = datetime(2026, 11, 23, 12, 0, tzinfo=TZ)
    s = shapers.siradaki_ders(only, now)["siradaki_ders"]
    assert s["tarih"] == "2026-11-30" and s["kac_dakika_sonra"] == 7 * 1440 + 540 - 720


def test_siradaki_ders_program_bos():
    c = shapers.siradaki_ders([], datetime(2026, 11, 23, 12, 0, tzinfo=TZ))
    assert c == {"bulundu": False, "devam_eden_ders": None, "siradaki_ders": None}


def test_dersin_basladigi_dakika_siradaki_sayilmaz():
    now = datetime(2026, 11, 23, 9, 0, tzinfo=TZ)  # tam başlangıç: ders devam ediyor, sıradaki Veritabanı
    c = shapers.siradaki_ders(PROGRAM, now)
    assert c["devam_eden_ders"]["baslik"] == "Algoritma" and c["siradaki_ders"]["baslik"] == "Veritabanı"
