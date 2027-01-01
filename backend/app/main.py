import asyncio
import logging
import os
import re
import time
from datetime import datetime, timedelta
from collections import deque
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Literal

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field

from . import chat as chat_mod
from . import mcp_gomulu
from .rules import hat_uygun
from .auth import get_current_user, oauth2, password_login
from .config import (firebase_service_account_file, google_ayari, service_role_key, supabase_anon_key,
                     supabase_url)
from .db import Db
from .ego import EgoClient, EgoError
from .push import FcmSender, service_account_provider
from .rag.depo import DosyaDepo
from .rag.embeddings import make_embedder
from .rag.search import search as rag_search
from .schemas import (DuyuruOut, ArrivalsOut, ChatIn, ChatOut, HealthOut, NotificationOut, ProfileOut, ScheduleItemOut,
                      SearchOut, StopOut, TokenOut)
from .scheduler import TZ, safe_run
from .duyuru_izleyici import guvenli_izle as duyuru_izle
from .fakulteler import router_olustur as fakulte_router
from .google import GoogleServisi, router_olustur as google_router
from .taslaklar import router_olustur as taslak_router

VERSION = "0.4.0"

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("app")

STATIC = Path(__file__).parent / "static"
ego = EgoClient()
state = {"db": None, "rag": None, "push": None, "embedder": None, "scheduler": False, "gonderici": None, "google": None,
         "chat_model": None, "chat_mcp": None}   # chat_mcp: token -> MCP istemcisi (async bağlam yöneticisi)


_mcp_app = mcp_gomulu.yukle()   # MCP_GOMULU=1 ise gömülü MCP uygulaması, değilse None


@asynccontextmanager
async def lifespan(app):
    async with AsyncExitStack() as stack:
        if _mcp_app is not None:
            await stack.enter_async_context(_mcp_app.lifespan(app))
            log.info("MCP gömülü: %s", mcp_gomulu.adres())
        async with _asil_lifespan(app):
            yield


@asynccontextmanager
async def _asil_lifespan(app):
    sched = None
    url, key = supabase_url(), service_role_key()
    if url and key:
        state["db"] = db = Db(url, key)
        sa = firebase_service_account_file()
        if sa:
            try:
                project_id, provider = service_account_provider(sa)
                state["push"] = FcmSender(project_id, provider)
                log.info("Push açık (Firebase projesi: %s)", project_id)
            except Exception:
                log.exception("Firebase hizmet hesabı okunamadı, push kapalı")
        else:
            log.warning("FIREBASE_SERVICE_ACCOUNT_FILE yok: push kapalı, bildirimler yalnızca kaydedilir")
        gayar = google_ayari()
        if gayar:
            try:
                state["google"] = state["gonderici"] = GoogleServisi(db, gayar)
                log.info("Google bağlantısı açık (Gmail gönderme + Takvim etkinliği)")
            except Exception:
                log.exception("Google ayarı geçersiz (GOOGLE_TOKEN_KEY?), mail/takvim kapalı")
        else:
            log.warning("GOOGLE_* ayarları eksik: mail gönderme ve takvim ekleme kapalı")
        # RAG deposu: varsayılan olarak backend'in içindeki dosya (RAG_DEPO=supabase ile eski Supabase yolu)
        state["rag"] = db if os.environ.get("RAG_DEPO", "dosya") == "supabase" else DosyaDepo.yukle()
        state["embedder"] = make_embedder()
        if state["embedder"]:
            log.info("RAG araması açık (%s)", state["embedder"].model_id)
        else:
            log.warning("GEMINI_API_KEY / OPENAI_API_KEY yok: RAG araması kapalı")
        if os.environ.get("GEMINI_API_KEY"):
            try:
                state["chat_model"] = chat_mod.GeminiModel()
                state["chat_mcp"] = lambda token: chat_mod.McpAracIstemcisi(chat_mod.mcp_url(), token)
                log.info("Sohbet açık (MCP: %s)", chat_mod.mcp_url())
            except Exception:
                log.exception("Sohbet modeli başlatılamadı, /chat kapalı")
        else:
            log.warning("GEMINI_API_KEY yok: /chat kapalı")
        sched = AsyncIOScheduler(timezone=TZ)
        sched.add_job(safe_run, "interval", seconds=60, args=[db, ego, state["push"]],
                      max_instances=1, coalesce=True)
        sched.add_job(duyuru_izle, "interval", minutes=15, args=[db, state["push"]], max_instances=1, coalesce=True,
                      next_run_time=datetime.now(TZ) + timedelta(seconds=90))
        sched.start()
        state["scheduler"] = True
        log.info("Bildirim zamanlayıcısı başladı (60 sn aralık)")
    else:
        log.warning("SUPABASE_SERVICE_ROLE_KEY yok: bildirim zamanlayıcısı kapalı")
    yield
    if sched:
        sched.shutdown(wait=False)


