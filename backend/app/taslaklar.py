"""Mail ve takvim taslakları (model taslak hazırlar, KULLANICI uygulamada onaylar).

Güvenlik tasarımı:
- Model/MCP yalnızca taslak OLUŞTURUR. Gönderme `POST /me/taslaklar/{id}/onayla` ile, uygulamadaki onay
  düğmesinden gelir ve burada bir `gonderici` (mail/takvim sağlayıcısı) bağlı değilse reddedilir.
- Taslak yalnızca sahibine görünür, 24 saat geçerlidir, günlük sayısı sınırlıdır.
- Onay atomiktir: aynı taslak iki kez gönderilemez.
"""
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Protocol
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator

log = logging.getLogger("taslaklar")
TZ = ZoneInfo("Europe/Istanbul")
GUNLUK_TASLAK_SINIRI = 20
GECERLILIK = timedelta(hours=24)
MAX_ETKINLIK_SURESI = timedelta(hours=24)
EPOSTA = re.compile(r"^[^@\s<>,;()\[\]]{1,64}@[^@\s<>,;()\[\]]+\.[^@\s<>,;()\[\]]{2,}$")


def _simdi() -> datetime:
    return datetime.now(TZ)


class GondermeHatasi(Exception):
    """Sağlayıcı gönderemedi (kullanıcıya ayrıntı verilmez)."""


class BaglantiYok(GondermeHatasi):
    """Kullanıcının Google hesabı bağlı değil ya da bağlantı iptal edilmiş: taslak korunur, 412 döner."""


IZINLI_ALAN = "ankara.edu.tr"


def sadece_kurum() -> bool:
    """Varsayılan: her adrese taslak hazırlanabilir (gönderme yine kullanıcı onayıyla). TASLAK_SADECE_KURUM=1 ile yalnızca ankara.edu.tr."""
    return os.environ.get("TASLAK_SADECE_KURUM", "").strip() == "1"


def alan_izinli(adres: str) -> bool:
    alan = adres.rsplit("@", 1)[-1]
    return alan == IZINLI_ALAN or alan.endswith("." + IZINLI_ALAN)


class Gonderici(Protocol):
    async def gonder(self, user_id: str, tur: str, icerik: dict) -> None: ...


def _tek_satir(v: str, ad: str) -> str:
    v = v.strip()
    if "\n" in v or "\r" in v:
        raise ValueError(f"{ad} tek satır olmalı")
    return v


class MailIn(BaseModel):
    alici: list[str] = Field(min_length=1, max_length=5, description="1-5 e-posta adresi")
    konu: str = Field(min_length=1, max_length=200)
    govde: str = Field(min_length=1, max_length=5000)

    @field_validator("alici")
    @classmethod
    def _alici(cls, v):
        temiz = []
        for a in v:
            a = a.strip().lower()
            if len(a) > 254 or not EPOSTA.match(a):
                raise ValueError(f"Geçersiz e-posta adresi: {a[:60]}")
            if sadece_kurum() and not alan_izinli(a):
                raise ValueError(f"Bu sunucuda yalnızca @{IZINLI_ALAN} adreslerine mail gönderilebilir: {a[:60]}")
            if a not in temiz:
                temiz.append(a)
        return temiz

    @field_validator("konu")
    @classmethod
    def _konu(cls, v):
        v = _tek_satir(v, "Konu")
        if not v:
            raise ValueError("Konu boş olamaz")
        return v

    @field_validator("govde")
    @classmethod
    def _govde(cls, v):
        if not v.strip():
            raise ValueError("Mail metni boş olamaz")
        return v.strip()


class TakvimIn(BaseModel):
    baslik: str = Field(min_length=1, max_length=200)
    baslangic: datetime = Field(description="ISO biçimi, saat dilimi yoksa Türkiye saati sayılır")
    bitis: datetime
    yer: str | None = Field(None, max_length=200)
    aciklama: str | None = Field(None, max_length=2000)

    @field_validator("baslik")
    @classmethod
    def _baslik(cls, v):
        v = _tek_satir(v, "Başlık")
        if not v:
            raise ValueError("Başlık boş olamaz")
        return v

    @model_validator(mode="after")
    def _zamanlar(self):
        b = self.baslangic if self.baslangic.tzinfo else self.baslangic.replace(tzinfo=TZ)
        e = self.bitis if self.bitis.tzinfo else self.bitis.replace(tzinfo=TZ)
        self.baslangic, self.bitis = b.astimezone(TZ), e.astimezone(TZ)
        if self.bitis <= self.baslangic:
            raise ValueError("Bitiş, başlangıçtan sonra olmalı")
        if self.bitis - self.baslangic > MAX_ETKINLIK_SURESI:
            raise ValueError("Etkinlik en fazla 24 saat olabilir")
        if self.baslangic < _simdi() - timedelta(minutes=5):
            raise ValueError("Başlangıç geçmişte olamaz")
        return self


