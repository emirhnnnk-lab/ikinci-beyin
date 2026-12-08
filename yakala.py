"""Merkez Beyin 'Yakala' & 'Hatırla' aracı.

Saf Python 3.11 stdlib (`ctypes`, `struct`, `tkinter`, `sqlite3`, `ipaddress`, `urllib.parse`): dış paket gerekmez,
kayıt anında ağa çıkmaz, sistem başlangıcına/kayıt defterine izinsiz hiçbir şey yazmaz.

Özellikler:
1. **Yakala (`ekle` / `pencere`):**
   - URL, metin veya fikri `icerik/yakalananlar/YYYY-MM/` altına güvenli Markdown kartı olarak kaydeder.
   - URL'lerde SSRF / yerel ağ (`localhost`, özel IP, `.local`, `.internal`) kontrolü yapar; şifre ve API anahtarlarını maskeler.
   - Windows panosunu 1.0 sn zaman aşımlı ayrı alt süreçte (`--ic-pano-oku`) okur; kilitli pano arayüzü dondurmaz.
2. **Hatırla (`hatirla` veya pencere içinde `Ctrl+F`):**
   - Canlı `beyin.db` (`mode=ro`) üzerinde Türkçe FTS5/IDF ile arama yapar (`db.hafiza_ara`).
   - Seçilen kaydı Windows panosuna kopyalarken Microsoft'un 3 resmi gizlilik biçimini
     (`ExcludeClipboardContentFromMonitorProcessing`, `CanIncludeInClipboardHistory`, `CanUploadToCloudClipboard`)
     **ya hep ya hiç (all-or-nothing)** kuralıyla yazar: `Win+V` geçmişine ve Bulut Panosuna girmez.
3. **Kısayol Dinleyicisi (`dinle`, isteğe bağlı):**
   - `Ctrl+Alt+B` tuşunu `user32.RegisterHotKey` ile dinler ve basıldığında Yakala/Hatırla penceresini açar.

Kullanım:
  python -X utf8 yakala.py ekle "https://ornek.com/makale harika fikir" [--etiket icerik]
  python -X utf8 yakala.py hatirla "fırıncı bütçe" [--kopyala 1]
  python -X utf8 yakala.py pencere
  python -X utf8 yakala.py dinle
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import json
import os

import yollar  # noqa: E402
from pathlib import Path
import re
import struct
import subprocess
import sys
from urllib.parse import urlparse

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if BU_KLASOR not in sys.path:
    sys.path.insert(0, BU_KLASOR)

import db  # noqa: E402

ISTANBUL_TZ = timezone(timedelta(hours=3))
_UST_DIZIN = os.path.dirname(BU_KLASOR)
if os.path.basename(BU_KLASOR).lower() == "gelistirme":
    _UST_DIZIN = os.path.dirname(_UST_DIZIN)
VARSAYILAN_YAKALA_KOK = os.path.join(yollar.kok(), "yakalananlar")

URL_KALIP = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
GIZLI_MASKE = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|AIza[0-9A-Za-z_-]{30,}|AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9-]{10,}"
    r"|(?:şifre|sifre|parola|password|secret|api[_-]?key)\s*[:=]\s*\S+"
    r"|\b(?:\d[ -]?){13,19}\b)",
    re.IGNORECASE,
)


def _ip_yasak_mi(ip) -> bool:
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        return True
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None and _ip_yasak_mi(mapped):
        return True
    return False


def guvenli_url_mi(url: str) -> tuple[bool, str]:
    """Yalnız genel (public) HTTP/HTTPS adreslerini kabul eder; yerel/özel ağ ve kimlik bilgili URL'leri reddeder."""
    try:
        p = urlparse((url or "").strip())
    except ValueError:
        return False, "gecersiz_url"
    if p.scheme.lower() not in ("http", "https"):
        return False, "yalniz_http_https"
    if p.username or p.password:
        return False, "url_kimlik_bilgisi_yasak"
    host = (p.hostname or "").strip().lower().rstrip(".")
    if not host or "%" in host or "%" in (p.netloc or ""):
        return False, "sunucu_yok_veya_zone_yasak"
    if host in ("localhost", "ip6-localhost") or host.endswith((".local", ".internal", ".localhost", ".home.arpa")):
        return False, "yerel_sunucu_yasak"
    try:
        ip = ipaddress.ip_address(host)
        if _ip_yasak_mi(ip):
            return False, "ozel_ip_yasak"
    except ValueError:
        # Sayısal/hex tek parça host hilelerini engelle
        son = host.rsplit(".", 1)[-1]
        if son.isdigit() or son.startswith("0x"):
            return False, "sayisal_host_yasak"
    return True, "ok"


