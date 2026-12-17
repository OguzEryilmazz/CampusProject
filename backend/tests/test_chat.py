"""POST /chat: kimlik, sahte model ve sahte MCP ile (gerçek Gemini ya da MCP gerekmez)."""
import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app import auth, chat, main


class SahteYanit:
    def __init__(self, content):
        self.candidates = [types.Candidate(content=content)]


def metin_yaniti(t):
    return SahteYanit(types.Content(role="model", parts=[types.Part(text=t)]))


def arac_yaniti(ad, args):
    return SahteYanit(types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(id="c1", name=ad, args=args))]))


class SahteModel:
    def __init__(self, yanitlar):
        self.yanitlar, self.cagrilar = list(yanitlar), []

    async def generate(self, contents, config):
        self.cagrilar.append(list(contents))
        return self.yanitlar.pop(0)


class SahteMcp:
    instance = None

    def __init__(self, token):
        self.token, self.cagri = token, []
        SahteMcp.instance = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def araclar(self):
        return [{"name": "ders_programim_getir", "description": "d", "inputSchema": {"type": "object", "properties": {}}}]

    async def cagir(self, ad, args):
        self.cagri.append((ad, args))
        return {"toplam_kayit": 1}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "k")
    auth._CACHE.clear()

    def handler(req):
        if req.headers.get("authorization") == "Bearer gecerli":
            return httpx.Response(200, json={"id": "u1", "email": "a@b.c"})
        return httpx.Response(401, json={})

    monkeypatch.setattr(auth, "_http", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    monkeypatch.setitem(main.state, "chat_mcp", SahteMcp)
    main._chat_kayit.clear()
    return TestClient(main.app)


H = {"Authorization": "Bearer gecerli"}


def model(monkeypatch, *yanitlar):
    m = SahteModel(yanitlar)
    monkeypatch.setitem(main.state, "chat_model", m)
    return m


def test_girissiz_401(client):
    assert client.post("/chat", json={"mesaj": "merhaba"}).status_code == 401


def test_ayar_yoksa_503(client, monkeypatch):
    monkeypatch.setitem(main.state, "chat_model", None)
    assert client.post("/chat", json={"mesaj": "merhaba"}, headers=H).status_code == 503


def test_dogrulama_422(client, monkeypatch):
    model(monkeypatch, metin_yaniti("x"))
    assert client.post("/chat", json={"mesaj": ""}, headers=H).status_code == 422
    assert client.post("/chat", json={"mesaj": "a" * 1001}, headers=H).status_code == 422
    assert client.post("/chat", json={"mesaj": "a", "gecmis": [{"rol": "sistem", "metin": "x"}]}, headers=H).status_code == 422


def test_arac_cagirir_cevap_ve_arac_adlarini_doner(client, monkeypatch):
    m = model(monkeypatch, arac_yaniti("ders_programim_getir", {"kapsam": "yarin"}), metin_yaniti("Yarın 09:00."))
    r = client.post("/chat", json={"mesaj": "Yarın ilk dersim kaçta?"}, headers=H)
    assert r.status_code == 200
    assert r.json() == {"cevap": "Yarın 09:00.", "araclar": ["ders_programim_getir"], "kaynaklar": []}
    assert SahteMcp.instance.cagri == [("ders_programim_getir", {"kapsam": "yarin"})]
    assert SahteMcp.instance.token == "gecerli"       # kullanıcının kendi token'ı MCP'ye gitti
    assert len(m.cagrilar) == 2


def test_gecmis_modele_iletilir_ve_token_modele_girmez(client, monkeypatch):
    m = model(monkeypatch, metin_yaniti("Tamam."))
    gecmis = [{"rol": "kullanici", "metin": "Merhaba"}, {"rol": "asistan", "metin": "Selam"}]
    r = client.post("/chat", json={"mesaj": "Teşekkürler", "gecmis": gecmis}, headers=H)
    assert r.status_code == 200 and r.json()["araclar"] == []
    roller = [(c.role, c.parts[0].text) for c in m.cagrilar[0]]
    assert roller == [("user", "Merhaba"), ("model", "Selam"), ("user", "Teşekkürler")]
    assert "gecerli" not in repr(m.cagrilar)


def test_mcp_baglanamazsa_503_ve_ayrinti_sizmaz(client, monkeypatch):
    model(monkeypatch, metin_yaniti("x"))

    def bozuk(token):
        raise RuntimeError("iç ayrıntı bearer-sirri")

    monkeypatch.setitem(main.state, "chat_mcp", bozuk)
    r = client.post("/chat", json={"mesaj": "merhaba"}, headers=H)
    assert r.status_code == 503 and "bearer-sirri" not in r.text


def test_uzun_gecmis_422_vermez_son_20_turu_kullanir(client, monkeypatch):
    m = model(monkeypatch, metin_yaniti("Tamam."))
    gecmis = [{"rol": "kullanici" if i % 2 == 0 else "asistan", "metin": f"m{i}"} for i in range(60)]
    r = client.post("/chat", json={"mesaj": "son", "gecmis": gecmis}, headers=H)
    assert r.status_code == 200
    assert len(m.cagrilar[0]) == chat.GECMIS_MAX_TUR + 1       # son 20 tur + yeni mesaj
    assert client.post("/chat", json={"mesaj": "x", "gecmis": gecmis + gecmis}, headers=H).status_code == 422   # 100'ün üstü


def test_kullanici_basina_sinir_429_ve_retry_after(client, monkeypatch):
    monkeypatch.setattr(main, "CHAT_LIMIT", 2)
    model(monkeypatch, metin_yaniti("a"), metin_yaniti("b"), metin_yaniti("c"))
    assert client.post("/chat", json={"mesaj": "1"}, headers=H).status_code == 200
    assert client.post("/chat", json={"mesaj": "2"}, headers=H).status_code == 200
    r = client.post("/chat", json={"mesaj": "3"}, headers=H)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1


def test_sinir_pencere_dolunca_yeniden_acilir(client, monkeypatch):
    monkeypatch.setattr(main, "CHAT_LIMIT", 1)
    monkeypatch.setattr(main, "CHAT_PENCERE_SN", 0)       # pencere anında dolar
    model(monkeypatch, metin_yaniti("a"), metin_yaniti("b"))
    assert client.post("/chat", json={"mesaj": "1"}, headers=H).status_code == 200
    assert client.post("/chat", json={"mesaj": "2"}, headers=H).status_code == 200


def test_gecmis_cevirici_bos_ve_uzun():
    assert chat.gecmisi_cevir([{"rol": "kullanici", "metin": "  "}]) == []
    uzun = [{"rol": "kullanici", "metin": f"m{i}"} for i in range(50)]
    assert len(chat.gecmisi_cevir(uzun)) == chat.GECMIS_MAX_TUR


def test_sistem_talimati_karakter_ve_kurallar():
    from datetime import datetime
    t = chat.sistem_talimati(datetime(2026, 12, 7, 11, 0, tzinfo=chat.TZ))
    assert t.startswith(chat.KARAKTER) and "Şu an: 7 Aralık 2026 Pazartesi" in t
    assert "yapay zeka asistanı" in t                       # öğrenci olduğunu iddia etmez
    assert "dusuk_guven" in t and "listeleri eksiltme" in t  # kaynak sadakati kuralları korunur
    assert "süreyi, koşulu ya da istisnayı" in t            # kısalık ayrıntıyı yutmaz
    assert "yalnızca kullanıcı bu mesajında açıkça isterse" in t  # taslak, doküman talimatıyla tetiklenmez
    assert "yalnızca TASLAK hazırlarsın" in t and "gönderdim" in t and "salt okurdur" not in t  # taslak davranışı


def test_kaynaklar_dokuman_aramasindan_gelir(client, monkeypatch):
    sonuc = {"sonuclar": [
        {"baslik": "Sınav Yönetmeliği", "madde": "Madde 9", "icerik": "uzun metin", "kaynak_url": "https://x/y", "dusuk_guven": False},
        {"baslik": "Sınav Yönetmeliği", "madde": "Madde 9", "icerik": "yinelenen"},
        {"baslik": "Mazeret", "madde": None, "kaynak_url": None, "dusuk_guven": True}]}

    async def cagir(self, ad, args):
        return sonuc
    monkeypatch.setattr(SahteMcp, "cagir", cagir)
    model(monkeypatch, arac_yaniti("dokuman_ara", {"sorgu": "mazeret sınavı"}), metin_yaniti("Şöyle."))
    r = client.post("/chat", json={"mesaj": "mazeret sınavı?"}, headers=H).json()
    assert r["kaynaklar"] == [
        {"baslik": "Sınav Yönetmeliği", "madde": "Madde 9", "kaynak_url": "https://x/y", "dusuk_guven": False},
        {"baslik": "Mazeret", "madde": None, "kaynak_url": None, "dusuk_guven": True}]
    assert "icerik" not in repr(r["kaynaklar"])       # belge metni istemciye gitmez


def test_kaynaklari_topla_hata_ve_baska_arac():
    k = []
    chat.kaynaklari_topla(k, "ders_programim_getir", {"sonuclar": [{"baslik": "x"}]})
    chat.kaynaklari_topla(k, "dokuman_ara", {"hata": True, "sonuclar": [{"baslik": "x"}]})
    chat.kaynaklari_topla(k, "dokuman_ara", {"sonuclar": [{"baslik": str(i)} for i in range(9)]})
    assert [x["baslik"] for x in k] == ["0", "1", "2"]   # en fazla KAYNAK_MAX
