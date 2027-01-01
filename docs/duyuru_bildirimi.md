# Duyuru bildirimi

Kullanıcı takip ettiği fakültelerin (ve isterse "genel" üniversite duyurularının) yeni duyurularını push olarak alır.

## Nasıl çalışır
- `backend/data/duyuru_kaynaklari.json` izlenen siteleri ve hangi fakülteye ait olduklarını tanımlar. Yalnızca robots.txt'e izin veren, WordPress API'si açık **izinli** siteler eklenir; yeni site eklerken önce `python -m kaynak_hazirla.web.kontrol <adres>` ile doğrula.
- Zamanlayıcı 15 dakikada bir her kaynağın son 10 duyurusuna bakar (yalnızca başlık, bağlantı, tarih; içerik saklanmaz). robots.txt okunamazsa o site atlanır.
- Bir kaynak ilk kez görüldüğünde mevcut duyurular **sessizce** kaydedilir (eski duyuru yağmaz). Sonradan gelenler takipçilere bildirilir.
- 14 günden eski tarihli duyuru yalnızca kaydedilir. Kullanıcı başına turda en fazla 3 bildirim gider, fazlası "N duyuru daha" olarak özetlenir.
- Bildirimleri kapatmış (`profiles.bildirim_acik = false`) ya da cihazı kayıtlı olmayan kullanıcıya gönderilmez. Geçersiz cihaz token'ları silinir.
- Başlık dış sitenin yazdığı güvenilmez metindir: etiket temizlenir, 140 karaktere kısaltılır; kaynak sitenin dışına giden bağlantılar atılır.

## Uçlar
| Uç | Ne yapar |
|---|---|
| `GET /fakulteler` | Seçilebilecek fakülteler ("genel" dahil) |
| `PUT /me/fakulteler` | Takip listesi (en fazla 5) |
| `GET /me/duyuru-akisi?limit=30` | Takip edilen fakültelerin son duyuruları: `baslik, url, kaynak_ad, fakulte_kodu, tarih, eklendi` |

Push verisi: `{"tur": "duyuru", "url": "https://..."}`; uygulama dokununca bu bağlantıyı açar.

## Kurulum
Supabase'de `supabase/migrations/011_kullanici_fakulteleri.sql` ve `012_duyuru_akisi.sql` çalıştırılır. Firebase (push) ayarlı değilse duyurular yine kaydedilir, yalnızca bildirim gitmez.
