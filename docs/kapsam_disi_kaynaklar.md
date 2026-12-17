# Kapsam dışı bırakılan kaynaklar

RAG'a ve uygulamaya yalnızca izin verilen ya da herkese açık statik kaynaklardan veri alınır. Aşağıdakiler bilerek **çekilmiyor**.
Her biri için erişim engelini aşmaya çalışılmadı (tarayıcı otomasyonu, başlık taklidi, çerez kopyalama yok).

| Kaynak | Neden | Durum |
|---|---|---|
| `oidb.ankara.edu.tr` (Öğrenci İşleri) | `robots.txt` genel botlara `Disallow: /` ve `Crawl-delay: 60` koyuyor (yalnız arama motorlarına izin var) | Çekilmez. Resmî izin istenebilir |
| `sks.ankara.edu.tr` | Aynı `robots.txt` kuralı | Çekilmez |
| `www.ankara.edu.tr` sayfaları ve duyuruları | Site Angular kabuğu; içerik `ubys.ankara.edu.tr/api/CMS/...` adresinden geliyor. Bu adres betik isteklerine 403 veriyor ve sayfada bot koruma işaretleri var (`/TSbd/...`, `X-TS-BP-Action`) | Çekilmez. Bilgi İşlem'den resmî akış ya da izin istenebilir |
| `ubys.ankara.edu.tr` | `robots.txt` dahil 403 | Çekilmez |
| Yönetici sayfaları (rektör, kurul, genel sekreter) | Kişisel veri | Çekilmez |
| `asym.ankara.edu.tr` | `kontrol` (14 Aralık 2026): robots.txt ana sayfa, wp-json ve rss için YASAK | Çekilmez |
| Birim siteleri: `comp.eng`, `eee`, `food.eng`, `chem.eng`, `geop.eng`, `www.ilef`, `egitim`, `kutuphane`, `bid` (`kontrol`, 16 Aralık 2026) | robots.txt ana sayfa, wp-json ve RSS için YASAK. Ayrıca `fenbilimleri`, `karmer`, `engelsiz`, `hastane`, `ataum`, `butam`, `beyin`, `ankaraim`, `guvenlik`, `bap` için `kesif` aracı wp-json'a robots.txt izin vermediği için istek göndermedi | Çekilmez. Birim ya da Bilgi İşlem'den resmî izin istenebilir |

## Yine de kullanılan kaynaklar
- Üniversitenin herkese açık statik PDF'leri (`wp-content/uploads/...`): `backend/data/kaynak_listesi.csv` ile, `robots.txt` kontrolüyle.
- Elle eklenmiş yönetmelik, yönerge ve akademik takvim (`backend/data/kaynaklar.json`).
- Bologna (resmî olmayan servis, değişebilir; raporda belirtilmeli).
- Uygulamadaki **Duyurular** sekmesi: resmî sayfa kullanıcının kendi cihazında gömülü tarayıcıyla açılır, sunucu veri çekmez.

Kod (`kaynak_hazirla/web/`, WordPress çekici ve site kontrol aracı) duruyor; izinli bir site bulunursa `kaynaklar_web.json`'a eklenir.
