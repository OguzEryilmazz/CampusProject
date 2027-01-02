"""EGO cevabında araç/durak koordinatı var mı? Tek istek atar, ham alanları yazar.

Kullanım (backend klasöründen):  python scripts/ego_yoklama.py 12579
Yalnızca backend'in zaten kullandığı uca, tek bir durak için bir istek gönderir.
"""
import json
import re
import sys

import httpx

URL = "https://egocptsrvand.ego.gov.tr/mblSrv14/service.asp"
durak = sys.argv[1] if len(sys.argv) > 1 else "12579"
r = httpx.get(URL, params={"FNC": "Otobusler", "DURAK": durak},
              headers={"User-Agent": "okul-bitirme-projesi/0.1"}, timeout=15)
print("HTTP", r.status_code)
data = r.json()
print("Üst düzey alanlar:", list(data.keys()))
rows = data.get("table") or []
print("Satır sayısı:", len(rows))
canli = [x for x in rows if (x.get("arac_no") or "-") not in ("-", "")]
print("Canlı araç satırı:", len(canli), "| tarife satırı:", len(rows) - len(canli))
for r_ in (canli or rows)[:4]:
    print(json.dumps(r_, ensure_ascii=False))
koord = re.compile(r"\b(3[5-9]|4[0-2])[.,]\d{3,}\b")  # Türkiye enlem/boylam benzeri sayılar
boyl = re.compile(r"\b(2[6-9]|3\d|4[0-4])[.,]\d{3,}\b")
bulunan = [k for row in rows for k, v in row.items() if koord.search(str(v)) or boyl.search(str(v))]
print("Koordinat benzeri değer taşıyan alanlar:", sorted(set(bulunan)) or "YOK")
