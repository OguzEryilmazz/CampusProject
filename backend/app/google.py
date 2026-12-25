"""Google hesabı bağlama (OAuth) ve kullanıcı adına mail gönderme / takvim etkinliği ekleme.

Güvenlik:
- Yalnızca en dar iki kapsam istenir: gmail.send (mail OKUYAMAZ) ve calendar.events.
- Refresh token'ı veritabanında Fernet ile şifreli saklanır (GOOGLE_TOKEN_KEY); düz hali asla yazılmaz, loglanmaz,
  istemciye verilmez. Tablo RLS'li ve politikasızdır: yalnızca backend (service_role) erişir.
- OAuth `state` imzalı ve 10 dakikalıktır (CSRF ve başka kullanıcıya bağlama saldırısına karşı); kullanıcıya bağlıdır.
- Mail içeriği ve token hiçbir log satırına girmez.
- Gerçek gönderme yalnızca kullanıcının onayladığı taslak için, `taslaklar.onayla` üzerinden yapılır.
"""
import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from datetime import date, timedelta
from email.message import EmailMessage
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .config import GOOGLE_KAPSAMLAR
from .taslaklar import BaglantiYok, GondermeHatasi

log = logging.getLogger("google")

YETKI_ADRESI = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ADRESI = "https://oauth2.googleapis.com/token"
IPTAL_ADRESI = "https://oauth2.googleapis.com/revoke"
GMAIL_GONDER = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
TAKVIM_EKLE = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
STATE_OMRU_SN = 600
TZ_AD = "Europe/Istanbul"


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _b64coz(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class Sifre:
    """Token şifreleme ve state imzalama. Anahtar GOOGLE_TOKEN_KEY (Fernet anahtarı ya da en az 32 karakterlik metin)."""

    def __init__(self, anahtar: str):
        try:
            self._f = Fernet(anahtar.encode())
        except Exception:
            if len(anahtar) < 32:
                raise ValueError("GOOGLE_TOKEN_KEY geçerli bir Fernet anahtarı ya da en az 32 karakter olmalı")
            self._f = Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"token:" + anahtar.encode()).digest()))
        self._imza = hashlib.sha256(b"state:" + anahtar.encode()).digest()

    def sifrele(self, metin: str) -> str:
        return self._f.encrypt(metin.encode()).decode()

    def coz(self, sifreli: str) -> str:
        try:
            return self._f.decrypt(sifreli.encode()).decode()
        except InvalidToken:
            raise ValueError("token çözülemedi")

    def state_uret(self, user_id: str, simdi: float | None = None) -> str:
        veri = _b64(json.dumps({"u": user_id, "e": int((simdi or time.time()) + STATE_OMRU_SN), "n": secrets.token_hex(8)},
                               separators=(",", ":")).encode())
        return f"{veri}.{_b64(hmac.new(self._imza, veri.encode(), hashlib.sha256).digest())}"

    def state_coz(self, state: str, simdi: float | None = None) -> str | None:
        """Geçerliyse kullanıcı kimliğini, değilse None döner."""
        try:
            veri, imza = state.split(".", 1)
            beklenen = _b64(hmac.new(self._imza, veri.encode(), hashlib.sha256).digest())
            if not hmac.compare_digest(imza, beklenen):
                return None
            d = json.loads(_b64coz(veri))
            return d["u"] if d["e"] >= (simdi or time.time()) else None
        except Exception:
            return None


