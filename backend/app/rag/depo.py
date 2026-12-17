"""RAG deposu: parçalar ve vektörler backend'in içinde bir klasörde durur (Supabase'e gerek yok).

Supabase'teki `documents` + `doc_chunks` + `match_chunks` işini yapar; aynı yöntem adlarına ve aynı erişim kuralına sahiptir,
bu yüzden `search`, `ingest_source`, `liste_yukle` vb. değişmeden çalışır.

Dosyalar (varsayılan backend/data/rag_indeks/):
  indeks.json.gz  belgeler + parça metinleri/meta
  vektorler.npy   float16, parça başına bir satır (dosya boyutunu yarıya indirir; kosinüs skoru için yeterince hassas)

Erişim kuralı (match_chunks ile aynı): bir parça, rolü boşsa ya da kullanıcının rolünü içeriyorsa VE fakültesi boşsa ya da
kullanıcının fakültesiyse görünür. Profil yoksa (rol/fakülte None) yalnızca herkese açık parçalar görünür.
Süreç içi, tek iş parçacıklı kullanım varsayılır (tek uvicorn süreci).
"""
import atexit
import gzip
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

log = logging.getLogger("rag.depo")
VARSAYILAN_KLASOR = Path(__file__).resolve().parents[2] / "data" / "rag_indeks"
MAX_SONUC = 20            # match_chunks'ın üst sınırıyla aynı
OTOMATIK_KAYIT_ARALIGI = 50   # bu kadar belge yazıldıktan sonra diske kaydet (uzun yüklemede ilerleme kaybolmasın)


def gorunur(roller, fakulte_parca, rol, fakulte) -> bool:
    roller = roller or []
    rol_ok = not roller or (rol is not None and rol in roller)
    fak_ok = fakulte_parca is None or (fakulte is not None and fakulte_parca == fakulte)
    return rol_ok and fak_ok


def _vektor(v) -> np.ndarray:
    if isinstance(v, str):          # PostgREST/ingest: "[0.1,0.2,...]"
        v = v.strip()[1:-1].split(",")
    return np.asarray(v, dtype=np.float32)