DESCRIPTION = """
**Akıllı Kampüs Asistanı** backend'i. Ankara Üniversitesi öğrencileri ve personeli için canlı otobüs
bildirimleri ve okul dokümanlarında kaynaklı arama sunar.

### Bu sayfayı denemek için
1. Sağ üstteki **Authorize** düğmesine tıkla.
2. Supabase'teki **e-posta ve şifreni** gir (`username` alanına e-posta). Diğer alanlar boş kalabilir.
3. Bir uç noktayı aç, **Try it out** ve **Execute** de. Yanıtı ve örnek isteği hemen görürsün.

### Notlar
* Otobüs verisi EGO'nun **resmi olmayan** servisinden gelir. Aynı durak için 30 sn önbellek kullanılır.
* `Kullanıcı` altındaki uç noktalar giriş yapan kişinin kendi verisini döndürür.
* Bildirimleri bu API değil zamanlayıcı üretir; buradan yalnızca okunur.
"""

TAGS = [
    {"name": "Sistem", "description": "Sunucu durumu ve istemci ayarları. Giriş gerekmez."},
    {"name": "Kimlik", "description": "Giriş. Mobil uygulama Supabase ile doğrudan giriş yapar; bu uç nokta bu sayfadaki deneme içindir."},
    {"name": "Kullanıcı", "description": "Giriş yapan kullanıcının profili, favori durakları ve bildirimleri."},
    {"name": "Duraklar", "description": "Bir durağa yaklaşan canlı araçlar (EGO)."},
    {"name": "Cihazlar", "description": "Push bildirimi için telefonun FCM token'ının kaydı."},
    {"name": "Doküman arama", "description": "Okul dokümanlarında (yönetmelik, duyuru) kaynaklı arama. Rol ve fakülte profilden alınır."},
]

app = FastAPI(title="Akıllı Kampüs API", version=VERSION, description=DESCRIPTION,
              openapi_tags=TAGS, lifespan=lifespan)
if _mcp_app is not None:
    app.mount(mcp_gomulu.MOUNT, _mcp_app)


def _db():
    if not state["db"]:
        raise HTTPException(503, "Sunucu ayarı eksik (service_role anahtarı)")
    return state["db"]
app.include_router(taslak_router(_db, get_current_user, lambda: state["gonderici"]))
app.include_router(google_router(_db, get_current_user, lambda: state["google"]))
app.include_router(fakulte_router(_db, get_current_user))


def _rag():
    """RAG deposu (dosya ya da Supabase); kullanıcı/profil işleri yine _db() ile yapılır."""
    return state["rag"] or _db()


# ---------------------------------------------------------------- Sistem
@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/health", tags=["Sistem"], response_model=HealthOut, summary="Sunucu durumu")
def health():
    """Sunucu ayakta mı ve hangi bileşenler açık? Anahtarlar ya da gizli değerler gösterilmez."""
    return {"durum": "ok", "surum": VERSION, "ozellikler": {
        "veritabani": state["db"] is not None,
        "zamanlayici": state["scheduler"],
        "push": state["push"] is not None,
        "rag": state["embedder"] is not None,
    }}