def metin_maskele(metin: str) -> str:
    return GIZLI_MASKE.sub("[REDACTED]", metin or "").strip()


def yakala_kaydet(
    metin: str,
    baslik: str = "",
    etiket: str = "",
    hedef_kok: str | None = None,
    simdi_iso: str = "",
    beyne: bool | None = None,
    db_yolu: str | None = None,
) -> dict:
    """Metin veya URL'yi yakalama kutusuna tekil Markdown kartı olarak kaydeder (ağa çıkmaz).

    Kart md'ye EK olarak beyne (`islenmemis`, dosya='yakalananlar/YYYY-MM/<ad>.md') da düşer; beyin hatası md
    kaydını bozmaz. `beyne=None` iken yalnız GERÇEK yakalama kökünde (hedef_kok/MERKEZ_YAKALA_KOK verilmemişse) yazar."""
    temiz = metin_maskele(metin)
    if not temiz:
        raise ValueError("Yakalanacak metin boş olamaz.")

    urller = URL_KALIP.findall(temiz)
    engellenen_urller: list[dict] = []
    gecerli_urller: list[str] = []
    for u in urller:
        ok, neden = guvenli_url_mi(u)
        if ok:
            gecerli_urller.append(u)
        else:
            engellenen_urller.append({"url": u, "neden": neden})
    if urller and not gecerli_urller and engellenen_urller:
        return {
            "durum": "guvensiz_url",
            "mesaj": f"Yerel/özel adres yakalanmaz ({engellenen_urller[0]['neden']}).",
            "engellenen": engellenen_urller,
        }

    simdi = db._iso_coz(db._simdi_iso(simdi_iso))
    ay_klasor = os.path.join(hedef_kok or os.environ.get("MERKEZ_YAKALA_KOK") or VARSAYILAN_YAKALA_KOK, simdi.strftime("%Y-%m"))
    os.makedirs(ay_klasor, exist_ok=True)

    ham_baslik = baslik.strip() or (gecerli_urller[0] if gecerli_urller else temiz.splitlines()[0][:60])
    slug = re.sub(r"[^a-z0-9]+", "-", db._tr_katla(metin_maskele(ham_baslik))).strip("-")[:36] or "not"
    kisa_hash = hashlib.sha256(f"{simdi.isoformat()}:{temiz}".encode("utf-8")).hexdigest()[:8]
    dosya_adi = f"{simdi.strftime('%Y%m%d-%H%M%S')}-{slug}-{kisa_hash}.md"
    tam_yol = os.path.join(ay_klasor, dosya_adi)

    etiket_t = re.sub(r"[^a-z0-9,_-]+", "", db._tr_katla(etiket or "gelen"))
    kart_satir = [
        "---",
        f"tarih: {simdi.isoformat(timespec='seconds')}",
        f"etiket: {etiket_t or 'gelen'}",
        f"kaynak_url: {gecerli_urller[0] if gecerli_urller else ''}",
        "durum: bekliyor",
        "---",
        "",
        f"# {metin_maskele(ham_baslik)[:90]}",
        "",
        temiz,
        "",
    ]
    with open(tam_yol, "w", encoding="utf-8") as f:
        f.write("\n".join(kart_satir))

    beyin_id: int | None = None
    beyin_hata = ""
    if beyne is None:
        beyne = hedef_kok is None and not os.environ.get("MERKEZ_YAKALA_KOK")
    if beyne:
        try:
            beyin_id = db.yakala_karti_ekle(
                f"{simdi.strftime('%Y-%m')}/{dosya_adi}",
                chr(10).join(kart_satir),
                db_path=db_yolu,
                simdi_iso=simdi_iso,
            )
        except Exception as exc:  # noqa: BLE001  beyin yazılamazsa kart md'de güvende
            beyin_hata = f"{type(exc).__name__}: {str(exc)[:80]}"

    return {
        "durum": "kaydedildi",
        "dosya": tam_yol,
        "urller": gecerli_urller,
        "engellenen": engellenen_urller,
        "beyin_islenmemis_id": beyin_id,
        "beyin_hata": beyin_hata,
    }