class DosyaDepo:
    def __init__(self, klasor=None):
        self.klasor = Path(klasor) if klasor else None
        self.belgeler: dict[int, dict] = {}
        self._kaynak: dict[str, int] = {}
        self.parcalar: list[dict] = []
        self._vek: list[np.ndarray] = []
        self._sonraki_id = 1
        self._mat = None            # normalize edilmiş float32 matris (arama önbelleği)
        self._kirli = False
        self._yazilan = 0
        if self.klasor:
            atexit.register(self.kaydet)

    # ------------------------------------------------------------ yükleme / kaydetme
    @classmethod
    def yukle(cls, klasor=None):
        d = cls(klasor or os.environ.get("RAG_DEPO_KLASOR") or VARSAYILAN_KLASOR)
        yol, vyol = d.klasor / "indeks.json.gz", d.klasor / "vektorler.npy"
        if not yol.exists() or not vyol.exists():
            log.warning("RAG deposu boş (%s yok): arama sonuç döndürmez", yol)
            return d
        with gzip.open(yol, "rt", encoding="utf-8") as f:
            veri = json.load(f)
        mat = np.load(vyol)
        if len(mat) != len(veri["parcalar"]):
            raise RuntimeError(f"RAG deposu bozuk: {len(veri['parcalar'])} parça, {len(mat)} vektör")
        d.belgeler = {b["id"]: b for b in veri["belgeler"]}
        d._kaynak = {b["kaynak_id"]: b["id"] for b in veri["belgeler"]}
        d.parcalar = veri["parcalar"]
        d._vek = list(mat)
        d._sonraki_id = veri.get("sonraki_id", max(d.belgeler, default=0) + 1)
        log.info("RAG deposu yüklendi: %d belge, %d parça", len(d.belgeler), len(d.parcalar))
        return d

    def kaydet(self):
        if not self.klasor or not self._kirli:
            return
        self.klasor.mkdir(parents=True, exist_ok=True)
        veri = {"surum": 1, "sonraki_id": self._sonraki_id, "belgeler": list(self.belgeler.values()), "parcalar": self.parcalar}
        gecici = self.klasor / "indeks.json.gz.tmp"
        with gzip.open(gecici, "wt", encoding="utf-8", compresslevel=6) as f:
            json.dump(veri, f, ensure_ascii=False)
        vgecici = self.klasor / "vektorler.tmp.npy"
        np.save(vgecici, np.vstack(self._vek).astype(np.float16) if self._vek else np.zeros((0, 0), np.float16))
        os.replace(gecici, self.klasor / "indeks.json.gz")      # önce metin, sonra vektör: ikisi birden değişmeden yükleme yapılmaz
        os.replace(vgecici, self.klasor / "vektorler.npy")
        self._kirli = False
        log.info("RAG deposu kaydedildi: %d belge, %d parça", len(self.belgeler), len(self.parcalar))

    def istatistik(self) -> dict:
        return {"belge": len(self.belgeler), "parca": len(self.parcalar)}

    # ------------------------------------------------------------ yazma (ingest sözleşmesi)
    async def get_document(self, kaynak_id):
        i = self._kaynak.get(kaynak_id)
        return {"id": i, "icerik_hash": self.belgeler[i].get("icerik_hash")} if i else None

    async def upsert_document(self, doc):
        i = self._kaynak.get(doc["kaynak_id"])
        if i is None:
            i = self._sonraki_id
            self._sonraki_id += 1
            self._kaynak[doc["kaynak_id"]] = i
        self.belgeler[i] = {**self.belgeler.get(i, {}), **doc, "id": i,
                            "updated_at": datetime.now(timezone.utc).isoformat()}
        self._kirli = True
        return i

    def belge_ekle(self, belge: dict):
        """Dışarıdan (Supabase aktarımı) kimliğiyle birlikte belge ekler."""
        self.belgeler[belge["id"]] = belge
        self._kaynak[belge["kaynak_id"]] = belge["id"]
        self._sonraki_id = max(self._sonraki_id, belge["id"] + 1)
        self._kirli = True

    async def delete_chunks(self, document_id):
        tut = [i for i, p in enumerate(self.parcalar) if p["document_id"] != document_id]
        if len(tut) != len(self.parcalar):
            self.parcalar = [self.parcalar[i] for i in tut]
            self._vek = [self._vek[i] for i in tut]
            self._mat, self._kirli = None, True

    async def insert_chunks(self, rows):
        for r in rows:
            self.parcalar.append({
                "document_id": r["document_id"], "chunk_index": r["chunk_index"], "madde": r.get("madde"),
                "icerik": r["icerik"], "baslik": r.get("baslik"), "kaynak_url": r.get("kaynak_url"),
                "roller": r.get("roller") or [], "fakulte": r.get("fakulte")})
            self._vek.append(_vektor(r["embedding"]))
        self._mat, self._kirli = None, True
        self._yazilan += 1
        if self.klasor and self._yazilan % OTOMATIK_KAYIT_ARALIGI == 0:
            self.kaydet()

    # ------------------------------------------------------------ okuma
    def _matris(self):
        if self._mat is None:
            m = np.vstack(self._vek).astype(np.float32) if self._vek else np.zeros((0, 1), np.float32)
            n = np.linalg.norm(m, axis=1, keepdims=True)
            self._mat = m / np.where(n == 0, 1, n)
        return self._mat

    async def match_chunks(self, embedding, k, rol, fakulte):
        if not self.parcalar:
            return []
        q = _vektor(embedding)
        m = self._matris()
        if m.shape[1] != len(q):
            raise ValueError(f"Vektör boyutu uyuşmuyor: depo {m.shape[1]}, sorgu {len(q)}")
        skor = m @ (q / (np.linalg.norm(q) or 1.0))
        uygun = np.array([gorunur(p["roller"], p["fakulte"], rol, fakulte) for p in self.parcalar])
        skor = np.where(uygun, skor, -np.inf)
        k = max(1, min(int(k), MAX_SONUC, int(uygun.sum()) or 1))
        en = np.argsort(-skor)[:k]
        return [{**{a: self.parcalar[i].get(a) for a in ("document_id", "madde", "icerik", "baslik", "kaynak_url")},
                 "id": int(i), "score": float(skor[i])} for i in en if np.isfinite(skor[i])]

    async def list_documents(self, tur, rol, fakulte, limit, offset):
        bel = [b for b in self.belgeler.values()
               if b.get("tur") == tur and gorunur(b.get("roller"), b.get("fakulte"), rol, fakulte)]
        bel.sort(key=lambda b: b.get("updated_at") or "", reverse=True)
        bel.sort(key=lambda b: b.get("yayin_tarihi") or "", reverse=True)      # tarihi olmayanlar sona
        return [{a: b.get(a) for a in ("id", "baslik", "kaynak_url", "yayin_tarihi", "updated_at")}
                for b in bel[offset:offset + limit]]

    async def first_chunks(self, document_ids):
        hedef = set(document_ids)
        return {p["document_id"]: p["icerik"] for p in self.parcalar if p["document_id"] in hedef and p["chunk_index"] == 0}


def rag_deposu(depo: str = "dosya", klasor=None):
    """CLI'lar için: 'dosya' (varsayılan) ya da 'supabase'."""
    if depo == "supabase":
        from app.config import service_role_key, supabase_url
        from app.db import Db
        url, key = supabase_url(), service_role_key()
        if not (url and key):
            raise SystemExit("SUPABASE_URL ve SUPABASE_SERVICE_ROLE_KEY .env içinde dolu olmalı")
        return Db(url, key)
    return DosyaDepo.yukle(klasor)
