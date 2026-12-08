"""Sohbet dizini (1. aşama): kullanıcının elle yazdığı mesajları Claude döküm dosyalarından çıkarıp beyinde aranabilir yapar.

Kaynak: ~/.claude/projects/**/*.jsonl. Yalnız `type=user` + `origin.kind=human` kayıtları alınır (kancalar, görev
bildirimleri, başka oturum/alt ajan mesajları, devir/brif ilk mesajları bu alanla zaten ayrışır; metin süzgeçleri ek emniyet).

Komutlar:
  python sohbet_dizini.py tara [--kuru] [--db YOL] [--ornek DOSYA]
  python sohbet_dizini.py ara "kelime" [--gun N] [--limit N] [--db YOL]

Tablolar (db.py şemasına dokunmaz; ilk kullanımda yedek alınarak kurulur, geri alma: DROP TABLE sohbet_*):
  sohbet_mesaj(id, mesaj_id UNIQUE, oturum, zaman, metin, norm, kirpildi, dosya=tam yol) + sohbet_fts (FTS5, yoksa LIKE)
  sohbet_konum(dosya PK, bayt, boyut)  -> dosya başına kalınan yer (artımlı tarama)
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os

import yollar  # noqa: E402
import random
import re
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone

_BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if _BU_KLASOR not in sys.path:
    sys.path.insert(0, _BU_KLASOR)

import db  # noqa: E402
import kasa_kopru  # noqa: E402

KAYNAK_KLASOR = os.path.join(os.path.expanduser("~"), ".claude", "projects")
TARAYICI_SURUMU = 2  # değişince bir kez baştan taranır (2: iş ortası mesajlar / queued_command)
UST_SINIR = 4000
KIRP_SINIR = 1500
KIRPMA_ISARETI = " […kırpıldı]"
BAGLAM = 300

_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S | re.I)
_PASTED = re.compile(r"<pasted_content\b[^>]*>.*?</pasted_content\b[^>]*>", re.S | re.I)
_BASLANGIC_ATLA = (
    "[SYSTEM NOTIFICATION", "<task-notification", "<scheduled-task", "<command-", "<local-command",
    "[Request interrupted", "Caveat:", "Background (from the session that started this one)",
    "This session is being continued", "Another Claude session", "SESSİZ İŞÇİ", "DEVİR KARTI",
    "Sen bir söz-iş denetçisisin", "<cross-session-message", "<agent-message",
)
_ICERIK_ATLA = ("cross-session-message", "agent-message", "Another Claude session", "[SYSTEM NOTIFICATION")

_FOLD = str.maketrans({"İ": "i", "I": "i", "ı": "i", "Ş": "s", "ş": "s", "Ğ": "g", "ğ": "g", "Ü": "u", "ü": "u",
                       "Ö": "o", "ö": "o", "Ç": "c", "ç": "c"})


def katla(metin: str) -> str:
    """Türkçe harfleri ASCII'ye indirip küçültür; uzunluk korunur (çevre kesimi için)."""
    return metin.translate(_FOLD).lower()


def _metin_al(kayit: dict):
    """Kayıt kullanıcının elle yazdığı mesaj değilse (None, neden); değilse (ham_metin, '')."""
    if kayit.get("type") != "user":
        return None, "user-degil"
    if kayit.get("isSidechain"):
        return None, "alt-ajan"
    if kayit.get("isMeta"):
        return None, "meta"
    if "toolUseResult" in kayit or kayit.get("sourceToolAssistantUUID"):
        return None, "arac-sonucu"
    origin = kayit.get("origin")
    if not isinstance(origin, dict) or origin.get("kind") != "human":
        return None, "insan-degil"
    if kayit.get("turnOrigin") in ("host_synthetic", "sdk", "scheduled", "peer", "task_notification"):
        return None, "insan-degil"
    icerik = (kayit.get("message") or {}).get("content")
    if isinstance(icerik, list):
        parcalar = []
        for b in icerik:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_result":
                return None, "arac-sonucu"
            if b.get("type") == "text":
                parcalar.append(b.get("text", ""))
        icerik = "\n".join(parcalar)
    if not isinstance(icerik, str):
        return None, "bos"
    return icerik, ""


_INGILIZCE = {"the", "and", "is", "to", "of", "with", "for", "this", "that", "in", "are", "will", "you", "your", "here", "step", "we", "it", "be"}
_BRIF = re.compile(r"^\s*(PROJE|GÖREV|Görev|GOREV)\s*:.*?^\s*(HEDEF|GİRDİ|KABUL)\s*:", re.S | re.M)


_BASLIK = re.compile(r"^#{1,6}\s+\S", re.M)
_EPOSTA = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")


