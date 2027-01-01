"""Supabase PostgREST istemcisi (service_role anahtarıyla, yalnızca backend)."""
from datetime import datetime, timezone

import httpx


class Db:
    def __init__(self, url, key, http=None):
        self.base = f"{url}/rest/v1"
        self.http = http or httpx.AsyncClient(timeout=15)
        self.headers = {"apikey": key, "Authorization": f"Bearer {key}"}

    async def _get(self, table, params):
        r = await self.http.get(f"{self.base}/{table}", params=params, headers=self.headers)
        r.raise_for_status()
        return r.json()

    async def schedule_today(self, gun):
        return await self._get("schedule_items",
                               {"gun": f"eq.{gun}", "select": "user_id,baslangic,bitis"})

    async def favorite_stops(self, user_ids):
        return await self._get("favorite_stops", {
            "user_id": f"in.({','.join(user_ids)})",
            "select": "user_id,durak_no,ad,bildirim_dk",
        })

    async def profiles(self, user_ids):
        """user_id -> {"kampus": ..., "bildirim_acik": ...}"""
        rows = await self._get("profiles", {
            "id": f"in.({','.join(user_ids)})", "select": "id,kampus,bildirim_acik"})
        return {r["id"]: {"kampus": r["kampus"], "bildirim_acik": r["bildirim_acik"]} for r in rows}

    async def campus_lines(self, campuses):
        """kampüs adı -> o kampüse hizmet veren hat_no kümesi (bizim tanımladığımız liste)."""
        quoted = ",".join('"' + c.replace('"', '\\"') + '"' for c in campuses)
        rows = await self._get("campus_lines", {"kampus": f"in.({quoted})", "select": "kampus,hat_no"})
        out = {}
        for r in rows:
            out.setdefault(r["kampus"], set()).add(r["hat_no"])
        return out

    async def recent_notifications(self, user_ids, since):
        """(user_id, durak_no) -> yakın zamanda bildirilen arac_no kümesi."""
        since_utc = since.astimezone(timezone.utc).isoformat()
        rows = await self._get("notifications", {
            "user_id": f"in.({','.join(user_ids)})",
            "created_at": f"gte.{since_utc}",
            "select": "user_id,durak_no,araclar",
        })
        out = {}
        for r in rows:
            kume = out.setdefault((r["user_id"], r["durak_no"]), set())
            kume.update(a["arac_no"] for a in (r.get("araclar") or []))
        return out

    async def insert_notification(self, n):
        """Bildirimi kaydeder, oluşan satırın id'sini döndürür."""
        r = await self.http.post(f"{self.base}/notifications", json=n,
                                 headers={**self.headers, "Prefer": "return=representation"})
        r.raise_for_status()
        rows = r.json()
        return rows[0]["id"] if rows else None

    async def mark_sent(self, notification_id, when=None):
        when = when or datetime.now(timezone.utc)
        r = await self.http.patch(f"{self.base}/notifications", params={"id": f"eq.{notification_id}"},
                                  json={"sent_at": when.astimezone(timezone.utc).isoformat()},
                                  headers=self.headers)
        r.raise_for_status()

    async def tokens_of(self, user_id):
        rows = await self._get("device_tokens", {"user_id": f"eq.{user_id}", "select": "token"})
        return [r["token"] for r in rows]

    async def upsert_device(self, user_id, token, platform):
        r = await self.http.post(
            f"{self.base}/device_tokens", params={"on_conflict": "token"},
            json={"user_id": user_id, "token": token, "platform": platform,
                  "last_seen": datetime.now(timezone.utc).isoformat()},
            headers={**self.headers, "Prefer": "resolution=merge-duplicates,return=minimal"})
        r.raise_for_status()

    async def delete_device(self, token, user_id=None):
        params = {"token": f"eq.{token}"}
        if user_id:  # istemciden gelen silmede yalnızca kendi cihazı
            params["user_id"] = f"eq.{user_id}"
        r = await self.http.delete(f"{self.base}/device_tokens", params=params, headers=self.headers)
        r.raise_for_status()


    # ---- Kullanıcıya dönük okumalar ----
    async def profile_of(self, user_id):
        rows = await self._get("profiles", {
            "id": f"eq.{user_id}", "select": "ad,rol,fakulte,kampus,bildirim_acik"})
        return rows[0] if rows else None

    async def favorite_stops_of(self, user_id):
        return await self._get("favorite_stops", {
            "user_id": f"eq.{user_id}", "select": "id,durak_no,ad,bildirim_dk", "order": "created_at.asc"})

    async def notifications_of(self, user_id, limit=20):
        return await self._get("notifications", {
            "user_id": f"eq.{user_id}", "order": "created_at.desc", "limit": str(limit),
            "select": "id,durak_no,mesaj,dakika,araclar,created_at,sent_at"})
        
    async def schedule_of(self, user_id, gun=None):
        """Kullanıcının ders programı (haftalık satırlar). gun verilirse yalnızca o gün (1=Pzt … 7=Paz)."""
        params = {"user_id": f"eq.{user_id}", "select": "id,gun,baslangic,bitis,baslik,yer",
                  "order": "gun.asc,baslangic.asc"}
        if gun is not None:
            params["gun"] = f"eq.{gun}"
        return await self._get("schedule_items", params)

    # ---- RAG ----
    @staticmethod
    def _vec(v):
        return v if isinstance(v, str) else "[" + ",".join(f"{x:.6f}" for x in v) + "]"

    async def get_document(self, kaynak_id):
        rows = await self._get("documents", {"kaynak_id": f"eq.{kaynak_id}", "select": "id,icerik_hash"})
        return rows[0] if rows else None

    async def upsert_document(self, doc):
        r = await self.http.post(f"{self.base}/documents", params={"on_conflict": "kaynak_id"}, json=doc,
                                 headers={**self.headers,
                                          "Prefer": "resolution=merge-duplicates,return=representation"})
        r.raise_for_status()
        return r.json()[0]["id"]

    async def delete_chunks(self, document_id):
        r = await self.http.delete(f"{self.base}/doc_chunks", params={"document_id": f"eq.{document_id}"},
                                   headers=self.headers)
        r.raise_for_status()

    async def insert_chunks(self, rows, batch=100):
        for i in range(0, len(rows), batch):
            r = await self.http.post(f"{self.base}/doc_chunks", json=rows[i:i + batch],
                                     headers={**self.headers, "Prefer": "return=minimal"})
            if r.status_code >= 400:   # gövde (PostgREST'in hata nedeni) kaybolmasın
                raise httpx.HTTPStatusError(f"{r.status_code}: {r.text[:300]}", request=r.request, response=r)

    async def match_chunks(self, embedding, k, rol, fakulte):
        r = await self.http.post(f"{self.base}/rpc/match_chunks", headers=self.headers, json={
            "query_embedding": self._vec(embedding), "match_count": k,
            "p_rol": rol, "p_fakulte": fakulte})
        r.raise_for_status()
        return r.json()

    async def user_scope(self, user_id):
        """Giriş yapmış kullanıcının (rol, fakülte) bilgisi; profil yoksa (None, None)."""
        rows = await self._get("profiles", {"id": f"eq.{user_id}", "select": "rol,fakulte"})
        return (rows[0]["rol"], rows[0]["fakulte"]) if rows else (None, None)

    # ---- Duyurular (documents tablosunda tur = 'duyuru') ----
    @staticmethod
    def _tirnak(v):
        """PostgREST filtre değerini çift tırnağa alır (boşluk, virgül, parantez güvenli)."""
        return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'

    @classmethod
    def erisim_filtresi(cls, rol, fakulte):
        """Kullanıcının görebileceği kayıtlar: roller boş ya da rolünü içerir; fakülte boş ya da kendi fakültesi.
        match_chunks'taki kuralın aynısı; rol/fakülte profilden gelir."""
        rol_f = "roller.eq.{}" + (f",roller.cs.{{{cls._tirnak(rol)}}}" if rol else "")
        fak_f = "fakulte.is.null" + (f",fakulte.eq.{cls._tirnak(fakulte)}" if fakulte else "")
        return f"(or({rol_f}),or({fak_f}))"

    async def list_documents(self, tur, rol, fakulte, limit, offset):
        return await self._get("documents", {
            "tur": f"eq.{tur}", "and": self.erisim_filtresi(rol, fakulte),
            "select": "id,baslik,kaynak_url,yayin_tarihi,updated_at",
            "order": "yayin_tarihi.desc.nullslast,updated_at.desc", "limit": limit, "offset": offset})

    async def first_chunks(self, document_ids):
        """{document_id: ilk parçanın metni}"""
        if not document_ids:
            return {}
        rows = await self._get("doc_chunks", {
            "document_id": "in.(" + ",".join(str(int(i)) for i in document_ids) + ")",
            "chunk_index": "eq.0", "select": "document_id,icerik"})
        return {r["document_id"]: r["icerik"] for r in rows}
    
    
    # ---- Mail ve takvim taslakları ----
    async def taslak_ekle(self, user_id, tur, icerik, gecerlilik):
        r = await self.http.post(f"{self.base}/eylem_taslaklari", headers={**self.headers, "Prefer": "return=representation"},
                                 json={"user_id": user_id, "tur": tur, "icerik": icerik, "gecerlilik": gecerlilik})
        r.raise_for_status()
        return r.json()[0]

    async def taslak_sayisi(self, user_id, since):
        """since'den bu yana oluşturulan taslak sayısı (en fazla 51'e kadar sayar)."""
        rows = await self._get("eylem_taslaklari", {"user_id": f"eq.{user_id}", "select": "id",
                                                    "olusturuldu": f"gte.{since.isoformat()}", "limit": "51"})
        return len(rows)

    async def taslaklar_of(self, user_id, durum=None, limit=20):
        params = {"user_id": f"eq.{user_id}", "order": "olusturuldu.desc", "limit": str(limit),
                  "select": "id,tur,icerik,durum,olusturuldu,gecerlilik,gonderildi"}
        if durum:
            params["durum"] = f"eq.{durum}"
        return await self._get("eylem_taslaklari", params)

    async def taslak_bul(self, user_id, taslak_id):
        rows = await self._get("eylem_taslaklari", {"id": f"eq.{taslak_id}", "user_id": f"eq.{user_id}",
                                                    "select": "id,tur,icerik,durum,olusturuldu,gecerlilik,gonderildi"})
        return rows[0] if rows else None

    async def taslak_durum_guncelle(self, user_id, taslak_id, yeni, onceki, gonderildi=None):
        """Yalnızca durum `onceki` ise ve taslak bu kullanıcınınsa günceller (atomik). Güncellenen satırı ya da None döner."""
        govde = {"durum": yeni}
        if gonderildi:
            govde["gonderildi"] = gonderildi
        r = await self.http.patch(f"{self.base}/eylem_taslaklari",
                                  params={"id": f"eq.{taslak_id}", "user_id": f"eq.{user_id}", "durum": f"eq.{onceki}"},
                                  json=govde, headers={**self.headers, "Prefer": "return=representation"})
        r.raise_for_status()
        rows = r.json()
        return rows[0] if rows else None

    # ---- Google bağlantıları (token şifreli; yalnızca service_role erişir) ----
    async def google_baglanti_kaydet(self, user_id, sifreli_token, kapsamlar):
        r = await self.http.post(f"{self.base}/google_hesap_baglantilari", params={"on_conflict": "user_id"},
                                 json={"user_id": user_id, "refresh_token_sifreli": sifreli_token, "kapsamlar": kapsamlar,
                                       "baglandi": datetime.now(timezone.utc).isoformat()},
                                 headers={**self.headers, "Prefer": "resolution=merge-duplicates"})
        r.raise_for_status()

    async def google_baglanti_getir(self, user_id):
        rows = await self._get("google_hesap_baglantilari", {"user_id": f"eq.{user_id}", "select": "refresh_token_sifreli,kapsamlar"})
        return rows[0] if rows else None

    async def google_baglanti_sil(self, user_id):
        r = await self.http.delete(f"{self.base}/google_hesap_baglantilari", params={"user_id": f"eq.{user_id}"}, headers=self.headers)
        r.raise_for_status()

    # ---- Takip edilen fakülteler ----
    async def fakulteler_of(self, user_id):
        rows = await self._get("kullanici_fakulteleri", {"user_id": f"eq.{user_id}", "select": "fakulte_kodu",
                                                        "order": "eklendi.asc"})
        return [r["fakulte_kodu"] for r in rows]

    async def fakulteleri_ayarla(self, user_id, kodlar):
        """Kullanıcının takip listesini verilen kümeyle değiştirir (yalnızca bu kullanıcının satırlarına dokunur)."""
        r = await self.http.delete(f"{self.base}/kullanici_fakulteleri", params={"user_id": f"eq.{user_id}"}, headers=self.headers)
        r.raise_for_status()
        if kodlar:
            r = await self.http.post(f"{self.base}/kullanici_fakulteleri", headers=self.headers,
                                     json=[{"user_id": user_id, "fakulte_kodu": k} for k in kodlar])
            r.raise_for_status()

    # ---- Duyuru akışı ----
    async def duyuru_kaynagi_var_mi(self, kaynak_kodu):
        rows = await self._get("duyuru_akisi", {"kaynak_kodu": f"eq.{kaynak_kodu}", "select": "url", "limit": "1"})
        return bool(rows)

    async def duyurulari_ekle(self, satirlar):
        """Yeni duyuruları ekler, YALNIZCA gerçekten eklenenleri döndürür (url zaten varsa atlanır)."""
        if not satirlar:
            return []
        r = await self.http.post(f"{self.base}/duyuru_akisi", params={"on_conflict": "url"}, json=satirlar,
                                 headers={**self.headers, "Prefer": "resolution=ignore-duplicates,return=representation"})
        r.raise_for_status()
        return r.json()

    async def fakulte_takipcileri(self, fakulte_kodu):
        rows = await self._get("kullanici_fakulteleri", {"fakulte_kodu": f"eq.{fakulte_kodu}", "select": "user_id"})
        return [r["user_id"] for r in rows]

    async def duyuru_akisi_of(self, kodlar, limit=30):
        """Takip edilen fakülte kodlarının son duyuruları. 'genel' kodu fakulte_kodu boş olan genel duyuruları kapsar."""
        if not kodlar:
            return []
        fak = [k for k in kodlar if k != "genel"]
        kosullar = []
        if fak:
            kosullar.append("fakulte_kodu.in.(" + ",".join(f'"{k}"' for k in fak) + ")")
        if "genel" in kodlar:
            kosullar.append("fakulte_kodu.is.null")
        return await self._get("duyuru_akisi", {"or": "(" + ",".join(kosullar) + ")", "order": "eklendi.desc", "limit": str(limit),
                                                "select": "url,kaynak_ad,fakulte_kodu,baslik,tarih,eklendi"})
