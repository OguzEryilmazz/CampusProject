# Mobil uygulama için sohbet ucu (`POST /chat`)

Uygulama yalnızca backend'i çağırır. Gemini anahtarı ve MCP bağlantısı sunucuda kalır; cihaza hiçbir anahtar girmez.

```
Flutter ──POST /chat (Bearer token)──▶ backend ──▶ Gemini
                                          └──MCP (aynı token)──▶ MCP sunucusu ──▶ backend REST ──▶ Supabase
```

Araçlar kullanıcının **kendi token'ıyla** çalışır: başkasının verisine erişim yoktur, rol ve fakülte filtresi backend'de uygulanır.

## İstek

`POST /chat`, başlık: `Authorization: Bearer <Supabase access_token>` (uygulamanın giriş sonrası zaten kullandığı token).

```json
{
  "mesaj": "Yarın ilk dersim saat kaçta?",
  "gecmis": [
    {"rol": "kullanici", "metin": "Merhaba"},
    {"rol": "asistan", "metin": "Merhaba! Nasıl yardımcı olabilirim?"}
  ]
}
```

- `mesaj`: 1–1000 karakter.
- `gecmis`: isteğe bağlı, eskiden yeniye, en fazla 100 tur gönderilebilir (sunucu son 20'yi kullanır; tur başına en çok 8000 karakter). **Sunucu durum saklamaz**: uygulama her yanıttan sonra kullanıcı mesajını ve `cevap`'ı kendi listesine ekleyip bir sonraki istekte geri gönderir. `rol` yalnızca `kullanici` ya da `asistan`.

## Yanıt (200)

```json
{"cevap": "Yarın ilk dersiniz 09:00'da, B-204'te.", "araclar": ["ders_programim_getir"], "kaynaklar": []}
```

`araclar`, cevap için çağrılan araçlar: arayüzde "Ders programına baktım" gibi küçük bir not için kullanılabilir (boş olabilir).
`kaynaklar`, doküman aramasından gelen en fazla 3 kaynak: `baslik`, `madde`, `kaynak_url` (boş olabilir), `dusuk_guven` (true ise "en yakın olabilecek kaynak" diye göster). Belge metni gelmez. Arama yapılmadıysa boştur. Eski istemciler bu alanı yok sayabilir.

## Hata kodları

| Kod | Anlamı | Uygulamada ne yapılır |
|---|---|---|
| 401 | Token yok ya da geçersiz | Yeniden giriş |
| 422 | Mesaj boş/çok uzun ya da `gecmis` biçimi hatalı | İstemci hatası |
| 503 | Sohbet ayarı eksik ya da asistana/MCP'ye ulaşılamıyor | "Asistan şu an kullanılamıyor" |
| 504 | 60 sn içinde cevap gelmedi | "Tekrar dene" |
| 429 | Çok sık soru (kullanıcı başına sınır); `Retry-After` başlığı saniyeyi verir | "Biraz bekleyip tekrar dene" |

Cevap 5-20 sn sürebilir (araç çağrıları + model): istek zaman aşımını en az 60 sn yapın ve yükleniyor göstergesi koyun.

## Flutter örneği

```dart
final res = await http.post(
  Uri.parse('$baseUrl/chat'),
  headers: {
    'Authorization': 'Bearer ${session.accessToken}',
    'Content-Type': 'application/json; charset=utf-8',
  },
  body: jsonEncode({'mesaj': mesaj, 'gecmis': gecmis}),
).timeout(const Duration(seconds: 65));
if (res.statusCode == 200) {
  final j = jsonDecode(utf8.decode(res.bodyBytes));
  gecmis.addAll([
    {'rol': 'kullanici', 'metin': mesaj},
    {'rol': 'asistan', 'metin': j['cevap']},
  ]);
}
```

`utf8.decode(res.bodyBytes)` Türkçe karakterler için önemlidir.

## Sunucu tarafı kurulum


Gömülü kipte (`MCP_GOMULU=1`, canlı ortamda böyle) ayrı MCP sunucusu gerekmez; `MCP_URL` ve `BACKEND_URL` verme. Bkz. `docs/render_canliya.md`.
`backend/.env` içinde `GEMINI_API_KEY` dolu olmalı; MCP sunucusu `MCP_URL` adresinde çalışmalı (varsayılan `http://127.0.0.1:8080/mcp`) ve `BACKEND_URL` olarak bu backend'i görmeli. Başlangıç log'unda `Sohbet açık (MCP: ...)` yazar; `GEMINI_API_KEY yok: /chat kapalı` yazıyorsa uç 503 döner.

Gemini anahtarı ve kullanıcı token'ı günlüğe yazılmaz.

## Duyurular (GET /duyurular)

Giriş token'ıyla çağrılır: `GET /duyurular?limit=20&offset=0` (limit 1-50). Yanıt, en yenisi üstte bir listedir:
`[{"id": 1, "baslik": "...", "tarih": "2026-12-01", "ozet": "...", "kaynak_url": "https://..."}]`.
Rol ve fakülte profilden alınır, istemciden gönderilemez. `tarih` ve `kaynak_url` null olabilir. Kaynak, RAG'a yüklenen `duyuru` belgeleridir:
RAG'a bir duyuru girince uygulamada da görünür. Duyuru yoksa liste boştur (hata değil).
