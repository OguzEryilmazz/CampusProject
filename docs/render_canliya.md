# Ücretsiz canlıya alma (Render, tek servis)

Backend ve MCP **tek serviste** çalışır (`MCP_GOMULU=1`). Ayrı MCP sunucusu, ayrı `MCP_URL` yok.
Mobil uygulama yalnızca `https://<servis>.onrender.com` adresini kullanır.

## Kurulum
1. render.com → New → **Blueprint** → bu GitHub deposunu seç (kökteki `render.yaml` okunur). Dal: `feat/rag-bologna` (ya da main'e birleşince `main`).
2. Sorulan gizli değerleri gir: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `GEMINI_API_KEY`.
   `.env` dosyasını GitHub'a koyma. `DEMO_MODU` ekleme (yalnızca gösteri için).
3. Deploy bitince `https://<servis>.onrender.com/health` → `{"durum":"ok"}` görmelisin.
4. `/docs` → Authorize (e-posta/şifre) → `POST /chat` ile dene.
5. Flutter'da `baseUrl` değerini bu adrese çevir.

## Ücretsiz planın sınırları (dürüst liste)
- 15 dk istek gelmezse servis uyur; ilk istek ~1 dk sürer. Uyurken **bildirim zamanlayıcısı da durur** (APScheduler süreç içinde).
  Önlem: UptimeRobot ile `/health` adresine 5 dakikada bir istek attır (bu bir çözüm önerisi, denemedik).
- Render ücretsiz planı "üretim için değil" diyor; servis her an yeniden başlayabilir. Bitirme sunumu için yeterli, gerçek kullanım için değil.
- 512 MB RAM: fastmcp + google-genai ile sınıra yakın olabilir. Bellek hatası olursa Logs'tan bak.
- Tek süreç şart: `--workers` ekleme.

## Alternatif
Sürekli açık kalması gerekirse Cloud Run (`docs/canliya_alma.md`), yaklaşık aylık 40 dolar.

## Yerelde aynı düzeni denemek
```
$env:MCP_GOMULU="1"; uvicorn app.main:app --reload --env-file .env
```
Sohbet kendi içindeki `/mcp-server/mcp` adresine bağlanır.
