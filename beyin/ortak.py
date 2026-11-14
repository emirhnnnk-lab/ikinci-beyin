# Beyin otomasyonları: ortak yardımcılar. Model çağırmaz, ağa çıkmaz, dosya silmez.
# (Kendi işaret/durum dosyaları dışında hiçbir yere yazmaz.) Kod sıfırdan.
import datetime
import io
import json
import os
import sys
import time

KASA = os.environ.get("BEYIN_KASA", os.path.join(os.path.expanduser("~"), "Obsidian Vault"))
KARIYER = os.environ.get("BEYIN_KARIYER", os.path.join(os.path.expanduser("~"), "kariyer"))
MEMORY = os.environ.get("BEYIN_HAFIZA", os.path.join(os.path.expanduser("~"), ".claude", "memory"))
BEYIN = os.path.dirname(os.path.abspath(__file__))
DURUM = os.path.join(BEYIN, "durum")
OTURUMLAR = os.path.join(DURUM, "oturumlar")

# Oturumda "not düşüldü mü" diye izlenen üç dosya.
IZLENEN = [
    os.path.join(KARIYER, "DEVAM.md"),
    os.path.join(KASA, "Günlük Rota.md"),
    os.path.join(KASA, "Yarım İşler.md"),
]
IZLENEN_AD = "DEVAM.md / Günlük Rota.md / Yarım İşler.md"


def stdin_json():
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        ham = sys.stdin.buffer.read()
        if not ham.strip():
            return {}
        return json.loads(ham.decode("utf-8", "replace"))
    except Exception:
        return {}


def kisa(sid):
    return "".join(c for c in str(sid) if c.isalnum())[:8] or "bilinmiyor"


def oku(yol):
    try:
        with io.open(yol, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def mtime(yol):
    try:
        return os.path.getmtime(yol)
    except OSError:
        return 0.0


def durum_yolu(sid):
    return os.path.join(OTURUMLAR, kisa(sid) + ".json")


def durum_oku(sid):
    try:
        with io.open(durum_yolu(sid), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def durum_yaz(sid, d):
    try:
        os.makedirs(OTURUMLAR, exist_ok=True)
        gecici = durum_yolu(sid) + ".tmp"
        with io.open(gecici, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(gecici, durum_yolu(sid))
    except Exception:
        pass


def tum_durumlar():
    sonuc = []
    try:
        for ad in os.listdir(OTURUMLAR):
            if ad.endswith(".json"):
                try:
                    with io.open(os.path.join(OTURUMLAR, ad), encoding="utf-8") as f:
                        sonuc.append(json.load(f))
                except Exception:
                    pass
    except OSError:
        pass
    return sonuc


def saat(ts):
    return datetime.datetime.fromtimestamp(ts).strftime("%d.%m %H:%M")


def simdi():
    return time.time()