@app.get("/config", tags=["Sistem"], summary="İstemci ayarları")
def config():
    """Mobil uygulamanın Supabase'e bağlanması için adres ve **anon** anahtar.

    Anon anahtar istemciye açık olacak şekilde tasarlanmıştır, yetki satır düzeyinde güvenlikle
    sağlanır. `service_role` anahtarı ve Firebase hizmet hesabı asla burada olmaz.
    """
    return {"supabase_url": supabase_url(), "supabase_anon_key": supabase_anon_key()}


# ---------------------------------------------------------------- Kimlik
@app.post("/auth/token", tags=["Kimlik"], response_model=TokenOut, summary="E-posta ve şifreyle giriş")
async def login(form: OAuth2PasswordRequestForm = Depends()):
    """Supabase hesabıyla giriş yapar ve erişim token'ı döndürür (`username` = e-posta)."""
    return {"access_token": await password_login(form.username, form.password), "token_type": "bearer"}


# ---------------------------------------------------------------- Kullanıcı
@app.get("/me", tags=["Kullanıcı"], response_model=ProfileOut, summary="Profilim")
async def me(user: dict = Depends(get_current_user)):
    """Adım, rolüm, fakültem, kampüsüm ve bildirim ayarım."""
    prof = await _db().profile_of(user["id"])
    if not prof:
        raise HTTPException(404, "Profil bulunamadı")
    return prof


@app.get("/me/stops", tags=["Kullanıcı"], response_model=list[StopOut],
         summary="Favori duraklarım ve canlı araçlar (filtrelenmiş)")
async def my_stops(tum_hatlar: bool = Query(False, description="true ise kampüs hat süzgeci uygulanmaz, durağa gelen tüm hatlar döner."),
                   user: dict = Depends(get_current_user)):
    """Favori duraklarım ve her durakta **yalnızca kampüsüme hizmet veren hatların** canlı araçları.

    Kampüsüm için hat listesi tanımlı değilse ya da `tum_hatlar=true` ise tüm araçlar gösterilir (`filtre_aktif: false`).
    """
    db = _db()
    stops, prof = await asyncio.gather(db.favorite_stops_of(user["id"]), db.profile_of(user["id"]))
    kampus = (prof or {}).get("kampus")
    hatlar = set() if tum_hatlar else ((await db.campus_lines([kampus])).get(kampus, set()) if kampus else set())

    async def one(s):
        try:
            arr = await ego.arrivals(s["durak_no"])
        except EgoError:
            return {**s, "canli": [], "filtre_aktif": bool(hatlar), "veri_alinamadi": True, "stale": False}
        canli = [v for v in arr["canli"] if hat_uygun(v["hat_no"], hatlar)] if hatlar else arr["canli"]
        return {**s, "canli": canli, "filtre_aktif": bool(hatlar), "veri_alinamadi": False,
                "stale": arr["stale"]}

    return await asyncio.gather(*(one(s) for s in stops))


@app.get("/me/notifications", tags=["Kullanıcı"], response_model=list[NotificationOut],
         summary="Son bildirimlerim")
async def my_notifications(limit: int = Query(20, ge=1, le=100, description="En fazla kaç bildirim"),
                           user: dict = Depends(get_current_user)):
    """Bana üretilen bildirimler, en yeniden eskiye. `sent_at` boşsa bildirim yalnızca kaydedilmiştir, push gitmemiştir."""
    return await _db().notifications_of(user["id"], limit)

@app.get("/me/schedule", tags=["Kullanıcı"], response_model=list[ScheduleItemOut], summary="Ders programım")
async def my_schedule(gun: int | None = Query(None, ge=1, le=7, description="1=Pazartesi … 7=Pazar. Boşsa tüm hafta."),
                      user: dict = Depends(get_current_user)):
    """Giriş yapan kullanıcının ders programı, gün ve başlangıç saatine göre sıralı. Yalnızca kendi satırları döner."""
    return await _db().schedule_of(user["id"], gun)


# ---------------------------------------------------------------- Duraklar
@app.get("/stops/{durak_no}/arrivals", tags=["Duraklar"], response_model=ArrivalsOut,
         summary="Bir durağa yaklaşan araçlar (ham)")
