-- 010: Taslak türüne 'ders_programi' eklenir (ders programını takvime haftalık tekrarla ekleme).
alter table public.eylem_taslaklari drop constraint if exists eylem_taslaklari_tur_check;
alter table public.eylem_taslaklari
  add constraint eylem_taslaklari_tur_check check (tur in ('mail', 'takvim', 'ders_programi'));
