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

## Adres listesinden otomatik indirme (önerilen)
Belgeleri elle indirmek yerine adreslerini `backend/data/kaynak_listesi.csv` dosyasına yaz; araç indirir, metne çevirir ve yükler.
```powershell
python -m kaynak_hazirla.liste_yukle data/kaynak_listesi.csv --kuru    # indirir ve gösterir, yazmaz
python -m kaynak_hazirla.liste_yukle data/kaynak_listesi.csv           # gerçek yükleme
```
Satır başında `#` olan satırlar yok sayılır (B: eski tarihli kararlar ve C: bölüm belgeleri varsayılan olarak kapalı).
Kurallar: yalnızca https, `robots.txt` izin vermiyorsa o belge atlanır ("indirilemedi" yazar), istekler arası 2 sn bekleme.
`roller` sütunu boşsa belge herkese açıktır; personel belgeleri için `akademisyen|idari` yaz.

## PDF keşfi (izinli sitelerde otomatik aday listesi)
```powershell
python -m kaynak_hazirla.web.kesif            # data/izinli_siteler.txt içindeki siteler
python -m kaynak_hazirla.liste_yukle data/kesif_adaylari.csv --kuru
```
Araç her sitenin robots.txt'ine bakar, izin varsa WordPress'in herkese açık medya listesinden (`/wp-json/wp/v2/media`) PDF'leri toplar ve
`data/kesif_adaylari.csv` yazar. Yönetmelik/yönerge/rehber görünenler etkin, diğerleri ve 2022'den eski olanlar `#` ile kapalı gelir;
`kaynak_listesi.csv`'de zaten olan adresler eklenmez. Yüklemeden önce dosyayı gözden geçir. İzin vermeyen ya da engelleyen site atlanır.

### Geniş mod ve parça parça yükleme
```powershell
python -m kaynak_hazirla.web.kesif --genis                                   # ihale/sonuç/ilan/bütçe vb. dışındaki her PDF etkin
python -m kaynak_hazirla.liste_yukle data/kesif_adaylari.csv --site ai.eng.ankara.edu.tr --kuru
python -m kaynak_hazirla.liste_yukle data/kesif_adaylari.csv --site ai.eng.ankara.edu.tr
```
`--site` yalnızca adresinde o metin geçen satırları işler; büyük listeyi site site yüklemek için kullan, her turdan sonra `rag_eval.runner` çalıştır.
Roller: `ardek`, `veri`, `sgdb`, `hte` sitelerinin ve başlığında personel/atama/kadro/performans geçen belgelerin rolü `akademisyen|idari` yazılır (öğrenci görmez); diğerleri herkese açıktır.
Supabase ücretsiz planda veritabanı 500 MB'dir; her parça yaklaşık 6 KB vektör + metin + indeks tutar. Büyük yüklemeden önce Supabase → Reports → Database'ten boyutu kontrol et.
