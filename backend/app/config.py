import os
from urllib.parse import urlparse


def supabase_url():
    """https://xyz.supabase.co/rest/v1/ gibi yola sahip adreslerden yalnızca kökü alır."""
    url = os.environ.get("SUPABASE_URL")
    if not url:
        return None
    p = urlparse(url.strip())
    return f"{p.scheme}://{p.netloc}" if p.scheme and p.netloc else None


def supabase_anon_key():
    return os.environ.get("SUPABASE_ANON_KEY")


def service_role_key():
    """YALNIZCA backend'de kullanılır (RLS'yi aşar). İstemciye ya da /config'e asla verilmez."""
    return os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_SECRET_KEY")


def firebase_service_account_file():
    """Firebase hizmet hesabı JSON dosyasının yolu (GİZLİ, repoya girmez). Yoksa push kapalı."""
    return os.environ.get("FIREBASE_SERVICE_ACCOUNT_FILE") or None

GOOGLE_KAPSAMLAR = ("https://www.googleapis.com/auth/gmail.send", "https://www.googleapis.com/auth/calendar.events")


def google_ayari():
    """Google OAuth ayarı (GİZLİ, repoya girmez). Dördünden biri eksikse None: Google özellikleri kapalı."""
    k = {a: (os.environ.get(a) or "").strip() for a in
         ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI", "GOOGLE_TOKEN_KEY")}
    return k if all(k.values()) else None
