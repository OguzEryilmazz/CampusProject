-- 011: Kullanıcının takip ettiği fakülteler (duyuru bildirimi ve uygulamada fakülte kısayolları için).
-- Yazma yalnızca backend (service_role); kullanıcı yalnızca kendi satırlarını okuyabilir.
create table if not exists public.kullanici_fakulteleri (
  user_id uuid not null references auth.users (id) on delete cascade,
  fakulte_kodu text not null check (length(fakulte_kodu) between 1 and 40),
  eklendi timestamptz not null default now(),
  primary key (user_id, fakulte_kodu)
);

alter table public.kullanici_fakulteleri enable row level security;
drop policy if exists kullanici_fakulteleri_kendi_okuma on public.kullanici_fakulteleri;
create policy kullanici_fakulteleri_kendi_okuma on public.kullanici_fakulteleri
  for select using (user_id = (select auth.uid()));