class GoogleServisi:
    def __init__(self, db, ayar: dict, http: httpx.AsyncClient | None = None):
        self.db, self.ayar = db, ayar
        self.http = http or httpx.AsyncClient(timeout=15)
        self.sifre = Sifre(ayar["GOOGLE_TOKEN_KEY"])

    # ------------------------------------------------------------ bağlama
    def yetki_adresi(self, user_id: str) -> str:
        return YETKI_ADRESI + "?" + urlencode({
            "client_id": self.ayar["GOOGLE_CLIENT_ID"], "redirect_uri": self.ayar["GOOGLE_REDIRECT_URI"],
            "response_type": "code", "scope": " ".join(GOOGLE_KAPSAMLAR), "access_type": "offline",
            "prompt": "consent", "include_granted_scopes": "false", "state": self.sifre.state_uret(user_id)})

    async def kodu_bagla(self, user_id: str, kod: str) -> bool:
        """Yetki kodunu token'a çevirir; istenen kapsamlar verilmişse şifreli saklar."""
        try:
            r = await self.http.post(TOKEN_ADRESI, data={
                "code": kod, "client_id": self.ayar["GOOGLE_CLIENT_ID"], "client_secret": self.ayar["GOOGLE_CLIENT_SECRET"],
                "redirect_uri": self.ayar["GOOGLE_REDIRECT_URI"], "grant_type": "authorization_code"})
        except httpx.HTTPError:
            log.error("Google token isteği başarısız (ağ)")
            return False
        if r.status_code != 200:
            log.error("Google yetki kodu reddedildi (HTTP %s)", r.status_code)
            return False
        j = r.json()
        verilen = set((j.get("scope") or "").split())
        if not j.get("refresh_token") or not set(GOOGLE_KAPSAMLAR) <= verilen:
            log.error("Google bağlantısı eksik: refresh_token ya da kapsam yok")
            return False
        await self.db.google_baglanti_kaydet(user_id, self.sifre.sifrele(j["refresh_token"]), " ".join(sorted(verilen)))
        return True

    async def bagli_mi(self, user_id: str) -> bool:
        return await self.db.google_baglanti_getir(user_id) is not None

    async def ayril(self, user_id: str) -> None:
        satir = await self.db.google_baglanti_getir(user_id)
        if not satir:
            return
        try:   # Google tarafında da iptal et (en iyi çaba); hata olsa da yerel kayıt silinir
            await self.http.post(IPTAL_ADRESI, data={"token": self.sifre.coz(satir["refresh_token_sifreli"])})
        except Exception:
            log.warning("Google token iptali yapılamadı, yerel kayıt siliniyor")
        await self.db.google_baglanti_sil(user_id)

    # ------------------------------------------------------------ erişim token'ı
    async def _erisim_tokeni(self, user_id: str) -> str:
        satir = await self.db.google_baglanti_getir(user_id)
        if not satir:
            raise BaglantiYok()
        try:
            refresh = self.sifre.coz(satir["refresh_token_sifreli"])
        except ValueError:
            await self.db.google_baglanti_sil(user_id)
            raise BaglantiYok()
        try:
            r = await self.http.post(TOKEN_ADRESI, data={
                "client_id": self.ayar["GOOGLE_CLIENT_ID"], "client_secret": self.ayar["GOOGLE_CLIENT_SECRET"],
                "refresh_token": refresh, "grant_type": "refresh_token"})
        except httpx.HTTPError:
            raise GondermeHatasi()
        if r.status_code == 400 and r.json().get("error") == "invalid_grant":   # kullanıcı erişimi geri çekti
            await self.db.google_baglanti_sil(user_id)
            raise BaglantiYok()
        if r.status_code != 200:
            raise GondermeHatasi()
        return r.json()["access_token"]

    # ------------------------------------------------------------ gönderici (taslaklar.Gonderici)
    async def _google_istegi(self, user_id: str, yontem: str, adres: str, baslik: dict, *, json_govde=None, params=None):
        try:
            r = await self.http.request(yontem, adres, json=json_govde, params=params, headers=baslik)
        except httpx.HTTPError:
            raise GondermeHatasi()
        if r.status_code == 401 or (r.status_code == 403 and "insufficient" in r.text.lower()):
            await self.db.google_baglanti_sil(user_id)   # yetki geri çekilmiş ya da kapsam eksik: yeniden bağlansın
            raise BaglantiYok()
        if r.status_code >= 300:
            log.error("Google %s %s başarısız (HTTP %s)", yontem, adres.rsplit("/", 1)[-1], r.status_code)   # gövde loglanmaz
            raise GondermeHatasi()
        return r

    async def gonder(self, user_id: str, tur: str, icerik: dict) -> None:
        erisim = await self._erisim_tokeni(user_id)
        baslik = {"Authorization": f"Bearer {erisim}"}
        if tur == "mail":
            m = EmailMessage()
            m["To"] = ", ".join(icerik["alici"])
            m["Subject"] = icerik["konu"]
            m.set_content(icerik["govde"])
            await self._google_istegi(user_id, "POST", GMAIL_GONDER, baslik, json_govde={"raw": _b64(m.as_bytes())})
        elif tur == "takvim":
            olay = {"summary": icerik["baslik"],
                    "start": {"dateTime": icerik["baslangic"], "timeZone": TZ_AD},
                    "end": {"dateTime": icerik["bitis"], "timeZone": TZ_AD}}
            if icerik.get("yer"):
                olay["location"] = icerik["yer"]
            if icerik.get("aciklama"):
                olay["description"] = icerik["aciklama"]
            await self._google_istegi(user_id, "POST", TAKVIM_EKLE, baslik, json_govde=olay)
        elif tur == "ders_programi":
            await self._ders_programi(user_id, baslik, icerik)
        else:
            raise GondermeHatasi()

    async def _ders_programi(self, user_id: str, baslik: dict, icerik: dict) -> None:
        """Her ders için dönem sonuna kadar haftalık tekrarlı etkinlik açar. Daha önce eklenmiş ders atlanır (yinelenme yok)."""
        bas, bit = date.fromisoformat(icerik["baslangic_tarihi"]), date.fromisoformat(icerik["bitis_tarihi"])
        dk = icerik.get("hatirlatma_dk")
        for d in icerik["dersler"]:
            ilk = bas + timedelta(days=(int(d["gun"]) - bas.isoweekday()) % 7)
            if ilk > bit:
                continue
            anahtar = hashlib.sha256(f"{user_id}|{d['gun']}|{d['baslangic']}|{d['baslik']}".encode()).hexdigest()[:24]
            var = await self._google_istegi(user_id, "GET", TAKVIM_EKLE, baslik, params={
                "privateExtendedProperty": f"kampus_ders={anahtar}", "maxResults": 1, "fields": "items(id)"})
            if var.json().get("items"):
                continue
            olay = {"summary": d["baslik"],
                    "start": {"dateTime": f"{ilk.isoformat()}T{d['baslangic']}:00", "timeZone": TZ_AD},
                    "end": {"dateTime": f"{ilk.isoformat()}T{d['bitis']}:00", "timeZone": TZ_AD},
                    "recurrence": [f"RRULE:FREQ=WEEKLY;UNTIL={bit:%Y%m%d}T205959Z"],   # 23:59:59 Türkiye saati = 20:59:59Z
                    "extendedProperties": {"private": {"kampus_ders": anahtar}}}
            if d.get("yer"):
                olay["location"] = d["yer"]
            if dk is not None:
                olay["reminders"] = {"useDefault": False, "overrides": [{"method": "popup", "minutes": int(dk)}]}
            await self._google_istegi(user_id, "POST", TAKVIM_EKLE, baslik, json_govde=olay)


