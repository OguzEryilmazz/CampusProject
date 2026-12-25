# Google bağlantısı (mail gönderme, takvime ekleme)

Model yalnızca **taslak** hazırlar; kullanıcı uygulamadaki karttan onaylayınca backend kullanıcının kendi Google hesabıyla gönderir/ekler.

## Uçlar
| Uç | Ne yapar |
|---|---|
| `GET /google/durum` | `{yapilandirildi, bagli}` |
| `GET /google/baglan` | `{url}`: Google izin sayfası (tarayıcı/WebView'da aç) |
| `GET /google/callback` | Google'ın yönlendirdiği adres (uygulama çağırmaz) |
| `POST /google/ayril` | Bağlantıyı keser, token'ı Google'da iptal eder ve siler |
| `POST /me/taslaklar/mail` · `/takvim` | Taslak oluşturur (hiçbir şey göndermez) |
| `POST /me/taslaklar/ders-programi` | Gövde: `{bitis_tarihi, baslangic_tarihi?, hatirlatma_dk?}`. Dersleri sunucu kullanıcının kendi programından alır; onaylanınca her ders için haftalık tekrarlı etkinlik ve (verildiyse) takvim hatırlatması açılır. Aynı ders ikinci kez eklenmez |
| `GET /me/taslaklar?durum=taslak` | Bekleyen taslaklar (onay kartı bundan çizilir) |
| `POST /me/taslaklar/{id}/onayla` | Kullanıcı onayı: gönderir/ekler. 409 işlendi · 410 süresi doldu · 412 Google bağlı değil (taslak korunur) · 502 gönderilemedi · 503 kapalı |
| `DELETE /me/taslaklar/{id}` | İptal |

## Güvenlik
- İstenen izinler: `gmail.send` (mail okuyamaz) ve `calendar.events`.
- Refresh token veritabanında **Fernet ile şifreli** (`GOOGLE_TOKEN_KEY`); `google_hesap_baglantilari` tablosu RLS'li ve politikasızdır (yalnızca backend).
- OAuth `state` imzalı ve 10 dakikalık; callback kullanıcıyı state'ten alır.
- Mail her adrese hazırlanabilir; gönderme yalnızca kullanıcı onay kartında gerçek alıcıyı görüp bastığında olur. Sunucuyu yalnızca kuruma kısıtlamak için `TASLAK_SADECE_KURUM=1`.
- Mail içeriği ve token loglanmaz.

## Kurulum
1. Google Cloud: Gmail API + Calendar API etkin, OAuth istemcisi (Web), yönlendirme adresi `https://<servis>.onrender.com/google/callback`.
2. Supabase: `supabase/migrations/009_google_hesap_baglantilari.sql` (ve 008) çalıştırılır.
3. Ortam değişkenleri (yalnızca Render panelinde/`.env`'de): `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `GOOGLE_TOKEN_KEY`
   (anahtar üretmek: `python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"`).
   Anahtarı değiştirirsen mevcut bağlantılar çözülemez, kullanıcılar yeniden bağlanır.
