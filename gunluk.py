# -*- coding: utf-8 -*-
"""gunluk.py (v3 Adım 1): günde bir kez koşan öz-denetim. Sonucu veritabanının yanındaki saglik.json'a yazar;
kanca şefin ilk kartına tek satır olarak basar (sorun yoksa "SAĞLIK: tamam ...", varsa UYARILAR altında).

Yaptıkları (hepsi yerel, ağ yok, API kredisi yok):
  1. Son yedek var mı, kaç saatlik?
  2. Geri yükleme provası: son yedek geçici klasöre kopyalanır, bütünlüğü ve kayıt sayısı kontrol edilir.
  3. Duman: kanca.py o kopya üstünde ayrı süreçte çağrılır; "MERKEZ BEYİN" kartı basıyor mu?
  4. Canlı veritabanı hızlı bütünlük kontrolü (salt-okur).
  5. Üç aydan eski gösterim izi dosyalarını siler.
Kanca bunu günde bir kez ayrı süreçte başlatır (gunluk.damga). Elle: python gunluk.py [--db yol]
"""
from __future__ import annotations

import glob
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if BU_KLASOR not in sys.path:
    sys.path.insert(0, BU_KLASOR)

import db  # noqa: E402


def _son_yedek(db_yolu: str) -> tuple[str, float]:
    """(yol, yaş saat). Yedek klasörleri yedek.py'den; yoksa veritabanının yanındaki yedekler\\."""
    klasorler: list[str] = []
    try:
        import yedek  # noqa: PLC0415

        klasorler = [k for k in yedek.hedef_klasorler(db_yolu) if k]
    except Exception:  # noqa: BLE001
        pass
    klasorler.append(os.path.join(os.path.dirname(db_yolu), "yedekler"))
    adaylar: list[str] = []
    for k in dict.fromkeys(klasorler):
        adaylar.extend(glob.glob(os.path.join(k, "*.db")))
    adaylar = [a for a in adaylar if os.path.isfile(a) and os.path.getsize(a) > 0]
    if not adaylar:
        return "", -1.0
    en_yeni = max(adaylar, key=os.path.getmtime)
    return en_yeni, (time.time() - os.path.getmtime(en_yeni)) / 3600.0


def _say(yol: str) -> tuple[str, int]:
    con = sqlite3.connect("file:" + yol.replace("\\", "/") + "?mode=ro", uri=True)
    try:
        b = con.execute("PRAGMA quick_check").fetchone()[0]
        n = con.execute("SELECT COUNT(*) FROM hafiza").fetchone()[0]
        return str(b), int(n)
    finally:
        con.close()


def _duman(kopya_db: str, calisma: str) -> str:
    """Kopya veritabanı üstünde kancayı gerçek sözleşmesiyle (stdin JSON -> stdout JSON) çağırır. '' = geçti."""
    env = dict(os.environ)
    env.update({
        "MERKEZ_BEYIN_DB": kopya_db, "MERKEZ_KANCA_LOG": os.path.join(calisma, "kanca.log"),
        "MERKEZ_YEDEK_DIS": os.path.join(calisma, "dis"), "MERKEZ_SENKRON": "0", "MERKEZ_KASA_AYNA": "0",
        "MERKEZ_MCP_TARA": "0", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
    })
    env.pop("MERKEZ_GUNLUK", None)
    girdi = json.dumps({"session_id": "gunluk-duman", "prompt": "günlük duman testi", "hook_event_name": "UserPromptSubmit"})
    try:
        r = subprocess.run(
            [sys.executable, "-X", "utf8", "-B", os.path.join(BU_KLASOR, "kanca.py")],
            input=girdi.encode("utf-8"), capture_output=True, timeout=30, env=env, cwd=BU_KLASOR,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
    except Exception as exc:  # noqa: BLE001
        return f"kanca çalışmadı ({type(exc).__name__})"
    cikti = r.stdout.decode("utf-8", "replace").strip()
    if os.path.exists(os.path.join(BU_KLASOR, "KAPALI")):
        return "KAPALI dosyası duruyor: kanca kapalı (hafıza basılmıyor)"
    if r.returncode != 0:
        return f"kanca çıkış kodu {r.returncode}"
    try:
        metin = json.loads(cikti)["hookSpecificOutput"]["additionalContext"]
    except Exception:  # noqa: BLE001
        return "kanca kart basmadı (çıktı boş ya da bozuk)"
    return "" if "MERKEZ BEYİN" in metin else "kanca kartında MERKEZ BEYİN başlığı yok"


def calistir(db_yolu: str | None = None, simdi: datetime | None = None) -> dict:
    db_yolu = os.path.abspath(str(db._db_yolunu_coz(db_yolu)))
    veri = os.path.dirname(db_yolu)
    simdi = simdi or datetime.now(db.ISTANBUL_TZ)
    sorun: list[str] = []
    yapilan: list[str] = []

    yedek_yol, yas = _son_yedek(db_yolu)
    if not yedek_yol:
        sorun.append("hiç yedek yok")
    elif yas > 30:
        sorun.append(f"son yedek {int(yas)} saat önce ({os.path.basename(yedek_yol)})")
    else:
        yapilan.append(f"yedek {int(yas)} sa")

    try:
        canli_b, canli_n = _say(db_yolu)
        if canli_b != "ok":
            sorun.append("canlı veritabanı bütünlük: " + canli_b[:60])
    except Exception as exc:  # noqa: BLE001
        canli_n = -1
        sorun.append(f"canlı veritabanı açılamadı ({type(exc).__name__})")

    if yedek_yol:
        calisma = tempfile.mkdtemp(prefix="beyin-gunluk-")
        try:
            kopya = os.path.join(calisma, "beyin.db")
            shutil.copy2(yedek_yol, kopya)
            b, n = _say(kopya)
            if b != "ok":
                sorun.append("yedek bütünlük: " + b[:60])
            elif canli_n > 0 and n < 0.8 * canli_n:
                sorun.append(f"yedekte kayıt az ({n} / canlı {canli_n})")
            else:
                yapilan.append("geri yükleme provası")
                d = _duman(kopya, calisma)
                if d:
                    sorun.append("duman: " + d)
                else:
                    yapilan.append("duman")
        except Exception as exc:  # noqa: BLE001
            sorun.append(f"geri yükleme provası koşmadı ({type(exc).__name__}: {str(exc)[:50]})")
        finally:
            shutil.rmtree(calisma, ignore_errors=True)

    try:  # üç aydan eski gösterim izleri
        sinir = (simdi.year * 12 + simdi.month - 1) - 3
        for f in glob.glob(os.path.join(veri, "iz", "gosterim-*.jsonl")):
            ay = os.path.basename(f)[9:15]
            if ay.isdigit() and (int(ay[:4]) * 12 + int(ay[4:6]) - 1) < sinir:
                os.remove(f)
    except Exception:  # noqa: BLE001
        pass

    try:  # v3 Adım 2: haftalık yakım satırı (dökümler salt-okur; veri yoksa sessiz)
        import yakim  # noqa: PLC0415

        yakim.yaz(veri)
    except Exception:  # noqa: BLE001
        pass

    sonuc = {"zaman": simdi.isoformat(timespec="seconds"), "sorun": sorun, "ozet": ", ".join(yapilan)}
    with io.open(os.path.join(veri, "saglik.json"), "w", encoding="utf-8") as f:
        json.dump(sonuc, f, ensure_ascii=False)
    return sonuc


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    yol = sys.argv[sys.argv.index("--db") + 1] if "--db" in sys.argv else None
    print(json.dumps(calistir(yol), ensure_ascii=False))