async def arrivals(durak_no: str, user: dict = Depends(get_current_user)):
    """Durağa yaklaşan **tüm** canlı araçlar ve tarife satırları, filtresiz.

    Kampüs hatlarına göre filtrelenmiş görünüm için `/me/stops` kullanılır.
    """
    if not re.fullmatch(r"\d{1,7}", durak_no):
        raise HTTPException(422, "Durak numarası yalnızca rakamlardan oluşmalı")
    try:
        return await ego.arrivals(durak_no)
    except EgoError:
        raise HTTPException(503, "EGO'dan veri alınamadı, resmi tarifeye bakınız")


# ---------------------------------------------------------------- Cihazlar
class DeviceIn(BaseModel):
    token: str = Field(min_length=20, max_length=4096, description="FCM cihaz token'ı")
    platform: Literal["android", "ios"] = "android"


@app.post("/devices", tags=["Cihazlar"], status_code=204, summary="Cihazımı kaydet")
async def register_device(body: DeviceIn, user: dict = Depends(get_current_user)):
    """Mobil uygulama, FCM cihaz token'ını giriş yaptıktan sonra buraya kaydeder."""
    await _db().upsert_device(user["id"], body.token, body.platform)


@app.delete("/devices/{token}", tags=["Cihazlar"], status_code=204, summary="Cihazımı kaldır")
async def unregister_device(token: str, user: dict = Depends(get_current_user)):
    """Çıkış yaparken cihazın bildirim almasını durdurur (yalnızca kendi cihazı)."""
    await _db().delete_device(token, user_id=user["id"])


# ---------------------------------------------------------------- Doküman arama
@app.get("/rag/search", tags=["Doküman arama"], response_model=SearchOut, summary="Dokümanlarda ara")
async def rag_search_endpoint(q: str = Query(min_length=2, max_length=500, description="Soru ya da arama metni"),
                              k: int = Query(5, ge=1, le=10, description="Kaç parça döndürülsün"),
                              user: dict = Depends(get_current_user)):
    """Okul dokümanlarında arama. Rol ve fakülte **profilimden** alınır, istemciden gönderilemez."""
    db = _db()
    if not state["embedder"]:
        raise HTTPException(503, "RAG ayarı eksik (GEMINI_API_KEY ya da OPENAI_API_KEY)")
    rol, fakulte = await db.user_scope(user["id"])
    try:
        return {"sonuclar": await rag_search(_rag(), state["embedder"], q, rol, fakulte, k)}
    except Exception:
        log.exception("RAG araması başarısız")
        raise HTTPException(503, "Arama şu an yapılamıyor")


# ---------------------------------------------------------------- Duyurular
def ozet_uret(icerik: str, baslik: str, n: int = 200) -> str:
    """İlk parçadan başlık ve 'Yayın tarihi' satırlarını atıp kısa özet çıkarır."""
    satirlar = [l.strip() for l in (icerik or "").splitlines() if l.strip()]
    satirlar = [l for l in satirlar if l != baslik and not l.startswith("Yayın tarihi:") and not l.endswith(baslik)]
    metin = " ".join(satirlar)
    return metin if len(metin) <= n else metin[:n].rsplit(" ", 1)[0] + "…"


@app.get("/duyurular", tags=["Duyurular"], response_model=list[DuyuruOut], summary="Duyurular")
async def duyurular(limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0, le=1000),
                    user: dict = Depends(get_current_user)):
    """Okul duyuruları, en yenisi üstte. Rol ve fakülte **profilimden** alınır (istemciden gönderilemez).
    Kaynak, RAG'a yüklenen `duyuru` belgeleridir; aynı duyuru hem burada hem asistanın cevabında görünür."""
    db = _db()
    rol, fakulte = await db.user_scope(user["id"])
    try:
        rag = _rag()
        belgeler = await rag.list_documents("duyuru", rol, fakulte, limit, offset)
        ilk = await rag.first_chunks([b["id"] for b in belgeler])
    except Exception:
        log.exception("Duyurular okunamadı")
        raise HTTPException(503, "Duyurular şu an alınamıyor")
    return [{"id": b["id"], "baslik": b["baslik"], "tarih": b.get("yayin_tarihi"),
             "ozet": ozet_uret(ilk.get(b["id"], ""), b["baslik"]), "kaynak_url": b.get("kaynak_url")}
            for b in belgeler]


