"""Merkez Beyin günlük yedeği: sqlite3 backup API ile iki yere (OneDrive içi + OneDrive dışı), 14 gün tutar.

Kanca içinden `yedek_al` çağrılır; süre 500 ms'yi aşarsa `ayri_surec_baslat` ile kopuk alt süreç açılır.
CLI: python yedek.py --db <yol> [--tarih YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
from datetime import date, datetime
import os

import yollar  # noqa: E402
import re
import sqlite3
import subprocess
import sys
import time

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
TUTMA_GUN = 14
_DOSYA_KALIBI = re.compile(r"^beyin-(\d{8})\.db$")


def dis_klasoru_coz(db_yolu: str) -> str:
    """İkinci yedek klasörü: MERKEZ_YEDEK_DIS > db yanı/yedek-dis (başka diske almak için MERKEZ_YEDEK_DIS ver)."""
    env = os.environ.get("MERKEZ_YEDEK_DIS")
    if env:
        return env
    db_klasoru = os.path.dirname(os.path.abspath(db_yolu))
    return os.path.join(db_klasoru, "yedek-dis")


def hedef_klasorler(db_yolu: str) -> list[str]:
    """Günlük yedeğin yazılacağı iki klasör."""
    ic = os.path.join(os.path.dirname(os.path.abspath(db_yolu)), "yedekler", "gunluk")
    return [ic, dis_klasoru_coz(db_yolu)]


def _eskileri_temizle(klasor: str, bugun: date, gun: int = TUTMA_GUN) -> int:
    silinen = 0
    try:
        adlar = os.listdir(klasor)
    except OSError:
        return 0
    for ad in adlar:
        m = _DOSYA_KALIBI.match(ad)
        if not m:
            continue
        try:
            d = datetime.strptime(m.group(1), "%Y%m%d").date()
        except ValueError:
            continue
        if (bugun - d).days > gun:
            try:
                os.remove(os.path.join(klasor, ad))
                silinen += 1
            except OSError:
                pass
    return silinen


def yedek_al(db_yolu: str, tarih: str = "") -> dict:
    """db'yi iki hedefe `beyin-YYYYMMDD.db` olarak yedekler (geçici dosya + atomik taşıma); eskileri budar."""
    if not os.path.isfile(db_yolu):
        raise FileNotFoundError(db_yolu)
    gun = date.fromisoformat(tarih[:10]) if tarih else date.today()
    ad = f"beyin-{gun.strftime('%Y%m%d')}.db"
    yazilanlar: list[str] = []
    kaynak = sqlite3.connect(db_yolu, timeout=5.0)
    try:
        for klasor in hedef_klasorler(db_yolu):
            os.makedirs(klasor, exist_ok=True)
            gecici = os.path.join(klasor, ad + ".tmp")
            hedef = os.path.join(klasor, ad)
            if os.path.exists(gecici):
                os.remove(gecici)
            dst = sqlite3.connect(gecici)
            try:
                kaynak.backup(dst)
            finally:
                dst.close()
            os.replace(gecici, hedef)
            yazilanlar.append(hedef)
            _eskileri_temizle(klasor, gun)
    finally:
        kaynak.close()
    return {"yazilan": yazilanlar}


def ayri_surec_baslat(db_yolu: str, tarih: str = "") -> None:
    """Yedeği kancadan bağımsız, kopuk bir alt süreç olarak başlatır (beklemez)."""
    komut = [sys.executable, "-X", "utf8", os.path.join(BU_KLASOR, "yedek.py"), "--db", db_yolu]
    if tarih:
        komut += ["--tarih", tarih]
    bayraklar = 0
    if os.name == "nt":
        bayraklar = getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
    subprocess.Popen(
        komut,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=bayraklar,
        close_fds=True,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Merkez Beyin günlük yedeği")
    ap.add_argument("--db", required=True)
    ap.add_argument("--tarih", default="")
    args = ap.parse_args()
    t0 = time.perf_counter()
    sonuc = yedek_al(args.db, args.tarih)
    ms = (time.perf_counter() - t0) * 1000.0
    # Kopuk süreçte çalıştıysa bakım kaydını kendisi günceller.
    try:
        c = sqlite3.connect(args.db, timeout=5.0)
        try:
            c.execute("INSERT OR IGNORE INTO bakim_durumu (id) VALUES (1)")
            c.execute(
                "UPDATE bakim_durumu SET son_yedek = ?, yedek_ms = ? WHERE id = 1",
                ((args.tarih or date.today().isoformat())[:10], round(ms, 1)),
            )
            c.commit()
        finally:
            c.close()
    except sqlite3.Error:
        pass
    print(sonuc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
