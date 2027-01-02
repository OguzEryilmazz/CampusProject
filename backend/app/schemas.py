"""API yanıt modelleri. /docs sayfasındaki örnekler ve alan açıklamaları buradan gelir."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class AracKonum(BaseModel):
    """Aracın EGO'dan gelen anlık konumu."""
    enlem: float = Field(examples=[39.782387])
    boylam: float = Field(examples=[32.81514])
    hiz_kmh: int | None = None
    yon_derece: int | None = Field(None, description="0=kuzey, saat yönünde.", examples=[354])
    zaman: str | None = Field(None, description="EGO'nun konum zamanı (yerel saat).", examples=["02.01.2027 12:36:42"])


class Vehicle(BaseModel):
    """Durağa yaklaşan canlı bir araç."""
    hat_no: str | None = Field(None, examples=["114-1"])
    hat_ad: str | None = Field(None, examples=["GÖLBAŞI-KAMPÜS-YURTLAR-AŞTİ-AKKÖPRÜ"])
    arac_no: str = Field(examples=["12-133"])
    dakika: int | None = Field(None, description="Durağa kalan süre (dk). 'Geliyor' ise 0, anlaşılamadıysa null.", examples=[9])
    geliyor: bool = Field(False, description="EGO 'Geliyor' diyorsa true.")
    sure_ham: str = Field("", description="EGO'nun verdiği ham süre metni.", examples=["9 dk"])
    detay: str = Field("", examples=["Körüklü, Engelli"])
    gecti: bool = Field(False, description="Araç bu durağı geçti (dakika anlamsız).")
    konum: AracKonum | None = Field(None, description="Aracın anlık konumu; EGO vermediyse null.")
    doluluk: str | None = Field(None, description="EGO doluluk seviyesi (ör. boş); veri yoksa null.", examples=["boş"])


class TarifeRow(BaseModel):
    """Canlı aracı olmayan hat için tarife bilgisi (hattın İLK durağından kalkış)."""
    hat_no: str | None = None
    hat_ad: str | None = None
    aciklama: str = Field(examples=["Sonraki Hareket Saati İlk Duraktan 11:00 / 27 dk Sonra"])
    saat: str | None = Field(None, examples=["11:00"])


class ArrivalsOut(BaseModel):
    durak: str = Field(examples=["12579"])
    canli: list[Vehicle]
    tarife: list[TarifeRow]
    bos: bool = Field(False, description="EGO boş liste döndürdü: durakta araç yok ya da numara geçersiz.")
    alindi: str | None = Field(None, description="EGO'dan alındığı zaman.")
    stale: bool = Field(False, description="EGO yanıt vermedi, son geçerli veri gösteriliyor.")


class ProfileOut(BaseModel):
    ad: str = Field(examples=["Test Öğrenci"])
    rol: str = Field(examples=["ogrenci"])
    fakulte: str | None = Field(None, examples=["Mühendislik"])
    kampus: str | None = Field(None, examples=["Gölbaşı 50. Yıl"])
    bildirim_acik: bool = True


class StopOut(BaseModel):
    """Kullanıcının favori durağı ve kampüs hatlarına göre filtrelenmiş canlı araçlar."""
    id: int
    durak_no: str
    ad: str
    bildirim_dk: int = Field(description="Otobüs durağa en fazla kaç dk kala bildirim gelsin.", examples=[10])
    canli: list[Vehicle]
    filtre_aktif: bool = Field(description="false ise kampüsünüz için hat listesi tanımsızdır ve tüm araçlar gösterilir.")
    veri_alinamadi: bool = Field(False, description="Bu durak için EGO verisi alınamadı.")
    stale: bool = False


class NotificationOut(BaseModel):
    id: int
    durak_no: str
    mesaj: str = Field(examples=["Saat 09:00 dersin için Ev durağına yaklaşan otobüsler: 114-1 (5 dk), 115-1 (10 dk)."])
    dakika: int | None = None
    araclar: list[dict] = Field(default_factory=list)
    created_at: str
    sent_at: str | None = Field(None, description="Push gönderildiyse zamanı, yalnızca kaydedildiyse null.")


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class HealthOut(BaseModel):
    durum: str = "ok"
    surum: str
    ozellikler: dict[str, bool] = Field(description="Hangi bileşenlerin açık olduğu (anahtarlar gösterilmez).")


class SearchHit(BaseModel):
    icerik: str
    baslik: str
    madde: str | None = None
    kaynak_url: str | None = None
    score: float
    dusuk_guven: bool = Field(False, description="True: skor kesin eşiğin altında (gri bölge); kesin kaynak gibi sunulmamalı.")


class SearchOut(BaseModel):
    sonuclar: list[SearchHit]


class ScheduleItemOut(BaseModel):
    """Kullanıcının ders programındaki bir satır."""
    id: int
    gun: int = Field(description="Haftanın günü: 1=Pazartesi … 7=Pazar (isoweekday).", examples=[1])
    baslangic: str = Field(description="Başlangıç saati (Europe/Istanbul).", examples=["09:00:00"])
    bitis: str = Field(description="Bitiş saati (Europe/Istanbul).", examples=["10:50:00"])
    baslik: str = Field(examples=["Algoritma ve Programlama"])
    yer: str | None = Field(None, examples=["B-204"])


class ChatTurn(BaseModel):
    rol: Literal["kullanici", "asistan"]
    metin: str = Field(max_length=8000)


class ChatIn(BaseModel):
    mesaj: str = Field(min_length=1, max_length=1000, description="Kullanıcının yeni mesajı", examples=["Yarın ilk dersim saat kaçta?"])
    gecmis: list[ChatTurn] = Field(default_factory=list, max_length=100,
                                   description="Önceki turlar (eskiden yeniye). Sunucu durum saklamaz, son 20 turu kullanır.")


class ChatKaynak(BaseModel):
    baslik: str
    madde: str | None = None
    kaynak_url: str | None = None
    dusuk_guven: bool = Field(False, description="true ise kesin kaynak değil, en yakın olabilecek sonuç")


class ChatOut(BaseModel):
    cevap: str
    kaynaklar: list[ChatKaynak] = Field(default_factory=list, description="Doküman aramasından gelen kaynaklar (en fazla 3); arama yapılmadıysa boş")
    araclar: list[str] = Field(description="Cevap için çağrılan araçların adları", examples=[["ders_programim_getir"]])


class DuyuruOut(BaseModel):
    id: int
    baslik: str
    tarih: date | None = Field(None, description="Yayın tarihi (yoksa null)")
    ozet: str = Field("", description="Duyuru metninin ilk kısmı (en fazla ~200 karakter)")
    kaynak_url: str | None = Field(None, description="Resmî sayfa; uygulamada 'Kaynağı aç' bağlantısı")
