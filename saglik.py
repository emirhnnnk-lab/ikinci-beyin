"""Merkez Beyin sağlık raporu (YALNIZ OKUR): bütünlük, yedek yaşı, senkron, sayılar, konular, MCP süreçleri.

Kullanım: python -X utf8 saglik.py [--db yol] [--json]
Veritabanını salt okunur (mode=ro) açar; şema göçü yapmaz, hiçbir şey yazmaz.
TEK İSTİSNA `--mcp-kaydet`: eski kodlu MCP süreçlerini tarar ve yalnız `bakim_durumu.mcp_eski` alanına yazar
(kanca günlük bakımda bunu kopuk alt süreç olarak başlatır; soğuk tarama ~1 sn sürdüğü için kancada yapılmaz).
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import glob
import json
import os

import yollar  # noqa: E402
import sqlite3
import sys
import time
from pathlib import Path

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
ISTANBUL_TZ = timezone(timedelta(hours=3))


def _db_yolu(arguman: str | None) -> str:
    if arguman:
        return arguman
    env = os.environ.get("MERKEZ_BEYIN_DB")
    if env:
        return env
    yol_dosyasi = os.path.join(BU_KLASOR, "db_yolu.txt")
    if os.path.isfile(yol_dosyasi):
        with open(yol_dosyasi, "r", encoding="utf-8-sig") as f:
            ilk = f.readline().strip()
        if ilk:
            return ilk
    return os.path.join(yollar.kok(), "beyin.db")


def _sorgu(conn: sqlite3.Connection, sql: str, params: tuple = ()):
    try:
        return conn.execute(sql, params).fetchall()
    except sqlite3.Error:
        return None


def _tek(conn: sqlite3.Connection, sql: str, params: tuple = (), varsayilan=None):
    satirlar = _sorgu(conn, sql, params)
    if not satirlar:
        return varsayilan
    return satirlar[0][0]


def _mcp_surecleri() -> dict:
    """Çalışan mcp_beyin.py süreç sayısı ve en eskisinin yaşı (dakika); psutil yoksa doğrulanamadı."""
    try:
        import psutil  # noqa: PLC0415
    except ImportError:
        return {"durum": "psutil_yok"}
    simdi = time.time()
    yaslar: list[float] = []
    try:
        for p in psutil.process_iter(["cmdline", "create_time"]):
            komut = " ".join(p.info.get("cmdline") or [])
            if "mcp_beyin.py" in komut.replace("\\", "/"):
                yaslar.append((simdi - float(p.info["create_time"])) / 60.0)
    except Exception as exc:  # noqa: BLE001
        return {"durum": f"hata:{type(exc).__name__}"}
    return {
        "sayi": len(yaslar),
        "en_eski_yas_dk": round(max(yaslar), 1) if yaslar else None,
    }


def _mcp_ata_eslesme(db_yolu: str) -> dict:
    """N5 (salt-okur): çalışan mcp_beyin.py süreçlerinin claude atası pid'leri ile `oturumlar.surec_pid`
    (kancanın logladığı `ata=`) kaç tanesinde eşleşiyor. Eşleşmeyen = o MCP'nin oturumu db'de bulunamıyor
    (ata pid yeniden kullanımı ya da kanca henüz o oturumu görmedi). Yazma yok."""
    try:
        import psutil  # noqa: PLC0415
    except ImportError:
        return {"durum": "psutil_yok"}
    try:
        if BU_KLASOR not in sys.path:
            sys.path.insert(0, BU_KLASOR)
        import db  # noqa: PLC0415

        atalar: list[int] = []
        for p in psutil.process_iter(["cmdline", "pid"]):
            komut = " ".join(p.info.get("cmdline") or [])
            if "mcp_beyin.py" in komut.replace("\\", "/"):
                a = db.ata_claude_pid(int(p.info["pid"]))
                if a > 0:
                    atalar.append(a)
        conn = sqlite3.connect(f"file:{db_yolu}?mode=ro", uri=True, timeout=2)
        try:
            pidler = {int(r[0]) for r in conn.execute("SELECT surec_pid FROM oturumlar WHERE surec_pid > 0")}
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        return {"durum": f"hata:{type(exc).__name__}"}
    benzersiz = set(atalar)
    return {"mcp_ata_sayi": len(benzersiz), "oturum_pid_eslesen": len(benzersiz & pidler)}


def topla(db_yolu: str) -> dict:
    """Sağlık göstergelerini sözlük olarak toplar."""
    rapor: dict = {"db": os.path.abspath(db_yolu), "zaman": datetime.now(ISTANBUL_TZ).isoformat(timespec="seconds")}
    if not os.path.isfile(db_yolu):
        rapor["hata"] = "db dosyası yok"
        return rapor

    rapor["db_boyut_kb"] = round(os.path.getsize(db_yolu) / 1024.0, 1)
    uri = Path(os.path.abspath(db_yolu)).as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    try:
        bugun = datetime.now(ISTANBUL_TZ).date().isoformat()
        rapor["butunluk"] = _tek(conn, "PRAGMA quick_check", varsayilan="okunamadi")
        rapor["sema_surumu"] = _tek(conn, "PRAGMA user_version", varsayilan=0)

        bakim = _sorgu(conn, "SELECT * FROM bakim_durumu WHERE id = 1")
        rapor["bakim"] = dict(bakim[0]) if bakim else {}
        yedek_dosyalari = sorted(
            glob.glob(os.path.join(os.path.dirname(os.path.abspath(db_yolu)), "yedekler", "gunluk", "beyin-*.db"))
        )
        if yedek_dosyalari:
            son = yedek_dosyalari[-1]
            yas_gun = (time.time() - os.path.getmtime(son)) / 86400.0
            rapor["son_yedek"] = {"dosya": os.path.basename(son), "yas_gun": round(yas_gun, 2), "sayi": len(yedek_dosyalari)}
        else:
            rapor["son_yedek"] = None

        rapor["son_senkron"] = _tek(conn, "SELECT MAX(son_senkron) FROM senkron_durumu")
        rapor["sayilar"] = {
            "canli": _tek(conn, "SELECT COUNT(*) FROM hafiza", varsayilan=0),
            "canli_kayit_katmani": _tek(conn, "SELECT COUNT(*) FROM hafiza WHERE COALESCE(katman, 'kayit') = 'kayit'"),
            "canli_belge_katmani": _tek(conn, "SELECT COUNT(*) FROM hafiza WHERE katman = 'belge'"),
            "arsiv": _tek(conn, "SELECT COUNT(*) FROM hafiza_arsiv", varsayilan=0),
            "tasnifsiz": _tek(
                conn,
                "SELECT COUNT(*) FROM hafiza WHERE COALESCE(katman, 'kayit') = 'kayit' "
                "AND COALESCE(konu, '') IN ('', 'tasnifsiz')",
            ),
            "suresi_dolan_canli": _tek(
                conn,
                "SELECT COUNT(*) FROM hafiza WHERE COALESCE(gecerlilik_bitis, '') != '' "
                "AND substr(gecerlilik_bitis, 1, 10) < ?",
                (bugun,),
            ),
            "islenmemis_bekleyen": _tek(conn, "SELECT COUNT(*) FROM islenmemis WHERE durum = 'bekliyor'"),
            "bastirilan": _tek(conn, "SELECT COUNT(*) FROM bastirilan"),
            "oturum": _tek(conn, "SELECT COUNT(*) FROM oturumlar"),
        }
        konular = _sorgu(
            conn,
            "SELECT konu, COUNT(*) AS n FROM hafiza WHERE COALESCE(konu, '') != '' GROUP BY konu ORDER BY n DESC, konu",
        )
        rapor["konular"] = {r["konu"]: r["n"] for r in konular} if konular else {}

        # Düzenli çelişki taramasının girdisi (anlamsal çelişkiyi KOD çözemez; bunlar taze Opus denetçiye gidecek liste)
        sinir14 = (datetime.now(ISTANBUL_TZ) - timedelta(days=14)).isoformat(timespec="seconds")
        cift = _sorgu(
            conn,
            "SELECT yeni_anahtar, eski_anahtar, konu, yazan_model, zaman FROM hukum_gunlugu "
            "WHERE hukum = 'kalsin' AND zaman >= ? ORDER BY id DESC LIMIT 100",
            (sinir14,),
        )
        rapor["kalsin_ciftleri_14gun"] = [dict(r) for r in cift] if cift else []
        cok = _sorgu(
            conn,
            "SELECT konu, COUNT(*) AS n FROM hafiza WHERE COALESCE(katman, 'kayit') = 'kayit' "
            "AND COALESCE(konu, '') NOT IN ('', 'tasnifsiz') AND anahtar NOT LIKE 'limit.%' "
            "GROUP BY konu HAVING n > 3 ORDER BY n DESC, konu",
        )
        rapor["konular_3ten_cok"] = {r["konu"]: r["n"] for r in cok} if cok else {}
        dirilen = _sorgu(
            conn,
            """
            SELECT h.anahtar, a.yerine_gecen, a.arsiv_zamani FROM hafiza h
            JOIN hafiza_arsiv a ON a.id = (SELECT MAX(x.id) FROM hafiza_arsiv x WHERE x.anahtar = h.anahtar
                 AND x.arsiv_turu = 'ezildi' AND COALESCE(x.geri_alindi, 0) = 0)
            WHERE COALESCE(h.katman, 'kayit') = 'kayit' AND COALESCE(h.konu, '') IN ('', 'tasnifsiz')
              AND h.guncelleme_zamani > a.arsiv_zamani
            """,
        )
        rapor["dirilen_kayitlar"] = [dict(r) for r in dirilen] if dirilen else []
        oto = _sorgu(conn, "SELECT islem, COUNT(*) AS n FROM islenmemis WHERE islem != '' GROUP BY islem")
        rapor["islenmemis_otomatik"] = {r["islem"]: r["n"] for r in oto} if oto else {}
        oturum_durum = _sorgu(conn, "SELECT durum, COUNT(*) AS n FROM oturumlar GROUP BY durum")
        rapor["oturum_durumlari"] = {r["durum"]: r["n"] for r in oturum_durum} if oturum_durum else {}

        # Parçalanmış konu dedektörü ve açılış/oturum bağlam şişmesi doktoru
        if BU_KLASOR not in sys.path:
            sys.path.insert(0, BU_KLASOR)
        import db as _db_mod  # noqa: PLC0415

        rapor["parcali_konular"] = _db_mod.parcali_konu_gruplari(conn, bugun)
        rapor["acilis_yuku"] = _acilis_yuku_olc(conn, _db_mod)
    finally:
        conn.close()

    klasor = os.path.dirname(os.path.abspath(db_yolu))
    kendi = os.path.basename(db_yolu).lower()
    rapor["cakisma_kopyalari"] = sorted(
        ad for ad in os.listdir(klasor) if ad.lower().startswith("beyin") and ad.lower().endswith(".db") and ad.lower() != kendi
    )
    rapor["mcp_surecleri"] = _mcp_surecleri()
    rapor["mcp_ata_eslesme"] = _mcp_ata_eslesme(db_yolu)
    rapor["kanca_hatalari_24s"] = _kanca_hatalari(os.environ.get("MERKEZ_KANCA_LOG") or os.path.join(yollar.kok(), "kanca.log"))
    return rapor


ACILIS_BRIF_UYARI_KR = 8000
ACILIS_TOPLAM_UYARI_KR = 32000
OTURUM_TOKEN_UYARI = 180000


def _acilis_yuku_olc(conn: sqlite3.Connection, db_mod) -> dict:
    """Açılış şişmesi ölçümü (salt-okur): ilk tur şef brifi, yerel kural dosyaları,
    MCP şema boyutu ve aktif oturum tepe bağlam tokenını ölçer; şişme varsa somut uyarı üretir."""
    sonuc: dict = {
        "sef_brif_kr": 0,
        "isci_brif_kr": 0,
        "yerel_kural_kr": 0,
        "mcp_sema_kr": 0,
        "yerel_toplam_kr": 0,
        "tahmini_yerel_token": 0,
        "aktif_oturum_maks_token": 0,
        "uyarilar": [],
    }
    try:
        sef_brif = db_mod.beyin_durum_ozeti(konu_ipucu="", ortam="claude_code", rol="sef", conn=conn)
        isci_brif = db_mod.beyin_durum_ozeti(konu_ipucu="test", ortam="claude_code", rol="isci", conn=conn)
        sonuc["sef_brif_kr"] = len(sef_brif)
        sonuc["isci_brif_kr"] = len(isci_brif)
    except Exception as exc:  # noqa: BLE001
        sonuc["brif_hata"] = f"{type(exc).__name__}:{str(exc)[:80]}"

    ust = os.path.dirname(BU_KLASOR)
    if os.path.basename(BU_KLASOR).lower() == "gelistirme":
        ust = os.path.dirname(ust)
    calisma_kok = os.environ.get("MERKEZ_CALISMA_KOK") or yollar.calisma_kok()
    yerel_kr = 0
    for ad in ("CLAUDE.md", "AGENTS.md"):
        p = os.path.join(calisma_kok, ad)
        if os.path.isfile(p):
            try:
                yerel_kr += os.path.getsize(p)
            except OSError:
                pass
    sonuc["yerel_kural_kr"] = yerel_kr

    try:
        import mcp_beyin as _mcp_mod  # noqa: PLC0415

        sonuc["mcp_sema_kr"] = len(json.dumps(_mcp_mod.TOOLS, ensure_ascii=False))
    except Exception:  # noqa: BLE001
        sonuc["mcp_sema_kr"] = 0

    toplam_kr = sonuc["sef_brif_kr"] + sonuc["yerel_kural_kr"] + sonuc["mcp_sema_kr"]
    sonuc["yerel_toplam_kr"] = toplam_kr
    sonuc["tahmini_yerel_token"] = int(round(toplam_kr / 3.6))

    maks_tok = _tek(
        conn,
        "SELECT COALESCE(MAX(tahmini_token), 0) FROM oturumlar WHERE durum = 'aktif'",
        varsayilan=0,
    )
    sonuc["aktif_oturum_maks_token"] = int(maks_tok or 0)

    uyarilar: list[str] = []
    if sonuc["sef_brif_kr"] > ACILIS_BRIF_UYARI_KR:
        uyarilar.append(
            f"şef ilk tur brifi şişkin ({sonuc['sef_brif_kr']} kr > {ACILIS_BRIF_UYARI_KR}); bekleyen iş/işlenmemiş kuyruğunu erit"
        )
    if toplam_kr > ACILIS_TOPLAM_UYARI_KR:
        uyarilar.append(
            f"yerel açılış yükü şişkin ({toplam_kr} kr ~{sonuc['tahmini_yerel_token']} tok); kural dosyalarını sadeleştir"
        )
    if sonuc["aktif_oturum_maks_token"] > OTURUM_TOKEN_UYARI:
        uyarilar.append(
            f"aktif oturum bağlamı yüksek ({sonuc['aktif_oturum_maks_token']} tok > {OTURUM_TOKEN_UYARI}); devir zamanı"
        )
    sonuc["uyarilar"] = uyarilar
    return sonuc


def _kanca_hatalari(log_yolu: str, saat: int = 24) -> dict:
    """kanca.log'da son `saat` saatteki hatalı (hata= dolu) satır sayısı ve sonuncunun metni."""
    import re  # noqa: PLC0415

    if not os.path.isfile(log_yolu):
        return {"sayi": 0, "log": "yok"}
    sinir = datetime.now(ISTANBUL_TZ) - timedelta(hours=saat)
    n, son = 0, ""
    with open(log_yolu, "r", encoding="utf-8", errors="replace") as f:
        for satir in f:
            m = re.match(r"\[([^\]]+)\].*? hata=(.*)$", satir)
            if not m or m.group(2).strip() in ("", "-"):
                continue
            try:
                if datetime.fromisoformat(m.group(1)) < sinir:
                    continue
            except ValueError:
                continue
            n += 1
            son = m.group(2).strip()[:100]
    return {"sayi": n, "son": son}


