-- 012: Fakülte/birim duyuru akışı (yalnızca başlık, bağlantı, tarih). Yeni duyuru bildirimi için "daha önce görülenler" kaydı.
-- Yazma ve okuma yalnızca backend (service_role); istemciler uç üzerinden okur.
create table if not exists public.duyuru_akisi (
  url text primary key,
  kaynak_kodu text not null,
  kaynak_ad text not null,
  fakulte_kodu text,               -- null: genel duyuru
  baslik text not null,
  tarih date,
  eklendi timestamptz not null default now()
);

create index if not exists duyuru_akisi_fakulte_idx on public.duyuru_akisi (fakulte_kodu, eklendi desc);
create index if not exists duyuru_akisi_kaynak_idx on public.duyuru_akisi (kaynak_kodu);

alter table public.duyuru_akisi enable row level security;
revoke all on public.duyuru_akisi from anon, authenticated;
