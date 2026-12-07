# Belgeleri toplu RAG'a yükleme

Bir kurumun yönetmelik, yönerge ya da duyuru belgelerini (PDF, TXT, MD, HTML) bir klasöre koyup tek komutla yükleme.
Web'den otomatik çekme izin verilmeyen siteler için bu yol kullanılır: belgeleri sen kendi tarayıcından indirirsin.

## Klasör düzeni
```
backend/data/toplu/
  strateji/                 ← bir kurum, bir klasör
    belge-1.pdf
    belge-2.pdf
    kaynaklar.csv           ← isteğe bağlı
  personel/
    ...
```
`backend/data/toplu/` git'e eklenmez (belgeler büyük olabilir); yükleme sonrası veritabanında durur.

## Komutlar (backend klasöründen)
```powershell
# önce kuru çalıştır: veritabanına yazmaz, hangi dosyanın nasıl yükleneceğini gösterir
python -m kaynak_hazirla.toplu data/toplu/strateji --kurum "Strateji Geliştirme Daire Başkanlığı" --tur yonerge --kuru
# sonra gerçek yükleme
python -m kaynak_hazirla.toplu data/toplu/strateji --kurum "Strateji Geliştirme Daire Başkanlığı" --tur yonerge
```
- `--tur`: `yonetmelik`, `yonerge`, `duyuru`... Uygulamadaki **Duyurular** listesi yalnızca `duyuru` türünü gösterir.
- `--roller ogrenci,akademisyen`: yalnızca bu rollere görünür (boş = herkes).
- Değişmeyen dosya atlanır; dosya değişirse aynı kayıt güncellenir.
- Metni olmayan (taranmış) PDF atlanır ve raporda "metin yok" yazar. Bunlar için OCR gerekir.

## kaynaklar.csv (isteğe bağlı)
```
dosya;baslik;kaynak_url;yayin_tarihi
staj-yonergesi.pdf;Staj Yönergesi;https://sgdb.ankara.edu.tr/...;2026-11-01
```
`kaynak_url` doluysa asistan cevapta o bağlantıyı kaynak olarak gösterir (uygulamada Kaynaklar listesi). Boşsa kaynak yalnızca başlıktır.
CSV'de olmayan dosyanın başlığı dosya adından üretilir.
