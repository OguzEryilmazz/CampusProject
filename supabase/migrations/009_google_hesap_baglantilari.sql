-- 009: Google hesap bağlantıları (Gmail gönderme + Takvim etkinliği ekleme).
-- refresh_token_sifreli, backend'de Fernet (GOOGLE_TOKEN_KEY) ile şifrelenmiş halde saklanır; düz token asla yazılmaz.
-- RLS açık ve HİÇBİR politika yok: istemci (anon/authenticated) bu tabloyu okuyamaz da yazamaz, yalnızca service_role (backend).

create table if not exists public.google_hesap_baglantilari (
  user_id uuid primary key references auth.users (id) on delete cascade,
  refresh_token_sifreli text not null,
  kapsamlar text not null,
  baglandi timestamptz not null default now()
);

alter table public.google_hesap_baglantilari enable row level security;
revoke all on public.google_hesap_baglantilari from anon, authenticated;