# ---------------------------------------------------------------- Sohbet
CHAT_ZAMAN_ASIMI_SN = 60
# Kullanıcı başına sohbet sınırı (Gemini kotasını korur). Süreç içi sayaç: tek süreç (--workers yok) varsayımıyla çalışır.
CHAT_LIMIT = int(os.environ.get("CHAT_LIMIT", "20"))               # pencere başına istek
CHAT_PENCERE_SN = int(os.environ.get("CHAT_PENCERE_SN", "600"))   # pencere uzunluğu (10 dk)
_chat_kayit: dict[str, deque] = {}


def _chat_siniri_asildi(kullanici_id: str) -> int:
    """Sınır aşıldıysa kaç saniye sonra tekrar denenebileceğini, aşılmadıysa 0 döndürür ve isteği sayar."""
    simdi = time.monotonic()
    q = _chat_kayit.setdefault(kullanici_id, deque())
    while q and simdi - q[0] >= CHAT_PENCERE_SN:
        q.popleft()
    if len(q) >= CHAT_LIMIT:
        return max(1, int(CHAT_PENCERE_SN - (simdi - q[0])))
    q.append(simdi)
    return 0


@app.post("/chat", tags=["Sohbet"], response_model=ChatOut, summary="Asistanla sohbet")
async def chat_endpoint(body: ChatIn, user: dict = Depends(get_current_user), token: str | None = Depends(oauth2)):
    """Asistana bir mesaj gönderir; asistan, **kullanıcının kendi yetkisiyle** MCP araçlarını (profil, ders programı,
    duraklar, bildirimler, doküman arama) çağırıp cevap üretir.

    Sohbet geçmişi istemcide tutulur: önceki turları `gecmis` ile geri gönderin (en fazla 20 tur, yalnızca metin).
    `araclar`, cevap için hangi araçların çağrıldığını söyler (arayüzde "Ders programına baktım" gibi gösterilebilir).
    `kaynaklar`, doküman aramasından gelen kaynaklardır (baslik, madde, kaynak_url, dusuk_guven; en fazla 3).
    """
    model, mcp_fabrikasi = state["chat_model"], state["chat_mcp"]
    if not model or not mcp_fabrikasi:
        raise HTTPException(503, "Sohbet ayarı eksik (GEMINI_API_KEY)")
    bekle = _chat_siniri_asildi(user["id"])
    if bekle:
        raise HTTPException(429, "Çok fazla istek gönderdin, biraz sonra tekrar dene", headers={"Retry-After": str(bekle)})
    cagrilan: list[str] = []
    kaynaklar: list[dict] = []

    async def calistir():
        async with mcp_fabrikasi(token) as mcp:
            araclar = chat_mod.deklarasyonlar(await mcp.araclar())
            gecmis = chat_mod.gecmisi_cevir([t.model_dump() for t in body.gecmis])
            return await chat_mod.cevapla(body.mesaj, gecmis, model, mcp, araclar,
                                          olay=lambda ad, args: cagrilan.append(ad) if ad not in cagrilan else None,
                                          sonuc_olay=lambda ad, sonuc: chat_mod.kaynaklari_topla(kaynaklar, ad, sonuc))

    try:
        cevap = await asyncio.wait_for(calistir(), CHAT_ZAMAN_ASIMI_SN)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Asistan zamanında cevap veremedi")
    except Exception:
        log.exception("Sohbet başarısız")       # token günlüğe girmez
        raise HTTPException(503, "Asistana şu an ulaşılamıyor")
    return {"cevap": cevap, "araclar": cagrilan, "kaynaklar": kaynaklar}