def _metin(r: dict) -> str:
    if "hata" in r:
        return f"SAĞLIK: {r['hata']} ({r['db']})"
    s = r["sayilar"]
    satirlar = [
        f"MERKEZ BEYİN SAĞLIK | {r['zaman']} | {r['db']} ({r['db_boyut_kb']} KB, şema {r['sema_surumu']})",
        f"  bütünlük: {r['butunluk']}",
        f"  son yedek: {r['son_yedek']}",
        f"  son senkron: {r['son_senkron']}",
        f"  canlı {s['canli']} (kayıt {s['canli_kayit_katmani']} / belge {s['canli_belge_katmani']}), arşiv {s['arsiv']}, "
        f"tasnifsiz {s['tasnifsiz']}, süresi dolan canlı {s['suresi_dolan_canli']}, işlenmemiş {s['islenmemis_bekleyen']}",
        f"  konular: {r['konular']}",
        f"  MCP süreçleri: {r['mcp_surecleri']}",
        f"  MCP ata/oturum pid eşleşmesi: {r.get('mcp_ata_eslesme')}",
        f"  çakışma kopyası: {r['cakisma_kopyalari'] or 'yok'}",
        f"  kanca hataları (24 sa): {r['kanca_hatalari_24s']}",
        f"  oturum durumları: {r['oturum_durumlari']}; işlenmemiş otomatik: {r['islenmemis_otomatik']}",
        f"  3'ten çok canlı kaydı olan konular: {r['konular_3ten_cok'] or 'yok'}",
        f"  son 14 günde 'kalsın' denen çiftler ({len(r['kalsin_ciftleri_14gun'])}): "
        + (
            "; ".join(f"{c['yeni_anahtar']} <-> {c['eski_anahtar']} [{c['konu']}]" for c in r["kalsin_ciftleri_14gun"][:15])
            or "yok"
        ),
        f"  DİRİLEN kayıtlar (ezilmişti, eski kodla yeniden yazıldı): {[d['anahtar'] for d in r['dirilen_kayitlar']] or 'yok'}",
        f"  PARÇALANMIŞ konular (ortak kök): {r.get('parcali_konular') or 'yok'}",
        "  açılış & bağlam doktoru: "
        + (
            f"şef_brif={r['acilis_yuku']['sef_brif_kr']}kr, yerel_toplam={r['acilis_yuku']['yerel_toplam_kr']}kr "
            f"(~{r['acilis_yuku']['tahmini_yerel_token']} tok), aktif_maks={r['acilis_yuku']['aktif_oturum_maks_token']} tok"
            + (f" | UYARI: {'; '.join(r['acilis_yuku']['uyarilar'])}" if r["acilis_yuku"].get("uyarilar") else " | normal")
            if r.get("acilis_yuku")
            else "ölçülmedi"
        ),
        "  not: anlamsal çelişkiyi kod çözemez; kalsın çiftleri ve 3'ten çok kayıtlı konular taze denetçiye (haftalık tarama) girdi.",
    ]
    return "\n".join(satirlar)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Merkez Beyin sağlık raporu (salt okur)")
    ap.add_argument("--db", default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--mcp-kaydet", action="store_true", help="eski MCP süreçlerini tara, bakim_durumu.mcp_eski'ye yaz")
    ap.add_argument("--yazimlar", action="store_true", help="oturum yazımlarını ve geri alma önizlemesini göster (salt-okur)")
    ap.add_argument("--oturum", default="", help="--yazimlar için oturum kimliği filtresi")
    ap.add_argument("--saat", type=int, default=24, help="--yazimlar için geriye dönük saat (varsayılan 24)")
    args = ap.parse_args()
    if args.yazimlar:
        yol = _db_yolu(args.db)
        if not os.path.isfile(yol):
            print(json.dumps({"hata": "db dosyası yok", "db": os.path.abspath(yol)}, ensure_ascii=False))
            return
        sys.path.insert(0, BU_KLASOR)
        import db  # noqa: PLC0415
        uri = Path(os.path.abspath(yol)).as_uri() + "?mode=ro"
        c = sqlite3.connect(uri, uri=True, timeout=3.0)
        c.row_factory = sqlite3.Row
        try:
            ozet = db.oturum_yazimlari(oturum_id=args.oturum, son_saat=args.saat, conn=c)
        finally:
            c.close()
        print(json.dumps(ozet, ensure_ascii=False, indent=2, default=str))
        return
    if args.mcp_kaydet:
        sys.path.insert(0, BU_KLASOR)
        import db  # noqa: PLC0415

        ozet = db.eski_mcp_surecleri_ozeti(3.0)
        yol = _db_yolu(args.db)
        c = sqlite3.connect(yol, timeout=5.0)
        try:
            c.execute("INSERT OR IGNORE INTO bakim_durumu (id) VALUES (1)")
            c.execute("UPDATE bakim_durumu SET mcp_eski = ? WHERE id = 1", (ozet,))
            c.commit()
        finally:
            c.close()
        print(ozet or "(eski süreç yok)")
        return
    rapor = topla(_db_yolu(args.db))
    if args.json:
        print(json.dumps(rapor, ensure_ascii=False, indent=2, default=str))
    else:
        print(_metin(rapor))


if __name__ == "__main__":
    main()