_SAYFA = """<!doctype html><html lang="tr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Akıllı Kampüs Asistanı</title><body style="font-family:system-ui,sans-serif;max-width:28rem;margin:4rem auto;padding:0 1rem;text-align:center">
<h2>{baslik}</h2><p>{metin}</p></body></html>"""


def _sayfa(baslik: str, metin: str, kod: int = 200) -> HTMLResponse:
    return HTMLResponse(_SAYFA.format(baslik=baslik, metin=metin), status_code=kod)


class BaglanOut(BaseModel):
    url: str


class DurumOut(BaseModel):
    yapilandirildi: bool
    bagli: bool


def router_olustur(get_db, get_user, get_servis) -> APIRouter:
    """get_servis(): GoogleServisi | None (Google ayarı yoksa None)."""
    r = APIRouter(prefix="/google", tags=["Google"])

    def _servis() -> GoogleServisi:
        s = get_servis()
        if s is None:
            raise HTTPException(503, "Google bağlantısı bu sunucuda yapılandırılmamış")
        return s

    @r.get("/durum", response_model=DurumOut, summary="Google hesabı bağlı mı?")
    async def durum(user: dict = Depends(get_user)):
        s = get_servis()
        return {"yapilandirildi": s is not None, "bagli": bool(s and await s.bagli_mi(user["id"]))}

    @r.get("/baglan", response_model=BaglanOut, summary="Google izin sayfasının adresi")
    async def baglan(user: dict = Depends(get_user)):
        """Dönen adresi tarayıcıda/WebView'da aç. Gmail'den yalnızca GÖNDERME ve takvime etkinlik EKLEME izni istenir."""
        return {"url": _servis().yetki_adresi(user["id"])}

    @r.get("/callback", include_in_schema=False)
    async def callback(code: str | None = Query(None), state: str | None = Query(None), error: str | None = Query(None)):
        s = get_servis()
        if s is None:
            return _sayfa("Bağlantı kurulamadı", "Sunucuda Google ayarı yok.", 503)
        if error or not code or not state:
            return _sayfa("Bağlantı iptal edildi", "Google hesabı bağlanmadı. Uygulamaya dönüp tekrar deneyebilirsin.", 400)
        uid = s.sifre.state_coz(state)
        if not uid:
            return _sayfa("Bağlantı süresi doldu", "Uygulamaya dönüp Google hesabını yeniden bağla.", 400)
        try:
            bagli = await s.kodu_bagla(uid, code)
        except Exception as e:   # çoğunlukla veritabanı: tablo yok / şema önbelleği eski / anahtar yetkisi
            ek = ""
            if isinstance(e, httpx.HTTPStatusError):
                ek = f" HTTP {e.response.status_code}: {e.response.text[:300]}"
            log.error("Google bağlantısı kaydedilemedi (%s).%s", type(e).__name__, ek)   # token/kod loglanmaz
            return _sayfa("Bağlantı kaydedilemedi", "Sunucu bağlantını kaydedemedi. Biraz sonra tekrar dene.", 500)
        if not bagli:
            return _sayfa("Bağlantı kurulamadı", "İstenen izinlerin ikisini de vermen gerekiyor. Uygulamadan tekrar dene.", 400)
        return _sayfa("Google hesabın bağlandı", "Uygulamaya dönebilirsin.")

    @r.post("/ayril", status_code=204, summary="Google bağlantısını kes")
    async def ayril(user: dict = Depends(get_user)):
        await _servis().ayril(user["id"])

    return r
