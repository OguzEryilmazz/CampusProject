# RAG deposu: backend'in içinde (dosya)

Parçalar ve vektörler artık Supabase'te değil, backend'in içinde `backend/data/rag_indeks/` klasöründe durur.
Supabase yalnızca giriş (auth) ve kullanıcı bilgileri (profil, favori durak, bildirim, cihaz) içindir.

## Neden
Ücretsiz Supabase planında 500 MB sınırı var; yüzlerce PDF'in vektörleri bunu doldurabilir. Dosya deposunda sınır yok, arama ağ
gidiş-dönüşü olmadan bellekte yapılır, canlıda (Render) tek servis olarak çalışır.

## Nasıl çalışır
- `app/rag/depo.py` → `DosyaDepo`: Supabase'teki `match_chunks` ile **aynı erişim kuralı** (parçanın rolü boşsa ya da kullanıcının rolünü içeriyorsa
  VE fakültesi boşsa ya da kullanıcının fakültesiyse görünür; profil yoksa yalnızca herkese açık), kosinüs benzerliği, en çok 20 sonuç.
- Dosyalar: `indeks.json.gz` (belgeler ve parça metinleri) + `vektorler.npy` (float16). Sunucu açılışta belleğe yükler.
- `search`, `/rag/search`, `/duyurular`, `/chat` ve MCP aracı değişmeden çalışır. Rol ve fakülte yine **profilden** (Supabase) gelir.
- `RAG_DEPO=supabase` ortam değişkeni eski Supabase yolunu açar (geri dönüş için). Yükleme komutlarında `--depo supabase`.

## Mevcut Supabase verisini aktarma (yeniden vektörlemeden)
```powershell
cd backend
..\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m app.rag.depo_aktar
python -m rag_eval.runner --sorular rag_eval/sorular.json     # sonuç eskisiyle aynı olmalı
```
Aktarım yalnızca boş depoya yapılır (üzerine yazmaz).

## Yeni veri yükleme
Tüm yükleme komutları varsayılan olarak dosya deposuna yazar ve sonunda kaydeder:
`ingest`, `kaynak_hazirla.liste_yukle`, `kaynak_hazirla.toplu`, `kaynak_hazirla.web.guncelle`.
Uzun yüklemede her 50 belgede bir otomatik kaydedilir; yarıda kesilirse o ana kadarki ilerleme korunur.

## Canlıya alma
`backend/data/rag_indeks/` klasörü git'e girer ve Docker imajıyla birlikte gider. Veri değişince (yeni PDF, güncel haber) klasörü yeniden
commit'leyip yeniden yayına al. Render'da disk geçici olduğu için sunucu çalışırken yazılan veri kalıcı olmaz; güncellemeyi yerelde yapıp yayına al.
Bellek: 20 bin parça yaklaşık 125 MB RAM (float32 önbellek); Render ücretsiz plan 512 MB.
GitHub tek dosya sınırı 100 MB: `vektorler.npy` bunu aşarsa parça sayısını azalt ya da vektör boyutunu düşür.
