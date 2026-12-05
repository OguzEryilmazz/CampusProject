# Canlıya alma (Google Cloud Run)

İki servis yayınlanır: **backend** (`kampus-backend`) ve **MCP sunucusu** (`kampus-mcp`). Telefon yalnızca backend'e bağlanır;
sohbette backend, MCP'yi ve Gemini'yi kendisi çağırır. Supabase zaten bulutta.

```
Telefon ──HTTPS──▶ kampus-backend ──▶ Supabase, Gemini, FCM
                        └──HTTPS──▶ kampus-mcp ──▶ kampus-backend (REST, kullanıcının token'ıyla)
```

Komutlar Windows PowerShell içindir (satır devamı `` ` ``) ve repo kökünden çalıştırılır. Proje: `campus-d5742` (Firebase ile aynı Google Cloud projesi).

## Maliyet (önce oku)

Bildirim zamanlayıcısı backend'in **içinde** çalışır (her 60 sn). Cloud Run boşta CPU'yu kıstığı ve servisi sıfıra indirdiği için
backend'in sürekli açık kalması gerekir: `--min-instances 1 --no-cpu-throttling`. Google'ın fiyat sayfasındaki oranlarla
(vCPU 0,000018 $/sn, bellek 0,000002 $/GiB·sn; aylık ücretsiz kota 240.000 vCPU·sn ve 450.000 GiB·sn) 1 vCPU + 512 MiB
bir ay boyunca yaklaşık **40–45 $** eder; bir hafta yaklaşık 10 $. Güncel fiyatı kendi faturalama hesabında kontrol et.
MCP sunucusu istek gelmediğinde sıfıra iner, maliyeti ihmal edilebilir.

- Sunum bittikten sonra masrafı durdurmak için: `gcloud run services update kampus-backend --region europe-west1 --min-instances 0`
  (sohbet ve doküman araması çalışır, **bildirim üretimi durur**) ya da servisi sil (`gcloud run services delete ...`).
- `--max-instances 1` zorunludur: birden çok kopya aynı bildirimi tekrar üretir, hız sınırı sayaçları da süreç içindedir.

## 1. Bir kere: gcloud kurulumu ve izinler

```powershell
gcloud auth login
gcloud config set project campus-d5742
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com

$PROJE_NO = gcloud projects describe campus-d5742 --format "value(projectNumber)"
gcloud projects add-iam-policy-binding campus-d5742 `
  --member "serviceAccount:$PROJE_NO-compute@developer.gserviceaccount.com" `
  --role "roles/secretmanager.secretAccessor"
```

İlk dağıtımda Artifact Registry deposu oluşturulsun mu diye sorarsa `Y` de.

## 2. Gizli değerleri Secret Manager'a koy

Değeri komut satırına yazmamak için geçici dosya kullan, sonra sil:

```powershell
Set-Content -NoNewline -Path .\gizli.txt -Value "<SUPABASE_SERVICE_ROLE_KEY değeri>"
gcloud secrets create supabase-service-role --data-file .\gizli.txt
Set-Content -NoNewline -Path .\gizli.txt -Value "<GEMINI_API_KEY değeri>"
gcloud secrets create gemini-api-key --data-file .\gizli.txt
Remove-Item .\gizli.txt

gcloud secrets create firebase-sa --data-file "C:\yol\firebase-hizmet-hesabi.json"
```

Bu değerler `backend\.env` içindekilerle aynıdır. Hiçbiri repoya, sohbete ya da ekran görüntüsüne girmemeli.

## 3. Backend'i yayınla (MCP_URL şimdilik yok)

```powershell
gcloud run deploy kampus-backend --source backend --region europe-west1 --allow-unauthenticated `
  --min-instances 1 --max-instances 1 --no-cpu-throttling --cpu 1 --memory 512Mi `
  --set-env-vars "SUPABASE_URL=https://PROJE_ID.supabase.co,SUPABASE_ANON_KEY=<anon anahtar>,FIREBASE_SERVICE_ACCOUNT_FILE=/secrets/firebase.json" `
  --set-secrets "SUPABASE_SERVICE_ROLE_KEY=supabase-service-role:latest,GEMINI_API_KEY=gemini-api-key:latest,/secrets/firebase.json=firebase-sa:latest"

$BACKEND = gcloud run services describe kampus-backend --region europe-west1 --format "value(status.url)"
$BACKEND
```

`--allow-unauthenticated` servisin internetten erişilebilir olması içindir; kimlik doğrulamasını uygulama yapar (Supabase token'ı). `SUPABASE_ANON_KEY` herkese açık (publishable) anahtardır, ortam değişkeni olarak konabilir. `DEMO_MODU` **koyma** (demo uçları kapalı kalsın; yalnızca sunumda gösterecekseniz `DEMO_MODU=1` ekle ve sonra kaldır).

Kontrol: `Invoke-RestMethod "$BACKEND/health"` ve tarayıcıda `$BACKEND/docs`.

## 4. MCP sunucusunu yayınla

```powershell
gcloud run deploy kampus-mcp --source mcp_server --region europe-west1 --allow-unauthenticated `
  --min-instances 0 --max-instances 1 `
  --set-env-vars "BACKEND_URL=$BACKEND"

$MCP = gcloud run services describe kampus-mcp --region europe-west1 --format "value(status.url)"
Invoke-RestMethod "$MCP/health"
```

MCP uç noktası herkese açık görünür ama geçerli bir Supabase token'ı olmadan 401 döner. Hız sınırı bellekte tutulduğu için tek kopya (`--max-instances 1`) gerekir.

## 5. Backend'e MCP adresini ver

```powershell
gcloud run services update kampus-backend --region europe-west1 --update-env-vars "MCP_URL=$MCP/mcp"
```

Başlangıç log'unda `Sohbet açık (MCP: https://...)` yazar: `gcloud run services logs read kampus-backend --region europe-west1 --limit 30`.

## 6. Uçtan uca kontrol

1. `$BACKEND/docs` → Authorize (kendi e-posta ve şifren) → `POST /chat` → `{"mesaj": "Mazeret sınavına nasıl başvururum?"}`.
2. Mobil uygulamada backend adresini `$BACKEND` yap (`adb reverse` artık gerekmez). HTTPS olduğu için Android'in düz HTTP (cleartext) ayarı da gerekmez.
3. Bildirim için: uygulamada giriş yap, cihaz kaydı `POST /devices` ile gider. Log'da `POST /devices ... 204` görünür.

## Güncelleme ve geri alma

Kodu değiştirince ilgili `gcloud run deploy ...` komutunu aynı bayraklarla tekrar çalıştırmak yeterlidir (ortam değişkenleri korunur;
bayrakları yeniden yazmak gerekmez, yalnızca `--source` ve `--region` yeter). Yeni sürüm bozuksa Cloud Console > Cloud Run >
Revisions bölümünden eski sürüme trafiği geri ver.

## Güvenlik notları

- Gizli anahtarlar yalnızca Secret Manager'da durur; imajın içinde yoktur (`.env` imaja girmez, `backend/.dockerignore` dışlar).
- `/chat` kullanıcı başına 10 dakikada 20 istekle sınırlıdır (`CHAT_LIMIT`, `CHAT_PENCERE_SN` ile değişir), aşılırsa 429 döner.
- Gemini anahtarına Google AI Studio'dan günlük kota/bütçe uyarısı koy; anahtar sızarsa hemen yenile ve secret'ı güncelle
  (`gcloud secrets versions add gemini-api-key --data-file ...`).
- Yayındaki sürümde `/docs` herkese açıktır (yalnızca şema gösterir, veri vermez). Kapatmak istersen ayrı bir değişiklik gerekir.
- Backend ve MCP'nin tek kopya çalışması bir ölçeklenme sınırıdır; sınıf projesi için yeterli, gerçek kullanımda zamanlayıcıyı
  ayrı bir iş olarak dışarı almak gerekir.
