"""Merkez Beyin yedekten geri dönüş (TEK güvenli yol; dosya kopyalama YASAK).

Kullanım:
  python -X utf8 geri_yukle.py --liste [--db <yol>]
  python -X utf8 geri_yukle.py --yedek <dosya|beyin-YYYYMMDD.db> --db <yol>            (yalnız ne yapacağını yazar)
  python -X utf8 geri_yukle.py --yedek <dosya|beyin-YYYYMMDD.db> --db <yol> --onay      (gerçekten geri yükler)

Neden betik: WAL modundaki ve açık süreçleri olan beyin.db üstüne dosya kopyalamak eski `-wal` içeriğinin yeni
dosyaya uygulanmasına ve bozulmaya yol açabilir. Burada sqlite3 backup API kullanılır.

--onay ile sırasıyla: (1) yedeğe `PRAGMA integrity_check`, (2) mevcut db'nin ANLIK yedeği
(`<db klasörü>\\yedekler\\geri-yukleme-oncesi\\beyin-onces-<zaman>.db`, o da doğrulanır), (3) backup API ile geri yükleme,
(4) sonuçta `integrity_check` + kayıt sayıları. Süreçleri ÖLDÜRMEZ; açık `mcp_beyin.py` süreci varsa uyarır.
Varsayılan db yolu YOK: --yedek için --db zorunlu; --liste'de --db yoksa çözülen yol açıkça basılır.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import os

import yollar  # noqa: E402
import re
import sqlite3
import sys
from pathlib import Path

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if BU_KLASOR not in sys.path:
    sys.path.insert(0, BU_KLASOR)

import yedek as yedek_modulu  # noqa: E402

_DOSYA = re.compile(r"^beyin-(\d{8})\.db$")


def _varsayilan_db() -> str:
    env = os.environ.get("MERKEZ_BEYIN_DB")
    if env:
        return env
    return os.path.join(yollar.kok(), "beyin.db")


def _salt_okur(yol: str) -> sqlite3.Connection:
    return sqlite3.connect(Path(os.path.abspath(yol)).as_uri() + "?mode=ro", uri=True, timeout=5.0)


def _sayilar(yol: str) -> dict:
    """Yedek/db içindeki canlı kayıt, arşiv, iş sayıları (tablo yoksa None)."""
    c = _salt_okur(yol)
    try:
        sonuc = {}
        for ad, sql in (
            ("hafiza", "SELECT COUNT(*) FROM hafiza"),
            ("arsiv", "SELECT COUNT(*) FROM hafiza_arsiv"),
            ("is", "SELECT COUNT(*) FROM is_kuyrugu"),
        ):
            try:
                sonuc[ad] = c.execute(sql).fetchone()[0]
            except sqlite3.Error:
                sonuc[ad] = None
        return sonuc
    finally:
        c.close()


def _butunluk(yol: str) -> str:
    c = _salt_okur(yol)
    try:
        return str(c.execute("PRAGMA integrity_check").fetchone()[0])
    finally:
        c.close()


def yedekleri_listele(db_yolu: str) -> list[dict]:
    """İki yedek klasöründeki günlük yedekler (en yeni önde): klasör, ad, tarih, boyut, sayılar."""
    sonuc: list[dict] = []
    for klasor in yedek_modulu.hedef_klasorler(db_yolu):
        if not os.path.isdir(klasor):
            continue
        for ad in sorted(os.listdir(klasor), reverse=True):
            m = _DOSYA.match(ad)
            if not m:
                continue
            tam = os.path.join(klasor, ad)
            try:
                sayilar = _sayilar(tam)
            except sqlite3.Error as exc:
                sayilar = {"hata": str(exc)[:60]}
            t = m.group(1)
            sonuc.append(
                {
                    "klasor": klasor,
                    "ad": ad,
                    "tam_yol": tam,
                    "tarih": f"{t[:4]}-{t[4:6]}-{t[6:]}",
                    "boyut_kb": round(os.path.getsize(tam) / 1024.0, 1),
                    "sayilar": sayilar,
                }
            )
    sonuc.sort(key=lambda x: (x["tarih"], x["klasor"]), reverse=True)
    return sonuc


def _yedek_coz(deger: str, db_yolu: str) -> str:
    if os.path.isfile(deger):
        return os.path.abspath(deger)
    for klasor in yedek_modulu.hedef_klasorler(db_yolu):
        aday = os.path.join(klasor, deger)
        if os.path.isfile(aday):
            return aday
    raise FileNotFoundError(f"yedek bulunamadı: {deger}")


def _acik_mcp_sayisi() -> int | None:
    try:
        import psutil  # noqa: PLC0415
    except ImportError:
        return None
    n = 0
    for p in psutil.process_iter(["name"]):
        try:
            if "python" in (p.info.get("name") or "").lower() and "mcp_beyin.py" in " ".join(p.cmdline()).replace("\\", "/"):
                n += 1
        except Exception:  # noqa: BLE001
            continue
    return n


def geri_yukle(yedek_yolu: str, db_yolu: str, onay: bool, cikti=print) -> int:
    """0 = başarılı (ya da onaysız plan), 1 = doğrulama hatası, 2 = kullanım hatası."""
    if not os.path.isfile(db_yolu):
        cikti(f"HATA: hedef db yok: {db_yolu}")
        return 2
    yedek_yolu = os.path.abspath(yedek_yolu)
    if os.path.normcase(yedek_yolu) == os.path.normcase(os.path.abspath(db_yolu)):
        cikti("HATA: yedek ile hedef aynı dosya")
        return 2
    kontrol = _butunluk(yedek_yolu)
    yedek_sayi = _sayilar(yedek_yolu)
    simdiki_sayi = _sayilar(db_yolu)
    onces_klasor = os.path.join(os.path.dirname(os.path.abspath(db_yolu)), "yedekler", "geri-yukleme-oncesi")
    cikti(f"HEDEF db      : {os.path.abspath(db_yolu)}  (şimdiki: {simdiki_sayi})")
    cikti(f"YEDEK         : {yedek_yolu}  (içinde: {yedek_sayi}; integrity_check: {kontrol})")
    if kontrol != "ok":
        cikti("DURDU: yedek bütünlük kontrolünden geçmedi; geri yüklenmez.")
        return 1
    acik = _acik_mcp_sayisi()
    if acik:
        cikti(f"UYARI: {acik} açık mcp_beyin.py süreci var. Geri yükleme backup API ile yapılır (dosya kopyası değil) ama "
              "en güvenlisi bütün Claude pencerelerini kapatmaktır.")
    if not onay:
        cikti(f"PLAN (--onay yok, hiçbir şey değişmedi): önce mevcut db'nin anlık yedeği {onces_klasor} altına alınır, "
              "sonra yedek backup API ile geri yüklenir, en sonda integrity_check yapılır. Çalıştırmak için --onay ekle.")
        return 0

    os.makedirs(onces_klasor, exist_ok=True)
    onces = os.path.join(onces_klasor, f"beyin-onces-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db")
    kaynak = sqlite3.connect(db_yolu, timeout=10.0)
    hedef_yedek = sqlite3.connect(onces)
    try:
        kaynak.backup(hedef_yedek)
    finally:
        hedef_yedek.close()
        kaynak.close()
    onces_kontrol = _butunluk(onces)
    cikti(f"ÖNCE-YEDEK    : {onces} (integrity_check: {onces_kontrol}, {_sayilar(onces)})")
    if onces_kontrol != "ok":
        cikti("DURDU: mevcut db'nin anlık yedeği doğrulanamadı; geri yükleme yapılmadı.")
        return 1

    src = _salt_okur(yedek_yolu)
    dst = sqlite3.connect(db_yolu, timeout=15.0)
    try:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode = WAL")
        dst.commit()
    finally:
        src.close()
        dst.close()
    son = _butunluk(db_yolu)
    cikti(f"SONUÇ         : {os.path.abspath(db_yolu)} integrity_check: {son}; içinde: {_sayilar(db_yolu)}")
    if son != "ok":
        cikti(f"HATA: geri yüklenen db doğrulanamadı. Eski hâl: {onces}")
        return 1
    cikti(f"TAMAM. Geri dönmek için aynı betikle --yedek \"{onces}\" --db ... --onay")
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Merkez Beyin yedekten geri dönüş (backup API)")
    ap.add_argument("--liste", action="store_true", help="iki yedek klasöründeki günlük yedekleri listele")
    ap.add_argument("--yedek", default=None, help="geri yüklenecek yedek (tam yol ya da beyin-YYYYMMDD.db)")
    ap.add_argument("--db", default=None, help="hedef db (--yedek için ZORUNLU)")
    ap.add_argument("--onay", action="store_true", help="gerçekten geri yükle (yoksa yalnız plan yazılır)")
    a = ap.parse_args()

    if a.liste:
        db_yolu = a.db or _varsayilan_db()
        print(f"DB: {os.path.abspath(db_yolu)}" + ("" if a.db else "  (varsayılan; --db ile değiştir)"))
        liste = yedekleri_listele(db_yolu)
        if not liste:
            print("(yedek yok)")
        for y in liste:
            print(f"{y['tarih']}  {y['boyut_kb']:>9} KB  {y['sayilar']}  {y['tam_yol']}")
        return 0
    if a.yedek:
        if not a.db:
            print("HATA: --yedek için --db ZORUNLU (varsayılan db yok; yanlış db'ye yüklememek için)", file=sys.stderr)
            return 2
        try:
            yol = _yedek_coz(a.yedek, a.db)
        except FileNotFoundError as exc:
            print(f"HATA: {exc}", file=sys.stderr)
            return 2
        return geri_yukle(yol, a.db, a.onay)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