MAX_DERS = 40
MAX_DONEM = timedelta(days=200)


class DersProgramiIn(BaseModel):
    """Ders programını takvime haftalık tekrarla ekleme isteği. Ders listesini SUNUCU kullanıcının kendi programından alır."""
    bitis_tarihi: date = Field(description="Dönem sonu (bu güne kadar her hafta tekrarlanır), örn. 2027-01-22")
    baslangic_tarihi: date | None = Field(None, description="Boşsa bugün. İlk haftanın dersleri bu tarihten itibaren eklenir.")
    hatirlatma_dk: int | None = Field(None, ge=0, le=1440, description="Dersten kaç dk önce takvim hatırlatması (boşsa varsayılan)")

    @model_validator(mode="after")
    def _donem(self):
        bas = self.baslangic_tarihi or _simdi().date()
        if self.bitis_tarihi < bas:
            raise ValueError("Bitiş tarihi başlangıçtan önce olamaz")
        if self.bitis_tarihi - bas > MAX_DONEM:
            raise ValueError("Dönem en fazla 200 gün olabilir")
        self.baslangic_tarihi = bas
        return self


def _saat(v) -> str:
    return str(v)[:5]


class TaslakOut(BaseModel):
    id: int
    tur: Literal["mail", "takvim", "ders_programi"]
    icerik: dict
    durum: str = Field(description="taslak, onaylandi, gonderildi, iptal, hata")
    olusturuldu: str
    gecerlilik: str
    gonderildi: str | None = None


def _sec(row: dict) -> dict:
    return {k: row.get(k) for k in ("id", "tur", "icerik", "durum", "olusturuldu", "gecerlilik", "gonderildi")}


def _gecmis_mi(iso: str) -> bool:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")) < datetime.now(timezone.utc)


