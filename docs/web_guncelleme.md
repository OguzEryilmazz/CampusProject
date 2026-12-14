# Web duyurularıyla RAG güncelleme

Üniversite ve Öğrenci İşleri sitelerindeki duyurular günde bir kez çekilir, değişenler vektörlenip RAG'a yazılır.

## Nasıl çalışır
- `data/kaynaklar_web.json`: izlenen siteler (`ad`, `taban`, `en_fazla`, `pdf`).
- `kaynak_hazirla/web/wp.py`: WordPress REST API'sinden (`/wp-json/wp/v2/posts`) son duyuruları alır. Duyuru metni, yayın tarihi ve (`pdf: true` ise) aynı siteden en fazla 3 PDF eki metne eklenir.
- `kaynak_hazirla/web/guncelle.py`: her duyuruyu mevcut `ingest_source` hattına verir. İçerik ya da ayar değişmediyse atlanır, değiştiyse aynı kaynak güncellenir (çoğalmaz).
- `.github/workflows/web-guncelle.yml`: her gün 07:00'de çalışır, elle de başlatılabilir.

Duyurular herkese açıktır (`roller` boş, `fakulte` boş) ve `tur = duyuru` olarak kaydedilir.

## Kurallar
Yalnızca https, `robots.txt`'e uyulur, istekler arası 2 sn bekleme, kimlikli User-Agent, PDF'ler yalnızca aynı siteden ve 8 MB altı.
Çekilen metin güvenilmez veridir; asistanın talimatı belge içindeki komutlara uymamasını zaten söyler.

## İlk kurulum (senin tarafında)
1. Siteyi kuru çalıştırmayla dene (veritabanına yazmaz, yalnızca listeler):
   ```powershell
   cd backend
   python -m kaynak_hazirla.web.guncelle --kuru
   ```
   "hata: ... WordPress API'sine ulaşılamadı" görürsen o site WordPress API'sini kapatmış ya da engelliyor; çıktıyı bana yapıştır.
2. Gerçek yazma (`.env` dolu olmalı): `python -m kaynak_hazirla.web.guncelle`
3. Otomatik çalışma için GitHub → Settings → Secrets and variables → Actions içine `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `GEMINI_API_KEY` ekle.

## Site kontrolü (önce bunu çalıştır)
```powershell
python -m kaynak_hazirla.web.kontrol https://oidb.ankara.edu.tr https://tto.ankara.edu.tr
```
Her site için robots.txt kuralını, WordPress API'sinin ve RSS'in durumunu gösterir. Çekme yalnızca robots.txt izin veren ve otomatik
istemciyi kabul eden sitelerde yapılır. İzin yoksa (YASAK) ya da site 403 veriyorsa başka yoldan girilmez; site sahibinden izin istenir.

Durum (14 Aralık 2026): `kontrol` ile izinli çıkan tek site `kurumsaliletisim.ankara.edu.tr` (robots.txt, wp-json ve RSS izinli); `kaynaklar_web.json` yalnızca onu içerir. `asym.ankara.edu.tr` robots.txt ile kapalı, çekilmez. Günlük zamanlama hâlâ kapalı (workflow `main`'de değil). Ayrıntı: `docs/kapsam_disi_kaynaklar.md`.

## Bilinen sınırlar
- GitHub **zamanlanmış** işleri yalnızca varsayılan dalda (`main`) çalıştırır. Workflow dosyası `main`'e birleşmeden günlük çalışma başlamaz; o zamana kadar elle (yukarıdaki komut) çalıştır.
- Depo 60 gün hareketsiz kalırsa GitHub zamanlanmış işi kapatır.
- GitHub'ın sunucuları yurt dışında; site yabancı IP'leri engelliyorsa iş hata verir (Actions logunda görünür).
- Silinen ya da yayından kalkan duyurular RAG'dan otomatik silinmez. Eski duyuru (örn. geçen yılın sınav tarihi) aramada çıkabilir; metinde yayın tarihi yazar ama arama tarihe göre sıralamaz.
- Yalnızca duyuru yazıları (WordPress "posts") çekilir; sabit sayfalar (örn. akademik takvim sayfası) çekilmez.
- Duyurular için ölçüm seti yok: bu veriyle `rag_eval` sonuçları ölçülmedi.
