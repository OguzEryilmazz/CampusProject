-- 008: Mail ve takvim taslakları.
-- Yazma yalnızca backend (service_role). Kullanıcı yalnızca kendi taslağını okuyabilir.
-- Not: 007 numarası profile bölüm/giriş yılı migration'ına ayrılmıştı, bu yüzden 008.

create table if not exists public.eylem_taslaklari (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  tur text not null check (tur in ('mail', 'takvim')),
  icerik jsonb not null,
  durum text not null default 'taslak'
    check (durum in ('taslak', 'onaylandi', 'gonderildi', 'iptal', 'hata')),
  olusturuldu timestamptz not null default now(),
  gecerlilik timestamptz not null,
  gonderildi timestamptz
);

create index if not exists eylem_taslaklari_kullanici_idx
  on public.eylem_taslaklari (user_id, olusturuldu desc);

alter table public.eylem_taslaklari enable row level security;

drop policy if exists eylem_taslaklari_kendi_okuma on public.eylem_taslaklari;
create policy eylem_taslaklari_kendi_okuma on public.eylem_taslaklari
  for select using (user_id = (select auth.uid()));
-- insert/update/delete politikası yok: yalnızca service_role (backend) yazar.
