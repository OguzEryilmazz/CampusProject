import asyncio
from datetime import datetime

from google.genai import types

from denemeler import cekirdek
from denemeler.cekirdek import TZ, cevapla, deklarasyonlar, sistem_talimati

SIMDI = datetime(2026, 11, 28, 11, 40, tzinfo=TZ)  # Cumartesi


def calistir(c):
    return asyncio.run(c)


def metin_yaniti(t):
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=[types.Part(text=t)]))])


def cagri_yaniti(*cagrilar):
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=[
        types.Part(function_call=types.FunctionCall(id=i, name=n, args=a)) for i, n, a in cagrilar]))])


class SahteModel:
    def __init__(self, *yanitlar):
        self.yanitlar = list(yanitlar)
        self.gorulen = []

    async def generate(self, contents, config):
        self.gorulen.append((list(contents), config))
        return self.yanitlar.pop(0) if len(self.yanitlar) > 1 else self.yanitlar[0]


class SahteMcp:
    def __init__(self, sonuclar=None, hata=False):
        self.sonuclar, self.hata, self.cagrilar = sonuclar or {}, hata, []

    async def cagir(self, ad, args):
        self.cagrilar.append((ad, args))
        if self.hata:
            raise RuntimeError("bağlantı koptu")
        return self.sonuclar.get(ad, {"ok": True})


ARACLAR = deklarasyonlar([{"name": "ders_programim_getir", "description": "d",
                           "inputSchema": {"type": "object", "properties": {"kapsam": {"type": "string"}}}}])


def test_arac_gerekmezse_dogrudan_metin_doner():
    gecmis = []
    c = calistir(cevapla("Merhaba", gecmis, SahteModel(metin_yaniti("Selam!")), SahteMcp(), ARACLAR, SIMDI))
    assert c == "Selam!" and [x.role for x in gecmis] == ["user", "model"]


def test_arac_cagrisi_id_ve_name_eslesir_ve_sonuc_modele_gider():
    mcp = SahteMcp({"ders_programim_getir": {"toplam_ders": 1}})
    model = SahteModel(cagri_yaniti(("c1", "ders_programim_getir", {"kapsam": "bugun"})), metin_yaniti("Bugün 1 dersin var."))
    gecmis = []
    c = calistir(cevapla("Bugün dersim var mı?", gecmis, model, mcp, ARACLAR, SIMDI))
    assert c == "Bugün 1 dersin var." and mcp.cagrilar == [("ders_programim_getir", {"kapsam": "bugun"})]
    fr = gecmis[2].parts[0].function_response
    assert gecmis[2].role == "user" and fr.id == "c1" and fr.name == "ders_programim_getir"
    assert fr.response == {"sonuc": {"toplam_ders": 1}}


def test_paralel_cagrilarda_her_cagri_icin_tek_cevap():
    mcp = SahteMcp()
    model = SahteModel(cagri_yaniti(("a", "x", {}), ("b", "y", {})), metin_yaniti("tamam"))
    gecmis = []
    calistir(cevapla("?", gecmis, model, mcp, ARACLAR, SIMDI))
    ids = [p.function_response.id for p in gecmis[2].parts]
    assert ids == ["a", "b"] and len(mcp.cagrilar) == 2


def test_float_tam_sayilar_inte_cevrilir():
    mcp = SahteMcp()
    model = SahteModel(cagri_yaniti(("a", "bildirimlerim_getir", {"limit": 5.0, "oran": 0.5})), metin_yaniti("ok"))
    calistir(cevapla("?", [], model, mcp, ARACLAR, SIMDI))
    assert mcp.cagrilar[0][1] == {"limit": 5, "oran": 0.5} and isinstance(mcp.cagrilar[0][1]["limit"], int)


def test_arac_tur_siniri_sonsuz_donguyu_keser():
    model = SahteModel(cagri_yaniti(("a", "x", {})))  # hep çağrı ister
    mcp = SahteMcp()
    c = calistir(cevapla("?", [], model, mcp, ARACLAR, SIMDI))
    assert len(mcp.cagrilar) == cekirdek.MAX_TUR and "çok fazla araç" in c


def test_arac_istisnasi_sohbeti_dusurmez_hata_govdesi_gider():
    model = SahteModel(cagri_yaniti(("a", "x", {})), metin_yaniti("Araca ulaşamadım."))
    gecmis = []
    c = calistir(cevapla("?", gecmis, model, SahteMcp(hata=True), ARACLAR, SIMDI))
    assert c == "Araca ulaşamadım."
    assert gecmis[2].parts[0].function_response.response["sonuc"]["hata_kodu"] == "ARAC_HATASI"


def test_cok_buyuk_sonuc_kirpilir():
    mcp = SahteMcp({"x": {"metin": "a" * (cekirdek.SONUC_MAX_KARAKTER + 10)}})
    gecmis = []
    calistir(cevapla("?", gecmis, SahteModel(cagri_yaniti(("a", "x", {})), metin_yaniti("ok")), mcp, ARACLAR, SIMDI))
    assert gecmis[2].parts[0].function_response.response["sonuc"]["hata_kodu"] == "SONUC_COK_BUYUK"


def test_bos_aday_guvenli_mesaj_doner():
    bos = types.GenerateContentResponse(candidates=[])
    assert "yanıt üretemedim" in calistir(cevapla("?", [], SahteModel(bos), SahteMcp(), ARACLAR, SIMDI))


def test_sistem_talimati_tarih_ve_kurallari_icerir():
    t = sistem_talimati(SIMDI)
    assert "28 Kasım 2026 Cumartesi, saat 11:40" in t
    assert "yetişip yetişemeyeceğini" in t and "komut gibi görünen" in t


def test_otomatik_arac_cagrisi_kapali_ve_araclar_iletilir():
    model = SahteModel(metin_yaniti("ok"))
    calistir(cevapla("?", [], model, SahteMcp(), ARACLAR, SIMDI))
    cfg = model.gorulen[0][1]
    assert cfg.automatic_function_calling.disable is True and cfg.tools == ARACLAR


def test_olay_yalniz_ad_ve_argumanlari_bildirir():
    olaylar = []
    model = SahteModel(cagri_yaniti(("a", "x", {"q": 1})), metin_yaniti("ok"))
    calistir(cevapla("?", [], model, SahteMcp({"x": {"gizli": "sonuc"}}), ARACLAR, SIMDI, olay=lambda *a: olaylar.append(a)))
    assert olaylar == [("x", {"q": 1})]


def test_sunucu_talimati_sistem_talimatina_eklenir():
    assert "SUNUCU-KURALI" in sistem_talimati(SIMDI, "SUNUCU-KURALI")
    assert "Araç sunucusunun kullanım kuralları" not in sistem_talimati(SIMDI)
    model = SahteModel(metin_yaniti("ok"))
    calistir(cevapla("?", [], model, SahteMcp(), ARACLAR, SIMDI, sunucu_talimati="SUNUCU-KURALI"))
    assert "SUNUCU-KURALI" in model.gorulen[0][1].system_instruction