def router_olustur(get_db, get_user, get_gonderici) -> APIRouter:
    """get_db(): Db, get_user: FastAPI bağımlılığı, get_gonderici(): Gonderici | None."""
    r = APIRouter(prefix="/me/taslaklar", tags=["Taslaklar"])

    async def _kaydet(user, tur: str, icerik: dict):
        db = get_db()
        bugun = _simdi().replace(hour=0, minute=0, second=0, microsecond=0)
        if await db.taslak_sayisi(user["id"], bugun) >= GUNLUK_TASLAK_SINIRI:
            raise HTTPException(429, "Günlük taslak sınırına ulaşıldı")
        return _sec(await db.taslak_ekle(user["id"], tur, icerik, (_simdi() + GECERLILIK).isoformat()))

    @r.post("/mail", response_model=TaslakOut, status_code=201, summary="Mail taslağı oluştur")
    async def mail_taslagi(body: MailIn, user: dict = Depends(get_user)):
        """Mail taslağı kaydeder. **Hiçbir şey göndermez**; gönderme `/onayla` ile ve kullanıcı onayıyla olur."""
        return await _kaydet(user, "mail", body.model_dump())

    @r.post("/takvim", response_model=TaslakOut, status_code=201, summary="Takvim etkinliği taslağı oluştur")
    async def takvim_taslagi(body: TakvimIn, user: dict = Depends(get_user)):
        """Etkinlik taslağı kaydeder. **Takvime eklemez**; ekleme `/onayla` ile ve kullanıcı onayıyla olur."""
        icerik = body.model_dump(mode="json")
        return await _kaydet(user, "takvim", icerik)

    @r.post("/ders-programi", response_model=TaslakOut, status_code=201,
            summary="Ders programını takvime ekleme taslağı oluştur")
    async def ders_programi_taslagi(body: DersProgramiIn, user: dict = Depends(get_user)):
        """Kullanıcının kayıtlı ders programından, dönem boyunca haftalık tekrarlı etkinlikler için TASLAK hazırlar.
        **Takvime eklemez**; ekleme `/onayla` ile ve kullanıcı onayıyla olur. Ders listesi sunucuda kullanıcının kendi
        programından alınır (istemci/model ders listesi gönderemez)."""
        satirlar = await get_db().schedule_of(user["id"])
        if not satirlar:
            raise HTTPException(422, "Kayıtlı ders programı yok")
        if len(satirlar) > MAX_DERS:
            raise HTTPException(422, f"Ders programı en fazla {MAX_DERS} satır olabilir")
        icerik = {"baslangic_tarihi": body.baslangic_tarihi.isoformat(), "bitis_tarihi": body.bitis_tarihi.isoformat(),
                  "hatirlatma_dk": body.hatirlatma_dk,
                  "dersler": [{"gun": int(d["gun"]), "baslangic": _saat(d["baslangic"]), "bitis": _saat(d["bitis"]),
                               "baslik": str(d["baslik"])[:200], "yer": (str(d["yer"])[:200] if d.get("yer") else None)}
                              for d in satirlar]}
        return await _kaydet(user, "ders_programi", icerik)

    @r.get("", response_model=list[TaslakOut], summary="Taslaklarım")
    async def taslaklarim(durum: str | None = Query(None, pattern="^(taslak|onaylandi|gonderildi|iptal|hata)$"),
                          limit: int = Query(20, ge=1, le=50), user: dict = Depends(get_user)):
        return [_sec(t) for t in await get_db().taslaklar_of(user["id"], durum, limit)]

    @r.delete("/{taslak_id}", status_code=204, summary="Taslağı iptal et")
    async def iptal(taslak_id: int, user: dict = Depends(get_user)):
        db = get_db()
        if not await db.taslak_bul(user["id"], taslak_id):
            raise HTTPException(404, "Taslak bulunamadı")
        if not await db.taslak_durum_guncelle(user["id"], taslak_id, "iptal", onceki="taslak"):
            raise HTTPException(409, "Taslak artık iptal edilemez")

    @r.post("/{taslak_id}/onayla", response_model=TaslakOut, summary="Taslağı onayla ve gönder (kullanıcı eylemi)")
    async def onayla(taslak_id: int, user: dict = Depends(get_user)):
        """Uygulamadaki **Gönder** düğmesi buraya gelir. Model bu ucu çağıramaz (MCP'de karşılığı yok)."""
        gonderici = get_gonderici()
        if gonderici is None:
            raise HTTPException(503, "Mail ve takvim sağlayıcısı bağlı değil")
        db = get_db()
        uid = user["id"]
        t = await db.taslak_bul(uid, taslak_id)
        if not t:
            raise HTTPException(404, "Taslak bulunamadı")
        if t["durum"] != "taslak":
            raise HTTPException(409, "Taslak zaten işlendi")
        if _gecmis_mi(t["gecerlilik"]):
            raise HTTPException(410, "Taslağın süresi dolmuş")
        if not await db.taslak_durum_guncelle(uid, taslak_id, "onaylandi", onceki="taslak"):
            raise HTTPException(409, "Taslak zaten işlendi")  # yarış: başka istek önce davrandı
        try:
            await gonderici.gonder(uid, t["tur"], t["icerik"])
        except BaglantiYok:
            # Hiçbir şey gönderilmedi: taslak yeniden onaylanabilsin (kullanıcı Google'ı bağlayıp tekrar dener)
            await db.taslak_durum_guncelle(uid, taslak_id, "taslak", onceki="onaylandi")
            raise HTTPException(412, "Google hesabı bağlı değil ya da bağlantının süresi dolmuş")
        except Exception as e:   # beklenmeyen hata da taslağı 'onaylandi'da bırakmamalı
            log.error("Taslak gönderilemedi (id=%s, tür=%s, hata=%s)", taslak_id, t["tur"], type(e).__name__)
            await db.taslak_durum_guncelle(uid, taslak_id, "hata", onceki="onaylandi")
            raise HTTPException(502, "Gönderilemedi, daha sonra tekrar dene")
        yeni = await db.taslak_durum_guncelle(uid, taslak_id, "gonderildi", onceki="onaylandi",
                                              gonderildi=datetime.now(timezone.utc).isoformat())
        return _sec(yeni or {**t, "durum": "gonderildi"})

    return r