_KIMLIK = re.compile(
    r"sb_(?:secret|publishable)_|service[_ ]?role|eyJ[A-Za-z0-9_\-]{20,}|(?:şifre|sifre|parola|password|pwd)\s*[:=]|"
    r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+\s+[A-Za-zİıŞşĞğÜüÖöÇç]+\d{2,}", re.I)


def _yapistirma_gibi(s: str) -> str:
    """kullanıcının kendi sözü olmayan yapıştırma (başka modelin İngilizce çıktısı, brif) izi varsa neden döner."""
    if _BRIF.search(s[:2000]) or (len(s) > 300 and _BASLIK.search(s)):
        return "brif-yapistirma"
    if len(s) > 150 and not re.search(r"[ğüşıöçĞÜŞİÖÇ]", s):
        kel = re.findall(r"[a-z']+", s.lower())
        if kel and sum(1 for k in kel if k in _INGILIZCE) / len(kel) > 0.12:
            return "ingilizce-yapistirma"
    return ""


def temizle(ham: str):
    """(metin, kirpildi, neden). metin None ise atlanır, neden doldurulur."""
    s = _PASTED.sub("", _REMINDER.sub("", ham)).strip()
    if not s:
        return None, False, "bos"
    for p in _BASLANGIC_ATLA:
        if s.startswith(p):
            return None, False, "sistem-metni"
    for p in _ICERIK_ATLA:
        if p in s[:3000]:
            return None, False, "baska-oturum"
    neden = _yapistirma_gibi(s)
    if neden:
        return None, False, neden
    if kasa_kopru._gizli_mi(s) or _KIMLIK.search(s):
        return None, False, "gizli"
    s = _EPOSTA.sub("[e-posta]", s)
    kirpildi = False
    if len(s) > UST_SINIR:
        s = s[:KIRP_SINIR] + KIRPMA_ISARETI
        kirpildi = True
    return s, kirpildi, ""


def mesaj_kimligi(zaman_ham: str, metin: str) -> str:
    """Oturumdan bağımsız: aynı an + aynı metin = tek kayıt (devam/çatal oturumlar çift yazmaz)."""
    return hashlib.sha1(f"{zaman_ham}|{metin}".encode("utf-8")).hexdigest()


def _yerel_zaman(iso: str) -> str:
    try:
        d = db._iso_coz((iso or "").replace("Z", "+00:00"))
        return d.strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ""


def _kuyruk_kaydi(kayit: dict):
    """attachment/queued_command (commandMode=prompt) kaydını user kaydı gibi döndürür; başkası None."""
    a = kayit.get("attachment")
    if not isinstance(a, dict) or a.get("type") != "queued_command" or a.get("commandMode") != "prompt":
        return None
    return {
        "type": "user", "origin": a.get("origin"), "isSidechain": kayit.get("isSidechain"),
        "sessionId": kayit.get("sessionId"), "timestamp": a.get("timestamp") or kayit.get("timestamp"),
        "message": {"role": "user", "content": a.get("prompt")},
    }


def dosya_oku(yol: str, baslangic: int = 0):
    """Yalnız tam satırları okur. Döner: (mesajlar, atlananlar, yeni_bayt). mesajlar: dict listesi."""
    mesajlar, atlanan = [], {}
    with open(yol, "rb") as f:
        f.seek(baslangic)
        veri = f.read()
    son = veri.rfind(b"\n")
    if son < 0:
        return mesajlar, atlanan, baslangic
    govde = veri[: son + 1]
    konum = baslangic
    son_gorulen: dict = {}
    for ham in govde.splitlines(keepends=True):
        bayt = konum
        konum += len(ham)
        satir = ham.strip()
        if not satir:
            continue
        try:
            kayit = json.loads(satir.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if not isinstance(kayit, dict):
            continue
        if kayit.get("type") == "attachment":
            kayit = _kuyruk_kaydi(kayit)  # iş ortasında yazılan mesaj: attachment/queued_command
        if kayit is None or kayit.get("type") != "user":
            continue
        metin, neden = _metin_al(kayit)
        if metin is not None:
            metin, kirpildi, neden = temizle(metin)
        else:
            kirpildi = False
        if metin is None:
            atlanan[neden] = atlanan.get(neden, 0) + 1
            continue
        oturum = kayit.get("sessionId") or os.path.splitext(os.path.basename(yol))[0]
        # aynı oturum + aynı metin + 10 dk içinde (aynı mesajın iki biçimi) tek kayıt
        try:
            ts = datetime.fromisoformat((kayit.get("timestamp") or "").replace("Z", "+00:00")).timestamp()
        except ValueError:
            ts = None
        if ts is not None:
            onceki = son_gorulen.get((oturum, metin))
            if onceki is not None and abs(ts - onceki) <= 600 and onceki != ts:
                atlanan["ayni-mesaj"] = atlanan.get("ayni-mesaj", 0) + 1
                continue
            son_gorulen[(oturum, metin)] = ts
        mesajlar.append({
            "mesaj_id": mesaj_kimligi(kayit.get("timestamp", ""), metin), "oturum": oturum,
            "zaman": _yerel_zaman(kayit.get("timestamp", "")), "metin": metin,
            "kirpildi": 1 if kirpildi else 0,
        })
    return mesajlar, atlanan, baslangic + len(govde)


def _kanon(yol: str) -> str:
    """Tek kanonik yol biçimi (sohbet_mesaj.dosya, sohbet_konum.dosya ve dosya okuma bunu kullanır):
    mutlak yol, ayraçlar tek tip, sondaki eğik çizgi/'..' yok, sürücü harfi büyük."""
    s = os.path.normpath(os.path.abspath(yol))
    if len(s) > 1 and s[1] == ":":
        s = s[0].upper() + s[1:]
    return s


def _anahtar(yol: str) -> str:
    """Aynı dosyanın yazım farklarını (büyük/küçük harf: yalnız Windows'ta) eşitleyen karşılaştırma anahtarı."""
    return os.path.normcase(_kanon(yol))


def _kilit_mi(exc: BaseException) -> bool:
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    m = str(exc).lower()
    return "locked" in m or "busy" in m


def dosyalari_bul(klasor: str | None = None) -> list[str]:
    gorulen: dict = {}
    for p in sorted(glob.glob(os.path.join(klasor or KAYNAK_KLASOR, "**", "*.jsonl"), recursive=True)):
        gorulen.setdefault(_anahtar(p), _kanon(p))
    return sorted(gorulen.values())


# --------------------------------------------------------------------------------------
# Veritabanı
# --------------------------------------------------------------------------------------

_SEMA = """
CREATE TABLE IF NOT EXISTS sohbet_mesaj (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mesaj_id TEXT NOT NULL UNIQUE,
    oturum TEXT NOT NULL,
    zaman TEXT NOT NULL DEFAULT '',
    metin TEXT NOT NULL,
    norm TEXT NOT NULL,
    kirpildi INTEGER NOT NULL DEFAULT 0,
    dosya TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sohbet_zaman ON sohbet_mesaj(zaman);
CREATE TABLE IF NOT EXISTS sohbet_konum (
    dosya TEXT PRIMARY KEY,
    bayt INTEGER NOT NULL DEFAULT 0,
    boyut INTEGER NOT NULL DEFAULT 0,
    bas TEXT NOT NULL DEFAULT ''
);
"""
_FTS_SEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS sohbet_fts USING fts5(norm, content='sohbet_mesaj', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS sohbet_ai AFTER INSERT ON sohbet_mesaj BEGIN
    INSERT INTO sohbet_fts(rowid, norm) VALUES (new.id, new.norm);
END;
CREATE TRIGGER IF NOT EXISTS sohbet_ad AFTER DELETE ON sohbet_mesaj BEGIN
    INSERT INTO sohbet_fts(sohbet_fts, rowid, norm) VALUES ('delete', old.id, old.norm);
END;
"""


def _tablo_var(conn, ad: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (ad,)).fetchone() is not None


def _yedek_al(conn, yol: str) -> str:
    klasor = os.path.join(os.path.dirname(os.path.abspath(yol)), "yedekler")
    os.makedirs(klasor, exist_ok=True)
    hedef = os.path.join(klasor, "sohbet-dizini-oncesi-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".db")
    d = sqlite3.connect(hedef)
    try:
        conn.backup(d)
    finally:
        d.close()
    return hedef


_FTS_LOG_YAZILDI = False


def _fts_hata_logla(exc: BaseException) -> None:
    """FTS kurulum hatasını (kilit dışı) süreç başına bir kez MERKEZ_KANCA_LOG'a (yoksa modül klasöründeki kanca.log) yazar."""
    global _FTS_LOG_YAZILDI
    if _FTS_LOG_YAZILDI or _kilit_mi(exc):
        return
    _FTS_LOG_YAZILDI = True
    yol = os.environ.get("MERKEZ_KANCA_LOG") or os.path.join(yollar.kok(), "kanca.log")
    try:
        with open(yol, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} sohbet_dizini fts_hata={type(exc).__name__}: {exc} (LIKE yedeği kullanılıyor)\n")
    except OSError:
        pass


def hazirla(conn, db_yolu: str | None = None) -> dict:
    """Tabloları kurar (yoksa); kurmadan önce yedek alır.
    Döner: {'fts': bool, 'yedek': yol|'', 'fts_hata': ''|neden} (fts_hata: FTS kurulamadıysa nedeni; arama LIKE ile sürer)."""
    yedek = ""
    if not _tablo_var(conn, "sohbet_mesaj"):
        yol = db_yolu or db._db_yolunu_coz(None)
        if yol != ":memory:" and not yol.startswith("file:") and os.path.isfile(yol):
            yedek = _yedek_al(conn, yol)
        conn.execute("BEGIN IMMEDIATE")
        try:
            for ifade in [s for s in _SEMA.split(";") if s.strip()]:
                conn.execute(ifade)
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    if "bas" not in {r[1] for r in conn.execute("PRAGMA table_info(sohbet_konum)")}:
        # iki süreç aynı anda kalkarsa: kilit altında yeniden bak; yarışı kaybeden "duplicate column" ile çökmesin
        conn.execute("BEGIN IMMEDIATE")
        try:
            if "bas" not in {r[1] for r in conn.execute("PRAGMA table_info(sohbet_konum)")}:
                conn.execute("ALTER TABLE sohbet_konum ADD COLUMN bas TEXT NOT NULL DEFAULT ''")
            conn.execute("COMMIT")
        except sqlite3.OperationalError as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            if "duplicate column" not in str(exc).lower():
                raise
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    fts = _tablo_var(conn, "sohbet_fts")
    fts_hata = ""
    if not fts:
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS sohbet_fts USING fts5(norm, content='sohbet_mesaj', content_rowid='id')")
                conn.execute("CREATE TRIGGER IF NOT EXISTS sohbet_ai AFTER INSERT ON sohbet_mesaj BEGIN INSERT INTO sohbet_fts(rowid, norm) VALUES (new.id, new.norm); END")
                conn.execute("CREATE TRIGGER IF NOT EXISTS sohbet_ad AFTER DELETE ON sohbet_mesaj BEGIN INSERT INTO sohbet_fts(sohbet_fts, rowid, norm) VALUES ('delete', old.id, old.norm); END")
                conn.execute("INSERT INTO sohbet_fts(sohbet_fts) VALUES ('rebuild')")
                conn.execute("COMMIT")
                fts = True
            except Exception as exc:  # LIKE yedeği kalır; ama neden kaybolmaz (dönüşte fts_hata + log)
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                fts_hata = f"{type(exc).__name__}: {exc}"
                _fts_hata_logla(exc)
        except sqlite3.OperationalError as exc:
            fts = False
            fts_hata = f"{type(exc).__name__}: {exc}"
            _fts_hata_logla(exc)
    return {"fts": fts, "yedek": yedek, "fts_hata": fts_hata}


def _baglan(db_yolu: str | None, bilgi: dict | None = None):
    """Bağlantıyı açar, tabloları hazırlar. bilgi verilirse hazirla'nın dönüşüyle (fts_hata dahil) doldurulur."""
    conn = db.baglan(db_yolu)
    try:
        b = hazirla(conn, db_yolu)
    except BaseException:
        conn.close()
        raise
    if bilgi is not None and isinstance(b, dict):
        bilgi.update(b)
    return conn


_YALNIZ_AD = "instr(dosya, '/') = 0 AND instr(dosya, '\\') = 0 AND dosya <> ''"
_META_ESKIAD = "eskiad:"  # sohbet_meta: "eskiad:<ad>" -> "<imza: aday kümesi + diskteki aday kümesi (sha1)>|<kalan yalnız-ad satır sayısı>"
_ZAMAN_BICIMI = "%Y-%m-%d %H:%M:%S"
_AYNI_MESAJ_SN = 600


def _ayni_mesaj_var(conn, m: dict) -> bool:
    """Aynı oturum + aynı metin + 10 dk içinde, başka mesaj_id'li satır dizinde var mı (aynı mesajın iki biçimi:
    attachment/queued_command ve normal user kaydı; mesaj_id zamanı içerdiği için ayrı taramalarda çift olurdu).
    zaman aralığı idx_sohbet_zaman ile daraltılır (sütun sarılmaz: bastan taramada O(n^2) olmasın)."""
    z = m.get("zaman") or ""
    if not z:
        return False
    try:
        d = datetime.strptime(z, _ZAMAN_BICIMI)
    except ValueError:
        return False
    alt = (d - timedelta(seconds=_AYNI_MESAJ_SN)).strftime(_ZAMAN_BICIMI)
    ust = (d + timedelta(seconds=_AYNI_MESAJ_SN)).strftime(_ZAMAN_BICIMI)
    return conn.execute(
        "SELECT 1 FROM sohbet_mesaj WHERE zaman >= ? AND zaman <= ? AND oturum = ? AND metin = ? AND mesaj_id <> ? LIMIT 1",
        (alt, ust, m["oturum"], m["metin"], m["mesaj_id"]),
    ).fetchone() is not None


def _mesaj_yaz(conn, m: dict, yol: str, sonuc: dict | None, eski_idler: set) -> None:
    """Tek mesajı ekler (tekilleştirme + sayaçlar). Açık bir yazma işlemi içinde çağrılır."""
    if _ayni_mesaj_var(conn, m):
        if sonuc is not None:
            sonuc["atlanan"]["ayni-mesaj"] = sonuc["atlanan"].get("ayni-mesaj", 0) + 1
        return
    cur = conn.execute(
        "INSERT OR IGNORE INTO sohbet_mesaj(mesaj_id, oturum, zaman, metin, norm, kirpildi, dosya) VALUES (?,?,?,?,?,?,?)",
        (m["mesaj_id"], m["oturum"], m["zaman"], m["metin"], katla(m["metin"]), m["kirpildi"], yol),
    )
    if sonuc is not None:
        if cur.rowcount and m["mesaj_id"] not in eski_idler:
            sonuc["yeni"] += 1
        else:
            sonuc["cift"] += 1  # zaten vardı (ya da aynı işlemde silinip yeniden yazıldı)


def _konum_yaz(conn, yol: str, bayt: int, boyut: int, bas: str) -> None:
    conn.execute(
        "INSERT INTO sohbet_konum(dosya, bayt, boyut, bas) VALUES (?,?,?,?) "
        "ON CONFLICT(dosya) DO UPDATE SET bayt=excluded.bayt, boyut=excluded.boyut, bas=excluded.bas",
        (yol, bayt, boyut, bas),
    )


def _yollari_birlestir(conn, disk: dict) -> None:
    """Dizindeki tam yolları (sohbet_konum.dosya, sohbet_mesaj.dosya) kanonik biçime getirir; idempotent, kilit altında.
    disk: {_anahtar: _kanon yol} (şu an diskte bulunan dosyalar). Aynı dosyanın farklı yazımları (/ ile \\, sürücü harfi
    ve harf büyüklüğü, sondaki eğik çizgi, göreli yol) tek yola bağlanır: diskte olanın yazımı, değilse kanonik yazım.
    Konum satırları çakışırsa en büyük bayt (kendi bas/boyut'uyla) kalır: iki satır da dosyanın başından kesintisiz
    okuduğundan birleşimi budur; bayat çıkarsa ana döngüdeki boyut/bas denetimi baştan okutur, mesaj kaybolmaz.
    Yalnız-ad (ayraçsız) satırlara dokunmaz; onları _eski_adlari_tasi işler."""
    def plan() -> dict:
        yollar = {r[0] for r in conn.execute("SELECT dosya FROM sohbet_konum")}
        yollar |= {r[0] for r in conn.execute("SELECT DISTINCT dosya FROM sohbet_mesaj")}
        hedefler: dict = {}
        harita: dict = {}
        for d in sorted(yollar):
            if not d or ("/" not in d and "\\" not in d):
                continue
            k = _anahtar(d)
            h = disk.get(k) or hedefler.setdefault(k, _kanon(d))
            if h != d:
                harita[d] = h
        return harita

    if not plan():  # çoğu taramada iş yok: kilit alma
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        for d, h in plan().items():  # kilit altında yeniden hesaplanır
            satir = conn.execute("SELECT bayt, boyut, bas FROM sohbet_konum WHERE dosya = ?", (d,)).fetchone()
            if satir is not None:
                var = conn.execute("SELECT bayt FROM sohbet_konum WHERE dosya = ?", (h,)).fetchone()
                if var is None or satir[0] > var[0]:
                    _konum_yaz(conn, h, satir[0], satir[1], satir[2])
                conn.execute("DELETE FROM sohbet_konum WHERE dosya = ?", (d,))
            conn.execute("UPDATE sohbet_mesaj SET dosya = ? WHERE dosya = ?", (h, d))
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def _tam_oku(yol: str):
    """Dosyayı 0'dan okur: (mesajlar, yeni_bayt, boyut, bas)."""
    mesajlar, _atl, yeni_bayt = dosya_oku(yol, 0)
    with open(yol, "rb") as f:
        bas = hashlib.sha1(f.read(min(256, yeni_bayt))).hexdigest()
    return mesajlar, yeni_bayt, os.path.getsize(yol), bas


def _eskiad_say(conn, ad: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM sohbet_mesaj WHERE dosya = ?", (ad,)).fetchone()[0]


def _eskiad_imza(adaylar, disk_adaylar) -> str:
    """Aday kümesi (kayıtlı + diskteki yollar) ve diskteki aday kümesinin karması. Dosya boyutu/değişme zamanı YOK:
    canlı oturum dosyasının sona eklemesi adı yeniden işletmez (eklenen kısmı ana döngü artımlı okur)."""
    parca = ["A:" + y for y in sorted(adaylar)] + ["D:" + y for y in sorted(disk_adaylar)]
    return hashlib.sha1("\n".join(parca).encode("utf-8")).hexdigest()


def _eskiad_ayni(conn, ad: str, dimza: str) -> bool:
    """Bu ad en son aynı imzayla (aday kümesi + diskteki aday kümesi) ve aynı kalan yalnız-ad satır sayısıyla işlendi mi?"""
    r = conn.execute("SELECT deger FROM sohbet_meta WHERE anahtar = ?", (_META_ESKIAD + ad,)).fetchone()
    return r is not None and r[0] == f"{dimza}|{_eskiad_say(conn, ad)}"


def _eski_adlari_tasi(conn, konumlu, bulunan, sonuc: dict | None = None, zorla: bool = False) -> dict:
    """Eski sürüm sohbet_mesaj.dosya'ya yalnız dosya adını yazıyordu; şimdi tam yol yazılıyor.
    - Ad tek bir bilinen yola (konumu kayıtlı ya da diskte) denk geliyorsa: eski satırlar o yola çevrilir (UPDATE).
      Ad eşleştirmesi os.path.normcase ile yapılır; UPDATE/DELETE db'deki ham ad ile.
    - Ad birden çok yola denk geliyorsa: diskteki bu yolların hepsi 0'dan okunur; tek işlemde (BEGIN IMMEDIATE)
      o adın yalnız-ad satırları ve bu yolların tam yollu satırları silinip her mesaj kendi tam yoluyla yeniden
      yazılır, konumları güncellenir. Okuma kilit dışında yapılır; kilit altında her aday için sohbet_konum'daki bayt
      dışarıda okunan yeni_bayt'tan büyükse (ya da aynı bayt ama farklı bas ise: başka tarama araya girmiş) dosya
      kilit altında yeniden okunur; böylece konum geri gitmez, öbür taramanın yazdığı satır silinmez.
      Tüm adaylar diskteyse adın kalan yalnız-ad satırları silinir. Bir aday diskte değilse (yalnız konumu kayıtlı),
      okunan mesajlarla çakışanlar silinir; KALANLAR (eksik adaya ait olabilecek satırlar) TEK eksik aday varsa ona
      UPDATE ile bağlanır (ad bir daha yalnız-ad kalmaz). Birden çok eksik aday varsa hangisine ait oldukları ayırt
      edilemez: satırlar yalnız-ad olarak KALIR (silinmez, keyfi bir adaya bağlanmaz) ve imza yazılır.
      Adaylardan biri okunamazsa o ad bu taramada olduğu gibi bırakılır (sonraki taramada yeniden denenir).
    - Boşa okuma/kilit yok: bir ad işlendikten sonra imza (sohbet_meta "eskiad:<ad>" = aday kümesi + diskteki aday kümesi
      karması | kalan yalnız-ad satır sayısı) değişmedikçe sonraki taramalar o adın dosyalarını okumaz ve yazma kilidi
      almaz; aday kümesi ya da diskteki küme değişince (örn. eksik aday diske gelince) ad yeniden işlenir. İmza kilit
      altında da yeniden denetlenir (araya giren tarama aynı durumu işlediyse atlanır). zorla=True imzaya bakmaz.
    Döner: {yol: (bayt, bas)} -> çoklu adlar için yazılan konumlar (ana döngü bunları yeniden okumaz)."""
    if conn.execute(f"SELECT 1 FROM sohbet_mesaj WHERE {_YALNIZ_AD} LIMIT 1").fetchone() is None:
        return {}
    disk = set(bulunan)
    adlar: dict = {}
    for y in list(bulunan) + sorted(konumlu):
        adlar.setdefault(os.path.normcase(os.path.basename(y)), set()).add(y)  # birleşim: kayıtlı yol diskteki yolu ezmez

    def adaylari(ad: str) -> set:
        return adlar.get(os.path.normcase(ad), set())

    yalniz_adlar = [r[0] for r in conn.execute(f"SELECT DISTINCT dosya FROM sohbet_mesaj WHERE {_YALNIZ_AD}").fetchall()]
    if not any(adaylari(ad) for ad in yalniz_adlar):
        return {}  # hiçbir adın bilinen yolu yok: yapılacak şey yok (kilit alma)
    # çoklu adların dosyaları işlem dışında okunur (kilit kısa kalsın)
    okunan: dict = {}
    for ad in yalniz_adlar:
        adaylar = adaylari(ad)
        if len(adaylar) < 2:
            continue
        disk_adaylar = sorted(adaylar & disk)
        if not disk_adaylar:
            continue  # hiçbir aday diskte değil: okunacak şey yok, satırlar yalnız-ad kalır
        dimza = _eskiad_imza(adaylar, disk_adaylar)
        if not zorla and _eskiad_ayni(conn, ad, dimza):
            continue  # aday kümesi, disk ve kalan satırlar değişmedi: okumaya gerek yok
        hazir = {}
        try:
            for y in disk_adaylar:
                hazir[y] = _tam_oku(y)
        except OSError:
            continue
        okunan[ad] = (hazir, adaylar <= disk, dimza)
    if not okunan and not any(len(adaylari(ad)) == 1 for ad in yalniz_adlar):
        return {}  # yapılacak şey yok: yazma kilidi alma
    yazilan: dict = {}
    conn.execute("BEGIN IMMEDIATE")
    try:
        eskiler = [r[0] for r in conn.execute(f"SELECT DISTINCT dosya FROM sohbet_mesaj WHERE {_YALNIZ_AD}")]
        for ad in eskiler:  # kilit altında yeniden bakılır: eşzamanlı tarama bu adı zaten taşıdıysa atlanır
            adaylar = adaylari(ad)
            if len(adaylar) == 1:
                conn.execute("UPDATE sohbet_mesaj SET dosya = ? WHERE dosya = ?", (next(iter(adaylar)), ad))
                continue
            if ad not in okunan:
                continue
            hazir, hepsi_diskte, dimza = okunan[ad]
            if not zorla and _eskiad_ayni(conn, ad, dimza):
                continue  # araya giren tarama aynı durumu işledi
            try:
                for y in list(hazir):
                    _m, yeni_bayt, _b, bas = hazir[y]
                    k = conn.execute("SELECT bayt, bas FROM sohbet_konum WHERE dosya = ?", (y,)).fetchone()
                    if k is not None and (k[0] > yeni_bayt or (k[0] == yeni_bayt and k[1] != bas)):
                        hazir[y] = _tam_oku(y)  # başka tarama bu dosyayı ilerletmiş: kilit altında güncel oku
            except OSError:
                continue  # bu ad için henüz hiçbir şey yazılmadı; olduğu gibi kalır
            idler = {m["mesaj_id"] for (ms, _b, _s, _h) in hazir.values() for m in ms}
            eski_idler = {r[0] for r in conn.execute("SELECT mesaj_id FROM sohbet_mesaj WHERE dosya = ?", (ad,))}
            for y in hazir:
                eski_idler |= {r[0] for r in conn.execute("SELECT mesaj_id FROM sohbet_mesaj WHERE dosya = ?", (y,))}
                conn.execute("DELETE FROM sohbet_mesaj WHERE dosya = ?", (y,))
            if hepsi_diskte:
                conn.execute("DELETE FROM sohbet_mesaj WHERE dosya = ?", (ad,))
            else:
                for mid in idler:
                    conn.execute("DELETE FROM sohbet_mesaj WHERE dosya = ? AND mesaj_id = ?", (ad, mid))
                eksik = sorted(adaylar - disk)
                if len(eksik) == 1:  # kalanlar yalnız o eksik adayın olabilir
                    conn.execute("UPDATE sohbet_mesaj SET dosya = ? WHERE dosya = ?", (eksik[0], ad))
                # birden çok eksik aday: satırlar hangisinin olduğu bilinmeden bağlanmaz; yalnız-ad kalır (imza aşağıda)
            for y, (mesajlar, yeni_bayt, boyut, bas) in hazir.items():
                for m in mesajlar:
                    _mesaj_yaz(conn, m, y, sonuc, eski_idler)
                _konum_yaz(conn, y, yeni_bayt, boyut, bas)
                yazilan[y] = (yeni_bayt, bas)
            kalan = _eskiad_say(conn, ad)
            if kalan:  # kalan yalnız-ad satırı var: aynı durumda yeniden okunmasın
                conn.execute("INSERT INTO sohbet_meta(anahtar, deger) VALUES (?, ?) "
                             "ON CONFLICT(anahtar) DO UPDATE SET deger=excluded.deger",
                             (_META_ESKIAD + ad, f"{dimza}|{kalan}"))
        # artık yalnız-ad satırı kalmayan adların imzası silinir
        conn.execute(f"DELETE FROM sohbet_meta WHERE anahtar LIKE 'eskiad:%' AND substr(anahtar, {len(_META_ESKIAD) + 1}) "
                     f"NOT IN (SELECT dosya FROM sohbet_mesaj WHERE {_YALNIZ_AD})")
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    return yazilan


def tara(db_yolu: str | None = None, kuru: bool = False, klasor: str | None = None, ornek_sayi: int = 0,
         bastan: bool = False) -> dict:
    """Dosyaları (artımlı) tarar. kuru=True: veritabanına hiç dokunmaz, baştan sayar.
    Kilit/meşgul hatasında (başka süreç yazıyor) geri alır, kalan yazmayı bırakır (konum ilerlemez, sonraki tarama
    yeniden dener), sonuc['kilitli'] sayar ve normal döner; kilit dışı hatalar yukarı çıkar.
    FTS kurulum hatası sonuc['fts_hata']'da ('tür: mesaj') görünür; arama LIKE ile sürer."""
    t0 = time.time()
    sonuc = {"dosya": 0, "boyut": 0, "alinan": 0, "yeni": 0, "cift": 0, "atlanan": {}, "ornek": [], "sure": 0.0, "kilitli": 0,
             "fts_hata": ""}
    if kuru:
        conn = None
    else:
        bilgi: dict = {}
        try:
            conn = _baglan(db_yolu, bilgi)
        except sqlite3.OperationalError as exc:
            if not _kilit_mi(exc):
                raise
            sonuc["kilitli"] = 1
            sonuc["sure"] = round(time.time() - t0, 1)
            return sonuc
        sonuc["fts_hata"] = bilgi.get("fts_hata") or ""
    konumlar: dict = {}
    surum_degisti = False
    yeniden = False
    kilitli = False
    anlik: dict = {}
    db_konumlu: set = set()  # konumu veritabanında kayıtlı dosyalar (konumsuz dosya 0'dan okunurken eski satırları silinir)
    dosyalar = dosyalari_bul(klasor)
    if not kuru:
        try:
            _yollari_birlestir(conn, {_anahtar(y): y for y in dosyalar})
            konumlar = {r["dosya"]: (r["bayt"], r["bas"]) for r in conn.execute("SELECT * FROM sohbet_konum")}
            db_konumlu = set(konumlar)
            anlik = dict(konumlar)  # bu taramanın dosya başına bildiği (bayt, bas): db anlık görüntüsü (+ kendi yazdıkları)
            conn.execute("CREATE TABLE IF NOT EXISTS sohbet_meta (anahtar TEXT PRIMARY KEY, deger TEXT)")
            r = conn.execute("SELECT deger FROM sohbet_meta WHERE anahtar='tarayici_surumu'").fetchone()
            surum_degisti = (r is None and bool(konumlar)) or (r is not None and r[0] != str(TARAYICI_SURUMU))
            yeniden = bastan or surum_degisti
            if yeniden:
                # konumlar sıfırlanır; her dosyanın eski satırları kendi yazma işleminde (BEGIN IMMEDIATE) silinip yeniden yazılır
                konumlar = {}
            yazilan = _eski_adlari_tasi(conn, db_konumlu, dosyalar, sonuc, zorla=yeniden)
            db_konumlu |= set(yazilan)
            # yeniden modunda da: bu dosyalar az önce güncel sürümle 0'dan okunup yazıldı, ana döngü bir daha okumasın
            konumlar.update(yazilan)
            anlik.update(yazilan)
        except sqlite3.OperationalError as exc:
            if not _kilit_mi(exc):
                conn.close()
                raise
            kilitli = True
            sonuc["kilitli"] += 1
        except Exception:
            conn.close()
            raise
    yazilan_yollar = set(yazilan) if (not kuru and not kilitli) else set()

    def _atla(yol_: str) -> None:
        # yeniden taramada okunamayan dosyanın konumu silinir: sürüm yazılsa da sonraki taramada 0'dan (yeni sürümle) okunur
        nonlocal kilitli
        if yeniden and conn is not None:
            try:
                conn.execute("DELETE FROM sohbet_konum WHERE dosya = ?", (yol_,))
            except sqlite3.OperationalError as exc:
                if not _kilit_mi(exc):
                    raise
                kilitli = True
                sonuc["kilitli"] += 1

    havuz = []
    gorulen: set = set()
    try:
        for yol in ([] if kilitli else dosyalar):
            try:
                boyut = os.path.getsize(yol)
            except OSError:
                _atla(yol)  # diğer OSError yolları gibi: yeniden taramada konum silinir, sonra 0'dan okunur
                continue
            sonuc["dosya"] += 1
            sonuc["boyut"] += boyut
            bayt, eski_bas = konumlar.get(yol, (0, ""))
            def _bas(n: int) -> str:
                with open(yol, "rb") as f:
                    return hashlib.sha1(f.read(min(256, n))).hexdigest()

            try:
                # küçüldü ya da baştan yazıldı (okunmuş ilk <=256 bayt değişti): baştan oku (mesaj_id eşsiz, çift kayıt olmaz)
                if bayt > boyut or (bayt > 0 and eski_bas != _bas(bayt)):
                    bayt = 0
            except OSError:
                _atla(yol)
                continue
            if bayt == boyut and (bayt > 0 or yol in yazilan_yollar):
                continue
            try:
                mesajlar, atlanan, yeni_bayt = dosya_oku(yol, bayt)
            except OSError:
                _atla(yol)
                continue
            for k, v in atlanan.items():
                sonuc["atlanan"][k] = sonuc["atlanan"].get(k, 0) + v
            sonuc["alinan"] += len(mesajlar)
            if kuru:
                for m in mesajlar:
                    if m["mesaj_id"] in gorulen:
                        sonuc["cift"] += 1
                        continue
                    gorulen.add(m["mesaj_id"])
                    havuz.append((m["metin"], m["oturum"]))
                continue
            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if not _kilit_mi(exc):
                    raise
                # yazılamadı: bu dosyanın sayıları geri alınır, konum ilerlemez, kalan yazma bırakılır
                kilitli = True
                sonuc["kilitli"] += 1
                sonuc["alinan"] -= len(mesajlar)
                for k, v in atlanan.items():
                    sonuc["atlanan"][k] -= v
                    if sonuc["atlanan"][k] <= 0:
                        del sonuc["atlanan"][k]
                break
            try:
                # okuma kilit dışında yapıldı: başka tarama bu dosyayı bu arada yazıp konumu ilerlettiyse (db'deki
                # (bayt, bas) bu taramanın bildiğinden farklı) eski okumayla ne silinir ne yazılır; dosya atlanır
                k = conn.execute("SELECT bayt, bas FROM sohbet_konum WHERE dosya = ?", (yol,)).fetchone()
                if (None if k is None else (k[0], k[1])) != anlik.get(yol):
                    conn.execute("ROLLBACK")
                    sonuc["alinan"] -= len(mesajlar)
                    for kk, v in atlanan.items():
                        sonuc["atlanan"][kk] -= v
                        if sonuc["atlanan"][kk] <= 0:
                            del sonuc["atlanan"][kk]
                    sonuc["atlanan"]["eszamanli"] = sonuc["atlanan"].get("eszamanli", 0) + 1
                    continue
                eski_idler: set = set()
                if bayt == 0 and (yeniden or yol not in db_konumlu):
                    # aynı işlem içinde: eski satırlar silinir, yeniler yazılır; dizin hiçbir an boş kalmaz
                    # tam yol: farklı klasörde aynı adlı .jsonl birbirinin satırını silmez
                    eski_idler = {r[0] for r in conn.execute(
                        "SELECT mesaj_id FROM sohbet_mesaj WHERE dosya = ?", (yol,))}
                    conn.execute("DELETE FROM sohbet_mesaj WHERE dosya = ?", (yol,))
                for m in mesajlar:
                    _mesaj_yaz(conn, m, yol, sonuc, eski_idler)
                yeni_bas = _bas(yeni_bayt)
                _konum_yaz(conn, yol, yeni_bayt, boyut, yeni_bas)
                conn.execute("COMMIT")
                anlik[yol] = (yeni_bayt, yeni_bas)
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        if conn is not None and not kilitli:  # bu taramada herhangi bir kilit olduysa sürüm yazılmaz (bekleyen yeniden tarama atlanmasın)
            try:
                conn.execute("INSERT INTO sohbet_meta(anahtar, deger) VALUES ('tarayici_surumu', ?) "
                             "ON CONFLICT(anahtar) DO UPDATE SET deger=excluded.deger", (str(TARAYICI_SURUMU),))
            except sqlite3.OperationalError as exc:
                if not _kilit_mi(exc):
                    raise
                sonuc["kilitli"] += 1
    finally:
        if conn is not None:
            conn.close()
    if kuru and ornek_sayi:
        rnd = random.Random(int(os.environ.get("SOHBET_TOHUM", "7")))
        sonuc["ornek"] = rnd.sample(havuz, min(ornek_sayi, len(havuz)))
    sonuc["sure"] = round(time.time() - t0, 1)
    return sonuc


def _cevre(metin: str, kelimeler: list[str]) -> str:
    tek = " ".join(metin.split())
    n = katla(tek)
    konum = -1
    for k in kelimeler:
        konum = n.find(k)
        if konum >= 0:
            break
    if konum < 0:
        return tek[:BAGLAM]
    bas = max(0, konum - BAGLAM // 3)
    parca = tek[bas: bas + BAGLAM]
    return ("…" if bas > 0 else "") + parca


def ara(kelime: str, db_yolu: str | None = None, gun: int = 0, limit: int = 20, tarama_yap: bool = True) -> list[str]:
    if tarama_yap:
        try:
            tara(db_yolu)
        except sqlite3.OperationalError as exc:
            if not _kilit_mi(exc):
                raise  # kilitliyse mevcut dizinle aranır
    kelimeler = [k for k in re.findall(r"\w+", katla(kelime))]
    if not kelimeler:
        return []
    try:
        conn = _baglan(db_yolu)
    except sqlite3.OperationalError as exc:
        if not _kilit_mi(exc):
            raise
        conn = db.baglan(db_yolu)  # kurulum kilitli: tablolar zaten varsa onlarla ara
        if not _tablo_var(conn, "sohbet_mesaj"):
            conn.close()
            return []
    try:
        kosul, params = "", []
        if gun and gun > 0:
            kosul = " AND m.zaman >= ?"
            params.append((datetime.now() - timedelta(days=gun)).strftime("%Y-%m-%d %H:%M:%S"))
        satirlar = None
        if _tablo_var(conn, "sohbet_fts"):
            sorgu = " ".join('"' + k.replace('"', '""') + '"*' for k in kelimeler)
            try:
                satirlar = conn.execute(
                    "SELECT m.zaman, m.oturum, m.metin FROM sohbet_fts f JOIN sohbet_mesaj m ON m.id = f.rowid "
                    "WHERE sohbet_fts MATCH ?" + kosul + " ORDER BY m.zaman DESC LIMIT ?",
                    [sorgu] + params + [limit],
                ).fetchall()
            except sqlite3.OperationalError:
                satirlar = None
        if satirlar is None:
            like = " AND ".join("m.norm LIKE ? ESCAPE '\\'" for _ in kelimeler)
            lp = ["%" + k.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for k in kelimeler]
            satirlar = conn.execute(
                f"SELECT m.zaman, m.oturum, m.metin FROM sohbet_mesaj m WHERE {like}{kosul} ORDER BY m.zaman DESC LIMIT ?",
                lp + params + [limit],
            ).fetchall()
        return [f"{r['zaman']} | {str(r['oturum'])[:8]} | {_cevre(r['metin'], kelimeler)}" for r in satirlar]
    finally:
        conn.close()


def _ornek_yaz(sonuc: dict, yol: str) -> None:
    os.makedirs(os.path.dirname(yol), exist_ok=True)
    satirlar = [
        f"dosya sayisi: {sonuc['dosya']}",
        f"toplam boyut: {sonuc['boyut']} bayt ({sonuc['boyut'] / 1048576:.1f} MB)",
        f"alinan mesaj: {sonuc['alinan']}",
        f"atlanan (tur: sayi): {json.dumps(sonuc['atlanan'], ensure_ascii=False)}",
        f"sure: {sonuc['sure']} sn",
        "", f"RASTGELE {len(sonuc['ornek'])} MESAJ (ilk 200 karakter | oturum):",
    ]
    for metin, oturum in sonuc["ornek"]:
        satirlar.append(f"- [{str(oturum)[:8]}] " + " ".join(metin.split())[:200])
    with open(yol, "w", encoding="utf-8") as f:
        f.write("\n".join(satirlar) + "\n")


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="Sohbet dizini")
    alt = ap.add_subparsers(dest="komut", required=True)
    t = alt.add_parser("tara")
    t.add_argument("--kuru", action="store_true")
    t.add_argument("--bastan", action="store_true", help="konumları sıfırla, baştan tara (satır silmez, çift üretmez)")
    t.add_argument("--db")
    t.add_argument("--klasor")
    t.add_argument("--ornek", help="kuru taramada sayilari + 40 ornegi bu dosyaya yaz")
    a = alt.add_parser("ara")
    a.add_argument("kelime")
    a.add_argument("--gun", type=int, default=0)
    a.add_argument("--limit", type=int, default=20)
    a.add_argument("--db")
    args = ap.parse_args()
    if args.komut == "tara":
        s = tara(args.db, kuru=args.kuru, klasor=args.klasor, ornek_sayi=40 if args.ornek else 0, bastan=args.bastan)
        if args.ornek:
            _ornek_yaz(s, args.ornek)
        print(f"dosya={s['dosya']} boyut={s['boyut']} alinan={s['alinan']} cift={s['cift']} yeni={s['yeni']} atlanan={s['atlanan']} sure={s['sure']}sn"
              + (f" kilitli={s['kilitli']}" if s["kilitli"] else ""))
        if s.get("fts_hata"):
            print(f"UYARI: FTS kurulamadi ({s['fts_hata']}); arama LIKE ile calisir", file=sys.stderr)
    else:
        for satir in ara(args.kelime, args.db, args.gun, args.limit):
            print(satir)


if __name__ == "__main__":
    main()
