"""Fakülte listesi ve kullanıcının takip ettiği fakülteler.

Liste `data/fakulteler.json` dosyasındadır (adres uydurulmaz: doğrulanmamış adresler null). Takip listesi, duyuru
bildirimleri ve uygulamadaki fakülte kısayolları için kullanılır.
"""
import json
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

DOSYA = Path(__file__).resolve().parent.parent / "data" / "fakulteler.json"
MAX_TAKIP = 5


@lru_cache
def liste() -> tuple[dict, ...]:
    return tuple(json.loads(DOSYA.read_text(encoding="utf-8"))["fakulteler"])


def kodlar() -> set[str]:
    return {f["kod"] for f in liste()}


class BolumOut(BaseModel):
    ad: str
    url: str | None = None


class FakulteOut(BaseModel):
    kod: str = Field(examples=["muhendislik"])
    ad: str = Field(examples=["Mühendislik Fakültesi"])
    url: str | None = Field(None, description="Resmî web sayfası; null ise henüz tanımlı değil.")
    bolumler: list[BolumOut] = []
    takip: bool = Field(False, description="Kullanıcı bu fakülteyi takip ediyor mu (giriş yapılmışsa).")


class DuyuruOut(BaseModel):
    baslik: str
    url: str
    kaynak_ad: str
    fakulte_kodu: str | None = None
    tarih: str | None = None
    eklendi: str


class TakipIn(BaseModel):
    fakulteler: list[str] = Field(max_length=MAX_TAKIP, description=f"Takip edilecek fakülte kodları (en fazla {MAX_TAKIP}); boş liste hepsini bırakır.")

    @field_validator("fakulteler")
    @classmethod
    def _gecerli(cls, v):
        bilinmeyen = [k for k in v if k not in kodlar()]
        if bilinmeyen:
            raise ValueError(f"Bilinmeyen fakülte kodu: {bilinmeyen[0][:40]}")
        return list(dict.fromkeys(v))   # yinelenenleri at, sırayı koru


def router_olustur(get_db, get_user) -> APIRouter:
    r = APIRouter(tags=["Fakülteler"])

    def _cikti(takip: set[str]):
        return [{**f, "bolumler": f.get("bolumler", []), "takip": f["kod"] in takip} for f in liste()]

    @r.get("/fakulteler", response_model=list[FakulteOut], summary="Fakülte listesi (giriş gerekmez, takip alanı false)")
    async def fakulteler():
        return _cikti(set())

    @r.get("/me/fakulteler", response_model=list[FakulteOut], summary="Fakülte listesi ve benim takip ettiklerim")
    async def benim(user: dict = Depends(get_user)):
        return _cikti(set(await get_db().fakulteler_of(user["id"])))

    @r.put("/me/fakulteler", response_model=list[FakulteOut], summary="Takip ettiğim fakülteleri ayarla")
    async def ayarla(body: TakipIn, user: dict = Depends(get_user)):
        await get_db().fakulteleri_ayarla(user["id"], body.fakulteler)
        return _cikti(set(body.fakulteler))

    @r.get("/me/duyuru-akisi", response_model=list[DuyuruOut], summary="Takip ettiğim fakültelerin son duyuruları")
    async def duyuru_akisi(limit: int = Query(30, ge=1, le=100), user: dict = Depends(get_user)):
        """Takip ettiğin fakültelerin (ve 'genel' seçiliyse genel duyuruların) son duyuruları: başlık ve bağlantı.
        Bağlantıyı uygulama harici tarayıcıda açar; duyuru içeriği sunucuda saklanmaz."""
        db = get_db()
        takip = await db.fakulteler_of(user["id"])
        return await db.duyuru_akisi_of(takip, limit)

    return r