# --- Windows Güvenli Pano Okuma & Bulut Panosuna Sızdırmayan Yazma ---

def _win_pano_oku_dogrudan() -> str:
    """Yalnız alt süreçten çağrılır: CF_UNICODETEXT (13) okur, sıra numarası değiştiyse reddeder."""
    if os.name != "nt":
        return ""
    import ctypes  # noqa: PLC0415

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.GetClipboardData.restype = ctypes.c_void_p

    sira_once = user32.GetClipboardSequenceNumber()
    if not user32.OpenClipboard(None):
        return ""
    metin = ""
    try:
        if user32.IsClipboardFormatAvailable(13):  # CF_UNICODETEXT
            h = user32.GetClipboardData(13)
            if h:
                ptr = kernel32.GlobalLock(h)
                if ptr:
                    try:
                        metin = ctypes.wstring_at(ptr)
                    finally:
                        kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()
    sira_sonra = user32.GetClipboardSequenceNumber()
    if sira_once != sira_sonra:
        return ""
    return metin[:4000]


def pano_oku_izole(zaman_asimi_sn: float = 1.0) -> str:
    """Ana süreci kilitli pano sahiplerinden korumak için panoyu 1 sn zaman aşımlı alt süreçte okur."""
    if os.name != "nt":
        return ""
    try:
        r = subprocess.run(
            [sys.executable, "-X", "utf8", os.path.abspath(__file__), "--ic-pano-oku"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=zaman_asimi_sn,
            check=False,
        )
        return (r.stdout or "").strip() if r.returncode == 0 else ""
    except Exception:  # noqa: BLE001
        return ""


def gizli_pano_formatlari_hazirla(metin: str, format_kaydet_fn) -> list[tuple[int, bytes]]:
    """Windows pano geçmişi (`Win+V`), bulut panosu ve pano izleyicilerini kapatan format yüklerini üretir.

    Birim testlerinde `format_kaydet_fn` enjekte edilerek gerçek panoya dokunmadan doğrulanabilir.
    """
    if not metin:
        raise ValueError("Kopyalanacak metin boş olamaz.")
    fmt_monitor = int(format_kaydet_fn("ExcludeClipboardContentFromMonitorProcessing"))
    fmt_history = int(format_kaydet_fn("CanIncludeInClipboardHistory"))
    fmt_cloud = int(format_kaydet_fn("CanUploadToCloudClipboard"))
    if not (fmt_monitor and fmt_history and fmt_cloud):
        raise RuntimeError("Gizlilik pano biçimleri kaydedilemedi; kopyalama iptal edildi.")
    utf16_bytes = metin.encode("utf-16-le") + b"\x00\x00"
    return [
        (fmt_monitor, b"\x00"),
        (fmt_history, struct.pack("<I", 0)),
        (fmt_cloud, struct.pack("<I", 0)),
        (13, utf16_bytes),  # CF_UNICODETEXT en son yazılır
    ]


def panoya_gizli_kopyala(metin: str) -> bool:
    """Metni Windows panosuna ya-hep-ya-hiç gizlilik işaretleriyle yazar; hata olursa panoyu boşaltır."""
    if os.name != "nt":
        raise RuntimeError("Gizli pano kopyalama yalnız Windows'ta desteklenir.")
    import ctypes  # noqa: PLC0415

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    GMEM_MOVEABLE = 0x0002

    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    user32.RegisterClipboardFormatW.argtypes = [ctypes.c_wchar_p]
    user32.RegisterClipboardFormatW.restype = ctypes.c_uint
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = ctypes.c_int
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_int
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CreateWindowExW.argtypes = [
        ctypes.c_uint,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_uint,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    user32.CreateWindowExW.restype = ctypes.c_void_p
    user32.DestroyWindow.argtypes = [ctypes.c_void_p]
    user32.DestroyWindow.restype = ctypes.c_int

    yukler = gizli_pano_formatlari_hazirla(metin, user32.RegisterClipboardFormatW)
    owner = user32.CreateWindowExW(0, "STATIC", "", 0, 0, 0, 0, 0, None, None, None, None)
    if not owner:
        raise RuntimeError("Geçici pano sahibi penceresi açılamadı.")
    try:
        if not user32.OpenClipboard(owner):
            raise RuntimeError("Pano açılamadı (başka süreç kilitliyor olabilir).")
        try:
            if not user32.EmptyClipboard():
                raise RuntimeError("Pano temizlenemedi.")
            for fmt, ham in yukler:
                h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(ham))
                if not h_mem:
                    user32.EmptyClipboard()
                    raise MemoryError("GlobalAlloc başarısız.")
                ptr = kernel32.GlobalLock(h_mem)
                if not ptr:
                    kernel32.GlobalFree(h_mem)
                    user32.EmptyClipboard()
                    raise RuntimeError("GlobalLock başarısız.")
                ctypes.memmove(ptr, ham, len(ham))
                kernel32.GlobalUnlock(h_mem)
                if not user32.SetClipboardData(fmt, h_mem):
                    kernel32.GlobalFree(h_mem)
                    user32.EmptyClipboard()
                    raise RuntimeError(f"SetClipboardData başarısız (format={fmt}).")
        finally:
            user32.CloseClipboard()
    finally:
        user32.DestroyWindow(owner)
    return True


def hatirla_ara(sorgu: str, db_yolu: str | None = None, limit: int = 10) -> list[dict]:
    """Canlı `beyin.db` (`mode=ro`) üzerinde hızlı Hatırla araması yapar."""
    yol = db_yolu or db._varsayilan_db_yolu()
    if not os.path.isfile(yol):
        return []
    uri = Path(os.path.abspath(yol)).as_uri() + "?mode=ro"
    conn = db.sqlite3.connect(uri, uri=True, timeout=2.0)
    conn.row_factory = db.sqlite3.Row
    try:
        yanit = db.hafiza_ara(sorgu=sorgu, limit=limit, conn=conn)
        return [
            {
                "anahtar": r["anahtar"],
                "konu": r.get("konu") or "",
                "kategori": r.get("kategori") or "",
                "tarih": (r.get("guncelleme_zamani") or "")[:10],
                "icerik": r.get("icerik") or "",
            }
            for r in yanit.get("sonuclar", [])
        ]
    finally:
        conn.close()


def pencere_ac(baslangic_modu: str = "yakala", db_yolu: str | None = None) -> None:
    """Koyu temalı Yakala & Hatırla (`Ctrl+F` ile geçişli) tkinter penceresi."""
    import tkinter as tk  # noqa: PLC0415

    pano_metin = pano_oku_izole(1.0) if baslangic_modu == "yakala" else ""
    root = tk.Tk()
    root.title("Merkez Beyin — Yakala / Hatırla (Ctrl+F geçiş, Esc çıkış)")
    root.geometry("620x380")
    root.configure(bg="#0d0c0a")
    root.attributes("-topmost", True)

    mod = tk.StringVar(value=baslangic_modu)
    durum_var = tk.StringVar(value="Enter / Ctrl+Enter: Kaydet | Ctrl+F: Hatırla moduna geç | Esc: Kapat")

    ust = tk.Label(root, textvariable=durum_var, bg="#0d0c0a", fg="#d9a441", font=("Consolas", 9), anchor="w")
    ust.pack(fill="x", padx=12, pady=(10, 4))

    cerceve = tk.Frame(root, bg="#0d0c0a")
    cerceve.pack(fill="both", expand=True, padx=12, pady=4)

    # Yakala bileşenleri
    yakala_frame = tk.Frame(cerceve, bg="#0d0c0a")
    metin_kutusu = tk.Text(
        yakala_frame, bg="#171411", fg="#ece7da", insertbackground="#d9a441", font=("Consolas", 10), height=12, wrap="word"
    )
    metin_kutusu.pack(fill="both", expand=True)
    if pano_metin:
        metin_kutusu.insert("1.0", pano_metin)

    # Hatırla bileşenleri
    hatirla_frame = tk.Frame(cerceve, bg="#0d0c0a")
    arama_var = tk.StringVar()
    arama_giris = tk.Entry(hatirla_frame, textvariable=arama_var, bg="#171411", fg="#ece7da", insertbackground="#d9a441", font=("Consolas", 11))
    arama_giris.pack(fill="x", pady=(0, 6))
    liste = tk.Listbox(hatirla_frame, bg="#171411", fg="#ece7da", selectbackground="#d9a441", selectforeground="#0d0c0a", font=("Consolas", 10), height=6)
    liste.pack(fill="x", pady=(0, 6))
    onizleme = tk.Text(hatirla_frame, bg="#12100e", fg="#d8cfb5", font=("Consolas", 9), height=7, wrap="word")
    onizleme.pack(fill="both", expand=True)
    sonuclar_bellek: list[dict] = []

    def _arama_guncelle(*_a):
        nonlocal sonuclar_bellek
        sonuclar_bellek = hatirla_ara(arama_var.get(), db_yolu=db_yolu, limit=12)
        liste.delete(0, "end")
        onizleme.delete("1.0", "end")
        for s in sonuclar_bellek:
            liste.insert("end", f"[{s['konu'] or 'belge'}] {s['anahtar']} ({s['tarih']})")
        if sonuclar_bellek:
            liste.selection_set(0)
            _secim_goster()

    def _secim_goster(*_a):
        sec = liste.curselection()
        if not sec or sec[0] >= len(sonuclar_bellek):
            return
        onizleme.delete("1.0", "end")
        onizleme.insert("1.0", sonuclar_bellek[sec[0]]["icerik"])

    arama_var.trace_add("write", _arama_guncelle)
    liste.bind("<<ListboxSelect>>", _secim_goster)

    def _mod_uygula():
        if mod.get() == "yakala":
            hatirla_frame.pack_forget()
            yakala_frame.pack(fill="both", expand=True)
            durum_var.set("YAKALA | Ctrl+Enter: Kaydet | Ctrl+F: Hatırla aramasına geç | Esc: Kapat")
            metin_kutusu.focus_set()
        else:
            yakala_frame.pack_forget()
            hatirla_frame.pack(fill="both", expand=True)
            durum_var.set("HATIRLA (Gizli Pano) | Enter: Seçileni kopyala | Ctrl+F: Yakala'ya dön | Esc: Kapat")
            _arama_guncelle()
            arama_giris.focus_set()

    def _aksiyon(_e=None):
        if mod.get() == "yakala":
            icerik = metin_kutusu.get("1.0", "end").strip()
            if not icerik:
                durum_var.set("Boş metin kaydedilmez.")
                return "break"
            r = yakala_kaydet(icerik, db_yolu=db_yolu)
            if r["durum"] == "kaydedildi":
                root.destroy()
            else:
                durum_var.set(r.get("mesaj") or r["durum"])
            return "break"
        sec = liste.curselection()
        if sec and sec[0] < len(sonuclar_bellek):
            try:
                panoya_gizli_kopyala(sonuclar_bellek[sec[0]]["icerik"])
                root.destroy()
            except Exception as exc:  # noqa: BLE001
                durum_var.set(f"Kopyalama hatası: {exc}")
        return "break"

    def _degistir(_e=None):
        mod.set("hatirla" if mod.get() == "yakala" else "yakala")
        _mod_uygula()
        return "break"

    root.bind("<Escape>", lambda _e: root.destroy())
    root.bind("<Control-f>", _degistir)
    root.bind("<Control-F>", _degistir)
    root.bind("<Control-Return>", _aksiyon)
    arama_giris.bind("<Return>", _aksiyon)
    liste.bind("<Return>", _aksiyon)

    _mod_uygula()
    root.mainloop()


def kisayol_dinle(db_yolu: str | None = None) -> None:
    """Windows'ta `Ctrl+Alt+B` kısayolunu dinler; tuşa basılınca Yakala/Hatırla penceresini açar."""
    if os.name != "nt":
        raise RuntimeError("Global kısayol dinleyicisi yalnız Windows'ta çalışır.")
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    user32 = ctypes.windll.user32
    MOD_ALT = 0x0001
    MOD_CONTROL = 0x0002
    MOD_NOREPEAT = 0x4000
    VK_B = 0x42
    WM_HOTKEY = 0x0312

    if not user32.RegisterHotKey(None, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_B):
        raise RuntimeError("Ctrl+Alt+B kısayolu başka bir uygulamada kayıtlı veya açılamadı.")
    print("Yakala dinleyicisi aktif (Ctrl+Alt+B). Durdurmak için Ctrl+C.")
    msg = wintypes.MSG()
    try:
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY:
                subprocess.Popen([sys.executable, "-X", "utf8", os.path.abspath(__file__), "pencere"] + (["--db", db_yolu] if db_yolu else []))
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    finally:
        user32.UnregisterHotKey(None, 1)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if "--ic-pano-oku" in sys.argv:
        sys.stdout.write(_win_pano_oku_dogrudan())
        return

    ap = argparse.ArgumentParser(description="Merkez Beyin Yakala & Hatırla aracı")
    sub = ap.add_subparsers(dest="komut")

    p_ekle = sub.add_parser("ekle", help="Metin veya URL'yi yakalama kutusuna kaydet")
    p_ekle.add_argument("metin")
    p_ekle.add_argument("--baslik", default="")
    p_ekle.add_argument("--etiket", default="gelen")
    p_ekle.add_argument("--hedef", default=None)

    p_hat = sub.add_parser("hatirla", help="Merkez Beyin'de ara ve isteğe bağlı gizli panoya kopyala")
    p_hat.add_argument("sorgu", nargs="?", default="")
    p_hat.add_argument("--db", default=None)
    p_hat.add_argument("--limit", type=int, default=10)
    p_hat.add_argument("--kopyala", type=int, default=0, help="1-tabanlı sonuç numarasını gizli panoya kopyala")

    p_pen = sub.add_parser("pencere", help="Yakala/Hatırla masaüstü penceresini aç")
    p_pen.add_argument("--mod", choices=["yakala", "hatirla"], default="yakala")
    p_pen.add_argument("--db", default=None)

    p_al = sub.add_parser("beyne-al", help="Yakalananlar klasöründeki beyinde olmayan kartları beyne al (toplu telafi)")
    p_al.add_argument("--kok", default=None)
    p_al.add_argument("--db", default=None)

    p_din = sub.add_parser("dinle", help="Ctrl+Alt+B global kısayolunu dinle")
    p_din.add_argument("--db", default=None)

    args = ap.parse_args()
    if args.komut == "ekle":
        try:
            sonuc = yakala_kaydet(args.metin, baslik=args.baslik, etiket=args.etiket, hedef_kok=args.hedef)
        except (ValueError, OSError) as e:
            print(f"HATA: {e}", file=sys.stderr)
            sys.exit(1)
        print(json.dumps(sonuc, ensure_ascii=False, indent=2))
        if sonuc.get("durum") != "kaydedildi":
            sys.exit(2)
        return
    if args.komut == "hatirla":
        sonuclar = hatirla_ara(args.sorgu, db_yolu=args.db, limit=args.limit)
        if args.kopyala and 1 <= args.kopyala <= len(sonuclar):
            secilen = sonuclar[args.kopyala - 1]
            panoya_gizli_kopyala(secilen["icerik"])
            print(json.dumps({"durum": "gizli_panoya_kopyalandi", "anahtar": secilen["anahtar"]}, ensure_ascii=False))
            return
        print(json.dumps(sonuclar, ensure_ascii=False, indent=2))
        return
    if args.komut == "beyne-al":
        print(json.dumps(db.yakalananlari_beyne_al(args.kok or VARSAYILAN_YAKALA_KOK, db_path=args.db), ensure_ascii=False, indent=2))
        return
    if args.komut == "dinle":
        kisayol_dinle(db_yolu=args.db)
        return
    pencere_ac(baslangic_modu=getattr(args, "mod", "yakala"), db_yolu=getattr(args, "db", None))


if __name__ == "__main__":
    main()
