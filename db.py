"""Merkez Beyin çekirdek veritabanı motoru (saf Python 3.11 + SQLite WAL/FTS5)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
import os

import yollar  # noqa: E402
import re
import sqlite3
import threading
import time

ISTANBUL_TZ = timezone(timedelta(hours=3))
_SEMA_KILIDI = threading.Lock()
_HAZIR_DBLER: set[str] = set()

_TR_KATLA_TABLOSU = str.maketrans(
    {
        "ı": "i",
        "İ": "i",
        "I": "i",
        "ş": "s",
        "Ş": "s",
        "ğ": "g",
        "Ğ": "g",
        "ç": "c",
        "Ç": "c",
        "ö": "o",
        "Ö": "o",
        "ü": "u",
        "Ü": "u",
        "â": "a",
        "Â": "a",
        "î": "i",
        "Î": "i",
        "û": "u",
        "Û": "u",
    }
)

_DURAK_KELIMELER = frozenset(
    {
        "ve",
        "ile",
        "bir",
        "bu",
        "şu",
        "su",
        "o",
        "de",
        "da",
        "ki",
        "mi",
        "mı",
        "mu",
        "mü",
        "için",
        "icin",
        "gibi",
        "daha",
        "çok",
        "cok",
        "az",
        "en",
        "her",
        "ne",
        "nedir",
        "neden",
        "neydi",
        "nasıl",
        "nasil",
        "kaç",
        "kac",
        "kim",
        "kimin",
        "nerede",
        "nereye",
        "hangi",
        "hangisi",
        "miydi",
        "mıydı",
        "midi",
        "muydu",
        "müydü",
        "acaba",
        "kanka",
        "aga",
        "hacı",
        "hacım",
        "ben",
        "biz",
        "sen",
        "siz",
        "bana",
        "bize",
        "şunu",
        "sunu",
        "bunu",
        "onu",
        "bunun",
        "şunun",
        "sunun",
        "onun",
        "ya",
        "veya",
        "ama",
        "fakat",
        "ise",
        "zaman",
        "yap",
        "yapıyor",
        "yapiyor",
        "yapacak",
        "olan",
        "oldu",
        "olur",
        "olacak",
        "olacaktı",
        "olacakti",
        "ver",
        "var",
        "yok",
        "yeni",
        "eski",
        "hakkında",
        "üzerine",
        "dair",
        "şimdi",
        "simdi",
        "bugün",
        "bugun",
        "dün",
        "dun",
        "yarın",
        "yarin",
        "lütfen",
        "lutfen",
        "tamam",
        "evet",
        "hayır",
        "hayir",
        "misin",
        "mısın",
        "musun",
        "müsün",
        "miyiz",
        "mıyız",
        "muyuz",
        "müyüz",
        "bakalım",
        "bakalim",
        "hadi",
        "şey",
        "sey",
        "şeyi",
        "seyi",
        "tek",
        "cümle",
        "cumle",
        "kısaca",
        "kisaca",
        "söyle",
        "soyle",
        "anlat",
        "göster",
        "goster",
        "yaz",
        "oku",
        "bul",
        "mesela",
        "yani",
        "sadece",
        "sonra",
        "önce",
        "once",
        "yapar",
        "yapın",
        "yapin",
        "yapmak",
        "yapma",
        "yapılır",
        "yapilir",
        "yapıyor",
        "yazar",
        "yazın",
        "yazmak",
        "yazılır",
        "yazilir",
        "nedir",
        "nasıl",
        "nasildir",
        "kaçtır",
        "kactir",
        "kaçta",
        "kacta",
        "hangisi",
    }
)

_DURAK_KELIMELER_KATLANMIS = frozenset(
    k.translate(_TR_KATLA_TABLOSU).lower() for k in _DURAK_KELIMELER
)
# v3 (Adım 3): sohbet dolgu sözcükleri. Hafızada geçseler bile bir mesajı bir kayda bağlamazlar ("tamam devam et").
_SOHBET_DOLGU = frozenset({
    "tamam", "devam", "peki", "selam", "merhaba", "gunaydin", "bugun", "yarin", "simdi", "hemen", "biraz", "hava", "nasil",
    "neydi", "nedir", "kacti", "neyle", "kimdi", "kimin", "hangi", "hangisi", "konusalim", "konusuruz", "bakalim", "bakarim",
    "yapalim", "edelim", "hadi", "olur", "olsun", "evet", "hayir", "lutfen", "sence", "bence", "galiba", "aynen", "kanka", "abi",
    "reis", "sagol", "tesekkurler", "eyvallah", "super", "guzel", "harika", "anladim", "anlamadim", "durumda", "yazmistik",
    "yapiyorduk", "demistik", "konusmustuk", "bakar", "misin", "musun", "lazim", "gerek", "aslinda", "yani", "falan", "filan",
})
_DURAK_KELIMELER_KATLANMIS = _DURAK_KELIMELER_KATLANMIS | _SOHBET_DOLGU

_SEMA_SQL = """
CREATE TABLE IF NOT EXISTS hafiza (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    anahtar TEXT UNIQUE NOT NULL,
    kategori TEXT NOT NULL,
    icerik TEXT NOT NULL,
    kaynak_model TEXT NOT NULL,
    kanit TEXT DEFAULT '',
    kaynak_oturum_id TEXT DEFAULT '',
    kaynak_ortam TEXT DEFAULT '',
    guncelleme_zamani TEXT NOT NULL,
    konu TEXT DEFAULT '',
    gecerlilik_bitis TEXT DEFAULT '',
    katman TEXT DEFAULT 'kayit'
);

CREATE TABLE IF NOT EXISTS hafiza_arsiv (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    anahtar TEXT NOT NULL,
    kategori TEXT NOT NULL,
    eski_icerik TEXT NOT NULL,
    eski_kaynak_model TEXT,
    eski_zamani TEXT,
    degistiren_model TEXT,
    degistirme_nedeni TEXT DEFAULT '',
    arsiv_zamani TEXT NOT NULL,
    yerine_gecen TEXT DEFAULT '',
    arsiv_turu TEXT DEFAULT 'guncellendi',
    konu TEXT DEFAULT '',
    kanit TEXT DEFAULT '',
    geri_alindi INTEGER DEFAULT 0
);

CREATE VIRTUAL TABLE IF NOT EXISTS hafiza_fts USING fts5(
    anahtar,
    kategori,
    icerik,
    content='hafiza',
    content_rowid='id',
    tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS hafiza_ai AFTER INSERT ON hafiza BEGIN
    INSERT INTO hafiza_fts(rowid, anahtar, kategori, icerik)
    VALUES (new.id, new.anahtar, new.kategori, new.icerik);
END;

CREATE TRIGGER IF NOT EXISTS hafiza_ad AFTER DELETE ON hafiza BEGIN
    INSERT INTO hafiza_fts(hafiza_fts, rowid, anahtar, kategori, icerik)
    VALUES ('delete', old.id, old.anahtar, old.kategori, old.icerik);
END;

CREATE TRIGGER IF NOT EXISTS hafiza_au AFTER UPDATE ON hafiza BEGIN
    INSERT INTO hafiza_fts(hafiza_fts, rowid, anahtar, kategori, icerik)
    VALUES ('delete', old.id, old.anahtar, old.kategori, old.icerik);
    INSERT INTO hafiza_fts(rowid, anahtar, kategori, icerik)
    VALUES (new.id, new.anahtar, new.kategori, new.icerik);
END;

CREATE TABLE IF NOT EXISTS gozlem_ve_oneriler (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tur TEXT NOT NULL CHECK(tur IN ('gozlem','oneri')),
    kategori TEXT NOT NULL,
    baslik TEXT NOT NULL,
    detay TEXT NOT NULL,
    dayanak_veri TEXT DEFAULT '',
    ureten_model TEXT NOT NULL,
    durum TEXT NOT NULL DEFAULT 'izin_bekliyor' CHECK(durum IN ('izin_bekliyor','onaylandi','reddedildi')),
    kullanici_notu TEXT DEFAULT '',
    terfi_hedefi TEXT DEFAULT '',
    olusturma_zamani TEXT NOT NULL,
    karar_zamani TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS is_kuyrugu (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kulvar TEXT NOT NULL CHECK(kulvar IN ('para','icerik','sistem','kisisel')),
    baslik TEXT NOT NULL,
    brif TEXT DEFAULT '',
    kabul_olcutleri TEXT DEFAULT '',
    atanan_rol TEXT NOT NULL,
    denetci_rol TEXT NOT NULL,
    oncelik INTEGER NOT NULL DEFAULT 2,
    durum TEXT NOT NULL DEFAULT 'sirada' CHECK(durum IN ('sirada','calisiyor','denetimde','bekliyor_kullanici','konusulacak','bitti','park')),
    cikti_yolu TEXT DEFAULT '',
    denetim_notu TEXT DEFAULT '',
    kaynak_oturum_id TEXT DEFAULT '',
    kaynak_ortam TEXT DEFAULT '',
    olusturma_zamani TEXT NOT NULL,
    guncelleme_zamani TEXT NOT NULL,
    raf TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS kanallar (
    kod TEXT PRIMARY KEY,
    ad TEXT NOT NULL,
    platform TEXT NOT NULL,
    format TEXT NOT NULL DEFAULT 'short',
    durum TEXT NOT NULL DEFAULT 'aktif',
    takvim_kurali TEXT DEFAULT '',
    kimlik_ozeti TEXT DEFAULT '',
    ses_profili TEXT DEFAULT '',
    son_paylasim_zamani TEXT DEFAULT '',
    guncelleme_zamani TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS icerik_hatti (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kanal_kodu TEXT NOT NULL,
    baslik TEXT NOT NULL,
    kaynak_tohum TEXT DEFAULT '',
    asama TEXT NOT NULL DEFAULT 'tohum' CHECK(asama IN ('tohum','kanca_secimi','senaryo','senaryo_denetim','ses_whisper','gorsel_kurgu','gorsel_denetim','yayina_hazir','yayinlandi')),
    kancalar_json TEXT DEFAULT '',
    senaryo_yolu TEXT DEFAULT '',
    ses_yolu TEXT DEFAULT '',
    video_yolu TEXT DEFAULT '',
    denetci_hukmu TEXT DEFAULT '',
    planlanan_yayin_zamani TEXT DEFAULT '',
    olusturma_zamani TEXT NOT NULL,
    guncelleme_zamani TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS oturumlar (
    oturum_id TEXT PRIMARY KEY,
    ortam TEXT NOT NULL,
    model TEXT NOT NULL,
    baslangic_zamani TEXT NOT NULL,
    son_etkilesim_zamani TEXT NOT NULL,
    tur_sayisi INTEGER NOT NULL DEFAULT 1,
    tahmini_token INTEGER NOT NULL DEFAULT 0,
    durum TEXT NOT NULL DEFAULT 'aktif',
    surec_pid INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS kanca_izleri (
    oturum_id TEXT PRIMARY KEY,
    damga_json TEXT NOT NULL,
    anahtarlar_json TEXT NOT NULL,
    son_gorulme_sira INTEGER NOT NULL,
    son_gorulme_zamani TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bastirilan (
    anahtar TEXT PRIMARY KEY,
    neden TEXT DEFAULT '',
    yerine_gecen TEXT DEFAULT '',
    zaman TEXT NOT NULL,
    icerik_karma TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS islenmemis (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dosya TEXT NOT NULL,
    satir_no INTEGER DEFAULT 0,
    metin TEXT NOT NULL,
    karma TEXT NOT NULL,
    eklenme TEXT NOT NULL,
    durum TEXT NOT NULL DEFAULT 'bekliyor' CHECK(durum IN ('bekliyor','islendi','gecildi')),
    islenen_anahtar TEXT DEFAULT '',
    islem_zamani TEXT DEFAULT '',
    islem TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS hukum_gunlugu (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    yeni_anahtar TEXT NOT NULL,
    eski_anahtar TEXT NOT NULL,
    hukum TEXT NOT NULL CHECK(hukum IN ('kalsin','eziyor')),
    konu TEXT DEFAULT '',
    yazan_oturum TEXT DEFAULT '',
    yazan_model TEXT DEFAULT '',
    zaman TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS senkron_durumu (
    dosya_rel TEXT PRIMARY KEY,
    mtime_ns INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    anahtarlar_json TEXT NOT NULL,
    son_senkron TEXT NOT NULL,
    boyut INTEGER DEFAULT -1
);

CREATE TABLE IF NOT EXISTS bakim_durumu (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    son_gunluk TEXT DEFAULT '',
    son_yedek TEXT DEFAULT '',
    yedek_ms REAL DEFAULT 0,
    kontrol_zamani TEXT DEFAULT '',
    kontrol_sonuc TEXT DEFAULT '',
    cakisma TEXT DEFAULT '',
    mcp_eski TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_hukum_gunlugu_zaman ON hukum_gunlugu(zaman);
CREATE INDEX IF NOT EXISTS idx_hafiza_kategori ON hafiza(kategori);
CREATE INDEX IF NOT EXISTS idx_hafiza_arsiv_anahtar ON hafiza_arsiv(anahtar);
CREATE INDEX IF NOT EXISTS idx_gozlem_durum ON gozlem_ve_oneriler(durum);
CREATE INDEX IF NOT EXISTS idx_is_kulvar_durum ON is_kuyrugu(kulvar, durum);
CREATE INDEX IF NOT EXISTS idx_icerik_kanal_asama ON icerik_hatti(kanal_kodu, asama);
CREATE INDEX IF NOT EXISTS idx_kanca_izleri_sira ON kanca_izleri(son_gorulme_sira DESC);
"""


class BeyinDbYok(FileNotFoundError):
    """Veritabanı dosyası yok ve yeni db kurma izni verilmemiş (sessizce boş beyin kurulmaz)."""


def _db_yolunu_coz(db_path: str | None = None) -> str:
    """Kullanılacak SQLite dosya yolunu çözer (argüman > MERKEZ_BEYIN_DB > db_yolu.txt > yanındaki beyin.db).

    Yalnız yolu çözer; klasör ya da dosya YARATMAZ (kurma izni `_kurma_izni` ile ayrı verilir).
    """
    yol = db_path if db_path is not None else os.environ.get("MERKEZ_BEYIN_DB")
    if not yol:
        bu_klasor = os.path.dirname(os.path.abspath(__file__))
        yol_dosyasi = os.path.join(bu_klasor, "db_yolu.txt")
        if os.path.isfile(yol_dosyasi):
            try:
                with open(yol_dosyasi, "r", encoding="utf-8-sig") as f:
                    yol = f.readline().strip()
            except OSError:
                yol = ""
        if not yol:
            yol = os.path.join(yollar.kok(), "beyin.db")
    return yol


def _kurma_izni(db_path: str | None, kur: bool) -> bool:
    """Eksik db dosyasının YENİDEN kurulmasına izin var mı?

    Evet: açık `kur=True`, argümanla verilmiş açık yol (testler, betikler, --db), MERKEZ_BEYIN_DB ortam
    değişkeni (geçici/özel yol) ya da MERKEZ_BEYIN_KUR=1. Canlı kanca ve MCP bunların hiçbirini kullanmaz
    (yol varsayılan çözülür): db dosyası yoksa kurmazlar, `BeyinDbYok` ile açık hata verirler.
    """
    if kur or db_path is not None:
        return True
    return bool(os.environ.get("MERKEZ_BEYIN_DB")) or os.environ.get("MERKEZ_BEYIN_KUR") == "1"


def _iso_coz(iso_str: str) -> datetime:
    """ISO-8601 metnini Istanbul saat dilimli (UTC+3) datetime nesnesine çevirir."""
    dt = datetime.fromisoformat(iso_str.strip())
    if dt.tzinfo is None:
        return dt.replace(tzinfo=ISTANBUL_TZ)
    return dt.astimezone(ISTANBUL_TZ)


def _simdi_iso(simdi_iso: str = "") -> str:
    """Geçerli zamanı veya verilen zamanı ISO-8601 string olarak döndürür."""
    if simdi_iso and simdi_iso.strip():
        return _iso_coz(simdi_iso).isoformat(timespec="seconds")
    return datetime.now(ISTANBUL_TZ).isoformat(timespec="seconds")


def _tr_kucult(metin: str) -> str:
    """Türkçe büyük I/İ harflerini bozmadan küçük harfe çevirir."""
    return metin.replace("İ", "i").replace("I", "ı").lower().strip()


def _tr_katla(metin: str) -> str:
    """Türkçe özel harfleri arama ve kök eşleştirme için temel ASCII harflere katlar."""
    return metin.translate(_TR_KATLA_TABLOSU).lower().strip()


def _bosluk_norm(metin: str) -> str:
    """Karşılaştırmalar için boşlukları ve harf büyüklüğünü normalleştirir."""
    return re.sub(r"\s+", " ", _tr_kucult(metin))


def _anlamli_kelimeler(metin: str) -> set[str]:
    """Kısmi benzerlik kontrolü için anlamlı kelimeleri ayıklar."""
    kelimeler = re.findall(r"[^\W_]+", _tr_kucult(metin), flags=re.UNICODE)
    return {
        k
        for k in kelimeler
        if len(k) >= 3 and _tr_katla(k) not in _DURAK_KELIMELER_KATLANMIS
    }


_TURKCE_EKLER = (
    "lerimizden",
    "larımızdan",
    "lerinize",
    "larınıza",
    "lerimizde",
    "larımızda",
    "lerimizi",
    "larımızı",
    "lerimize",
    "larımıza",
    "lerimiz",
    "larımız",
    "leriniz",
    "larınız",
    "leriyle",
    "larıyla",
    "lerinden",
    "larından",
    "lerinde",
    "larında",
    "lerine",
    "larına",
    "lerini",
    "larını",
    "lerin",
    "ların",
    "lerim",
    "larım",
    "imize",
    "ımıza",
    "umuza",
    "ümüze",
    "imiz",
    "ımız",
    "umuz",
    "ümüz",
    "iniz",
    "ınız",
    "unuz",
    "ünüz",
    "siyle",
    "sıyla",
    "leri",
    "ları",
    "lere",
    "lara",
    "ler",
    "lar",
    "nden",
    "ndan",
    "den",
    "dan",
    "ten",
    "tan",
    "nde",
    "nda",
    "yle",
    "yla",
    "nin",
    "nın",
    "nun",
    "nün",
    "miz",
    "mız",
    "muz",
    "müz",
    "niz",
    "nız",
    "nuz",
    "nüz",
    "iyor",
    "ıyor",
    "uyor",
    "üyor",
    "ecek",
    "acak",
    "yor",
    "miş",
    "mış",
    "muş",
    "müş",
    "dir",
    "dır",
    "dur",
    "dür",
    "tir",
    "tır",
    "tur",
    "tür",
    "lik",
    "lık",
    "luk",
    "lük",
    "siz",
    "sız",
    "suz",
    "süz",
    "mek",
    "mak",
    "ci",
    "cı",
    "cu",
    "cü",
    "çi",
    "çı",
    "çu",
    "çü",
    "li",
    "lı",
    "lu",
    "lü",
    "si",
    "sı",
    "su",
    "sü",
    "ni",
    "nı",
    "nu",
    "nü",
    "ye",
    "ya",
    "yi",
    "yı",
    "yu",
    "yü",
    "im",
    "ım",
    "um",
    "üm",
    "in",
    "ın",
    "un",
    "ün",
    "de",
    "da",
    "te",
    "ta",
    "ki",
    "me",
    "ma",
    "e",
    "a",
    "i",
    "ı",
    "u",
    "ü",
    "m",
    "n",
)

_YUMUSAMA_TERS_HARITA = {"ğ": "k", "b": "p", "c": "ç", "d": "t"}


def _yumusama_tersleri(kok: str) -> list[str]:
    """Son sessizi yumuşamış Türkçe kökün sert ünsüz adayını döndürür (kitab -> kitap)."""
    if len(kok) >= 4 and kok[-1] in _YUMUSAMA_TERS_HARITA:
        return [kok[:-1] + _YUMUSAMA_TERS_HARITA[kok[-1]]]
    return []


_SOZLUK_ONBELLEK: dict[str, tuple[tuple, dict[str, set[str]]]] = {}


def _hafiza_sozlugu_cikar(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """Hafıza tablosundaki >=4 harfli kelimeleri katlanmış anahtarla indeksler (süreç içi önbellekli)."""
    try:
        anahtar_degeri = tuple(
            conn.execute(
                "SELECT COALESCE(MAX(id), 0), COUNT(*), COALESCE(MAX(guncelleme_zamani), '') FROM hafiza"
            ).fetchone()
        )
    except sqlite3.Error:
        anahtar_degeri = ()
    db_adi = ""
    try:
        db_adi = conn.execute("PRAGMA database_list").fetchone()[2] or ":memory:"
    except Exception:
        db_adi = ":memory:"
    onbellek = _SOZLUK_ONBELLEK.get(db_adi)
    if onbellek is not None and anahtar_degeri and onbellek[0] == anahtar_degeri:
        return onbellek[1]

    sozluk: dict[str, set[str]] = {}
    satirlar = conn.execute("SELECT anahtar, kategori, COALESCE(konu, '') AS konu, icerik FROM hafiza").fetchall()
    for satir in satirlar:
        metin = f"{satir['anahtar']} {satir['kategori']} {satir['konu']} {satir['icerik']}"
        for t in re.findall(r"[^\W_]+", metin, flags=re.UNICODE):
            if 4 <= len(t) <= 32:
                kat = _tr_katla(t)
                if kat not in _DURAK_KELIMELER_KATLANMIS:
                    sozluk.setdefault(kat, set()).add(t)
    try:  # v3 (Adım 3): eş anlam tablosu; yoksa sessiz. Özel anahtar 3 karakter: kök taramaları onu atlar
        es = {_tr_katla(r[0]): r[1] for r in conn.execute("SELECT kelime, karsilik FROM es_anlam").fetchall()}
        if es:
            sozluk[ES_ANLAM_ANAHTARI] = es  # type: ignore[assignment]
    except sqlite3.Error:
        pass
    if anahtar_degeri:
        _SOZLUK_ONBELLEK[db_adi] = (anahtar_degeri, sozluk)
    return sozluk


ES_ANLAM_ANAHTARI = "\x00es"


def es_anlam_ekle(kelime: str, karsilik: str, db_path: str | None = None) -> dict:
    """Aramada `kelime` yazılınca `karsilik` da aransın ("gravity" -> "antigravity"). Tablo ilk çağrıda kurulur."""
    k, v = _tr_katla(_tr_kucult(kelime or "")), (karsilik or "").strip()
    if len(k) < 2 or not v:
        raise ValueError("kelime ve karşılık boş olamaz")
    conn = baglan(db_path)
    try:
        with conn:
            conn.execute("CREATE TABLE IF NOT EXISTS es_anlam (kelime TEXT PRIMARY KEY, karsilik TEXT NOT NULL, eklenme TEXT NOT NULL)")
            conn.execute("INSERT OR REPLACE INTO es_anlam (kelime, karsilik, eklenme) VALUES (?, ?, ?)", (k, v, _simdi_iso()))
        _SOZLUK_ONBELLEK.clear()
        return {"durum": "yazildi", "kelime": k, "karsilik": v}
    finally:
        conn.close()


def _dl_mesafe(a: str, b: str, tavan: int) -> int:
    """Damerau-Levenshtein mesafesi (komşu iki harfin yer değiştirmesi 1 sayılır); tavanı aşınca tavan+1 döner."""
    la, lb = len(a), len(b)
    if abs(la - lb) > tavan:
        return tavan + 1
    onceki2: list[int] | None = None
    onceki = list(range(lb + 1))
    for i in range(1, la + 1):
        simdi = [i] + [0] * lb
        enaz = i
        for j in range(1, lb + 1):
            v = min(onceki[j] + 1, simdi[j - 1] + 1, onceki[j - 1] + (0 if a[i - 1] == b[j - 1] else 1))
            if onceki2 is not None and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                v = min(v, onceki2[j - 2] + 1)
            simdi[j] = v
            if v < enaz:
                enaz = v
        if enaz > tavan:
            return tavan + 1
        onceki2, onceki = onceki, simdi
    return onceki[lb]


def _sozlukte_var(k_kat: str, sozluk_kat: dict) -> bool:
    """Kelime (ya da çekim eki atılmış hâli) hafıza sözlüğünde geçiyor mu?"""
    if k_kat in sozluk_kat:
        return True
    return any(len(k_kat) - kes >= 4 and k_kat[:-kes] in sozluk_kat for kes in (1, 2, 3, 4))


def _yazim_duzelt(k_kat: str, sozluk_kat: dict, tavan: int | None = None) -> str:
    """Sözlükte olmayan kelimeye en yakın sözlük kelimesi: aynı ilk harf, kısa kelimede 1, uzunda (>=8) 2 hata. Yoksa ''.

    DAR tutuldu: 6 harften kısa kelime düzeltilmez (kısa kelimede yanlış düzeltme çok olur)."""
    n = len(k_kat)
    if n < 6:
        return ""
    tavan = tavan if tavan is not None else (1 if n < 8 else 2)
    en, en_m = "", tavan + 1
    for w in sozluk_kat:
        if w[0] != k_kat[0] or abs(len(w) - n) > tavan:
            continue
        m = _dl_mesafe(k_kat, w, tavan)
        if m < en_m:
            en, en_m = w, m
    return en if en_m <= tavan else ""


def _yazim_katmani(secilen: list[tuple[int, str]], sozluk_kat: dict) -> list[tuple[int, str]]:
    """v3 (Adım 3): (a) ayrı yazılmış iki kelimeyi birleştirir ("ornek marka" -> ornekmarka),
    (b) sözlükte olmayan kelimeyi en yakın sözlük kelimesine düzeltir ("ornekmrka" -> ornekmarka)."""
    sirali = sorted(secilen, key=lambda x: x[0])
    cikti: list[tuple[int, str]] = []
    i = 0
    while i < len(sirali):
        idx, kel = sirali[i]
        k = _tr_katla(_tr_kucult(kel))
        if i + 1 < len(sirali) and sirali[i + 1][0] == idx + 1:
            k2 = _tr_katla(_tr_kucult(sirali[i + 1][1]))
            if not (_sozlukte_var(k, sozluk_kat) and _sozlukte_var(k2, sozluk_kat)):
                hedef = (k + k2) if (k + k2) in sozluk_kat else _yazim_duzelt(k + k2, sozluk_kat, 1)
                if hedef:
                    cikti.append((idx, sorted(sozluk_kat[hedef], key=len)[0]))
                    i += 2
                    continue
        if len(k) >= 6 and not _sozlukte_var(k, sozluk_kat) and not any(w.startswith(k) for w in sozluk_kat):
            hedef = _yazim_duzelt(k, sozluk_kat)
            if hedef:
                cikti.append((idx, sorted(sozluk_kat[hedef], key=len)[0]))
                i += 1
                continue
        cikti.append((idx, kel))
        i += 1
    return cikti


def _kelime_adaylari(
    ham: str,
    sozluk_kat: dict[str, set[str]] | None = None,
) -> list[str]:
    """Kelime için orijinal + DB kök + Türkçe ek kırpma + yumuşama tersi önek adayları üretir."""
    k = _tr_kucult(ham)
    adaylar: list[str] = []

    def _ekle(deger: str) -> None:
        if deger and deger not in adaylar:
            adaylar.append(deger)

    _ekle(ham)
    if k != ham:
        _ekle(k)

    k_kat = _tr_katla(k)
    if sozluk_kat:
        for orij in sorted(sozluk_kat.get(k_kat, ()), key=len):
            _ekle(orij)

    if len(k) >= 5:
        if sozluk_kat:
            aday_tabanlar = [k_kat]
            for yum in _yumusama_tersleri(k):
                aday_tabanlar.append(_tr_katla(yum))
            for kes in (1, 2, 3, 4):
                if len(k) - kes >= 4:
                    parca = k[:-kes]
                    aday_tabanlar.append(_tr_katla(parca))
                    for yum in _yumusama_tersleri(parca):
                        aday_tabanlar.append(_tr_katla(yum))

            eslesen_kokler: list[str] = []
            for w_kat, orij_set in sozluk_kat.items():
                if len(w_kat) < 4 or w_kat in _DURAK_KELIMELER_KATLANMIS or w_kat == k_kat:
                    continue
                if any(
                    taban.startswith(w_kat) and len(taban) - len(w_kat) <= 10
                    for taban in aday_tabanlar
                ):
                    eslesen_kokler.extend(sorted(orij_set))
            for kok_orij in sorted(set(eslesen_kokler), key=len):
                _ekle(kok_orij)

        soyulmuslar: list[str] = []
        mevcut = k
        for _ in range(4):
            degisti = False
            for ek in _TURKCE_EKLER:
                if len(mevcut) - len(ek) >= 4 and mevcut.endswith(ek):
                    if ek in ("m", "n") and mevcut[-len(ek) - 1] not in "aeıioöuü":
                        continue
                    mevcut = mevcut[: -len(ek)]
                    if _tr_katla(mevcut) not in _DURAK_KELIMELER_KATLANMIS:
                        soyulmuslar.append(mevcut)
                    degisti = True
                    break
            if not degisti:
                break

        for s_kok in soyulmuslar:
            for yum in _yumusama_tersleri(s_kok):
                _ekle(yum)
            _ekle(s_kok)

        for kes in (1, 2, 3, 4):
            if len(k) - kes >= 4:
                parca = k[:-kes]
                if _tr_katla(parca) in _DURAK_KELIMELER_KATLANMIS:
                    continue
                for yum in _yumusama_tersleri(parca):
                    _ekle(yum)
                _ekle(parca)

    # Türkçe ı<->i FTS5 unicode61 uyumu için kök adaylarından ı içerenlere i varyantı da ekle
    ekstra_i: list[str] = []
    for aday in adaylar[:6]:
        if "ı" in aday and len(aday) >= 4:
            aday_i = aday.replace("ı", "i")
            if aday_i not in adaylar and aday_i not in ekstra_i:
                ekstra_i.append(aday_i)
    for aday_i in ekstra_i:
        _ekle(aday_i)

    return adaylar[:8]


def _sorgu_gruplari(
    sorgu: str,
    sozluk_kat: dict[str, set[str]] | None = None,
) -> list[tuple[str, str]]:
    """Doğal dil sorgusundan durak kelimeleri atar, en uzun 7 kelimeyi seçip (kelime, FTS5 grubu) çiftleri kurar."""
    ham_kelimeler = re.findall(r"[^\W_]+", sorgu, flags=re.UNICODE)
    if not ham_kelimeler:
        return []

    anlamli: list[tuple[int, str]] = []
    gorulen_anlamli: set[str] = set()
    yedek: list[tuple[int, str]] = []
    gorulen_yedek: set[str] = set()

    for idx, kelime in enumerate(ham_kelimeler):
        k_kucuk = _tr_kucult(kelime)
        k_kat = _tr_katla(k_kucuk)
        if k_kat not in gorulen_yedek:
            gorulen_yedek.add(k_kat)
            yedek.append((idx, kelime))
        if len(k_kucuk) < 2 or k_kat in _DURAK_KELIMELER_KATLANMIS:
            continue
        if k_kat not in gorulen_anlamli:
            gorulen_anlamli.add(k_kat)
            anlamli.append((idx, kelime))

    if not anlamli and len(yedek) >= 3:
        return []  # v3: yalnız dolgu sözcüklerinden oluşan cümle ("tamam devam et") hiçbir kayda bağlanmaz
    secilen = anlamli if anlamli else yedek
    if len(secilen) > 7:
        secilen = sorted(secilen, key=lambda item: (-len(_tr_kucult(item[1])), item[0]))[:7]
    es_anlam: dict = {}
    if sozluk_kat:
        secilen = _yazim_katmani(secilen, sozluk_kat)
        es_anlam = sozluk_kat.get(ES_ANLAM_ANAHTARI) or {}  # type: ignore[assignment]

    gruplar: list[tuple[str, str]] = []
    for _, kelime in secilen:
        adaylar = _kelime_adaylari(kelime, sozluk_kat=sozluk_kat)
        karsilik = es_anlam.get(_tr_katla(_tr_kucult(kelime)))
        if karsilik:
            for a in _kelime_adaylari(karsilik, sozluk_kat=sozluk_kat)[:3]:
                if a not in adaylar:
                    adaylar.append(a)
        parcalar = [f'"{a.replace(chr(34), chr(34) * 2)}"*' for a in adaylar]
        if len(parcalar) == 1:
            gruplar.append((kelime, parcalar[0]))
        else:
            gruplar.append((kelime, "(" + " OR ".join(parcalar) + ")"))
    return gruplar


def _fts_gruplari_hazirla(
    sorgu: str,
    sozluk_kat: dict[str, set[str]] | None = None,
) -> list[str]:
    """`_sorgu_gruplari`nın yalnız FTS5 grup metinleri (geriye uyum)."""
    return [g for _, g in _sorgu_gruplari(sorgu, sozluk_kat)]


def _like_kacis(metin: str) -> str:
    """SQL LIKE desenlerindeki özel joker karakterleri kaçırır."""
    return metin.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# Bekçi eşikleri TEK YERDE (token ve tur için yumuşak/sert eşik; ihtiyaca göre buradan ayarlanır).
# Tur = yalnız kullanıcının gerçek mesajı (alt ajan dönüşü ve sistem bildirimi sayılmaz: kanca.py `tur_sayilsin`).
DEVIR_YUMUSAK_TOKEN, DEVIR_SERT_TOKEN = 200_000, 400_000
DEVIR_YUMUSAK_TUR, DEVIR_SERT_TUR = 50, 75


def _devir_durumu_hesapla(tur_sayisi: int, tahmini_token: int, mola_dakika: float) -> tuple[str, str]:
    """Oturum yüküne ve mola süresine göre devir durumunu döndürür."""
    if tahmini_token >= DEVIR_SERT_TOKEN or tur_sayisi >= DEVIR_SERT_TUR:
        return "sert_devir", f"Limit eşiği ({DEVIR_SERT_TOKEN // 1000}k token / {DEVIR_SERT_TUR} tur) aşıldı; hemen yeni oturuma devret."
    if mola_dakika >= 60 and tur_sayisi >= 10:
        return "mola_bedava_devir", "1 saati aşan molada önbellek düştü; yeni oturum açmak neredeyse bedava."
    if tahmini_token >= DEVIR_YUMUSAK_TOKEN or tur_sayisi >= DEVIR_YUMUSAK_TUR:
        return "yumusak_devir", f"Yüksek bağlam ({DEVIR_YUMUSAK_TOKEN // 1000}k token / {DEVIR_YUMUSAK_TUR} tur); uygun noktada özetleyip devret."
    return "normal", ""


SEMA_SURUMU = 3014  # 3013: is_kuyrugu.raf; 3014: is_kuyrugu.durum 'konusulacak' (CHECK yenilenir)
_AYAR = {"busy_ms": 5000, "deneme": 2}


def ayarla(busy_ms: int | None = None, deneme: int | None = None) -> None:
    """Süreç genelinde kilit bekleme süresini (ms) ve yazma işlemi deneme sayısını ayarlar."""
    if busy_ms is not None:
        _AYAR["busy_ms"] = max(0, int(busy_ms))
    if deneme is not None:
        _AYAR["deneme"] = max(1, int(deneme))


class _Baglanti(sqlite3.Connection):
    """Bağlantı başına deneme sayısı taşıyabilen sqlite3.Connection."""

    varsayilan_deneme = 2


@contextmanager
def _yazma_tx(conn: sqlite3.Connection, deneme: int | None = None):
    """BEGIN IMMEDIATE ile yazma işlemi açar; kilit beklemesi `deneme` kez ile sınırlıdır."""
    n = max(1, int(deneme or getattr(conn, "varsayilan_deneme", _AYAR["deneme"])))
    for i in range(n):
        try:
            conn.execute("BEGIN IMMEDIATE")
            break
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() and i < n - 1:
                time.sleep(0.05 * (i + 1))
                continue
            raise
    try:
        yield
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def _sutun_ekle(conn: sqlite3.Connection, tablo: str, ad: str, tanim: str) -> bool:
    """Sütun yoksa ekler (yarışa dayanıklı); eklediyse True döner."""
    mevcut = {row[1] for row in conn.execute(f"PRAGMA table_info({tablo})").fetchall()}
    if ad in mevcut:
        return False
    try:
        conn.execute(f"ALTER TABLE {tablo} ADD COLUMN {ad} {tanim}")
    except sqlite3.OperationalError as exc:
        if "duplicate column" in str(exc).lower():
            return False
        raise
    return True


def _is_durum_check_yenile(conn: sqlite3.Connection) -> None:
    """3014: eski is_kuyrugu CHECK'i `konusulacak` durumunu kabul etmez; SQLite CHECK'i değiştiremediği için tablo
    yeniden kurulur (tüm satırlar, id'ler ve AUTOINCREMENT sayacı korunur). Zaten yeniyse hiçbir şey yapmaz."""
    satir = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'is_kuyrugu'").fetchone()
    if satir is None or "konusulacak" in (satir[0] or ""):
        return
    ddl = satir[0].replace("is_kuyrugu", "is_kuyrugu_yeni", 1).replace("'bekliyor_kullanici','bitti'", "'bekliyor_kullanici','konusulacak','bitti'", 1)
    if "konusulacak" not in ddl:
        raise RuntimeError("is_kuyrugu CHECK kalıbı tanınmadı; göç yapılmadı")
    sayac = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'is_kuyrugu'").fetchone()
    conn.execute("DROP TABLE IF EXISTS is_kuyrugu_yeni")
    conn.execute(ddl)
    conn.execute("INSERT INTO is_kuyrugu_yeni SELECT * FROM is_kuyrugu")
    conn.execute("DROP TABLE is_kuyrugu")
    conn.execute("ALTER TABLE is_kuyrugu_yeni RENAME TO is_kuyrugu")
    if sayac is not None:
        conn.execute("UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = 'is_kuyrugu'", (sayac[0],))
    conn.execute("CREATE INDEX IF NOT EXISTS idx_is_kulvar_durum ON is_kuyrugu(kulvar, durum)")


def _sema_goc_uygula(conn: sqlite3.Connection) -> None:
    """Mevcut veritabanlarında sonradan eklenen sütunları geriye uyumlu (varsayılanlı) tamamlar."""
    beklenen_sutunlar = {
        "hafiza": (
            ("kaynak_oturum_id", "TEXT DEFAULT ''"),
            ("kaynak_ortam", "TEXT DEFAULT ''"),
            ("konu", "TEXT DEFAULT ''"),
            ("gecerlilik_bitis", "TEXT DEFAULT ''"),
            ("katman", "TEXT DEFAULT 'kayit'"),
        ),
        "hafiza_arsiv": (
            ("yerine_gecen", "TEXT DEFAULT ''"),
            ("arsiv_turu", "TEXT DEFAULT 'guncellendi'"),
            ("konu", "TEXT DEFAULT ''"),
            ("kanit", "TEXT DEFAULT ''"),
            ("geri_alindi", "INTEGER DEFAULT 0"),
        ),
        "is_kuyrugu": (
            ("kaynak_oturum_id", "TEXT DEFAULT ''"),
            ("kaynak_ortam", "TEXT DEFAULT ''"),
            ("raf", "TEXT DEFAULT ''"),
        ),
        "senkron_durumu": (("boyut", "INTEGER DEFAULT -1"),),
        "oturumlar": (("surec_pid", "INTEGER DEFAULT 0"),),
        "bastirilan": (("icerik_karma", "TEXT DEFAULT ''"),),
        "islenmemis": (("islem", "TEXT DEFAULT ''"),),
        "bakim_durumu": (("mcp_eski", "TEXT DEFAULT ''"),),
    }
    for tablo, sutunlar in beklenen_sutunlar.items():
        for ad, tanim in sutunlar:
            _sutun_ekle(conn, tablo, ad, tanim)
    _is_durum_check_yenile(conn)
    # Katman ataması anahtar önekine göre ve KOŞULSUZ (idempotent): göç yarıda kesilip tekrarlansa da
    # md aynası / hafıza notu aynası satırları `belge` kalır; elle yazılmış kayıtlar (md.*/not.* öneksiz) etkilenmez.
    conn.execute(
        "UPDATE hafiza SET katman = 'belge' "
        "WHERE kategori = 'md_senkron' AND (anahtar LIKE 'md.%' OR anahtar LIKE 'not.%') "
        "AND COALESCE(katman, 'kayit') != 'belge'"
    )
    for ddl in (
        "CREATE INDEX IF NOT EXISTS idx_hafiza_konu ON hafiza(konu)",
        "CREATE INDEX IF NOT EXISTS idx_hafiza_katman ON hafiza(katman)",
        "CREATE INDEX IF NOT EXISTS idx_hafiza_arsiv_tur ON hafiza_arsiv(arsiv_turu)",
        "CREATE INDEX IF NOT EXISTS idx_islenmemis_durum ON islenmemis(durum)",
    ):
        conn.execute(ddl)


def _sema_goc_tx(conn: sqlite3.Connection) -> None:
    """Şema göçünü (ALTER'lar + katman ataması + user_version) TEK işlemde uygular: yarıda kesilirse hiçbiri kalmaz.

    `conn` autocommit (isolation_level=None) olmalıdır. WAL ve executescript bu işlemin DIŞINDA yapılır.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        if conn.execute("PRAGMA user_version").fetchone()[0] < SEMA_SURUMU:
            _sema_goc_uygula(conn)
            conn.execute(f"PRAGMA user_version = {SEMA_SURUMU}")
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def baglan(
    db_path: str | None = None,
    busy_ms: int | None = None,
    deneme: int | None = None,
    kur: bool = False,
) -> sqlite3.Connection:
    """SQLite bağlantısını WAL, foreign_keys=ON ve UTF-8 ayarlarıyla açar; şema gerekirse kurulur/göç edilir.

    db dosyası yoksa ve kurma izni yoksa (bkz. `_kurma_izni`) `BeyinDbYok` fırlatır; boş beyin kurmaz.
    """
    yol = _db_yolunu_coz(db_path)
    bellek = yol == ":memory:"
    ozel_uri = yol.startswith("file:")
    tam_yol = yol if (bellek or ozel_uri) else os.path.abspath(yol)
    if not bellek and not ozel_uri:
        # Her bağlanışta denetlenir (uzun yaşayan MCP süreci, OneDrive taşıma/silme sonrası boş db kurmasın)
        if not os.path.isfile(tam_yol):
            if not _kurma_izni(db_path, kur):
                raise BeyinDbYok(f"merkez beyin veritabanı bulunamadı: {tam_yol}")
            _HAZIR_DBLER.discard(tam_yol)
            ust_klasor = os.path.dirname(tam_yol)
            if ust_klasor:
                os.makedirs(ust_klasor, exist_ok=True)
    bekleme = int(busy_ms if busy_ms is not None else _AYAR["busy_ms"])
    if not bellek and tam_yol not in _HAZIR_DBLER:
        with _SEMA_KILIDI:
            if tam_yol not in _HAZIR_DBLER:
                init_conn = sqlite3.connect(yol, timeout=max(bekleme, 1) / 1000.0, isolation_level=None)
                try:
                    init_conn.execute(f"PRAGMA busy_timeout = {bekleme}")
                    surum = init_conn.execute("PRAGMA user_version").fetchone()[0]
                    if surum < SEMA_SURUMU:
                        init_conn.execute("PRAGMA journal_mode = WAL")
                        init_conn.execute("PRAGMA foreign_keys = ON")
                        init_conn.executescript(_SEMA_SQL)
                        _sema_goc_tx(init_conn)
                    _HAZIR_DBLER.add(tam_yol)
                finally:
                    init_conn.close()

    conn = sqlite3.connect(
        yol, timeout=max(bekleme, 1) / 1000.0, isolation_level=None, factory=_Baglanti
    )
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {bekleme}")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.varsayilan_deneme = max(1, int(deneme or _AYAR["deneme"]))
    if bellek:
        conn.executescript(_SEMA_SQL)
        _sema_goc_uygula(conn)
    return conn


@contextmanager
def _baglanti(db_path: str | None, conn: sqlite3.Connection | None):
    """Verilen bağlantıyı kullanır (kapatmaz) ya da yeni bağlantı açıp işin sonunda kapatır."""
    if conn is not None:
        yield conn
        return
    yeni = baglan(db_path)
    try:
        yield yeni
    finally:
        yeni.close()


def kanca_iz_oku(oturum_id: str, db_path: str | None = None, conn: sqlite3.Connection | None = None) -> dict | None:
    """Belirtilen oturuma ait kanca iz durumunu veritabanından okur."""
    oturum_t = (oturum_id or "").strip()
    if not oturum_t:
        return None
    with _baglanti(db_path, conn) as c:
        satir = c.execute(
            "SELECT damga_json, anahtarlar_json, son_gorulme_sira FROM kanca_izleri WHERE oturum_id = ?",
            (oturum_t,),
        ).fetchone()
        if satir is None:
            return None
        return {
            "damga": json.loads(satir["damga_json"]),
            "anahtarlar": json.loads(satir["anahtarlar_json"]),
            "son_gorulme_sira": satir["son_gorulme_sira"],
        }


def kanca_iz_yaz(
    oturum_id: str,
    damga: dict,
    anahtarlar: list[str],
    maks_oturum: int = 200,
    db_path: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> None:
    """Oturum kanca izini eşzamanlı güvenli biçimde günceller ve en eski görülenleri budar."""
    oturum_t = (oturum_id or "").strip()
    if not oturum_t:
        raise ValueError("oturum_id boş olamaz")

    simdi = _simdi_iso()
    damga_json = json.dumps(damga or {}, ensure_ascii=False)
    anahtarlar_json = json.dumps(list(anahtarlar or []), ensure_ascii=False)
    limit_sayi = max(1, int(maks_oturum))

    with _baglanti(db_path, conn) as c:
        with _yazma_tx(c):
            yeni_sira = c.execute(
                "SELECT COALESCE(MAX(son_gorulme_sira), 0) + 1 FROM kanca_izleri"
            ).fetchone()[0]
            c.execute(
                """
                INSERT INTO kanca_izleri (
                    oturum_id, damga_json, anahtarlar_json, son_gorulme_sira, son_gorulme_zamani
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(oturum_id) DO UPDATE SET
                    damga_json = excluded.damga_json,
                    anahtarlar_json = excluded.anahtarlar_json,
                    son_gorulme_sira = excluded.son_gorulme_sira,
                    son_gorulme_zamani = excluded.son_gorulme_zamani
                """,
                (oturum_t, damga_json, anahtarlar_json, yeni_sira, simdi),
            )
            c.execute(
                """
                DELETE FROM kanca_izleri
                WHERE oturum_id NOT IN (
                    SELECT oturum_id FROM kanca_izleri
                    ORDER BY son_gorulme_sira DESC
                    LIMIT ?
                )
                """,
                (limit_sayi,),
            )


# --------------------------------------------------------------------------------------
# Hafıza: konu, karar ezme, arşiv
# --------------------------------------------------------------------------------------

_SURE_KALIPLARI = re.compile(
    r"\b(?:gecici|simdilik|bu hafta|bu aksam|bu gece|bu sabah|yarin|aksama)\b"
    r"|\bdeneme (?:olarak|suresi)\b"  # yalniz "deneme" degil: "deneme haftasi kapandi" gecmis olay, sure degil
    r"|['’`](?:y)?[ea] kadar\b"
    r"|\bsonuna kadar\b"  # "hafta sonuna kadar", "ay sonuna kadar" (kesme isaretsiz)
    r"|\bkadar gecerli\b"
    r"|\byenilenene kadar\b"
    # gelecek olay: "gorusme bu gece yapilacak", "toplanti sonucu ogrenilecek"
    r"|\b(?:gorusme|toplanti|randevu)\w*\b[^.;\n]{0,80}?\b(?:yapilacak|ogrenilecek|olacak|yapilir|ogrenilir)\b"
    # gun adi + kadar/'ye
    r"|\b(?:pazartesi|sali|carsamba|persembe|cuma|cumartesi|pazar)\b\s*(?:kadar\b|['’`](?:y)?[ea]\b)"
)

_ARSIV_INEN_TURLER = ("ezildi", "suresi_doldu", "temizlik")


def _konu_norm(konu: str | None) -> str:
    """Konu adını küçük harf, ASCII, tire biçimine getirir."""
    return re.sub(r"[^a-z0-9]+", "-", _tr_katla(konu or "")).strip("-")


def _anahtar_listesi(deger) -> list[str]:
    """Anahtar listesini (liste ya da virgüllü metin) temiz ve tekrarsız sıraya çevirir."""
    if deger is None:
        return []
    if isinstance(deger, str):
        deger = [p for p in re.split(r"[,\n]", deger)]
    sonuc: list[str] = []
    for d in deger:
        t = str(d).strip()
        if t and t not in sonuc:
            sonuc.append(t)
    return sonuc


_TARIH_KALIBI = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$")


def _tarih_gecerli_mi(deger: str) -> bool:
    """YALNIZ `YYYY-MM-DD` ya da tam ISO damga (`YYYY-MM-DDTHH:MM[:SS][+03:00]`) kabul; `20261201` gibi biçimler RED."""
    t = (deger or "").strip()
    if not _TARIH_KALIBI.match(t):
        return False
    try:
        datetime.fromisoformat(t[:-1] + "+00:00" if t.endswith("Z") else t)
    except ValueError:
        return False
    return True


def _bugun(simdi_iso: str = "") -> str:
    return _simdi_iso(simdi_iso)[:10]


_GECERLI_SQL = "(COALESCE(gecerlilik_bitis, '') = '' OR substr(gecerlilik_bitis, 1, 10) >= ?)"


def _kok_kumesi(metin: str) -> set[str]:
    """Sözcükçe benzerlik için katlanmış 5 harflik kök kümesi."""
    kokler: set[str] = set()
    for t in re.findall(r"[^\W_]+", metin or "", flags=re.UNICODE):
        kat = _tr_katla(t)
        if len(kat) >= 4 and kat not in _DURAK_KELIMELER_KATLANMIS:
            kokler.add(kat[:5])
    return kokler


def _benzer_kayitlar(
    conn: sqlite3.Connection,
    icerik: str,
    sayi: int,
    haric_anahtar: str = "",
    haric_konu: str | None = None,
    asgari_ortak: int = 1,
) -> list[dict]:
    """İçeriğe sözcükçe en yakın canlı kayıtları (anahtar, konu, tarih, 160 karakter) döndürür."""
    hedef = _kok_kumesi(icerik)
    if not hedef:
        return []
    puanli: list[tuple[float, str, dict]] = []
    for r in conn.execute(
        f"SELECT anahtar, konu, icerik, guncelleme_zamani FROM hafiza WHERE {_GECERLI_SQL}",
        (_bugun(),),
    ).fetchall():
        if r["anahtar"] == haric_anahtar:
            continue
        if haric_konu is not None and (r["konu"] or "") == haric_konu:
            continue
        diger = _kok_kumesi(r["icerik"] + " " + r["anahtar"])
        ortak = len(hedef & diger)
        if ortak < asgari_ortak:
            continue
        skor = ortak / ((len(hedef) * max(len(diger), 1)) ** 0.5)
        puanli.append(
            (
                skor,
                r["guncelleme_zamani"],
                {
                    "anahtar": r["anahtar"],
                    "konu": r["konu"] or "",
                    "tarih": (r["guncelleme_zamani"] or "")[:10],
                    "ozet": r["icerik"][:160],
                },
            )
        )
    puanli.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [p[2] for p in puanli[:sayi]]


# Başka konudaki GÜÇLÜ benzer kayıt (3. tur): arama skorlayıcısının ölçüsü (idf ağırlıklı kök kapsaması).
# Eşik, yanlış alarmı düşük tutacak biçimde seçildi: düşük eşik ilgisiz konularda sık uyarı üretir, yüksek eşik
# gerçek tekrarları kaçırır; 0.6 bu ikisi arasında bir denge noktasıdır (kayıt ve ilk 90 karakteri "yeni yazma" sayılarak sınanabilir).
BENZER_ESIK = 0.6
BENZER_MIN_ORTAK = 2
BENZER_KISA_KOK = 3  # Y3: bu kadar ya da daha az anlamlı kök = kısa içerik
BENZER_KISA_MIN_ORTAK = 3  # kısa içerikte en az bu kadar ortak kök (yani hepsi)
BENZER_KISA_ESIK = 0.75
BENZER_MAKS = 5

_GIZLI_ANAHTAR_KALIBI = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|xox[abp]-[A-Za-z0-9-]{10,})"
)
_GIZLI_SIFRE_KALIBI = re.compile(r"(?i)\b(?:[sş]ifre|parola|password|passwd)\s*(?:[:=]|is\b|ise\b)\s*(?=\S*\d)\S{6,}")
_KART_ADAYI_KALIBI = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")


def _luhn_gecerli(rakamlar: str) -> bool:
    toplam = 0
    for i, ch in enumerate(reversed(rakamlar)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        toplam += d
    return toplam % 10 == 0


def _gizli_veri_turu(icerik: str) -> str:
    """Kart numarası (Luhn), bilinen anahtar önekleri ya da 'şifre: <rakamlı değer>' kalıbı varsa türünü döndürür ('' = yok)."""
    metin = icerik or ""
    for m in _KART_ADAYI_KALIBI.finditer(metin):
        rakam = re.sub(r"\D", "", m.group())
        if 13 <= len(rakam) <= 19 and _luhn_gecerli(rakam):
            return "kart_numarasi"
    if _GIZLI_ANAHTAR_KALIBI.search(metin):
        return "api_anahtari"
    if _GIZLI_SIFRE_KALIBI.search(metin):
        return "sifre"
    return ""


def _harfli_kokler(metin: str) -> set[str]:
    """5 harflik katlanmış kökler; yalnız rakamdan oluşanlar (yıl, saat) benzerlik sayılmaz."""
    return {t for t in _kok_kumesi(metin) if re.search(r"[a-z]", t)}


def _guclu_benzerler(
    conn: sqlite3.Connection,
    icerik: str,
    haric_anahtar: str,
    haric_konu: str,
    hukumlu: set[str],
    bugun: str,
) -> list[dict]:
    """İçeriğe sözcükçe GÜÇLÜ benzeyen BAŞKA konulardaki canlı `kayit` satırları (hüküm verilmemiş olanlar).

    Ölçü: yeni içeriğin köklerinin idf kütlesinin kaç kısmı kayıtta (içerik+anahtar+konu) geçiyor (kapsama);
    idf, canlı kayıt kümesindeki kök sıklığından (arama skorlayıcısıyla aynı ln(1+N/df)). Eşik BENZER_ESIK,
    en az BENZER_MIN_ORTAK ortak kök.
    """
    hedef = _harfli_kokler(icerik)
    if len(hedef) < BENZER_MIN_ORTAK:
        return []
    # Y3: kısa içerikte 2 genel kök (ör. "oturu", "kayit") rastlantıyla %60'ı geçer; daha sıkı ölçü iste.
    kisa = len(hedef) <= BENZER_KISA_KOK
    min_ortak = min(BENZER_KISA_MIN_ORTAK, len(hedef)) if kisa else BENZER_MIN_ORTAK  # kısa: köklerin HEPSİ ortak olmalı
    esik = BENZER_KISA_ESIK if kisa else BENZER_ESIK
    satirlar = conn.execute(
        f"""
        SELECT anahtar, konu, icerik, guncelleme_zamani FROM hafiza
        WHERE COALESCE(katman, 'kayit') = 'kayit' AND anahtar NOT LIKE 'limit.%' AND {_GECERLI_SQL}
        """,
        (bugun,),
    ).fetchall()
    if not satirlar:
        return []
    kume = {r["anahtar"]: _harfli_kokler(f"{r['icerik']} {r['anahtar']} {r['konu'] or ''}") for r in satirlar}
    df: dict[str, int] = {}
    for k in kume.values():
        for t in k:
            df[t] = df.get(t, 0) + 1
    n = len(satirlar)

    def idf(t: str) -> float:
        return math.log(1.0 + n / max(df.get(t, 0), 1))

    toplam = sum(idf(t) for t in hedef) or 1.0
    bulunan: list[tuple[float, str, dict]] = []
    for r in satirlar:
        if r["anahtar"] == haric_anahtar or r["anahtar"] in hukumlu or (r["konu"] or "") == haric_konu:
            continue
        ortak = hedef & kume[r["anahtar"]]
        if len(ortak) < min_ortak:
            continue
        kapsama = sum(idf(t) for t in ortak) / toplam
        if kapsama < esik:
            continue
        konu = r["konu"] or ""
        konulu = konu not in ("", "tasnifsiz")
        bulunan.append(
            (
                kapsama,
                r["guncelleme_zamani"] or "",
                {
                    "anahtar": r["anahtar"],
                    "konu": konu or "(konusuz)",
                    "tarih": (r["guncelleme_zamani"] or "")[:10],
                    "icerik": r["icerik"][:240],
                    "benzerlik": round(kapsama, 2),
                    "ortak_kokler": sorted(ortak),
                    "not": (
                        f"bu kayıt yanlış konuda olabilir: doğru konu {konu} mu?"
                        if konulu
                        else "bu kayıt konusuz: doğru konu senin yazdığın konu mu?"
                    ),
                },
            )
        )
    bulunan.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [b[2] for b in bulunan[:BENZER_MAKS]]


def _karma(icerik: str) -> str:
    """Belge içeriğinin kısa SHA-256 karması (bastırma, içerik değişince düşsün diye)."""
    return hashlib.sha256((icerik or "").encode("utf-8")).hexdigest()[:16]


def _bastirma_dustu_mu(conn: sqlite3.Connection, bastirilan_satiri, yeni_icerik: str) -> bool:
    """Bastırılmış `not.*` aynasının içeriği DEĞİŞTİ mi? Karma yoksa (eski kayıt) arşivdeki son ezilen hâle bakılır;
    ikisi de bilinmiyorsa bastırma sürer (güvenli taraf)."""
    eski = (bastirilan_satiri["icerik_karma"] or "") if "icerik_karma" in bastirilan_satiri.keys() else ""
    if not eski:
        a = conn.execute(
            "SELECT eski_icerik FROM hafiza_arsiv WHERE anahtar = ? AND arsiv_turu IN ('ezildi', 'temizlik') "
            "AND COALESCE(geri_alindi, 0) = 0 ORDER BY id DESC LIMIT 1",
            (bastirilan_satiri["anahtar"],),
        ).fetchone()
        if a is None:
            return False
        eski = _karma(a["eski_icerik"])
    return eski != _karma(yeni_icerik)


def _hukum_logla(
    conn: sqlite3.Connection,
    yeni_anahtar: str,
    eski_anahtarlar: list[str],
    hukum: str,
    konu: str,
    oturum: str,
    model: str,
    simdi: str,
) -> None:
    for eski in eski_anahtarlar:
        conn.execute(
            "INSERT INTO hukum_gunlugu (yeni_anahtar, eski_anahtar, hukum, konu, yazan_oturum, yazan_model, zaman) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (yeni_anahtar, eski, hukum, konu, oturum or "", model or "", simdi),
        )


# İşlenmemiş kuyruk <-> yeni kayıt otomatik eşleşmesi (zarf arındırma dahil).
# KARARLAR.md satırlarındaki [Bölüm], (saat ölçüldü; Sessiz işçi...) ve Kaynak:... zarfı payda IDF'sini şişirip
# neredeyse tam örtüşen satırları eşiğin altında bırakabiliyordu; zarf soyulmuş satır kapsaması VEYA sıkı kart kapsaması kullanılır.
OTO_PENCERE_DK = 30
OTO_ESIK = 0.72
OTO_MIN_ORTAK = 5
OTO_KART_ESIK = 0.85
OTO_KART_MIN_ORTAK = 6
_BEYIN_ISARETI = re.compile(r"beyin\s*:\s*([A-Za-z0-9_.\-]+)", re.IGNORECASE)
_KUTUK_BASLIK = re.compile(r"^\s*\[[^\]]+\]\s*")
_KUTUK_PARANTEZ = re.compile(r"\([^)]{0,240}\)")
_KUTUK_KAYNAK_KUYRUK = re.compile(r"\bKaynak\s*:.*$", re.IGNORECASE)
_KUTUK_SON_SUTUNLAR = re.compile(r"(?:\s*\|\s*[^|]+){1,3}\s*$")

_KONU_KISA_OZGUL = frozenset({"mad", "3d", "ai", "cv", "seo", "web", "ig", "yt"})
_KONU_GENEL_PARCALAR = frozenset(
    {
        "reklam",
        "icerik",
        "uretim",
        "karar",
        "kararlar",
        "kural",
        "kurallar",
        "genel",
        "sistem",
        "plan",
        "takip",
        "takvim",
        "liste",
        "listesi",
        "grubu",
        "grup",
        "model",
        "modeller",
        "kanallar",
        "kanal",
        "hesap",
        "hesaplar",
        "isleri",
        "isler",
        "duzeni",
        "duzen",
        "konu",
        "test",
        "musteri",
        "proje",
        "notlar",
        "video",
        "shorts",
        "short",
        "reels",
        "uzun",
        "kisa",
        "otomasyon",
        "basvuru",
        "analiz",
        "tasarim",
        "fatura",
    }
)


def _zarf_parantezi_mi(eslesme: re.Match) -> str:
    kat = _tr_katla(eslesme.group(0))
    if any(k in kat for k in ("saat olculdu", "sessiz isci", "kayit karar")):
        return " "
    return eslesme.group(0)


def _kutuk_zarfi_temizle(metin: str) -> str:
    """KARARLAR.md satırındaki bölüm etiketi, kâtip üstveri parantezi ve Kaynak kuyruğunu soyar."""
    t = _KUTUK_BASLIK.sub(" ", metin or "")
    t = _KUTUK_PARANTEZ.sub(_zarf_parantezi_mi, t)
    t = _KUTUK_SON_SUTUNLAR.sub(" ", t)
    t = _KUTUK_KAYNAK_KUYRUK.sub(" ", t)
    return t.strip()


def _konu_ozgul_kokler(konu_t: str) -> set[str]:
    """Konu adındaki genel olmayan parçaların özgül köklerini döndürür ('mad', '3d' gibi kısa özel adlar dahil)."""
    norm = _konu_norm(konu_t)
    kokler: set[str] = set()
    for parca in norm.split("-"):
        if parca in _KONU_KISA_OZGUL:
            kokler.add(parca)
        elif len(parca) >= 4 and parca not in _KONU_GENEL_PARCALAR and parca not in _DURAK_KELIMELER_KATLANMIS:
            kokler.add(parca[:5])
    return kokler


def cakisan_konular_bul(conn: sqlite3.Connection, konu_t: str, bugun: str = "") -> list[dict]:
    """`konu_t` ile özgül kelime kökü paylaşan canlı konuları döndürür (`konu_t` kendisi hariç)."""
    hedef_kokler = _konu_ozgul_kokler(konu_t)
    if not hedef_kokler:
        return []
    b = bugun or _bugun()
    satirlar = conn.execute(
        f"""
        SELECT konu, COUNT(*) AS canli_sayi
        FROM hafiza
        WHERE COALESCE(konu, '') NOT IN ('', 'tasnifsiz') AND konu != ? AND {_GECERLI_SQL}
        GROUP BY konu ORDER BY canli_sayi DESC, konu
        """,
        (_konu_norm(konu_t), b),
    ).fetchall()
    bulunan: list[dict] = []
    for r in satirlar:
        ortak = hedef_kokler & _konu_ozgul_kokler(r["konu"])
        if ortak:
            bulunan.append(
                {
                    "konu": r["konu"],
                    "canli_sayi": int(r["canli_sayi"]),
                    "ortak_kokler": sorted(ortak),
                }
            )
    return bulunan


def parcali_konu_gruplari(conn: sqlite3.Connection, bugun: str = "") -> list[dict]:
    """Canlı konular arasında özgül kök paylaşan parçalanmış konu çiftlerini/gruplarını bulur (sağlık raporu için)."""
    b = bugun or _bugun()
    konular = [
        dict(r)
        for r in conn.execute(
            f"""
            SELECT konu, COUNT(*) AS n FROM hafiza
            WHERE COALESCE(konu, '') NOT IN ('', 'tasnifsiz') AND {_GECERLI_SQL}
            GROUP BY konu ORDER BY konu
            """,
            (b,),
        ).fetchall()
    ]
    ciftler: list[dict] = []
    for i in range(len(konular)):
        k1 = _konu_ozgul_kokler(konular[i]["konu"])
        if not k1:
            continue
        for j in range(i + 1, len(konular)):
            ortak = k1 & _konu_ozgul_kokler(konular[j]["konu"])
            if ortak:
                ciftler.append(
                    {
                        "konular": [konular[i]["konu"], konular[j]["konu"]],
                        "sayilar": [int(konular[i]["n"]), int(konular[j]["n"])],
                        "ortak_kokler": sorted(ortak),
                    }
                )
    return ciftler


def islenmemis_oto_esle(conn: sqlite3.Connection, simdi: str, pencere_dk: int = OTO_PENCERE_DK) -> list[dict]:
    """Son `pencere_dk` dakikada kuyruğa düşmüş `bekliyor` satırları, aynı sürede yazılmış/güncellenmiş `kayit`
    satırlarıyla güçlü sözcük örtüşmesi varsa `islendi` yapar (`islem='oto_eslesme'`). Eşleşmeyen kuyrukta kalır.

    Satır metni "-> beyin: <anahtar>" işareti taşıyor ve anahtar canlı ya da arşivdeyse o da `islendi` olur
    (`islem='beyin_isareti'`, kâtibin işaret düşmesi için).
    """
    sinir = (_iso_coz(simdi) - timedelta(minutes=pencere_dk)).isoformat(timespec="seconds")
    bekleyenler = conn.execute(
        "SELECT id, metin FROM islenmemis WHERE durum = 'bekliyor' AND eklenme >= ?", (sinir,)
    ).fetchall()
    if not bekleyenler:
        return []
    sonuc: list[dict] = []
    kalan = []
    for b in bekleyenler:
        m = _BEYIN_ISARETI.search(b["metin"] or "")
        if m:
            a = m.group(1).rstrip(".")
            var = conn.execute("SELECT 1 FROM hafiza WHERE anahtar = ?", (a,)).fetchone() or conn.execute(
                "SELECT 1 FROM hafiza_arsiv WHERE anahtar = ? LIMIT 1", (a,)
            ).fetchone()
            if var:
                conn.execute(
                    "UPDATE islenmemis SET durum = 'islendi', islenen_anahtar = ?, islem_zamani = ?, islem = 'beyin_isareti' "
                    "WHERE id = ? AND durum = 'bekliyor'",
                    (a, simdi, b["id"]),
                )
                sonuc.append({"id": b["id"], "anahtar": a, "islem": "beyin_isareti"})
                continue
        kalan.append(b)
    if not kalan:
        return sonuc
    yeniler = conn.execute(
        f"""
        SELECT anahtar, icerik FROM hafiza
        WHERE COALESCE(katman, 'kayit') = 'kayit' AND anahtar NOT LIKE 'limit.%'
          AND guncelleme_zamani >= ? AND {_GECERLI_SQL}
        """,
        (sinir, _bugun(simdi)),
    ).fetchall()
    if not yeniler:
        return sonuc
    tum = conn.execute(
        f"SELECT anahtar, icerik FROM hafiza WHERE COALESCE(katman, 'kayit') = 'kayit' AND anahtar NOT LIKE 'limit.%' AND {_GECERLI_SQL}",
        (_bugun(simdi),),
    ).fetchall()
    df: dict[str, int] = {}
    for r in tum:
        for t in _harfli_kokler(f"{r['icerik']} {r['anahtar']}"):
            df[t] = df.get(t, 0) + 1
    n = max(len(tum), 1)

    def idf(t: str) -> float:
        return math.log(1.0 + n / max(df.get(t, 0), 1))

    kume = {r["anahtar"]: _harfli_kokler(f"{r['icerik']} {r['anahtar']}") for r in yeniler}
    kart_idf_toplam = {a: (sum(idf(t) for t in d) or 1.0) for a, d in kume.items()}
    for b in kalan:
        ham_metin = b["metin"] or ""
        hedef_ham = _harfli_kokler(ham_metin)
        hedef_temiz = _harfli_kokler(_kutuk_zarfi_temizle(ham_metin))
        hedef = hedef_temiz if len(hedef_temiz) >= OTO_MIN_ORTAK else hedef_ham
        if len(hedef) < OTO_MIN_ORTAK:
            continue
        toplam = sum(idf(t) for t in hedef) or 1.0
        en_iyi: tuple[float, str] = (0.0, "")
        for a, d in kume.items():
            ortak = hedef & d
            ortak_ham = hedef_ham & d
            if len(ortak) < OTO_MIN_ORTAK and len(ortak_ham) < OTO_KART_MIN_ORTAK:
                continue
            kapsama_satir = (sum(idf(t) for t in ortak) / toplam) if len(ortak) >= OTO_MIN_ORTAK else 0.0
            kapsama_kart = (
                (sum(idf(t) for t in ortak_ham) / kart_idf_toplam[a])
                if len(ortak_ham) >= OTO_KART_MIN_ORTAK
                else 0.0
            )
            skor = max(
                kapsama_satir if kapsama_satir >= OTO_ESIK else 0.0,
                kapsama_kart if kapsama_kart >= OTO_KART_ESIK else 0.0,
            )
            if skor > en_iyi[0]:
                en_iyi = (skor, a)
        if en_iyi[0] >= OTO_ESIK:
            conn.execute(
                "UPDATE islenmemis SET durum = 'islendi', islenen_anahtar = ?, islem_zamani = ?, islem = 'oto_eslesme' "
                "WHERE id = ? AND durum = 'bekliyor'",
                (en_iyi[1], simdi, b["id"]),
            )
            sonuc.append({"id": b["id"], "anahtar": en_iyi[1], "islem": "oto_eslesme", "benzerlik": round(en_iyi[0], 2)})
    return sonuc


def konu_listele(db_path: str | None = None, conn: sqlite3.Connection | None = None) -> list[dict]:
    """Konu -> canlı kayıt sayısı ve son güncelleme (konusuz/`tasnifsiz` kayıtlar listelenmez)."""
    with _baglanti(db_path, conn) as c:
        return [
            dict(r)
            for r in c.execute(
                f"""
                SELECT konu, COUNT(*) AS canli_sayi, MAX(guncelleme_zamani) AS son_guncelleme
                FROM hafiza
                WHERE COALESCE(konu, '') NOT IN ('', 'tasnifsiz') AND {_GECERLI_SQL}
                GROUP BY konu ORDER BY konu
                """,
                (_bugun(),),
            ).fetchall()
        ]


def dirilen_kayitlar(conn: sqlite3.Connection, limit: int = 5) -> list[dict]:
    """Ezilmiş (geri alınmamış) olup SONRADAN aynı anahtarla, konusuz olarak yeniden canlıya yazılmış kayıtlar.

    Eski kodlu (konu/hüküm sözleşmesi olmayan) bir MCP süreci ezilmiş anahtarı konusuz yeniden yazabilir; yeni kod
    bunu yapamaz. Otomatik SİLİNMEZ: yalnız şef brifinde gösterilir (hafiza_ez ile indirmek şefe/kullanıcıya kalır).
    """
    satirlar = conn.execute(
        """
        SELECT h.anahtar, h.konu, h.guncelleme_zamani AS yazildi, a.yerine_gecen, a.arsiv_zamani
        FROM hafiza h
        JOIN hafiza_arsiv a ON a.id = (
            SELECT MAX(x.id) FROM hafiza_arsiv x
            WHERE x.anahtar = h.anahtar AND x.arsiv_turu = 'ezildi' AND COALESCE(x.geri_alindi, 0) = 0
        )
        WHERE COALESCE(h.katman, 'kayit') = 'kayit'
          AND COALESCE(h.konu, '') IN ('', 'tasnifsiz')
          AND h.guncelleme_zamani > a.arsiv_zamani
        ORDER BY h.id DESC LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(r) for r in satirlar]


def tasnifsiz_listele(db_path: str | None = None, conn: sqlite3.Connection | None = None) -> list[str]:
    """Konusuz ya da `tasnifsiz` konulu canlı `kayit` katmanı anahtarlarını döndürür (EN YENİ kayıt başta)."""
    with _baglanti(db_path, conn) as c:
        return [
            r[0]
            for r in c.execute(
                f"""
                SELECT anahtar FROM hafiza
                WHERE COALESCE(katman, 'kayit') = 'kayit'
                  AND (COALESCE(konu, '') IN ('', 'tasnifsiz')) AND {_GECERLI_SQL}
                ORDER BY id DESC
                """,
                (_bugun(),),
            ).fetchall()
        ]


def _red_konu(conn: sqlite3.Connection, durum: str, icerik: str, konu: str) -> dict:
    mesaj = (
        "Konu zorunlu. Aşağıdaki mevcut konulardan birini seç; gerçekten yeni bir iş ise yeni_konu=true ver."
        if durum == "konu_gerekli"
        else f"'{konu}' konusu canlıda yok. Aynı iş için ikinci bir konu adı uydurma; listeden seç ya da yeni_konu=true ver."
    )
    return {
        "durum": durum,
        "mesaj": mesaj,
        "konular": konu_listele(conn=conn),
        "en_yakin_kayitlar": _benzer_kayitlar(conn, icerik, 5),
    }


def _arsiv_ekle(
    conn: sqlite3.Connection,
    satir,
    tur: str,
    yerine_gecen: str,
    neden: str,
    degistiren: str,
    simdi: str,
) -> None:
    conn.execute(
        """
        INSERT INTO hafiza_arsiv (
            anahtar, kategori, eski_icerik, eski_kaynak_model, eski_zamani,
            degistiren_model, degistirme_nedeni, arsiv_zamani,
            yerine_gecen, arsiv_turu, konu, kanit
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            satir["anahtar"],
            satir["kategori"],
            satir["icerik"],
            satir["kaynak_model"],
            satir["guncelleme_zamani"],
            degistiren,
            neden,
            simdi,
            yerine_gecen,
            tur,
            satir["konu"] or "",
            satir["kanit"] or "",
        ),
    )


def _canli_indir(
    conn: sqlite3.Connection,
    satir,
    tur: str,
    yerine_gecen: str,
    neden: str,
    degistiren: str,
    simdi: str,
) -> None:
    """Canlı kaydı arşive indirir ve canlıdan siler; belge katmanıysa bastırılanlara ekler."""
    _arsiv_ekle(conn, satir, tur, yerine_gecen, neden, degistiren, simdi)
    conn.execute("DELETE FROM hafiza WHERE id = ?", (satir["id"],))
    if (satir["katman"] or "kayit") == "belge" and tur in ("ezildi", "temizlik"):
        conn.execute(
            "INSERT OR REPLACE INTO bastirilan (anahtar, neden, yerine_gecen, zaman, icerik_karma) VALUES (?, ?, ?, ?, ?)",
            (satir["anahtar"], neden, yerine_gecen, simdi, _karma(satir["icerik"])),
        )


def _ezme_uygula(
    conn: sqlite3.Connection,
    anahtarlar: list[str],
    yerine_gecen: str,
    neden: str,
    degistiren: str,
    simdi: str,
) -> tuple[list[str], list[str], list[str]]:
    ezilenler: list[str] = []
    bulunamayan: list[str] = []
    uyarilar: list[str] = []
    for k in anahtarlar:
        if k == yerine_gecen:
            continue
        satir = conn.execute("SELECT * FROM hafiza WHERE anahtar = ?", (k,)).fetchone()
        if satir is None:
            bulunamayan.append(k)
            continue
        _canli_indir(conn, satir, "ezildi", yerine_gecen, neden, degistiren, simdi)
        ezilenler.append(k)
        if k.startswith("not."):
            uyarilar.append(
                f"{k} bir hafıza dosyasının aynası; dosyayı da güncelle ya da sil: {satir['kanit'] or '(yol yok)'}"
            )
    return ezilenler, bulunamayan, uyarilar


_ISLENMEMIS_KANIT = re.compile(r"islenmemis:\s*(\d+(?:\s*,\s*\d+)*)", re.IGNORECASE)


def _islenmemis_isaretle(conn: sqlite3.Connection, kanit: str, anahtar: str, simdi: str) -> list[int]:
    eslesme = _ISLENMEMIS_KANIT.search(kanit or "")
    if not eslesme:
        return []
    idler = [int(x) for x in re.findall(r"\d+", eslesme.group(1))]
    islenen: list[int] = []
    for i in idler:
        cur = conn.execute(
            "UPDATE islenmemis SET durum = 'islendi', islenen_anahtar = ?, islem_zamani = ?, islem = 'kanit' "
            "WHERE id = ? AND durum = 'bekliyor'",
            (anahtar, simdi, i),
        )
        if cur.rowcount:
            islenen.append(i)
    return islenen


def _hafiza_yaz_core(
    conn: sqlite3.Connection,
    anahtar_t: str,
    kategori_t: str,
    icerik: str,
    kaynak_model: str,
    kanit: str,
    neden: str,
    oturum_t: str,
    ortam_t: str,
    konu: str,
    eziyor,
    kalsin,
    gecerlilik_bitis: str,
    suresiz: bool,
    yeni_konu: bool,
    zorla: bool,
    katman: str,
    simdi: str,
    beklenen_zaman: str = "",
) -> dict:
    """hafiza_yaz çekirdeği: açık bir yazma işlemi (tx) içinde çağrılır; RED durumlarında hiçbir şey yazmaz."""
    eziyor_l = _anahtar_listesi(eziyor)
    kalsin_l = _anahtar_listesi(kalsin)
    bitis = (gecerlilik_bitis or "").strip()
    konu_t = _konu_norm(konu)

    if bitis and not _tarih_gecerli_mi(bitis):
        return {
            "durum": "tarih_bicimi",
            "mesaj": "gecerlilik_bitis YYYY-MM-DD ya da tam ISO damga olmalı (ör. 2026-12-01); 20261201 gibi biçimler kabul edilmez.",
            "anahtar": anahtar_t,
        }

    bugun = _bugun(simdi)
    if bitis and not zorla and bitis[:10] < bugun:
        return {
            "durum": "gecmis_tarih",
            "mesaj": f"gecerlilik_bitis geçmişte ({bitis[:10]} < bugün {bugun}); yazıldığı anda görünmez olurdu.",
            "anahtar": anahtar_t,
        }
    # Y3: eşzamanlılık kontrolü benzerlik/hüküm RED'lerinden ÖNCE (asıl neden ilk denemede görünsün)
    mevcut = conn.execute("SELECT * FROM hafiza WHERE anahtar = ?", (anahtar_t,)).fetchone()
    if beklenen_zaman and mevcut is not None and katman != "belge" and (mevcut["guncelleme_zamani"] or "") != beklenen_zaman.strip():
        return {
            "durum": "baska_oturum_degistirdi",
            "mesaj": (
                f"'{anahtar_t}' sen okuduktan sonra değişti (okuduğun {beklenen_zaman.strip()}, şimdiki "
                f"{mevcut['guncelleme_zamani']}). Güncel hâlini hafiza_ara ile oku, birleştir, yeniden yaz."
            ),
            "anahtar": anahtar_t,
            "guncel": {
                "guncelleme_zamani": mevcut["guncelleme_zamani"],
                "kaynak_oturum_id": mevcut["kaynak_oturum_id"] or "",
                "icerik": mevcut["icerik"][:240],
            },
        }
    bastirma_dustu = False
    if katman == "belge":
        b = conn.execute("SELECT * FROM bastirilan WHERE anahtar = ?", (anahtar_t,)).fetchone()
        if b is not None:
            # `not.*` hafıza dosyası aynası: dosya içeriği DEĞİŞTİYSE bastırma düşer (ezme o metne yapışıktı);
            # içerik aynıysa bastırılmış kalır. `md.varliklar.*` anahtarı zaten içerik karmalı.
            if anahtar_t.startswith("not.") and _bastirma_dustu_mu(conn, b, icerik):
                conn.execute("DELETE FROM bastirilan WHERE anahtar = ?", (anahtar_t,))
                bastirma_dustu = True
            else:
                return {"durum": "bastirilmis", "anahtar": anahtar_t}
    elif not zorla:
        gizli = _gizli_veri_turu(icerik)
        if gizli:
            return {
                "durum": "gizli_veri",
                "mesaj": (
                    f"İçerik gizli veri gibi görünüyor ({gizli}); beyne kart numarası, şifre, API anahtarı YAZILMAZ. "
                    "Değeri çıkarıp yalnız nerede durduğunu yaz."
                ),
                "anahtar": anahtar_t,
            }
        if not konu_t or konu_t == "tasnifsiz":  # 'tasnifsiz' sistem etiketidir, elle konu olarak verilemez
            return _red_konu(conn, "konu_gerekli", icerik, konu_t)
        konu_canli = (
            conn.execute(f"SELECT 1 FROM hafiza WHERE konu = ? AND {_GECERLI_SQL} LIMIT 1", (konu_t, bugun)).fetchone()
            is not None
        )
        if not konu_canli:
            if not yeni_konu:
                return _red_konu(conn, "konu_bilinmiyor", icerik, konu_t)
            cakisan = cakisan_konular_bul(conn, konu_t, bugun)
            if cakisan:
                adlar = ", ".join(c["konu"] for c in cakisan)
                return {
                    "durum": "konu_cakisiyor",
                    "mesaj": (
                        f"'{konu_t}' yeni konusu canlıdaki mevcut konu(lar)la özgül kök paylaşıyor ({adlar}). "
                        "Aynı iş için ikinci konu çekmecesi açma; mevcut konuyu kullan."
                    ),
                    "konu": konu_t,
                    "cakisan_konular": cakisan,
                    "konular": konu_listele(conn=conn),
                }
        hukumlu = set(eziyor_l) | set(kalsin_l)
        eksikler = [
            r
            for r in conn.execute(
                f"""
                SELECT anahtar, guncelleme_zamani, icerik FROM hafiza
                WHERE konu = ? AND COALESCE(katman, 'kayit') = 'kayit' AND anahtar != ?
                  AND anahtar NOT LIKE 'limit.%' AND {_GECERLI_SQL}
                ORDER BY id
                """,
                (konu_t, anahtar_t, bugun),
            ).fetchall()
            if r["anahtar"] not in hukumlu
        ]
        benzerler = _guclu_benzerler(conn, icerik, anahtar_t, konu_t, hukumlu, bugun)
        if eksikler:
            yanit = {
                "durum": "hukum_gerekli",
                "mesaj": (
                    "Aynı konudaki her canlı kayıt için bir hüküm ver: bu yeni kayıt onu geçersiz kılıyor mu "
                    "(eziyor listesine anahtarını koy) yoksa yan yana geçerli mi (kalsin listesine koy)?"
                ),
                "konu": konu_t,
                "hukum_bekleyen_kayitlar": [
                    {"anahtar": r["anahtar"], "tarih": (r["guncelleme_zamani"] or "")[:10], "icerik": r["icerik"][:240]}
                    for r in eksikler
                ],
            }
            if benzerler:  # tek turda görsün: başka konudaki güçlü benzerler de hüküm isteyecek
                yanit["benzer_kayitlar"] = benzerler
                yanit["benzer_notu"] = "Bunlar BAŞKA konuda ve içeriğine güçlü benziyor; sonraki yazışta bunlar için de hüküm iste."
            return yanit
        if benzerler:
            return {
                "durum": "benzer_kayit_hukmu",
                "mesaj": (
                    "İçeriğe sözcükçe GÜÇLÜ benzeyen BAŞKA konularda canlı kayıt var. Yanlış konuya yazıyor olabilirsin: "
                    "kayıt başka bir konudaysa o konuyla yaz. Her biri için hüküm ver: bu yeni kayıt onu geçersiz kılıyor mu "
                    "(eziyor listesine anahtarını koy) yoksa yan yana geçerli mi (kalsin listesine koy)?"
                ),
                "konu": konu_t,
                "benzer_kayitlar": benzerler,
            }
        if not bitis and not suresiz and _SURE_KALIPLARI.search(_tr_katla(icerik)):
            return {
                "durum": "sure_gerekli",
                "mesaj": "İçerik süreli/geçici görünüyor: gecerlilik_bitis (YYYY-MM-DD) ver ya da suresiz=true de.",
                "anahtar": anahtar_t,
            }

    mevcut = conn.execute("SELECT * FROM hafiza WHERE anahtar = ?", (anahtar_t,)).fetchone()
    if not konu_t:
        if mevcut is not None and (mevcut["konu"] or ""):
            konu_t = mevcut["konu"]
        elif katman != "belge":
            konu_t = "tasnifsiz"

    ezilenler, bulunamayan, uyarilar = _ezme_uygula(conn, eziyor_l, anahtar_t, neden, kaynak_model, simdi)

    sonuc: dict
    if mevcut is not None:
        ayni = (
            mevcut["icerik"] == icerik
            and (mevcut["konu"] or "") == konu_t
            and (mevcut["gecerlilik_bitis"] or "") == bitis
        )
        if ayni:
            sonuc = {"durum": "degisiklik_yok", "id": mevcut["id"], "anahtar": anahtar_t}
        else:
            _arsiv_ekle(conn, mevcut, "guncellendi", "", neden, kaynak_model, simdi)
            conn.execute(
                """
                UPDATE hafiza
                SET kategori = ?, icerik = ?, kaynak_model = ?, kanit = ?,
                    kaynak_oturum_id = ?, kaynak_ortam = ?, guncelleme_zamani = ?,
                    konu = ?, gecerlilik_bitis = ?, katman = ?
                WHERE id = ?
                """,
                (kategori_t, icerik, kaynak_model, kanit, oturum_t, ortam_t, simdi, konu_t, bitis, katman, mevcut["id"]),
            )
            sonuc = {
                "durum": "guncellendi_eski_arsivlendi",
                "id": mevcut["id"],
                "anahtar": anahtar_t,
                "eski_icerik": mevcut["icerik"],
            }
            onceki_oturum = (mevcut["kaynak_oturum_id"] or "").strip()
            if katman != "belge" and onceki_oturum and oturum_t and onceki_oturum != oturum_t:
                try:
                    yas_dk = (_iso_coz(simdi) - _iso_coz(mevcut["guncelleme_zamani"])).total_seconds() / 60.0
                except ValueError:
                    yas_dk = 1e9
                if yas_dk <= 30:
                    sonuc["uyari_baska_oturum"] = (
                        f"Bu kayıt {int(yas_dk)} dk önce BAŞKA bir oturum ({onceki_oturum}) tarafından yazılmıştı; "
                        "eski hâli arşive indi (hafiza_geri_al ile dönülür). Birbirinin kararını ezmediğinden emin ol."
                    )
    else:
        cur = conn.execute(
            """
            INSERT INTO hafiza (
                anahtar, kategori, icerik, kaynak_model, kanit,
                kaynak_oturum_id, kaynak_ortam, guncelleme_zamani,
                konu, gecerlilik_bitis, katman
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (anahtar_t, kategori_t, icerik, kaynak_model, kanit, oturum_t, ortam_t, simdi, konu_t, bitis, katman),
        )
        sonuc = {"durum": "eklendi", "id": cur.lastrowid, "anahtar": anahtar_t}

    sonuc["konu"] = konu_t
    sonuc["ezilenler"] = ezilenler
    sonuc["bulunamayan"] = bulunamayan
    if uyarilar:
        sonuc["uyarilar"] = uyarilar
    if bastirma_dustu:
        sonuc["bastirma_dustu"] = True
    if katman != "belge" and sonuc["durum"] != "degisiklik_yok":
        # hüküm günlüğü: "kalsın" denen zıt çift sonradan izlenebilsin (düzenli çelişki taramasının girdisi)
        canli_kalsin = [
            k for k in kalsin_l if k != anahtar_t and conn.execute("SELECT 1 FROM hafiza WHERE anahtar = ?", (k,)).fetchone()
        ]
        _hukum_logla(conn, anahtar_t, canli_kalsin, "kalsin", konu_t, oturum_t, kaynak_model, simdi)
        _hukum_logla(conn, anahtar_t, ezilenler, "eziyor", konu_t, oturum_t, kaynak_model, simdi)
    islenen = _islenmemis_isaretle(conn, kanit, anahtar_t, simdi)
    if islenen:
        sonuc["islenen_satirlar"] = islenen
    if katman != "belge":
        oto = islenmemis_oto_esle(conn, simdi)
        if oto:
            sonuc["oto_islenen_satirlar"] = oto
    if katman != "belge" and konu_t:
        benzer = _benzer_kayitlar(conn, icerik, 3, haric_anahtar=anahtar_t, haric_konu=konu_t, asgari_ortak=2)
        if benzer:
            sonuc["baska_konuda_benzer"] = benzer
            sonuc["benzer_notu"] = "Bunlardan biri de eskidiyse hafiza_ez ile indir."
    return sonuc


def hafiza_yaz(
    anahtar: str,
    kategori: str,
    icerik: str,
    kaynak_model: str = "sistem",
    kanit: str = "",
    neden: str = "",
    kaynak_oturum_id: str = "",
    kaynak_ortam: str = "",
    konu: str = "",
    eziyor=None,
    kalsin=None,
    gecerlilik_bitis: str = "",
    suresiz: bool = False,
    yeni_konu: bool = False,
    zorla: bool = False,
    katman: str = "kayit",
    db_path: str | None = None,
    conn: sqlite3.Connection | None = None,
    beklenen_zaman: str = "",
) -> dict:
    """Kalıcı hafızaya yazar: konu zorunlu, aynı konudaki canlı kayıtlar için hüküm (eziyor/kalsin) şart.

    `zorla=True` yalnız iç betikler (göç, senkron, test) içindir ve konu/hüküm/süre denetimini atlar.
    Eski sürüm arşive iner; RED durumlarında (`gizli_veri`, `konu_gerekli`, `konu_bilinmiyor`, `hukum_gerekli`,
    `benzer_kayit_hukmu`, `sure_gerekli`, `baska_oturum_degistirdi`) hiçbir şey yazılmaz.
    `beklenen_zaman` (opsiyonel): okuduğun sürümün `guncelleme_zamani`; kayıt sonradan değiştiyse RED.
    """
    anahtar_t = anahtar.strip()
    kategori_t = kategori.strip()
    if not anahtar_t or not kategori_t:
        raise ValueError("anahtar ve kategori boş olamaz")
    simdi = _simdi_iso()
    with _baglanti(db_path, conn) as c:
        with _yazma_tx(c):
            return _hafiza_yaz_core(
                c,
                anahtar_t,
                kategori_t,
                icerik,
                kaynak_model,
                kanit,
                neden,
                (kaynak_oturum_id or "").strip(),
                (kaynak_ortam or "").strip(),
                konu,
                eziyor,
                kalsin,
                gecerlilik_bitis,
                bool(suresiz),
                bool(yeni_konu),
                bool(zorla),
                katman,
                simdi,
                (beklenen_zaman or "").strip(),
            )


def hafiza_ez(
    anahtarlar,
    neden: str,
    yerine_gecen: str = "",
    kaynak_model: str = "sistem",
    db_path: str | None = None,
) -> dict:
    """Yeni kayıt yazmadan canlı kayıtları arşive indirir (`arsiv_turu='ezildi'`)."""
    liste = _anahtar_listesi(anahtarlar)
    if not liste:
        raise ValueError("anahtarlar boş olamaz")
    simdi = _simdi_iso()
    conn = baglan(db_path)
    try:
        with _yazma_tx(conn):
            ezilenler, bulunamayan, uyarilar = _ezme_uygula(
                conn, liste, (yerine_gecen or "").strip(), neden, kaynak_model, simdi
            )
        sonuc = {"durum": "ezildi" if ezilenler else "bulunamadi", "ezilenler": ezilenler, "bulunamayan": bulunamayan}
        if uyarilar:
            sonuc["uyarilar"] = uyarilar
        return sonuc
    finally:
        conn.close()


def hafiza_geri_al(arsiv_id: int, db_path: str | None = None, ezeni_ez: bool = False) -> dict:
    """Arşiv satırını canlıya geri koyar (anahtar canlıda varsa hata verir) ve bastırmayı kaldırır.

    Onu ezen kayıt hâlâ canlıysa ikisi yan yana kalır: yanıt `uyari` verir; `ezeni_ez=True` ezeni de arşive indirir.
    Arşivdeki konu boşsa kayıt konusuz döner ve yanıt bunu söyler (hafiza_yaz ile konu ata)."""
    simdi = _simdi_iso()
    conn = baglan(db_path)
    try:
        with _yazma_tx(conn):
            a = conn.execute("SELECT * FROM hafiza_arsiv WHERE id = ?", (int(arsiv_id),)).fetchone()
            if a is None:
                raise ValueError(f"Arşiv kaydı bulunamadı: id={arsiv_id}")
            if a["geri_alindi"]:
                raise ValueError(f"Arşiv kaydı #{arsiv_id} zaten geri alınmış")
            if conn.execute("SELECT 1 FROM hafiza WHERE anahtar = ?", (a["anahtar"],)).fetchone():
                raise ValueError(f"'{a['anahtar']}' canlıda zaten var; önce onu arşive indir")
            belge = a["kategori"] == "md_senkron" or a["anahtar"].startswith(("md.", "not."))
            cur = conn.execute(
                """
                INSERT INTO hafiza (
                    anahtar, kategori, icerik, kaynak_model, kanit,
                    kaynak_oturum_id, kaynak_ortam, guncelleme_zamani,
                    konu, gecerlilik_bitis, katman
                ) VALUES (?, ?, ?, ?, ?, '', '', ?, ?, '', ?)
                """,
                (
                    a["anahtar"],
                    a["kategori"],
                    a["eski_icerik"],
                    a["eski_kaynak_model"] or "sistem",
                    a["kanit"] or "",
                    simdi,
                    a["konu"] or "",
                    "belge" if belge else "kayit",
                ),
            )
            conn.execute("UPDATE hafiza_arsiv SET geri_alindi = 1 WHERE id = ?", (int(arsiv_id),))
            conn.execute("DELETE FROM bastirilan WHERE anahtar = ?", (a["anahtar"],))
            sonuc = {"durum": "geri_alindi", "id": cur.lastrowid, "anahtar": a["anahtar"], "arsiv_id": int(arsiv_id)}
            uyarilar: list[str] = []
            ezen = (a["yerine_gecen"] or "").strip()
            if ezen and ezen != a["anahtar"]:
                ezen_satir = conn.execute("SELECT * FROM hafiza WHERE anahtar = ?", (ezen,)).fetchone()
                if ezen_satir is not None:
                    if ezeni_ez:
                        _canli_indir(conn, ezen_satir, "ezildi", a["anahtar"], f"geri alınan {a['anahtar']} yerine", "sistem", simdi)
                        sonuc["ezilen_ezen"] = ezen
                    else:
                        uyarilar.append(
                            f"ezen kayıt hâlâ canlı: {ezen}; ikisi birlikte canlı ve çelişebilir (hafiza_ez ile birini indir "
                            "ya da ezeni_ez=true ile geri al)"
                        )
            if not (a["konu"] or "").strip() and not (a["kategori"] == "md_senkron" or a["anahtar"].startswith(("md.", "not."))):
                uyarilar.append("kayıt KONUSUZ döndü (arşivde konu yoktu): hafiza_yaz ile aynı anahtara konu atayarak yeniden yaz")
            if uyarilar:
                sonuc["uyarilar"] = uyarilar
            return sonuc
    finally:
        conn.close()


def suresi_dolanlari_arsivle(
    simdi_iso: str = "",
    db_path: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> list[dict]:
    """`gecerlilik_bitis` bugünden önce olan canlı kayıtları `suresi_doldu` ile arşive indirir.

    Gün bazlıdır: bitiş günü dahil geçerlidir, ertesi gün düşer. İndirilenlerin listesini döndürür.
    """
    bugun = _bugun(simdi_iso)
    simdi = _simdi_iso(simdi_iso)
    with _baglanti(db_path, conn) as c:
        adaylar = c.execute(
            "SELECT id FROM hafiza WHERE COALESCE(gecerlilik_bitis, '') != '' AND substr(gecerlilik_bitis, 1, 10) < ? LIMIT 1",
            (bugun,),
        ).fetchall()
        if not adaylar:
            return []
        inenler: list[dict] = []
        with _yazma_tx(c):
            for satir in c.execute(
                "SELECT * FROM hafiza WHERE COALESCE(gecerlilik_bitis, '') != '' AND substr(gecerlilik_bitis, 1, 10) < ?",
                (bugun,),
            ).fetchall():
                _canli_indir(
                    c,
                    satir,
                    "suresi_doldu",
                    "",
                    f"gecerlilik_bitis {satir['gecerlilik_bitis']} geçti",
                    "bakim",
                    simdi,
                )
                inenler.append(
                    {"anahtar": satir["anahtar"], "konu": satir["konu"] or "", "gecerlilik_bitis": satir["gecerlilik_bitis"]}
                )
        return inenler


def islenmemis_gec(islenmemis_id: int, neden: str, db_path: str | None = None) -> dict:
    """İşlenmemiş kuyruk satırını 'karar değil' diye geçildi olarak işaretler."""
    simdi = _simdi_iso()
    conn = baglan(db_path)
    try:
        with _yazma_tx(conn):
            cur = conn.execute(
                "UPDATE islenmemis SET durum = 'gecildi', islenen_anahtar = ?, islem_zamani = ? "
                "WHERE id = ? AND durum = 'bekliyor'",
                (f"gecildi: {neden}"[:200], simdi, int(islenmemis_id)),
            )
            if not cur.rowcount:
                raise ValueError(f"Bekleyen islenmemis satırı bulunamadı: id={islenmemis_id}")
        return {"durum": "gecildi", "id": int(islenmemis_id)}
    finally:
        conn.close()


YAKALA_DOSYA_ONEKI = "yakalananlar/"  # Yakala (Ctrl+Alt+B) kartları `islenmemis.dosya` alanında bu önekle durur


def yakala_karti_ekle(
    dosya_rel: str,
    metin: str,
    db_path: str | None = None,
    conn: sqlite3.Connection | None = None,
    simdi_iso: str = "",
) -> int | None:
    """Yakala kartını beyne `islenmemis` kuyruğu olarak düşürür (md dosyasına EK; dosya yine yazılır).
    Aynı (dosya, karma) ikinci kez eklenmez. Döner: yeni satır id'si ya da None (zaten var/boş)."""
    rel = (dosya_rel or "").replace(chr(92), "/").strip()
    if not rel.startswith(YAKALA_DOSYA_ONEKI):
        rel = YAKALA_DOSYA_ONEKI + rel.lstrip("/")
    ham = (metin or "").replace(chr(13) + chr(10), chr(10))
    if ham.startswith("---" + chr(10)):  # front matter'ı at (kart md'sinin başı)
        son = ham.find(chr(10) + "---" + chr(10), 3)
        if son != -1:
            ham = ham[son + 5:]
    govde = re.sub(r"\s+", " ", ham).strip()
    if not govde:
        return None
    govde = govde if len(govde) <= 1500 else govde[:1497] + "..."
    karma = _karma(rel + "|" + govde)
    simdi = _simdi_iso(simdi_iso)
    with _baglanti(db_path, conn) as c:
        with _yazma_tx(c):
            var = c.execute("SELECT id FROM islenmemis WHERE dosya = ? AND karma = ?", (rel, karma)).fetchone()
            if var is not None:
                return None
            cur = c.execute(
                "INSERT INTO islenmemis (dosya, satir_no, metin, karma, eklenme) VALUES (?, 1, ?, ?, ?)",
                (rel, govde, karma, simdi),
            )
            return int(cur.lastrowid)


def yakalananlari_beyne_al(
    kok: str, db_path: str | None = None, conn: sqlite3.Connection | None = None, simdi_iso: str = ""
) -> dict:
    """`kok` (icerik/yakalananlar) altındaki YYYY-MM/*.md kartlarından beyinde olmayanları kuyruğa alır (toplu telafi)."""
    alinan: list[str] = []
    atlanan = 0
    if not os.path.isdir(kok):
        return {"alinan": alinan, "atlanan": 0}
    for ay in sorted(os.listdir(kok)):
        ay_yol = os.path.join(kok, ay)
        if not os.path.isdir(ay_yol):
            continue
        for ad in sorted(os.listdir(ay_yol)):
            if not ad.lower().endswith(".md"):
                continue
            with open(os.path.join(ay_yol, ad), "r", encoding="utf-8-sig") as f:
                ham = f.read()
            yeni = yakala_karti_ekle(f"{ay}/{ad}", ham, db_path=db_path, conn=conn, simdi_iso=simdi_iso)
            if yeni is None:
                atlanan += 1
            else:
                alinan.append(f"{ay}/{ad}#{yeni}")
    return {"alinan": alinan, "atlanan": atlanan}


def islenmemis_bekleyenler(
    conn: sqlite3.Connection, limit: int = 5, dosya: str = "", dosya_haric: str = "", onek: str = "", onek_haric: str = "",
    en_eski: str = "",
) -> tuple[int, list[dict]]:
    """Bekleyen işlenmemiş satır sayısını ve ilk `limit` satırı döndürür (isteğe bağlı dosya/önek süzgeci).

    v3: `en_eski` (ISO zaman) verilirse yalnız o andan sonra EKLENEN satırlar sayılır/döner (kartta bayat satır koruması)."""
    kosul, par = "durum = 'bekliyor'", []
    if en_eski:
        kosul += " AND eklenme >= ?"
        par.append(en_eski)
    if dosya:
        kosul += " AND dosya = ?"
        par.append(dosya)
    if dosya_haric:
        kosul += " AND dosya <> ?"
        par.append(dosya_haric)
    if onek:
        kosul += " AND substr(dosya, 1, ?) = ?"
        par.extend([len(onek), onek])
    if onek_haric:
        kosul += " AND substr(dosya, 1, ?) <> ?"
        par.extend([len(onek_haric), onek_haric])
    n = conn.execute(f"SELECT COUNT(*) FROM islenmemis WHERE {kosul}", par).fetchone()[0]
    satirlar = [
        dict(r)
        for r in conn.execute(
            f"SELECT id, dosya, metin FROM islenmemis WHERE {kosul} ORDER BY id LIMIT ?", par + [limit]
        ).fetchall()
    ]
    return n, satirlar



# --------------------------------------------------------------------------------------
# Limit ölçümü (orkestrasyon): şef get_usage sonrası limit_yaz; kanca şef brifinde tek satır basar
# --------------------------------------------------------------------------------------

LIMIT_ANAHTAR = "limit.son_olcum"
LIMIT_KADEME_ANAHTAR = "limit.kademeler"
LIMIT_KONU = "orkestrasyon-model"
LIMIT_BAYAT_SAAT = 6.0


def limit_yaz(
    yuzde_haftalik: float,
    yuzde_5saat: float | None = None,
    not_: str = "",
    simdi_iso: str = "",
    db_path: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> dict:
    """`limit.son_olcum` kaydına (konu `orkestrasyon-model`, katman `kayit`) ölçümü + zamanı yazar.

    Konu/hüküm/süre denetiminden muaftır; her yazışta ZAMAN kendini günceller (aynı yüzde olsa bile);
    eski hâl arşive İNMEZ (arşivi şişirmesin). Makine okuyan kısım `kanit` sütununda JSON'dur.
    """
    try:
        hafta = float(yuzde_haftalik)
        bes = None if yuzde_5saat is None else float(yuzde_5saat)
    except (TypeError, ValueError):
        raise ValueError("yuzde_haftalik ve yuzde_5saat sayı olmalı") from None
    for ad, v in (("yuzde_haftalik", hafta), ("yuzde_5saat", bes)):
        if v is not None and not (0.0 <= v <= 100.0):
            raise ValueError(f"{ad} 0-100 arası olmalı: {v}")
    zaman = _simdi_iso(simdi_iso)
    not_t = (not_ or "").strip()
    icerik = f"Limit ölçümü: haftalık %{hafta:g}" + (f" | 5 saatlik %{bes:g}" if bes is not None else "") + f" | ölçüm {zaman}"
    if not_t:
        icerik += f" | not: {not_t}"
    kanit = json.dumps({"haftalik": hafta, "bes_saat": bes, "zaman": zaman, "not": not_t}, ensure_ascii=False)
    with _baglanti(db_path, conn) as c:
        with _yazma_tx(c):
            mevcut = c.execute("SELECT id FROM hafiza WHERE anahtar = ?", (LIMIT_ANAHTAR,)).fetchone()
            if mevcut is None:
                c.execute(
                    """
                    INSERT INTO hafiza (anahtar, kategori, icerik, kaynak_model, kanit, kaynak_oturum_id, kaynak_ortam,
                                        guncelleme_zamani, konu, gecerlilik_bitis, katman)
                    VALUES (?, 'orkestrasyon', ?, 'sistem', ?, '', '', ?, ?, '', 'kayit')
                    """,
                    (LIMIT_ANAHTAR, icerik, kanit, zaman, LIMIT_KONU),
                )
                durum = "eklendi"
            else:
                c.execute(
                    "UPDATE hafiza SET icerik = ?, kanit = ?, guncelleme_zamani = ?, konu = ?, katman = 'kayit', "
                    "gecerlilik_bitis = '' WHERE id = ?",
                    (icerik, kanit, zaman, LIMIT_KONU, mevcut["id"]),
                )
                durum = "guncellendi"
    return {"durum": durum, "anahtar": LIMIT_ANAHTAR, "yuzde_haftalik": hafta, "yuzde_5saat": bes, "olcum": zaman}


def _limit_kademeleri(conn: sqlite3.Connection) -> list[tuple[float, str]]:
    """`limit.kademeler` kaydından (esik, metin) listesi (eşiğe göre artan). Satır biçimi: `esik|metin`."""
    r = conn.execute("SELECT icerik FROM hafiza WHERE anahtar = ?", (LIMIT_KADEME_ANAHTAR,)).fetchone()
    if r is None:
        return []
    sonuc: list[tuple[float, str]] = []
    for satir in (r["icerik"] or "").splitlines():
        esik_t, ayrac, metin = satir.partition("|")
        if not ayrac:
            continue
        try:
            esik = float(esik_t.strip().lstrip("%").replace(",", "."))
        except ValueError:
            continue
        metin = metin.strip()
        if metin:
            sonuc.append((esik, metin))
    return sorted(sonuc, key=lambda x: x[0])


def limit_satiri(conn: sqlite3.Connection, simdi_iso: str = "") -> str:
    """Şef brifi için tek LİMİT satırı. Ölçüm yoksa ya da 6 saatten eskiyse uyarı satırı."""
    yok = "LİMİT: ölçüm yok/eski → get_usage ile bak, limit_yaz ile kaydet"
    r = conn.execute("SELECT kanit FROM hafiza WHERE anahtar = ?", (LIMIT_ANAHTAR,)).fetchone()
    if r is None:
        return yok
    try:
        veri = json.loads(r["kanit"])
        hafta = float(veri["haftalik"])
        olcum = _iso_coz(str(veri["zaman"]))
    except (ValueError, TypeError, KeyError):
        return yok
    simdi = _iso_coz(_simdi_iso(simdi_iso))
    saat = (simdi - olcum).total_seconds() / 3600.0
    if saat > LIMIT_BAYAT_SAAT:
        return yok
    saat_t = f"{max(saat, 0.0):.1f}".rstrip("0").rstrip(".") or "0"
    satir = f"LİMİT: haftalık %{hafta:g} (ölçüm {olcum.strftime('%H:%M')}, {saat_t} saat önce)"
    uygun = [m for e, m in _limit_kademeleri(conn) if e <= hafta]
    if uygun:
        satir += f" → {uygun[-1]}"
    return satir


# --------------------------------------------------------------------------------------
# Arama
# --------------------------------------------------------------------------------------

KAYIT_BONUSU = 1.0
ORAN_AGIRLIGI = 2.0


def anlamli_kelime_sayisi(sorgu: str) -> int:
    """Sorgudaki durak olmayan tekil kelime sayısı (kanca asgari ilgi kararı için)."""
    return len(_anlamli_kelimeler(sorgu or ""))


def _tam_alt_dizge_ile_ara(
    conn: sqlite3.Connection,
    sorgu: str,
    kategori: str,
    limit: int,
    bugun: str = "",
) -> list[dict]:
    """Sorgu metnini LIKE kaçışıyla anahtar, kategori ve içerikte birebir alt-dizge olarak arar."""
    temiz = sorgu.strip()
    if not temiz:
        return []
    desen = f"%{_like_kacis(temiz)}%"
    sql = f"""
        SELECT * FROM hafiza
        WHERE (anahtar LIKE ? ESCAPE '\\' OR kategori LIKE ? ESCAPE '\\' OR icerik LIKE ? ESCAPE '\\')
          AND {_GECERLI_SQL}
    """
    params: list[object] = [desen, desen, desen, bugun or _bugun()]
    if kategori:
        sql += " AND kategori = ?"
        params.append(kategori)
    sql += " ORDER BY guncelleme_zamani DESC, id DESC LIMIT ?"
    params.append(limit)
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _like_ile_hafiza_ara(
    conn: sqlite3.Connection,
    sorgu: str,
    kategori: str,
    limit: int,
    bugun: str = "",
) -> list[dict]:
    """FTS5 eşleşmediğinde veya özel karakterli sorgularda LIKE ile arama yapar."""
    temiz = sorgu.strip()
    satirlar = _tam_alt_dizge_ile_ara(conn, temiz, kategori, limit, bugun)
    if satirlar:
        return satirlar

    kelimeler = re.findall(r"[^\W_]+", temiz, flags=re.UNICODE)
    if len(kelimeler) > 1:
        kosullar = []
        params: list[object] = []
        for kelime in kelimeler:
            kd = f"%{_like_kacis(kelime)}%"
            kosullar.append(
                "(anahtar LIKE ? ESCAPE '\\' OR kategori LIKE ? ESCAPE '\\' OR icerik LIKE ? ESCAPE '\\')"
            )
            params.extend([kd, kd, kd])
        kosullar.append(_GECERLI_SQL)
        params.append(bugun or _bugun())
        if kategori:
            kosullar.append("kategori = ?")
            params.append(kategori)
        sql = f"SELECT * FROM hafiza WHERE {' AND '.join(kosullar)} ORDER BY guncelleme_zamani DESC, id DESC LIMIT ?"
        params.append(limit)
        satirlar = [dict(r) for r in conn.execute(sql, params).fetchall()]
    return satirlar


def _arsiv_ara(
    conn: sqlite3.Connection,
    sorgu: str,
    kategori: str,
    limit: int,
) -> list[dict]:
    """Arşiv tablosunda LIKE tabanlı arama yapar."""
    temiz = sorgu.strip()
    if not temiz:
        sql = "SELECT * FROM hafiza_arsiv"
        params: list[object] = []
        if kategori:
            sql += " WHERE kategori = ?"
            params.append(kategori)
        sql += " ORDER BY arsiv_zamani DESC, id DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]

    desen = f"%{_like_kacis(temiz)}%"
    sql = """
        SELECT * FROM hafiza_arsiv
        WHERE (
            anahtar LIKE ? ESCAPE '\\'
            OR kategori LIKE ? ESCAPE '\\'
            OR eski_icerik LIKE ? ESCAPE '\\'
            OR degistirme_nedeni LIKE ? ESCAPE '\\'
        )
    """
    params = [desen, desen, desen, desen]
    if kategori:
        sql += " AND kategori = ?"
        params.append(kategori)
    sql += " ORDER BY arsiv_zamani DESC, id DESC LIMIT ?"
    params.append(limit)
    satirlar = [dict(r) for r in conn.execute(sql, params).fetchall()]
    if satirlar:
        return satirlar

    kelimeler = re.findall(r"[^\W_]+", temiz, flags=re.UNICODE)
    if len(kelimeler) > 1:
        kosullar = []
        params = []
        for kelime in kelimeler:
            kd = f"%{_like_kacis(kelime)}%"
            kosullar.append(
                "(anahtar LIKE ? ESCAPE '\\' OR kategori LIKE ? ESCAPE '\\' OR eski_icerik LIKE ? ESCAPE '\\' OR degistirme_nedeni LIKE ? ESCAPE '\\')"
            )
            params.extend([kd, kd, kd, kd])
        if kategori:
            kosullar.append("kategori = ?")
            params.append(kategori)
        sql = f"SELECT * FROM hafiza_arsiv WHERE {' AND '.join(kosullar)} ORDER BY arsiv_zamani DESC, id DESC LIMIT ?"
        params.append(limit)
        satirlar = [dict(r) for r in conn.execute(sql, params).fetchall()]
    return satirlar


# Arama puanlama (tek skor). Sabitler deneme kümesinde ayarlandı; sorguya özel istisna YOKTUR.
KONU_BONUSU = 4.0        # sorgu kelimesi KONU adının bir belirteciyle eşleşirse (grup başına)
ANAHTAR_AGIRLIGI = 1.0   # sorgu kelimesi ANAHTAR belirteciyle eşleşirse: idf * bu ağırlık (içerik eşleşmesinin üstüne)
TF_K = 1.2               # bm25 benzeri terim sıklığı doygunluğu (kısa kayıtta yoğun geçen kelime daha değerli)
KAPSAMA_ESIGI = 0.5      # eşleşen grupların idf kütlesi / toplam idf kütlesi (konu eşleşmesi olmayan satırlar için asgari)
KUYRUK_ORANI = 0.85      # en iyi skorun bu oranının altındaki kuyruk kesilir (konu eşleşmesi olmayan satırlar)
UZUN_SORGU_GRUBU = 4     # bu kadar ya da fazla anlamlı kelimeli istemde kapsama eşiği yerine >=2 grup eşleşmesi aranır
KONU_KUYRUK_ORANI = 0.5  # konu belirteci eşleşen (konusu sorguyla örtüşen) satırlar için daha gevşek kesim
GENEL_KELIME_DF = 0.05   # tek kelimelik sorguda konu/anahtar eşleşmesi yoksa: belge sıklığı bunu aşarsa genel sayılır, sonuç yok


def _belirtecler(metin: str) -> list[str]:
    """Anahtar/konu adını katlanmış küçük harf belirteçlerine böler (`maas_beklentisi` -> maas, beklentisi)."""
    return [t for t in re.split(r"[^a-z0-9]+", _tr_katla(metin or "")) if t]


def _belirtec_eslesir(kelime_kat: str, belirtecler: list[str]) -> bool:
    """Sorgu kelimesi bir belirteçle TAM eşit ya da (çekimli sorgu) belirteçle başlıyor mu? Alt dizge değil."""
    for t in belirtecler:
        if len(t) >= 3 and (t == kelime_kat or (len(t) >= 4 and kelime_kat.startswith(t) and len(kelime_kat) - len(t) <= 4)):
            return True
    return False


def _ozel_isim_mi(conn: sqlite3.Connection, idler: list[int], kelime_kat: str) -> bool:
    """Kelime korpusta ÖZEL İSİM gibi mi geçiyor (Fable, Opus, Excel, Gmail)? Cümle başı OLMAYAN geçişlerinin
    en az yarısı büyük harfle başlıyorsa evet (en az 2 geçiş). Genel ad ("saat", "durum", "model") küçük harfle geçer."""
    kok = kelime_kat if len(kelime_kat) < 6 else kelime_kat[: len(kelime_kat) - 2]
    toplam = buyuk = 0
    for r in conn.execute(f"SELECT icerik FROM hafiza WHERE id IN ({','.join('?' * len(idler))})", idler).fetchall():
        metin = r["icerik"] or ""
        for m in re.finditer(r"[^\W_]+", metin):
            if not _tr_katla(m.group()).startswith(kok):
                continue
            onceki = metin[: m.start()].rstrip()
            if not onceki or onceki[-1] in ".!?:;|" + chr(10):
                continue  # cümle/madde başı: büyük harf bir şey kanıtlamaz
            toplam += 1
            if m.group()[0].isupper():
                buyuk += 1
    return toplam >= 2 and buyuk * 2 >= toplam


def _fts_puanla(
    conn: sqlite3.Connection,
    gruplar: list[tuple[str, str]],
    kategori: str,
    limit: int,
    asgari_ilgi: float,
    bugun: str,
    skorlar: dict | None = None,
) -> list[dict] | None:
    """Tek skorla sıralama: idf ağırlıklı grup kapsaması + KONU/ANAHTAR belirteç eşleşmesi + kayıt katmanı.

    - Grup başına içerik eşleşmesi FTS5'ten (önek), konu/anahtar eşleşmesi canlı satırların belirteçlerinden gelir
      (FTS şemasına dokunulmaz). Her grubun ağırlığı idf = ln(1 + N/df): çok kayıtta geçen genel kelime düşük ağırlık.
    - Konu belirteci sorgu kelimesine eşitse büyük bonus; anahtar belirteci ek ağırlık; `kayit` katmanı sabit bonus.
    - `belge` satırı (not.*, md.varliklar.*), eşleşme kümesini kapsayan bir `kayit` satırı varsa onun önüne geçmez.
    - Kapsama eşiği ve en iyi skora göre kuyruk kesimi: ilk `limit`i doldurmak zorunlu değil.
    - Hiç aday yoksa None (LIKE yedeği çalışabilir); aday var ama eşiklerden geçen yok ise [] (yedek ÇALIŞMAZ).
    `skorlar` verilirse anahtar -> skor doldurulur (ayar/test).
    """
    n = len(gruplar)
    fts: list[dict[int, float]] = []
    for _kelime, grup in gruplar:
        eslesen: dict[int, float] = {}
        try:
            for r in conn.execute(
                "SELECT rowid AS rid, bm25(hafiza_fts) AS b FROM hafiza_fts WHERE hafiza_fts MATCH ? "
                "ORDER BY bm25(hafiza_fts) LIMIT 1000",
                (grup,),
            ).fetchall():
                eslesen[int(r["rid"])] = float(r["b"])
        except sqlite3.OperationalError:
            pass
        fts.append(eslesen)

    sql = f"SELECT id, anahtar, konu, katman, guncelleme_zamani FROM hafiza WHERE {_GECERLI_SQL}"
    params: list[object] = [bugun]
    if kategori:
        sql += " AND kategori = ?"
        params.append(kategori)
    canli = conn.execute(sql, params).fetchall()
    toplam = len(canli)
    if not toplam:
        return None
    kelimeler = [_tr_katla(_tr_kucult(k)) for k, _ in gruplar]

    satir_bilgi: dict[int, dict] = {}
    for r in canli:
        rid = int(r["id"])
        konu_b = _belirtecler(r["konu"] or "") if (r["konu"] or "") != "tasnifsiz" else []
        anahtar_b = _belirtecler(r["anahtar"])
        sistem_kaydi = r["anahtar"].startswith("limit.")  # makine ayar kaydı: yalnız ANAHTAR adıyla bulunur (içerik/konu gürültü)
        isaret = []
        for gi in range(n):
            c = rid in fts[gi] and not sistem_kaydi
            k = _belirtec_eslesir(kelimeler[gi], konu_b) and not sistem_kaydi
            a = _belirtec_eslesir(kelimeler[gi], anahtar_b)
            isaret.append((c, k, a))
        if any(c or k or a for c, k, a in isaret):
            satir_bilgi[rid] = {"r": r, "isaret": isaret}
    if not satir_bilgi:
        return None

    # içerik terim sıklığı (tf): FTS bm25 küçük korpusta ayırt etmediği için kendi bm25-benzeri doygunluğumuz
    govde = {
        int(d["id"]): _belirtecler(d["anahtar"] + " " + (d["icerik"] or ""))
        for d in conn.execute(
            f"SELECT id, anahtar, icerik FROM hafiza WHERE id IN ({','.join('?' * len(satir_bilgi))})", list(satir_bilgi)
        ).fetchall()
    }
    ort_uzunluk = (sum(len(t) for t in govde.values()) / max(len(govde), 1)) or 1.0
    govde_tf: dict[int, list[float]] = {}
    for rid, tokenler in govde.items():
        uzunluk_norm = 0.1 + 0.9 * len(tokenler) / ort_uzunluk
        tfler = []
        for gi in range(n):
            kok = kelimeler[gi] if len(kelimeler[gi]) < 6 else kelimeler[gi][: len(kelimeler[gi]) - 2]
            tf = sum(1 for t in tokenler if t.startswith(kok))
            tfler.append(tf * (TF_K + 1.0) / (tf + TF_K * uzunluk_norm) if tf else 0.0)
        govde_tf[rid] = tfler

    df = [sum(1 for b in satir_bilgi.values() if any(b["isaret"][gi])) for gi in range(n)]
    idf = [math.log(1.0 + toplam / max(d, 1)) for d in df]
    idf_toplam = sum(idf) or 1.0
    # v3 (Adım 3): hafızada geçen kelime grupları. (Denendi ve GERİ ALINDI: df=0 grupları paydadan düşürmek, cümledeki tek
    # nadir kelimenin alakasız kaydı çekmesine yol açtı; test_alakasiz_sorgular_bos_ya_da_ilgili bunu yakaladı.)
    canli_g = [gi for gi in range(n) if df[gi] > 0]

    if len(canli_g) == 1:
        g0 = canli_g[0]
        konu_anahtar_var = any(b["isaret"][g0][1] or b["isaret"][g0][2] for b in satir_bilgi.values())
        # tek kelimelik sorgu: yaygın kelimeyse sus. Cümlede tek tanıdık kelime: konu/anahtar/özel isim değilse sus.
        genel = df[g0] > max(3.0, GENEL_KELIME_DF * toplam) or n >= 2
        if not konu_anahtar_var and genel and not _ozel_isim_mi(conn, list(satir_bilgi), kelimeler[g0]):
            return []

    adaylar: list[dict] = []
    for rid, b in satir_bilgi.items():
        isaret = b["isaret"]
        eslesen_gruplar = frozenset(gi for gi in range(n) if any(isaret[gi]))
        konu_var = any(isaret[gi][1] for gi in range(n))
        kapsama = sum(idf[gi] for gi in eslesen_gruplar) / idf_toplam
        # v3 (Adım 3): mesajda bir konunun ÖZGÜL adı geçiyorsa ("haritab ne durumda") o konunun kayıtları oran eşiğine takılmaz
        ozgul_kokler = _konu_ozgul_kokler(b["r"]["konu"] or "") if konu_var else set()
        konu_ozgul = any(isaret[gi][1] and any(kelimeler[gi].startswith(k) for k in ozgul_kokler) for gi in range(n))
        if asgari_ilgi and not konu_ozgul and len(eslesen_gruplar) / n < asgari_ilgi:
            continue
        if n >= 2 and not konu_ozgul and kapsama < KAPSAMA_ESIGI and not (n >= UZUN_SORGU_GRUBU and len(eslesen_gruplar) >= 2):
            continue  # uzun doğal dil istemde (>=4 grup) en az 2 grubun eşleşmesi yeter
        skor = 0.0
        for gi in eslesen_gruplar:
            c, k, a = isaret[gi]
            icerik_w = max(govde_tf.get(rid, [0.0] * n)[gi], 0.5) if c else 0.0
            skor += idf[gi] * (icerik_w + (ANAHTAR_AGIRLIGI if a else 0.0)) + (KONU_BONUSU if k else 0.0)
        kayit_mi = (b["r"]["katman"] or "kayit") == "kayit"
        if kayit_mi:
            skor += KAYIT_BONUSU
        adaylar.append(
            {"id": rid, "skor": skor, "kume": eslesen_gruplar, "kayit": kayit_mi, "konu": konu_var, "zaman": b["r"]["guncelleme_zamani"] or ""}
        )
    if not adaylar:
        return []

    kayitlar = [a for a in adaylar if a["kayit"]]
    for a in adaylar:
        if a["kayit"]:
            continue
        ustler = [k["skor"] for k in kayitlar if k["kume"] >= a["kume"]]
        if ustler:
            a["skor"] = min(a["skor"], max(ustler) - 0.01)
    adaylar.sort(key=lambda a: a["zaman"], reverse=True)  # eşit skorda yeni olan önde (kararlı sıralama)
    adaylar.sort(key=lambda a: round(a["skor"], 3), reverse=True)
    en_iyi = adaylar[0]["skor"]
    kalan = [
        a for a in adaylar if a["skor"] >= (KONU_KUYRUK_ORANI if a["konu"] else KUYRUK_ORANI) * en_iyi
    ][:limit]
    idler = [a["id"] for a in kalan]
    satirlar = {
        int(d["id"]): dict(d)
        for d in conn.execute(f"SELECT * FROM hafiza WHERE id IN ({','.join('?' * len(idler))})", idler).fetchall()
    }
    sonuc = []
    for a in kalan:
        d = satirlar.get(a["id"])
        if d is None:
            continue
        if skorlar is not None:
            skorlar[d["anahtar"]] = round(a["skor"], 2)
        sonuc.append(d)
    return sonuc


def hafiza_ara(
    sorgu: str = "",
    kategori: str = "",
    arsiv_dahil: bool = False,
    limit: int = 15,
    asgari_ilgi: float = 0.0,
    db_path: str | None = None,
    conn: sqlite3.Connection | None = None,
    simdi_iso: str = "",
    skorlar: dict | None = None,
) -> dict:
    """Canlı hafızayı FTS5 + LIKE fallback ile arar; süresi geçmiş kayıtlar düşer, istenirse arşiv eklenir.

    `asgari_ilgi` (0-1): eşleşen sorgu grubu oranı bunun altındaysa sonuç verilmez (kanca için 0.5).
    """
    kat = kategori.strip()
    temiz = sorgu.strip()
    if temiz == "oturum_yazimlari" or temiz.startswith("oturum_yazimlari:"):
        oid = temiz.split(":", 1)[1].strip() if ":" in temiz else ""
        return oturum_yazimlari(oturum_id=oid, limit=limit, db_path=db_path, conn=conn, simdi_iso=simdi_iso)
    bugun = _bugun(simdi_iso)
    with _baglanti(db_path, conn) as c:
        if not temiz:
            sql = f"SELECT * FROM hafiza WHERE {_GECERLI_SQL}"
            params: list[object] = [bugun]
            if kat:
                sql += " AND kategori = ?"
                params.append(kat)
            sql += " ORDER BY guncelleme_zamani DESC, id DESC LIMIT ?"
            params.append(limit)
            sonuclar = [dict(r) for r in c.execute(sql, params).fetchall()]
        else:
            sonuclar = []
            tam_anahtar_sql = f"SELECT * FROM hafiza WHERE LOWER(anahtar) = LOWER(?) AND {_GECERLI_SQL}"
            tam_params: list[object] = [temiz, bugun]
            if kat:
                tam_anahtar_sql += " AND kategori = ?"
                tam_params.append(kat)
            tam_eslesen = [dict(r) for r in c.execute(tam_anahtar_sql, tam_params).fetchall()]

            if any(ch in temiz for ch in "%_'\"()*;"):
                sonuclar = _tam_alt_dizge_ile_ara(c, temiz, kat, limit, bugun)

            if not sonuclar:
                sozluk_kat = _hafiza_sozlugu_cikar(c)
                gruplar = _sorgu_gruplari(temiz, sozluk_kat=sozluk_kat)
                if gruplar:
                    puanli = _fts_puanla(c, gruplar, kat, limit, asgari_ilgi, bugun, skorlar)
                    if puanli is None:
                        sonuclar = _like_ile_hafiza_ara(c, temiz, kat, limit, bugun)  # hiç aday yok: LIKE yedeği
                    else:
                        sonuclar = puanli  # [] = bilerek boş (alakasız/genel sorgu); LIKE yedeği çalışmaz
                else:
                    sonuclar = _like_ile_hafiza_ara(c, temiz, kat, limit, bugun)

            if tam_eslesen:
                mevcut_idler = {r["id"] for r in tam_eslesen}
                sonuclar = (tam_eslesen + [r for r in sonuclar if r["id"] not in mevcut_idler])[:limit]

        arsiv = _arsiv_ara(c, temiz, kat, limit) if arsiv_dahil else []
        return {"sonuclar": sonuclar, "arsiv": arsiv}


def ilgili_hafiza(
    sorgu: str,
    limit: int,
    asgari_ilgi: float = 0.0,
    tek_kelime_siniri: int = 0,
    conn: sqlite3.Connection | None = None,
    db_path: str | None = None,
) -> list[dict]:
    """Kanca/brif için ilgili hafıza. `tek_kelime_siniri` geriye uyum için kabul edilir ama KULLANILMAZ:
    tek anlamlı kelimeli sorgu artık susturulmaz; genel kelimeyi (konu/anahtar eşleşmesi yok, belge sıklığı
    yüksek) puanlayıcı kendisi eler."""
    sonuclar = hafiza_ara(sorgu, limit=limit, asgari_ilgi=asgari_ilgi, conn=conn, db_path=db_path)["sonuclar"][:limit]
    # v3 (Adım 3): KISA mesaj koruması, yalnız kanca yolunda (elle hafiza_ara etkilenmez). 1-2 anlamlı kelimelik mesajda
    # kayıt ancak kelimelerden biri kaydın KONU ya da ANAHTAR adında geçiyorsa basılır ("girdim kanka", "evet yap" kayıt çekmesin).
    if not sonuclar:
        return sonuclar
    ham = re.findall(r"[^\W_]+", sorgu or "", flags=re.UNICODE)
    secilen = [(i, w) for i, w in enumerate(ham) if len(w) >= 3 and _tr_katla(_tr_kucult(w)) not in _DURAK_KELIMELER_KATLANMIS]
    if len(secilen) > 2:
        return sonuclar
    try:
        with _baglanti(db_path, conn) as c:
            secilen = _yazim_katmani(secilen, _hafiza_sozlugu_cikar(c))
    except sqlite3.Error:
        pass
    kelimeler = [_tr_katla(_tr_kucult(w)) for _, w in secilen]

    def _adinda(r: dict) -> bool:
        b = _belirtecler(r.get("konu") or "") + _belirtecler(r.get("anahtar") or "")
        return any(
            _belirtec_eslesir(k, b) or (len(k) >= 4 and any(len(t) >= 4 and t.startswith(k[: max(4, len(k) - 2)]) for t in b))
            for k in kelimeler
        )

    return [r for r in sonuclar if _adinda(r)]


# --------------------------------------------------------------------------------------
# Gözlem / öneri
# --------------------------------------------------------------------------------------

def gozlem_veya_oneri_ekle(
    tur: str,
    kategori: str,
    baslik: str,
    detay: str,
    ureten_model: str,
    dayanak_veri: str = "",
    db_path: str | None = None,
) -> dict:
    """Gözlem/öneri ekler; daha önce reddedilen başlıkları engeller, benzerlerde uyarır."""
    if tur not in ("gozlem", "oneri"):
        raise ValueError("tur yalnız 'gozlem' veya 'oneri' olabilir")

    baslik_t = baslik.strip()
    if not baslik_t:
        raise ValueError("baslik boş olamaz")

    norm_yeni = _bosluk_norm(baslik_t)
    yeni_kelimeler = _anlamli_kelimeler(baslik_t)
    simdi = _simdi_iso()

    conn = baglan(db_path)
    try:
        reddedilenler = conn.execute(
            "SELECT * FROM gozlem_ve_oneriler WHERE durum = 'reddedildi' ORDER BY id DESC"
        ).fetchall()

        benzer_uyarilar = []
        for red in reddedilenler:
            if _bosluk_norm(red["baslik"]) == norm_yeni:
                return {
                    "durum": "reddedilmis_tekrar_engellendi",
                    "uyari": f"Bu başlık daha önce #{red['id']} ile reddedildi: {red['baslik']}",
                    "reddedilen_id": red["id"],
                    "kullanici_notu": red["kullanici_notu"],
                }
            red_kelimeler = _anlamli_kelimeler(red["baslik"])
            ortak = yeni_kelimeler & red_kelimeler
            if ortak and (len(ortak) >= 2 or min(len(yeni_kelimeler), len(red_kelimeler)) <= 3):
                benzer_uyarilar.append(
                    {
                        "id": red["id"],
                        "baslik": red["baslik"],
                        "kullanici_notu": red["kullanici_notu"],
                        "ortak_kelimeler": sorted(ortak),
                    }
                )

        with _yazma_tx(conn):
            cur = conn.execute(
                """
                INSERT INTO gozlem_ve_oneriler (
                    tur, kategori, baslik, detay, dayanak_veri,
                    ureten_model, durum, olusturma_zamani
                ) VALUES (?, ?, ?, ?, ?, ?, 'izin_bekliyor', ?)
                """,
                (tur, kategori.strip(), baslik_t, detay, dayanak_veri, ureten_model, simdi),
            )
            return {
                "durum": "izin_bekliyor_eklendi",
                "id": cur.lastrowid,
                "benzer_ret_uyarisi": benzer_uyarilar,
            }
    finally:
        conn.close()


def oneri_izin_isle(
    oneri_id: int,
    karar: str,
    kullanici_notu: str = "",
    hedef_anahtar: str = "",
    hedef_kulvar: str = "sistem",
    kanal_kodu: str = "kanal1_ig",
    db_path: str | None = None,
) -> dict:
    """kullanıcının onay/ret kararını işler ve onaylanan kaydı terfi ettirir; hepsi TEK işlemde (atomik)."""
    karar_norm = _tr_kucult(karar)
    if karar_norm in ("onayla", "onaylandi", "onaylandı"):
        yeni_durum = "onaylandi"
    elif karar_norm in ("reddet", "reddedildi"):
        yeni_durum = "reddedildi"
    else:
        raise ValueError(f"Geçersiz karar: {karar}")

    simdi = _simdi_iso()
    conn = baglan(db_path)
    try:
        with _yazma_tx(conn):
            satir = conn.execute("SELECT * FROM gozlem_ve_oneriler WHERE id = ?", (oneri_id,)).fetchone()
            if satir is None:
                raise ValueError(f"Gözlem veya öneri bulunamadı: id={oneri_id}")
            kayit = dict(satir)
            if kayit["durum"] == yeni_durum:
                return {"id": oneri_id, "yeni_durum": yeni_durum, "terfi_hedefi": kayit["terfi_hedefi"]}

            # K14: ONAYLANMIŞ öneri sonradan reddedilirse terfi eden iş `park` olur (yetim `sirada` kalmaz);
            # hafıza/içerik terfisi otomatik silinmez, yanıtta uyarı verilir.
            geri_not: dict = {}
            if kayit["durum"] == "onaylandi" and yeni_durum == "reddedildi" and (kayit["terfi_hedefi"] or ""):
                hedef = kayit["terfi_hedefi"]
                if hedef.startswith("is_kuyrugu:"):
                    try:
                        hid = int(hedef.split(":", 1)[1])
                    except ValueError:
                        hid = 0
                    cur = conn.execute(
                        "UPDATE is_kuyrugu SET durum = 'park', guncelleme_zamani = ?, "
                        "denetim_notu = TRIM(COALESCE(denetim_notu, '') || ' ' || ?) "
                        "WHERE id = ? AND durum NOT IN ('bitti', 'park')",
                        (simdi, f"[{simdi[:10]}] dayandığı öneri #{oneri_id} sonradan reddedildi: iş park.", hid),
                    )
                    if cur.rowcount:
                        geri_not["park_edilen_is"] = hid
                else:
                    geri_not["uyari"] = f"terfi eden kayıt ({hedef}) otomatik geri alınmadı; elle kapat/indir"

            terfi_hedefi = ""
            if yeni_durum == "onaylandi":
                if kayit["tur"] == "gozlem":
                    anahtar = hedef_anahtar.strip() or f"gozlem.{oneri_id}"
                    _hafiza_yaz_core(
                        conn,
                        anahtar,
                        kayit["kategori"],
                        f"{kayit['baslik']}: {kayit['detay']}",
                        kayit["ureten_model"],
                        f"kullanıcı onaylı gözlem #{oneri_id}",
                        "",
                        "",
                        "",
                        "",
                        None,
                        None,
                        "",
                        False,
                        False,
                        True,
                        "kayit",
                        simdi,
                    )
                    terfi_hedefi = f"hafiza:{anahtar}"
                elif kayit["kategori"] == "icerik_fikri":
                    icerik_id, _ = _icerik_core(
                        conn,
                        None,
                        kanal_kodu,
                        kayit["baslik"],
                        kayit["detay"],
                        "tohum",
                        {},
                        simdi,
                    )
                    terfi_hedefi = f"icerik_hatti:{icerik_id}"
                else:
                    kulvar = "para" if kayit["kategori"] == "para_firsati" else hedef_kulvar
                    is_id, _, _ = _is_core(
                        conn,
                        None,
                        kulvar,
                        kayit["baslik"],
                        kayit["detay"],
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        "",
                        "",
                        simdi,
                    )
                    terfi_hedefi = f"is_kuyrugu:{is_id}"

            conn.execute(
                """
                UPDATE gozlem_ve_oneriler
                SET durum = ?, kullanici_notu = ?, terfi_hedefi = ?, karar_zamani = ?
                WHERE id = ?
                """,
                (yeni_durum, kullanici_notu, terfi_hedefi, simdi, oneri_id),
            )
            sonuc = {"id": oneri_id, "yeni_durum": yeni_durum, "terfi_hedefi": terfi_hedefi}
            sonuc.update(geri_not)
            return sonuc
    finally:
        conn.close()


def oneri_listele(
    durum: str = "izin_bekliyor",
    tur: str = "",
    limit: int = 20,
    db_path: str | None = None,
) -> list[dict]:
    """Gözlem ve önerileri durum/tür filtresiyle listeler."""
    conn = baglan(db_path)
    try:
        sql = "SELECT * FROM gozlem_ve_oneriler WHERE 1=1"
        params: list[object] = []
        if durum.strip():
            sql += " AND durum = ?"
            params.append(durum.strip())
        if tur.strip():
            sql += " AND tur = ?"
            params.append(tur.strip())
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


# --------------------------------------------------------------------------------------
# İş kuyruğu
# --------------------------------------------------------------------------------------

RAFLAR = (
    "müşteri ve satış",
    "içerik ve video",
    "iş başvurusu ve portföy",
    "sistem ve hesaplar",
    "deney ve yan proje",
)
_YENI_ROLLER = ("fable_sef", "opus_isci", "sonnet_isci", "haiku_isci", "opus_denetci", "kullanici")
_ESKI_ROL_KALIBI = re.compile(r"carbon|neon|flash|muhendis")


def _varsayilan_denetci_sec(atanan_rol: str) -> str:
    """Üreten kim olursa olsun denetçi opus_denetci; atanan kullanici ya da opus_denetci ise fable_sef."""
    rol_k = _tr_kucult(atanan_rol or "")
    if rol_k in ("kullanici", "opus_denetci"):
        return "fable_sef"
    return "opus_denetci"


def _eski_rol_uyarilari(*roller: str | None) -> list[str]:
    uyarilar: list[str] = []
    for rol in roller:
        if rol and rol not in _YENI_ROLLER and _ESKI_ROL_KALIBI.search(_tr_kucult(rol)):
            uyarilar.append(
                f"eski rol adı: '{rol}' kabul edildi; yeni roller: {', '.join(_YENI_ROLLER)}"
            )
    return uyarilar


def _is_core(
    conn: sqlite3.Connection,
    is_id,
    kulvar,
    baslik,
    brif,
    kabul_olcutleri,
    atanan_rol,
    denetci_rol,
    oncelik,
    durum,
    cikti_yolu,
    denetim_notu,
    oturum_t: str,
    ortam_t: str,
    simdi: str,
    raf: str | None = None,
) -> tuple[int, str, list[str]]:
    """İş ekleme/güncelleme çekirdeği (açık işlem içinde). Güncellemede yalnız None olan alan korunur."""
    uyarilar = _eski_rol_uyarilari(atanan_rol, denetci_rol)
    if raf is not None:
        raf = raf.strip()
        if raf and raf not in RAFLAR:
            raise ValueError(f"geçersiz raf: '{raf}'; olabilir: {', '.join(RAFLAR)} (ya da boş)")
    if is_id is not None:
        mevcut = conn.execute("SELECT * FROM is_kuyrugu WHERE id = ?", (is_id,)).fetchone()
        if mevcut is None:
            raise ValueError(f"İş bulunamadı: id={is_id}")

        def sec(yeni, eski):
            return eski if yeni is None else yeni

        yeni_atanan = sec(atanan_rol, mevcut["atanan_rol"])
        yeni_denetci = sec(denetci_rol, mevcut["denetci_rol"])
        if yeni_atanan == yeni_denetci:
            raise ValueError("Üreten kendi işini denetleyemez (çapraz model kuralı)")
        conn.execute(
            """
            UPDATE is_kuyrugu
            SET kulvar = ?, baslik = ?, brif = ?, kabul_olcutleri = ?,
                atanan_rol = ?, denetci_rol = ?, oncelik = ?, durum = ?,
                cikti_yolu = ?, denetim_notu = ?, kaynak_oturum_id = ?,
                kaynak_ortam = ?, guncelleme_zamani = ?, raf = ?
            WHERE id = ?
            """,
            (
                sec(kulvar, mevcut["kulvar"]),
                sec(baslik, mevcut["baslik"]),
                sec(brif, mevcut["brif"]),
                sec(kabul_olcutleri, mevcut["kabul_olcutleri"]),
                yeni_atanan,
                yeni_denetci,
                sec(oncelik, mevcut["oncelik"]),
                sec(durum, mevcut["durum"]),
                sec(cikti_yolu, mevcut["cikti_yolu"]),
                sec(denetim_notu, mevcut["denetim_notu"]),
                oturum_t,
                ortam_t,
                simdi,
                sec(raf, mevcut["raf"] or ""),
                is_id,
            ),
        )
        return int(is_id), "guncellendi", uyarilar

    if not (baslik or "").strip():
        raise ValueError("Yeni iş eklerken baslik boş olamaz")
    secilen_atanan = (atanan_rol or "").strip() or "sonnet_isci"
    secilen_denetci = (denetci_rol or "").strip() or _varsayilan_denetci_sec(secilen_atanan)
    if secilen_atanan == secilen_denetci:
        raise ValueError("Üreten kendi işini denetleyemez (çapraz model kuralı)")
    cur = conn.execute(
        """
        INSERT INTO is_kuyrugu (
            kulvar, baslik, brif, kabul_olcutleri, atanan_rol, denetci_rol,
            oncelik, durum, cikti_yolu, denetim_notu,
            kaynak_oturum_id, kaynak_ortam, olusturma_zamani, guncelleme_zamani, raf
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            kulvar or "sistem",
            baslik.strip(),
            brif or "",
            kabul_olcutleri or "",
            secilen_atanan,
            secilen_denetci,
            2 if oncelik is None else oncelik,
            durum or "sirada",
            cikti_yolu or "",
            denetim_notu or "",
            oturum_t,
            ortam_t,
            simdi,
            simdi,
            raf or "",
        ),
    )
    return int(cur.lastrowid), "eklendi", uyarilar


def is_ekle_veya_guncelle(
    is_id: int | None = None,
    kulvar: str | None = None,
    baslik: str | None = None,
    brif: str | None = None,
    kabul_olcutleri: str | None = None,
    atanan_rol: str | None = None,
    denetci_rol: str | None = None,
    oncelik: int | None = None,
    durum: str | None = None,
    cikti_yolu: str | None = None,
    denetim_notu: str | None = None,
    kaynak_oturum_id: str = "",
    kaynak_ortam: str = "",
    db_path: str | None = None,
    raf: str | None = None,
) -> dict:
    """İş kuyruğuna görev ekler veya günceller; güncellemede yalnız None verilen alan korunur ("" boşaltır)."""
    simdi = _simdi_iso()
    oturum_t = (kaynak_oturum_id or "").strip()
    ortam_t = (kaynak_ortam or "").strip()
    conn = baglan(db_path)
    try:
        with _yazma_tx(conn):
            hedef_id, islem, uyarilar = _is_core(
                conn,
                is_id,
                kulvar,
                baslik,
                brif,
                kabul_olcutleri,
                atanan_rol,
                denetci_rol,
                oncelik,
                durum,
                cikti_yolu,
                denetim_notu,
                oturum_t,
                ortam_t,
                simdi,
                raf,
            )
            guncel =conn.execute("SELECT * FROM is_kuyrugu WHERE id = ?", (hedef_id,)).fetchone()
            bekleyen = conn.execute(
                "SELECT COUNT(*) FROM is_kuyrugu WHERE durum = 'bekliyor_kullanici'"
            ).fetchone()[0]
            tavan_uyarisi = (
                f"UYARI: kullanıcıyı bekleyen {bekleyen} iş var (tavan 3). Yeni üretime geçmeden bekleyenleri temizle."
                if bekleyen > 3
                else ""
            )
            sonuc = {
                "durum": islem,
                "id": hedef_id,
                "is": dict(guncel),
                "bekliyor_kullanici_sayisi": bekleyen,
                "tavan_uyarisi": tavan_uyarisi,
            }
            if uyarilar:
                sonuc["uyarilar"] = uyarilar
            return sonuc
    finally:
        conn.close()


def is_listele(
    kulvar: str = "",
    durum: str = "",
    atanan_rol: str = "",
    limit: int = 25,
    db_path: str | None = None,
    raf: str = "",
) -> dict:
    """İş kuyruğunu para-öncelik sırasıyla listeler ve kullanıcı bekleme tavanını raporlar.

    raf süzgeci: raf adı ya da "(boş)" (rafsız işler). Çıktıdaki her işte `raf` alanı vardır.
    """
    conn = baglan(db_path)
    try:
        sql = "SELECT * FROM is_kuyrugu WHERE 1=1"
        params: list[object] = []
        if (raf or "").strip():
            if raf.strip() in ("(boş)", "(bos)", "boş", "bos"):
                sql += " AND COALESCE(raf, '') = ''"
            else:
                sql += " AND raf = ?"
                params.append(raf.strip())
        if kulvar.strip():
            sql += " AND kulvar = ?"
            params.append(kulvar.strip())
        if durum.strip():
            sql += " AND durum = ?"
            params.append(durum.strip())
        if atanan_rol.strip():
            sql += " AND atanan_rol = ?"
            params.append(atanan_rol.strip())
        sql += " ORDER BY CASE WHEN kulvar = 'para' THEN 0 ELSE 1 END ASC, oncelik ASC, id DESC LIMIT ?"
        params.append(limit)
        isler = [dict(r) for r in conn.execute(sql, params).fetchall()]
        bekleyen = conn.execute(
            "SELECT COUNT(*) FROM is_kuyrugu WHERE durum = 'bekliyor_kullanici'"
        ).fetchone()[0]
        return {
            "isler": isler,
            "bekliyor_kullanici_sayisi": bekleyen,
            "tavan_asildi": bekleyen > 3,
        }
    finally:
        conn.close()


# --------------------------------------------------------------------------------------
# Kanal ve içerik hattı
# --------------------------------------------------------------------------------------

def kanal_ekle_veya_guncelle(
    kod: str,
    ad: str | None = None,
    platform: str | None = None,
    format: str | None = None,
    durum: str | None = None,
    takvim_kurali: str | None = None,
    kimlik_ozeti: str | None = None,
    ses_profili: str | None = None,
    son_paylasim_zamani: str | None = None,
    db_path: str | None = None,
) -> dict:
    """İçerik kanallarını ekler veya günceller.

    Güncellemede yalnız None olan alan korunur; metin alanlarında "" boşaltır. ad/platform/format/durum
    zorunlu semantikte olduğu için boş metin de mevcut değeri korur.
    """
    kod_t = kod.strip()
    if not kod_t:
        raise ValueError("kanal kodu boş olamaz")

    simdi = _simdi_iso()
    conn = baglan(db_path)
    try:
        with _yazma_tx(conn):
            mevcut = conn.execute("SELECT * FROM kanallar WHERE kod = ?", (kod_t,)).fetchone()
            if mevcut is not None:

                def sec(yeni, eski, bos_koru=False):
                    if yeni is None or (bos_koru and yeni == ""):
                        return eski
                    return yeni

                conn.execute(
                    """
                    UPDATE kanallar
                    SET ad = ?, platform = ?, format = ?, durum = ?,
                        takvim_kurali = ?, kimlik_ozeti = ?, ses_profili = ?,
                        son_paylasim_zamani = ?, guncelleme_zamani = ?
                    WHERE kod = ?
                    """,
                    (
                        sec(ad, mevcut["ad"], True),
                        sec(platform, mevcut["platform"], True),
                        sec(format, mevcut["format"], True),
                        sec(durum, mevcut["durum"], True),
                        sec(takvim_kurali, mevcut["takvim_kurali"]),
                        sec(kimlik_ozeti, mevcut["kimlik_ozeti"]),
                        sec(ses_profili, mevcut["ses_profili"]),
                        sec(son_paylasim_zamani, mevcut["son_paylasim_zamani"]),
                        simdi,
                        kod_t,
                    ),
                )
                islem = "guncellendi"
            else:
                conn.execute(
                    """
                    INSERT INTO kanallar (
                        kod, ad, platform, format, durum, takvim_kurali,
                        kimlik_ozeti, ses_profili, son_paylasim_zamani, guncelleme_zamani
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        kod_t,
                        ad or kod_t,
                        platform or "",
                        format or "short",
                        durum or "aktif",
                        takvim_kurali or "",
                        kimlik_ozeti or "",
                        ses_profili or "",
                        son_paylasim_zamani or "",
                        simdi,
                    ),
                )
                islem = "eklendi"
            kanal = conn.execute("SELECT * FROM kanallar WHERE kod = ?", (kod_t,)).fetchone()
            return {"durum": islem, "kanal": dict(kanal)}
    finally:
        conn.close()


_ICERIK_ALANLARI = (
    "kancalar_json",
    "senaryo_yolu",
    "ses_yolu",
    "video_yolu",
    "denetci_hukmu",
    "planlanan_yayin_zamani",
)


def _icerik_core(
    conn: sqlite3.Connection,
    icerik_id,
    kanal_kodu,
    baslik,
    kaynak_tohum,
    asama,
    alanlar: dict,
    simdi: str,
) -> tuple[int, str]:
    """İçerik hattı ekleme/güncelleme çekirdeği (açık işlem içinde). `alanlar`: _ICERIK_ALANLARI değerleri."""
    if icerik_id is not None:
        mevcut = conn.execute("SELECT * FROM icerik_hatti WHERE id = ?", (icerik_id,)).fetchone()
        if mevcut is None:
            raise ValueError(f"İçerik bulunamadı: id={icerik_id}")

        def sec(yeni, eski):
            return eski if yeni is None else yeni

        yeni_asama = asama if asama else mevcut["asama"]
        degerler = [sec(alanlar.get(a), mevcut[a]) for a in _ICERIK_ALANLARI]
        conn.execute(
            """
            UPDATE icerik_hatti
            SET kanal_kodu = ?, baslik = ?, kaynak_tohum = ?, asama = ?,
                kancalar_json = ?, senaryo_yolu = ?, ses_yolu = ?, video_yolu = ?,
                denetci_hukmu = ?, planlanan_yayin_zamani = ?, guncelleme_zamani = ?
            WHERE id = ?
            """,
            (
                sec(kanal_kodu, mevcut["kanal_kodu"]),
                sec(baslik, mevcut["baslik"]),
                sec(kaynak_tohum, mevcut["kaynak_tohum"]),
                yeni_asama,
                *degerler,
                simdi,
                icerik_id,
            ),
        )
        return int(icerik_id), "guncellendi"

    if not (kanal_kodu or "").strip() or not (baslik or "").strip():
        raise ValueError("Yeni içerik eklerken kanal_kodu ve baslik boş olamaz")
    cur = conn.execute(
        """
        INSERT INTO icerik_hatti (
            kanal_kodu, baslik, kaynak_tohum, asama, kancalar_json,
            senaryo_yolu, ses_yolu, video_yolu, denetci_hukmu,
            planlanan_yayin_zamani, olusturma_zamani, guncelleme_zamani
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            kanal_kodu.strip(),
            baslik.strip(),
            kaynak_tohum or "",
            asama or "tohum",
            *[(alanlar.get(a) or "") for a in _ICERIK_ALANLARI],
            simdi,
            simdi,
        ),
    )
    return int(cur.lastrowid), "eklendi"


def icerik_ekle_veya_guncelle(
    icerik_id: int | None = None,
    kanal_kodu: str | None = None,
    baslik: str | None = None,
    kaynak_tohum: str | None = None,
    asama: str | None = None,
    kancalar_json: str | None = None,
    senaryo_yolu: str | None = None,
    ses_yolu: str | None = None,
    video_yolu: str | None = None,
    denetci_hukmu: str | None = None,
    planlanan_yayin_zamani: str | None = None,
    db_path: str | None = None,
) -> dict:
    """İçerik boru hattına kayıt ekler veya günceller; güncellemede yalnız None olan alan korunur."""
    simdi = _simdi_iso()
    alanlar = {
        "kancalar_json": kancalar_json,
        "senaryo_yolu": senaryo_yolu,
        "ses_yolu": ses_yolu,
        "video_yolu": video_yolu,
        "denetci_hukmu": denetci_hukmu,
        "planlanan_yayin_zamani": planlanan_yayin_zamani,
    }
    conn = baglan(db_path)
    try:
        with _yazma_tx(conn):
            hedef_id, islem = _icerik_core(conn, icerik_id, kanal_kodu, baslik, kaynak_tohum, asama, alanlar, simdi)
            satir = conn.execute("SELECT * FROM icerik_hatti WHERE id = ?", (hedef_id,)).fetchone()
            return {"durum": islem, "id": hedef_id, "icerik": dict(satir)}
    finally:
        conn.close()


def icerik_listele(
    kanal_kodu: str = "",
    asama: str = "",
    limit: int = 20,
    db_path: str | None = None,
) -> dict:
    """İçerik hattını ve kanallar özetini döndürür."""
    conn = baglan(db_path)
    try:
        sql = "SELECT * FROM icerik_hatti WHERE 1=1"
        params: list[object] = []
        if kanal_kodu.strip():
            sql += " AND kanal_kodu = ?"
            params.append(kanal_kodu.strip())
        if asama.strip():
            sql += " AND asama = ?"
            params.append(asama.strip())
        sql += " ORDER BY guncelleme_zamani DESC, id DESC LIMIT ?"
        params.append(limit)
        icerikler = [dict(r) for r in conn.execute(sql, params).fetchall()]

        kanal_sql = """
            SELECT k.*, COUNT(i.id) AS icerik_sayisi
            FROM kanallar k
            LEFT JOIN icerik_hatti i ON i.kanal_kodu = k.kod
        """
        kanal_params: list[object] = []
        if kanal_kodu.strip():
            kanal_sql += " WHERE k.kod = ?"
            kanal_params.append(kanal_kodu.strip())
        kanal_sql += """
            GROUP BY k.kod
            ORDER BY CASE WHEN k.durum = 'aktif' THEN 0 WHEN k.durum = 'planlaniyor' THEN 1 ELSE 2 END, k.kod ASC
        """
        kanallar = [dict(r) for r in conn.execute(kanal_sql, kanal_params).fetchall()]
        return {"icerikler": icerikler, "kanallar": kanallar}
    finally:
        conn.close()


# --------------------------------------------------------------------------------------
# Oturum nabzı
# --------------------------------------------------------------------------------------

def oturum_nabiz(
    oturum_id: str,
    ortam: str = "bilinmiyor",
    model: str = "bilinmiyor",
    tur_artis: int = 1,
    tahmini_token: int = 0,
    simdi_iso: str = "",
    db_path: str | None = None,
    conn: sqlite3.Connection | None = None,
    surec_pid: int = 0,
    tur_sayilsin: bool = True,
) -> dict:
    """Oturum tur/token/mola nabzını günceller ve devir kararını hesaplar.

    `tur_sayilsin=False`: satır yazılır (zaman/token tazelenir, mola doğru kalır) ama tur sayısı ARTMAZ
    (alt ajan dönüşü / sistem bildirimiyle başlayan tur kullanıcı turu değildir).

    `tur_artis=0` salt okurdur: yazma kilidi almaz, satır yoksa YARATMAZ. Token düşebilir (sıkıştırma
    sonrası): `tahmini_token > 0` ise doğrudan o yazılır, 0 ise mevcut korunur. Model/ortam `bilinmiyor`
    gelirse mevcut değer korunur.
    """
    oturum_t = oturum_id.strip()
    if not oturum_t:
        raise ValueError("oturum_id boş olamaz")

    simdi_str = _simdi_iso(simdi_iso)
    simdi_dt = _iso_coz(simdi_str)
    artis = max(0, tur_artis)

    def bilinen(deger: str | None, eski: str) -> str:
        return deger if deger and deger != "bilinmiyor" else eski

    with _baglanti(db_path, conn) as c:
        if artis == 0:
            mevcut = c.execute("SELECT * FROM oturumlar WHERE oturum_id = ?", (oturum_t,)).fetchone()
            if mevcut is None:
                yeni_tur, yeni_token, mola_dakika = 0, max(0, tahmini_token), 0.0
                ortam_son, model_son, son_zaman = ortam, model, simdi_str
            else:
                onceki_dt = _iso_coz(mevcut["son_etkilesim_zamani"])
                mola_dakika = max(0.0, round((simdi_dt - onceki_dt).total_seconds() / 60.0, 1))
                yeni_tur = mevcut["tur_sayisi"]
                yeni_token = tahmini_token if tahmini_token > 0 else mevcut["tahmini_token"]
                ortam_son, model_son, son_zaman = mevcut["ortam"], mevcut["model"], mevcut["son_etkilesim_zamani"]
        else:
            with _yazma_tx(c):
                mevcut = c.execute("SELECT * FROM oturumlar WHERE oturum_id = ?", (oturum_t,)).fetchone()
                if mevcut is None:
                    mola_dakika = 0.0
                    yeni_tur = artis if tur_sayilsin else 0
                    yeni_token = max(0, tahmini_token)
                    c.execute(
                        """
                        INSERT INTO oturumlar (
                            oturum_id, ortam, model, baslangic_zamani,
                            son_etkilesim_zamani, tur_sayisi, tahmini_token, durum, surec_pid
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'aktif', ?)
                        """,
                        (oturum_t, ortam, model, simdi_str, simdi_str, yeni_tur, yeni_token, max(0, int(surec_pid or 0))),
                    )
                    ortam_son, model_son, son_zaman = ortam, model, simdi_str
                else:
                    onceki_dt = _iso_coz(mevcut["son_etkilesim_zamani"])
                    mola_dakika = max(0.0, round((simdi_dt - onceki_dt).total_seconds() / 60.0, 1))
                    yeni_tur = mevcut["tur_sayisi"] + (artis if tur_sayilsin else 0)
                    yeni_token = tahmini_token if tahmini_token > 0 else mevcut["tahmini_token"]
                    ortam_son = bilinen(ortam, mevcut["ortam"])
                    model_son = bilinen(model, mevcut["model"])
                    son_zaman = simdi_str
                    c.execute(
                        """
                        UPDATE oturumlar
                        SET ortam = ?, model = ?, son_etkilesim_zamani = ?, durum = 'aktif',
                            tur_sayisi = ?, tahmini_token = ?,
                            surec_pid = CASE WHEN ? > 0 THEN ? ELSE COALESCE(surec_pid, 0) END
                        WHERE oturum_id = ?
                        """,
                        (ortam_son, model_son, son_zaman, yeni_tur, yeni_token, int(surec_pid or 0), int(surec_pid or 0), oturum_t),
                    )

    devir_durumu, devir_notu = _devir_durumu_hesapla(yeni_tur, yeni_token, mola_dakika)
    return {
        "oturum_id": oturum_t,
        "ortam": ortam_son,
        "model": model_son,
        "tur_sayisi": yeni_tur,
        "tahmini_token": yeni_token,
        "mola_dakika": mola_dakika,
        "devir_durumu": devir_durumu,
        "devir_notu": devir_notu,
        "son_etkilesim_zamani": son_zaman,
    }


def oturumlari_kapat(conn: sqlite3.Connection, simdi_iso: str = "", saat: int = 24) -> int:
    """`saat` saatten uzun süredir etkileşimsiz `aktif` oturumları `kapandi` işaretler (oturumlar.durum artık kullanılıyor:
    nabız her turda `aktif`e geri çevirir; 30 günden eskiler `oturumlari_buda` ile silinir)."""
    sinir = (_iso_coz(_simdi_iso(simdi_iso)) - timedelta(hours=saat)).isoformat(timespec="seconds")
    with _yazma_tx(conn):
        return conn.execute(
            "UPDATE oturumlar SET durum = 'kapandi' WHERE durum = 'aktif' AND son_etkilesim_zamani < ?", (sinir,)
        ).rowcount


def oturumlari_buda(conn: sqlite3.Connection, simdi_iso: str = "", gun: int = 30) -> int:
    """`gun` günden eski oturum satırlarını siler; silinen sayıyı döndürür."""
    sinir = (_iso_coz(_simdi_iso(simdi_iso)) - timedelta(days=gun)).isoformat(timespec="seconds")
    with _yazma_tx(conn):
        return conn.execute("DELETE FROM oturumlar WHERE son_etkilesim_zamani < ?", (sinir,)).rowcount


# --------------------------------------------------------------------------------------
# Süreç atası -> oturum kimliği (K3: kaynak_oturum_id otomatik doldurma)
# --------------------------------------------------------------------------------------

_ATA_ADLARI = ("claude.exe", "claude", "node.exe", "node")
_ATA_ONBELLEK: dict[str, int] = {}


def _ata_zincirini_yuru(baslangic_pid: int) -> int:
    """Windows: NtQueryInformationProcess ile ana süreç zincirini yürür; ilk claude/node atasının pid'i (yoksa 0).

    Tüm süreç tablosunu taramaz (her adım tek OpenProcess + sorgu, toplam ~1 ms).
    """
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    class PBI(ctypes.Structure):
        _fields_ = [
            ("ExitStatus", ctypes.c_long),
            ("PebBaseAddress", ctypes.c_void_p),
            ("AffinityMask", ctypes.c_size_t),
            ("BasePriority", ctypes.c_long),
            ("UniqueProcessId", ctypes.c_size_t),
            ("InheritedFromUniqueProcessId", ctypes.c_size_t),
        ]

    k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    nt = ctypes.windll.ntdll  # type: ignore[attr-defined]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    nt.NtQueryInformationProcess.argtypes = [
        wintypes.HANDLE,
        ctypes.c_ulong,
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong),
    ]

    def ana_pid(pid: int) -> int:
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return 0
        try:
            bilgi = PBI()
            dondu = ctypes.c_ulong(0)
            if nt.NtQueryInformationProcess(h, 0, ctypes.byref(bilgi), ctypes.sizeof(bilgi), ctypes.byref(dondu)) != 0:
                return 0
            return int(bilgi.InheritedFromUniqueProcessId)
        finally:
            k32.CloseHandle(h)

    def exe_adi(pid: int) -> str:
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return ""
        try:
            tampon = ctypes.create_unicode_buffer(520)
            boyut = wintypes.DWORD(520)
            if not k32.QueryFullProcessImageNameW(h, 0, tampon, ctypes.byref(boyut)):
                return ""
            return os.path.basename(tampon.value).lower()
        finally:
            k32.CloseHandle(h)

    pid = baslangic_pid
    for _ in range(32):
        ust = ana_pid(pid)
        if ust <= 0 or ust == pid:
            return 0
        if exe_adi(ust) in _ATA_ADLARI:
            return ust
        pid = ust
    return 0


def ata_claude_pid(baslangic_pid: int | None = None) -> int:
    """Bu sürecin EN YAKIN `claude`/`node` atasının pid'i; bulunamazsa (ya da Windows dışıysa) 0.

    Her Claude Code oturumunun kendi claude.exe süreci vardır; ortak atalar (masaüstü uygulaması,
    explorer) en yakın eşleşme alındığı için oturumları ayırmaz. Hata olursa 0 (güvenli düşüş).
    """
    if os.name != "nt":
        return 0
    baslangic = int(baslangic_pid if baslangic_pid is not None else os.getpid())
    anahtar = str(baslangic)
    if anahtar in _ATA_ONBELLEK:
        return _ATA_ONBELLEK[anahtar]
    try:
        sonuc = _ata_zincirini_yuru(baslangic)
    except Exception:  # noqa: BLE001
        sonuc = 0
    _ATA_ONBELLEK[anahtar] = sonuc
    return sonuc


def oturum_id_bul_ata(db_path: str | None = None, surec_pid: int | None = None) -> str:
    """Çağıran sürecin claude atasına karşılık gelen, son etkileşimi en yeni oturumun kimliği ('' = bulunamadı)."""
    pid = ata_claude_pid() if surec_pid is None else int(surec_pid)
    if pid <= 0:
        return ""
    with _baglanti(db_path, None) as c:
        satir = c.execute(
            "SELECT oturum_id FROM oturumlar WHERE surec_pid = ? ORDER BY son_etkilesim_zamani DESC LIMIT 1",
            (pid,),
        ).fetchone()
        return satir[0] if satir else ""


# --------------------------------------------------------------------------------------
# Bakım (kanca günlük adımları)
# --------------------------------------------------------------------------------------

def bakim_durumu_oku(conn: sqlite3.Connection) -> dict:
    """Tek satırlık bakim_durumu kaydını okur (yoksa boş sözlük)."""
    satir = conn.execute("SELECT * FROM bakim_durumu WHERE id = 1").fetchone()
    return dict(satir) if satir else {}


def _bakim_yaz(conn: sqlite3.Connection, **alanlar) -> None:
    kolonlar = ", ".join(f"{k} = ?" for k in alanlar)
    with _yazma_tx(conn):
        conn.execute("INSERT OR IGNORE INTO bakim_durumu (id) VALUES (1)")
        if alanlar:
            conn.execute(f"UPDATE bakim_durumu SET {kolonlar} WHERE id = 1", tuple(alanlar.values()))


def _db_dosya_yolu(conn: sqlite3.Connection) -> str:
    return conn.execute("PRAGMA database_list").fetchone()[2] or ""


def cakisma_kopyalari(db_yolu: str) -> list[str]:
    """db klasöründe `beyin*.db` (ve `beyin*.db-wal/-shm`) desenine uyan, kendisi dışındaki dosya adları (OneDrive çakışma kopyası).

    db'nin KENDİ `-wal`/`-shm` dosyaları (beyin.db-wal) çakışma sayılmaz; `beyin-DESKTOP.db-wal` gibi kopyalar sayılır."""
    if not db_yolu:
        return []
    klasor = os.path.dirname(os.path.abspath(db_yolu))
    kendi = os.path.basename(db_yolu).lower()
    bulunan: list[str] = []
    try:
        for ad in os.listdir(klasor):
            k = ad.lower()
            if not k.startswith("beyin") or k == kendi or k in (kendi + "-wal", kendi + "-shm", kendi + "-journal"):
                continue
            if k.endswith((".db", ".db-wal", ".db-shm")):
                bulunan.append(ad)
    except OSError:
        pass
    return sorted(bulunan)


def _mcp_taramasi_izinli(db_yolu: str) -> bool:
    """Süreç taraması yalnız GERÇEK (varsayılan yoldaki) db'de çalışır: test/kopya db'lerde gerçek süreçleri saymaz."""
    if os.environ.get("MERKEZ_MCP_TARA") == "0" or os.environ.get("MERKEZ_BEYIN_DB"):
        return os.environ.get("MERKEZ_MCP_TARA") == "1"
    try:
        return os.path.normcase(os.path.abspath(db_yolu)) == os.path.normcase(os.path.abspath(_db_yolunu_coz(None)))
    except Exception:  # noqa: BLE001
        return False


def _mcp_tarama_baslat(db_yolu: str) -> None:
    import subprocess  # noqa: PLC0415
    import sys  # noqa: PLC0415

    komut = [sys.executable, "-X", "utf8", os.path.join(os.path.dirname(os.path.abspath(__file__)), "saglik.py"),
             "--mcp-kaydet", "--db", db_yolu]
    bayraklar = 0
    if os.name == "nt":
        bayraklar = getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
    subprocess.Popen(komut, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=bayraklar, close_fds=True)


def eski_mcp_surecleri_ozeti(butce_sn: float = 1.5) -> str:
    """`mcp_beyin.py` dosyasının SON değişikliğinden ÖNCE açılmış (araç listesi/şeması eski) süreçlerin özeti.

    '' = hepsi güncel ya da psutil yok/süre doldu; 'N süreç (en eskisi X saat)' aksi halde. Yalnız python süreçlerinin
    komut satırına bakar (tüm süreçlerin cmdline'ı yavaş), `butce_sn` saniyede keser."""
    try:
        import psutil  # noqa: PLC0415
    except ImportError:
        return ""
    kod = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mcp_beyin.py")
    if not os.path.isfile(kod):
        return ""
    kod_zamani = os.path.getmtime(kod)
    bas = time.perf_counter()
    yaslar: list[float] = []
    simdi = time.time()
    for p in psutil.process_iter(["name", "create_time"]):
        if time.perf_counter() - bas > butce_sn:
            break
        try:
            ad = (p.info.get("name") or "").lower()
            if "python" not in ad:
                continue
            if "mcp_beyin.py" not in " ".join(p.cmdline()).replace("\\", "/"):
                continue
            if float(p.info["create_time"]) < kod_zamani:
                yaslar.append((simdi - float(p.info["create_time"])) / 3600.0)
        except Exception:  # noqa: BLE001
            continue
    if not yaslar:
        return ""
    return f"{len(yaslar)} süreç (en eskisi {max(yaslar):.0f} saat)"


def bakim_gunluk(
    conn: sqlite3.Connection,
    simdi_iso: str = "",
    zorla: bool = False,
    yedek_siniri_ms: float = 500.0,
    mcp_tara: bool | None = None,
) -> dict:
    """Günde bir ağır bakım: yedek, quick_check, oturum kapatma/budama, çakışma kopyası ve eski MCP süreci taraması."""
    bugun = _bugun(simdi_iso)
    durum = bakim_durumu_oku(conn)
    if not zorla and durum.get("son_gunluk") == bugun:
        return {"calisti": False}

    sonuc: dict = {"calisti": True}
    yol = _db_dosya_yolu(conn)
    alanlar: dict = {"son_gunluk": bugun}

    try:
        import yedek  # noqa: PLC0415

        if float(durum.get("yedek_ms") or 0) > yedek_siniri_ms:
            yedek.ayri_surec_baslat(yol, bugun)
            sonuc["yedek"] = "ayri_surec"
        else:
            t0 = time.perf_counter()
            yedek.yedek_al(yol, bugun)
            ms = (time.perf_counter() - t0) * 1000.0
            alanlar["son_yedek"] = bugun
            alanlar["yedek_ms"] = round(ms, 1)
            sonuc["yedek"] = f"{ms:.0f} ms"
    except Exception as exc:  # noqa: BLE001
        sonuc["yedek_hata"] = f"{type(exc).__name__}: {str(exc)[:100]}"

    try:
        sonuc_qc = conn.execute("PRAGMA quick_check").fetchone()[0]
        alanlar["kontrol_zamani"] = _simdi_iso(simdi_iso)
        alanlar["kontrol_sonuc"] = str(sonuc_qc)[:200]
        sonuc["quick_check"] = alanlar["kontrol_sonuc"]
    except Exception as exc:  # noqa: BLE001
        sonuc["quick_check_hata"] = type(exc).__name__

    try:
        sonuc["kapanan_oturum"] = oturumlari_kapat(conn, simdi_iso)
        sonuc["budanan_oturum"] = oturumlari_buda(conn, simdi_iso)
    except Exception as exc:  # noqa: BLE001
        sonuc["buda_hata"] = type(exc).__name__

    try:
        if mcp_tara is None:
            mcp_tara = _mcp_taramasi_izinli(yol)
        if mcp_tara:
            # Süreç taraması soğukken yavaş olabilir: kancayı BEKLETMEZ, kopuk alt süreçte çalışır ve sonucu
            # bakim_durumu.mcp_eski'ye kendisi yazar (brif bir sonraki çağrıda okur).
            _mcp_tarama_baslat(yol)
            sonuc["mcp_eski"] = "ayri_surec"
    except Exception:  # noqa: BLE001
        pass

    try:
        cakisma = cakisma_kopyalari(yol)
        alanlar["cakisma"] = ", ".join(cakisma)
        sonuc["cakisma"] = cakisma
    except Exception:  # noqa: BLE001
        pass

    _bakim_yaz(conn, **alanlar)
    return sonuc


def _saglik_uyarilari(conn: sqlite3.Connection, simdi_iso: str = "") -> list[str]:
    """bakim_durumu kaydından şef brifine girecek sağlık uyarı satırları."""
    durum = bakim_durumu_oku(conn)
    if not durum:
        canli = cakisma_kopyalari(_db_dosya_yolu(conn))
        return [f"SAĞLIK: OneDrive çakışma kopyası var: {', '.join(canli)}"] if canli else []
    uyarilar: list[str] = []
    bugun = _bugun(simdi_iso)
    son_yedek = durum.get("son_yedek") or ""
    try:
        yas = (date.fromisoformat(bugun) - date.fromisoformat(son_yedek)).days if son_yedek else None
    except ValueError:
        yas = None
    if yas is None:
        uyarilar.append("SAĞLIK: henüz tamamlanmış günlük yedek yok")
    elif yas > 2:
        uyarilar.append(f"SAĞLIK: son yedek {yas} gün önce ({son_yedek})")
    kontrol = durum.get("kontrol_sonuc") or ""
    if kontrol and kontrol != "ok":
        uyarilar.append(f"SAĞLIK: veritabanı bütünlük kontrolü bozuk: {kontrol[:120]}")
    canli_cakisma = cakisma_kopyalari(_db_dosya_yolu(conn))  # her çağrıda (tek listdir, ucuz); günlük kayıt yedek
    cakisma = ", ".join(canli_cakisma) or (durum.get("cakisma") or "")
    if cakisma:
        uyarilar.append(f"SAĞLIK: OneDrive çakışma kopyası var: {cakisma}")
    if durum.get("mcp_eski"):
        uyarilar.append(
            f"SAĞLIK: eski kodlu MCP süreci: {durum['mcp_eski']}; eski araç listesiyle yazıyor, "
            "bütün Claude pencerelerini (şef dahil) kapatıp aç"
        )
    return uyarilar


# --------------------------------------------------------------------------------------
# Durum özeti
# --------------------------------------------------------------------------------------

def _calisma_blogu_belirle(simdi_dt: datetime) -> str:
    """Istanbul saatine göre güncel çalışma bloğu etiketini üretir."""
    dk = simdi_dt.hour * 60 + simdi_dt.minute
    if 600 <= dk < 1125:
        return "GÜNDÜZ ÇALIŞMA BLOĞU"
    if 1125 <= dk < 1410:
        return "AKŞAM KARAR BLOĞU (bekleyen kararları konuşma vakti)"
    if dk >= 1410 or dk < 120:
        return "GECE ÜRETİM / SOHBET BLOĞU"
    return "GECE GEÇ SAAT UYARISI (yeni büyük iş açma)"


def _oturum_satiri(nabiz: dict) -> str:
    devir_ek = f" -> {nabiz['devir_notu']}" if nabiz["devir_notu"] else ""
    token = nabiz["tahmini_token"]
    token_metni = "ölçülmüyor" if (nabiz["ortam"] == "antigravity" and not token) else str(token)
    return (
        f"OTURUM [{nabiz['oturum_id']}]: model={nabiz['model']} | tur={nabiz['tur_sayisi']} "
        f"| token={token_metni} | mola={nabiz['mola_dakika']}dk | devir={nabiz['devir_durumu']}{devir_ek}"
    )


def _hafiza_satirlari(kayitlar: list[dict]) -> list[str]:
    """İlk (en ilgili) kart 600 karaktere kadar, ötekiler 320 karaktere kadar basılır (yarım kartla iş yapılmasın)."""
    satirlar: list[str] = []
    for i, hk in enumerate(kayitlar):
        sinir = 600 if i == 0 else 320
        ozet_icerik = hk["icerik"] if len(hk["icerik"]) <= sinir else hk["icerik"][: sinir - 3] + "..."
        satirlar.append(f"  - {hk['anahtar']}: {ozet_icerik}")
    return satirlar


def _cekirdek_hafiza(c: sqlite3.Connection, simdi_str: str, sayi: int = 5) -> list[dict]:
    """Konu ipucu yokken basılan çekirdek kartlar: sınıf KONUYA (önek yedek) göre; her sınıftan pay ayrılır
    (profil 2, kural/onay 1, orkestrasyon 2: `orkestrasyon.ekip` önde), kalan yer sırayla doldurulur.
    Eskiden yalnız `profil.`/`kural.` önekine bakıldığı için orkestrasyon kartları LIMIT 5'e hiç girmiyordu."""
    satirlar = [
        dict(r)
        for r in c.execute(
            f"SELECT * FROM hafiza WHERE anahtar NOT LIKE 'limit.%' AND {_GECERLI_SQL} ORDER BY id ASC",
            (_bugun(simdi_str),),
        ).fetchall()
    ]

    def sinif(r: dict) -> int:
        a, k = r["anahtar"], r["konu"] or ""
        if k == "profil" or a.startswith("profil."):
            return 0
        if a.startswith("kural.") or k in ("onay-gizlilik", "iletisim-gonderim"):
            return 1
        if k == LIMIT_KONU or a.startswith("orkestrasyon."):
            return 2
        return 3 if (r["katman"] or "kayit") == "kayit" else 4

    for r in satirlar:
        r["_sinif"] = sinif(r)
    satirlar.sort(key=lambda r: (r["_sinif"], 0 if r["anahtar"] == "orkestrasyon.ekip" else 1, r["id"]))
    pay = {0: 2, 1: 1, 2: 2}
    secilen: list[dict] = []
    for sn in (0, 1, 2):
        secilen.extend([r for r in satirlar if r["_sinif"] == sn][: pay[sn]])
    for r in satirlar:
        if len(secilen) >= sayi:
            break
        if r not in secilen:
            secilen.append(r)
    secilen = secilen[:sayi]
    secilen.sort(key=lambda r: (r["_sinif"], 0 if r["anahtar"] == "orkestrasyon.ekip" else 1, r["id"]))
    for r in secilen:
        r.pop("_sinif", None)
    return secilen


CEKIRDEK_VARSAYILAN = ("orkestrasyon.ekip", "orkestrasyon.ise_gore")
CEKIRDEK_LISTE_ANAHTARI = "cekirdek.liste"
CEKIRDEK_KART_SINIRI = 320


def _cekirdek_anahtar_listesi(c: sqlite3.Connection, simdi_str: str) -> list[str]:
    """Şefin HER ilk brifine basılan çekirdek kart anahtarları: `cekirdek.liste` kaydı (satır başına bir anahtar);
    kayıt yoksa/boşsa varsayılan iki orkestrasyon anahtarı. Kodda sabit liste yok, kayıt değişince liste değişir."""
    try:
        r = c.execute(
            f"SELECT icerik FROM hafiza WHERE anahtar = ? AND {_GECERLI_SQL}",
            (CEKIRDEK_LISTE_ANAHTARI, _bugun(simdi_str)),
        ).fetchone()
    except sqlite3.Error:
        r = None
    liste: list[str] = []
    if r is not None:
        for ham in (r["icerik"] or "").splitlines():
            a = ham.strip().strip("-*,").strip()
            if a and not a.startswith("#") and a not in liste:
                liste.append(a)
    return liste or list(CEKIRDEK_VARSAYILAN)


def _cekirdek_kartlari(c: sqlite3.Connection, simdi_str: str) -> list[dict]:
    kartlar: list[dict] = []
    for a in _cekirdek_anahtar_listesi(c, simdi_str):
        r = c.execute(
            f"SELECT * FROM hafiza WHERE anahtar = ? AND {_GECERLI_SQL}", (a, _bugun(simdi_str))
        ).fetchone()
        if r is not None:
            kartlar.append(dict(r))
    return kartlar


def _cekirdek_satirlari(kayitlar: list[dict]) -> list[str]:
    satirlar = []
    for hk in kayitlar:
        ic = hk["icerik"]
        if len(ic) > CEKIRDEK_KART_SINIRI:
            ic = ic[: CEKIRDEK_KART_SINIRI - 3] + "..."
        satirlar.append(f"  - {hk['anahtar']}: {ic}")
    return satirlar


def beyin_durum_ozeti(
    konu_ipucu: str = "",
    ortam: str = "bilinmiyor",
    oturum_id: str = "",
    simdi_iso: str = "",
    db_path: str | None = None,
    rol: str = "sef",
    uyarilar: list[str] | None = None,
    asgari_ilgi: float = 0.0,
    gosterilen: list[str] | None = None,
    tek_kelime_siniri: int = 0,
    conn: sqlite3.Connection | None = None,
    taze_gun: int = 0,
) -> str:
    """Her oturum için token dostu Türkçe canlı durum özeti üretir.

    v3 `taze_gun` > 0: bu kadar gündür güncellenmemiş iş satırları "canlı" diye basılmaz, tek BAYAT satırına iner;
    eski öneriler ve eski işlenmemiş notlar yalnız sayı olarak geçer. 0 = eski davranış (hepsi basılır).

    `rol='isci'`: yalnız tarih/oturum satırı + istemle eşleşen en çok 3 hafıza kaydı (iş listesi,
    içerik borusu, öneri listesi ve "önerebilirsin" talimatı işçiye basılmaz).
    """
    simdi_str = _simdi_iso(simdi_iso)
    simdi_dt = _iso_coz(simdi_str)
    blok = _calisma_blogu_belirle(simdi_dt)
    isci = rol == "isci"

    satirlar = [
        f"MERKEZ BEYİN | {simdi_dt.strftime('%Y-%m-%d %H:%M')} (TR) | Ortam: {ortam}"
        + (" | ROL: işçi" if isci else ""),
    ]
    if not isci:
        satirlar.append(f"BLOK: {blok}")

    with _baglanti(db_path, conn) as c:
        if oturum_id.strip():
            nabiz = oturum_nabiz(
                oturum_id=oturum_id.strip(),
                ortam=ortam,
                tur_artis=0,
                simdi_iso=simdi_str,
                conn=c,
            )
            satirlar.append(_oturum_satiri(nabiz))

        if not isci:
            try:
                satirlar.append(limit_satiri(c, simdi_str))
            except Exception:  # noqa: BLE001  limit satırı brifi asla bozmasın
                pass

        ilgi = max(asgari_ilgi, 0.0)
        if isci:
            if konu_ipucu.strip():
                kayitlar = ilgili_hafiza(konu_ipucu.strip(), 3, max(ilgi, 0.5), tek_kelime_siniri, c)
                if kayitlar:
                    satirlar.append(f"HAFIZA ({konu_ipucu.strip()[:60]}):")
                    satirlar.extend(_hafiza_satirlari(kayitlar))
                    if gosterilen is not None:
                        gosterilen.extend(k["anahtar"] for k in kayitlar)
            return "\n".join(satirlar)

        # KULLANICIYI BEKLEYEN: tüm kulvarlar, liste sayıyla birebir tutarlı
        esik = (simdi_dt - timedelta(days=taze_gun)).isoformat(timespec="seconds") if taze_gun > 0 else ""

        def _taze_mi(zaman: str | None) -> bool:
            return not esik or (zaman or "") >= esik

        def _bayat_satiri(eskiler: list) -> str:
            parca = [
                f"#{e['id']} {(e['baslik'] or '')[:34]}{'…' if len(e['baslik'] or '') > 34 else ''} "
                f"({(e['guncelleme_zamani'] or '')[8:10]}.{(e['guncelleme_zamani'] or '')[5:7]})"
                for e in eskiler[:8]
            ]
            fazla = f" · +{len(eskiler) - 8}" if len(eskiler) > 8 else ""
            return (
                f"  - BAYAT ({taze_gun}+ gündür güncellenmedi; doğrulamadan gündeme GETİRME, bittiyse kapat): "
                + " · ".join(parca) + fazla
            )

        bekleyenler_hepsi = c.execute(
            """
            SELECT id, kulvar, oncelik, baslik, atanan_rol, guncelleme_zamani
            FROM is_kuyrugu
            WHERE durum = 'bekliyor_kullanici'
            ORDER BY CASE WHEN kulvar = 'para' THEN 0 ELSE 1 END ASC, oncelik ASC, id DESC
            """
        ).fetchall()
        bekleyenler = [b for b in bekleyenler_hepsi if _taze_mi(b["guncelleme_zamani"])]
        bekleyen_eski = [b for b in bekleyenler_hepsi if not _taze_mi(b["guncelleme_zamani"])]
        bekleyen_sayi = len(bekleyenler)
        tavan_not = " [TAVAN AŞILDI >3!]" if bekleyen_sayi > 3 else ""
        satirlar.append(f"KULLANICIYI BEKLEYEN (tüm kulvarlar): {bekleyen_sayi}/3{tavan_not}")
        for b in bekleyenler[:8]:
            satirlar.append(f"  - #{b['id']} [{b['kulvar']}|P{b['oncelik']}] {b['baslik']} ({b['atanan_rol']})")
        if bekleyen_sayi > 8:
            satirlar.append(f"  - (+{bekleyen_sayi - 8} iş daha: is_listele durum=bekliyor_kullanici)")
        if bekleyen_eski:
            satirlar.append(_bayat_satiri(bekleyen_eski))

        para_hepsi = c.execute(
            """
            SELECT id, oncelik, durum, baslik, atanan_rol, guncelleme_zamani
            FROM is_kuyrugu
            WHERE kulvar = 'para' AND durum NOT IN ('bitti', 'park', 'bekliyor_kullanici', 'konusulacak')
            ORDER BY oncelik ASC, id DESC
            """
        ).fetchall()
        para_isler = [p for p in para_hepsi if _taze_mi(p["guncelleme_zamani"])][:3]
        para_eski = [p for p in para_hepsi if not _taze_mi(p["guncelleme_zamani"])]
        satirlar.append("PARA KULVARI açık işler (ilk 3; kullanıcıyı bekleyenler yukarıda, burada tekrar edilmez):")
        if para_isler:
            for p in para_isler:
                satirlar.append(f"  - #{p['id']} [P{p['oncelik']}|{p['durum']}] {p['baslik']} ({p['atanan_rol']})")
        elif not para_eski:
            satirlar.append("  - (açık para işi yok)")
        if para_eski:
            satirlar.append(_bayat_satiri(para_eski))

        hazir_icerikler = c.execute(
            "SELECT id, kanal_kodu, baslik FROM icerik_hatti WHERE asama = 'yayina_hazir' ORDER BY id DESC LIMIT 3"
        ).fetchall()
        aktif_icerikler = c.execute(
            """
            SELECT id, kanal_kodu, asama, baslik
            FROM icerik_hatti
            WHERE asama NOT IN ('yayinlandi', 'yayina_hazir')
            ORDER BY guncelleme_zamani DESC, id DESC
            LIMIT 3
            """
        ).fetchall()
        aktif_kanal_sayisi = c.execute("SELECT COUNT(*) FROM kanallar WHERE durum = 'aktif'").fetchone()[0]
        satirlar.append(
            f"KANAL & İÇERİK BORUSU | Aktif kanal: {aktif_kanal_sayisi} | Yayına hazır: {len(hazir_icerikler)}"
        )
        for h in hazir_icerikler:
            satirlar.append(f"  - [HAZIR] #{h['id']} ({h['kanal_kodu']}) {h['baslik']}")
        for a in aktif_icerikler:
            satirlar.append(f"  - [{a['asama']}] #{a['id']} ({a['kanal_kodu']}) {a['baslik']}")
        if not hazir_icerikler and not aktif_icerikler:
            satirlar.append("  - (üretimde içerik yok)")

        oneri_hepsi = c.execute(
            """
            SELECT id, tur, baslik, olusturma_zamani
            FROM gozlem_ve_oneriler
            WHERE durum = 'izin_bekliyor'
            ORDER BY id DESC
            """
        ).fetchall()
        bekleyen_oneriler = [o for o in oneri_hepsi if _taze_mi(o["olusturma_zamani"])][:3]
        oneri_eski = [o for o in oneri_hepsi if not _taze_mi(o["olusturma_zamani"])]
        if oneri_eski and not bekleyen_oneriler:
            satirlar.append(
                f"İZİN BEKLEYEN GÖZLEM & ÖNERİLER: taze yok ({len(oneri_eski)} eski öneri bekliyor: "
                + " ".join(f"#{o['id']}" for o in oneri_eski[:8])
                + "; kendiliğinden önerme, kullanıcı sorarsa aç)"
            )
        elif bekleyen_oneriler:
            satirlar.append("İZİN BEKLEYEN GÖZLEM & ÖNERİLER (Uygun anda kullanıcıdan izin isteyip önerebilirsin):")
            for o in bekleyen_oneriler:
                satirlar.append(f"  - #{o['id']} [{o['tur']}] {o['baslik']}")
        else:
            satirlar.append("İZİN BEKLEYEN GÖZLEM & ÖNERİLER: yok")

        # UYARILAR (yalnız doluysa)
        uyari_satirlari: list[str] = list(uyarilar or [])
        tasnifsiz = tasnifsiz_listele(conn=c)
        if tasnifsiz:
            liste_metni = ", ".join(tasnifsiz[:8]) + (" ..." if len(tasnifsiz) > 8 else "")
            uyari_satirlari.append(f"{len(tasnifsiz)} kayıt konusuz (tasnifsiz): {liste_metni}")
        for d in dirilen_kayitlar(c):
            ile = f"{d['yerine_gecen']} ile " if d["yerine_gecen"] else ""
            uyari_satirlari.append(
                f"DİRİLEN KAYIT: {d['anahtar']} (şu tarihte {(d['arsiv_zamani'] or '')[:16]} {ile}ezilmişti; "
                "eski kodlu bir oturum yeniden yazdı; hafiza_ez ile indir ya da doğru konuyla yeniden yaz)"
            )
        def _eski_notu(toplam: int, taze: int) -> str:
            return f" ({taze} taze aşağıda; {toplam - taze} eski: sayı olarak, ayrıntı islenmemis_listele)" if esik and toplam > taze else ""

        n_isl, isl = islenmemis_bekleyenler(c, 5, dosya_haric="Gelen Kutusu.md", onek_haric=YAKALA_DOSYA_ONEKI)
        if esik and n_isl:
            n_isl_taze, isl = islenmemis_bekleyenler(c, 5, dosya_haric="Gelen Kutusu.md", onek_haric=YAKALA_DOSYA_ONEKI, en_eski=esik)
        else:
            n_isl_taze = n_isl
        if n_isl:
            uyari_satirlari.append(f"KARARLAR.md'de beyne işlenmemiş {n_isl} satır{_eski_notu(n_isl, n_isl_taze)}" + (":" if isl else ""))
            for s in isl:
                metin = s["metin"] if len(s["metin"]) <= 200 else s["metin"][:197] + "..."
                uyari_satirlari.append(f"    #{s['id']} {metin}")
        n_tel, tel = islenmemis_bekleyenler(c, 5, dosya="Gelen Kutusu.md")
        if esik and n_tel:
            # telefon notunda asıl tarih metnin başındadır "(gg.aa) ...": beyne geç girmiş eski not taze sayılmaz
            def _not_taze(m: str) -> bool:
                mm = re.match(r"\s*\((\d{2})\.(\d{2})", m or "")
                if not mm:
                    return True
                try:
                    d = simdi_dt.replace(month=int(mm.group(2)), day=int(mm.group(1)))
                except ValueError:
                    return True
                if d > simdi_dt + timedelta(days=1):
                    d = d.replace(year=d.year - 1)
                return d >= simdi_dt - timedelta(days=taze_gun + 1)

            _n, tel_aday = islenmemis_bekleyenler(c, 40, dosya="Gelen Kutusu.md", en_eski=esik)
            tel_aday = [s for s in tel_aday if _not_taze(s["metin"])]
            n_tel_taze, tel = len(tel_aday), tel_aday[:5]
        else:
            n_tel_taze = n_tel
        if n_tel:
            uyari_satirlari.append(
                f"işlenmemiş {n_tel} telefon notu{_eski_notu(n_tel, n_tel_taze)} "
                "(Gelen Kutusu; karar ise hafiza_yaz kanit=islenmemis:<id>, değilse islenmemis_gec)" + (":" if tel else "")
            )
            for s in tel:
                metin = s["metin"] if len(s["metin"]) <= 200 else s["metin"][:197] + "..."
                uyari_satirlari.append(f"    #{s['id']} {metin}")
        n_yak, yak = islenmemis_bekleyenler(c, 4, onek=YAKALA_DOSYA_ONEKI)
        if esik and n_yak:
            n_yak_taze, yak = islenmemis_bekleyenler(c, 4, onek=YAKALA_DOSYA_ONEKI, en_eski=esik)
        else:
            n_yak_taze = n_yak
        if n_yak:
            uyari_satirlari.append(
                f"Yakala'dan (Ctrl+Alt+B) beyne işlenmemiş {n_yak} kart{_eski_notu(n_yak, n_yak_taze)} (fikir/karar ise hafiza_yaz kanit=islenmemis:<id>, değilse islenmemis_gec):"
            )
            for y_ in yak:
                m_ = y_["metin"] if len(y_["metin"]) <= 160 else y_["metin"][:157] + "..."
                uyari_satirlari.append(f"    #{y_['id']} {m_}")
        dolanlar = c.execute(
            "SELECT anahtar, konu FROM hafiza_arsiv WHERE arsiv_turu = 'suresi_doldu' AND geri_alindi = 0 "
            "AND arsiv_zamani >= ? ORDER BY id DESC LIMIT 5",
            ((simdi_dt - timedelta(hours=24)).isoformat(timespec="seconds"),),
        ).fetchall()
        if dolanlar:
            uyari_satirlari.append(
                "süresi dolup arşive inen karar: "
                + ", ".join(f"{d['anahtar']} ({d['konu'] or 'konusuz'})" for d in dolanlar)
            )
        uyari_satirlari.extend(_saglik_uyarilari(c, simdi_str))
        if uyari_satirlari:
            satirlar.append("UYARILAR:")
            satirlar.extend(f"  ! {u}" if not u.startswith(" ") else u for u in uyari_satirlari)

        cekirdek_kayitlar = _cekirdek_kartlari(c, simdi_str)
        cekirdek_anahtarlar = {k["anahtar"] for k in cekirdek_kayitlar}
        if cekirdek_kayitlar:
            satirlar.append("ÇEKİRDEK:")
            satirlar.extend(_cekirdek_satirlari(cekirdek_kayitlar))
            if gosterilen is not None:
                gosterilen.extend(k["anahtar"] for k in cekirdek_kayitlar)
        if konu_ipucu.strip():
            hafiza_kayitlari = [
                k
                for k in ilgili_hafiza(konu_ipucu.strip(), 5 + len(cekirdek_anahtarlar), ilgi, tek_kelime_siniri, c)
                if k["anahtar"] not in cekirdek_anahtarlar
            ][:5]
            satirlar.append(f"HAFIZA ({konu_ipucu.strip()[:80]}):")
        else:
            hafiza_kayitlari = [
                k for k in _cekirdek_hafiza(c, simdi_str, 5 + len(cekirdek_anahtarlar)) if k["anahtar"] not in cekirdek_anahtarlar
            ][:5]
            satirlar.append("ÇEKİRDEK HAFIZA:")

        if hafiza_kayitlari:
            satirlar.extend(_hafiza_satirlari(hafiza_kayitlari))
            if gosterilen is not None and konu_ipucu.strip():
                gosterilen.extend(k["anahtar"] for k in hafiza_kayitlari)
        else:
            satirlar.append("  - (eşleşen hafıza kaydı yok)")

    return "\n".join(satirlar)


def konu_birlestir(
    kaynak_konular: list[str] | str,
    hedef_konu: str,
    neden: str = "",
    kaynak_model: str = "sistem",
    db_path: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> dict:
    """Parçalanmış konuları (`kaynak_konular`) tek atomik işlemde `hedef_konu` altında toplar.

    Canlı `hafiza` kayıtlarının ve ilgili `hukum_gunlugu` satırlarının `konu` alanını günceller;
    içerikleri veya `guncelleme_zamani`'nı bozmaz, taşınan her anahtar için `hafiza_arsiv`'e `konu_tasindi`
    notu bırakmaz (canlı satır ezilmediği için). Döndürdüğü sözlük taşınan anahtarları listeler.
    """
    hedef_t = _konu_norm(hedef_konu)
    if not hedef_t or hedef_t == "tasnifsiz":
        raise ValueError("hedef_konu geçerli bir konu adı olmalıdır")
    kaynak_l = [_konu_norm(k) for k in _anahtar_listesi(kaynak_konular)]
    kaynak_l = [k for k in kaynak_l if k and k != hedef_t]
    if not kaynak_l:
        return {"durum": "degisiklik_yok", "hedef_konu": hedef_t, "tasinanlar": []}

    yer_tutucu = ",".join("?" for _ in kaynak_l)
    with _baglanti(db_path, conn) as c:
        with _yazma_tx(c):
            satirlar = c.execute(
                f"SELECT id, anahtar, konu FROM hafiza WHERE konu IN ({yer_tutucu}) ORDER BY id",
                tuple(kaynak_l),
            ).fetchall()
            if not satirlar:
                return {"durum": "degisiklik_yok", "hedef_konu": hedef_t, "tasinanlar": []}
            c.execute(
                f"UPDATE hafiza SET konu = ? WHERE konu IN ({yer_tutucu})",
                (hedef_t, *kaynak_l),
            )
            c.execute(
                f"UPDATE hukum_gunlugu SET konu = ? WHERE konu IN ({yer_tutucu})",
                (hedef_t, *kaynak_l),
            )
            return {
                "durum": "birlestirildi",
                "hedef_konu": hedef_t,
                "kaynak_konular": kaynak_l,
                "neden": neden,
                "kaynak_model": kaynak_model,
                "tasinanlar": [{"anahtar": r["anahtar"], "eski_konu": r["konu"]} for r in satirlar],
            }


def oturum_yazimlari(
    oturum_id: str = "",
    son_saat: int = 24,
    limit: int = 50,
    db_path: str | None = None,
    conn: sqlite3.Connection | None = None,
    simdi_iso: str = "",
) -> dict:
    """Salt-okur oturum yazım özeti ve geri alma önizlemesi.

    Hiçbir veriyi değiştirmez. Verilen `oturum_id`'nin (boşsa son `son_saat` saatteki tüm oturumların)
    canlıya yazdığı kayıtları ve arşive indirdiği eski sürümleri listeler; her işlem için geri alma komutu önerir.
    """
    oturum_t = (oturum_id or "").strip()
    lim = max(1, min(int(limit or 50), 200))
    simdi_dt = _iso_coz(_simdi_iso(simdi_iso))
    sinir = (simdi_dt - timedelta(hours=max(1, int(son_saat or 24)))).isoformat(timespec="seconds")

    with _baglanti(db_path, conn) as c:
        if oturum_t:
            canli_satirlar = c.execute(
                """
                SELECT id, anahtar, kategori, konu, kaynak_model, kaynak_oturum_id, kaynak_ortam, guncelleme_zamani, icerik
                FROM hafiza
                WHERE COALESCE(katman, 'kayit') = 'kayit' AND kaynak_oturum_id = ?
                ORDER BY guncelleme_zamani DESC, id DESC LIMIT ?
                """,
                (oturum_t, lim),
            ).fetchall()
        else:
            canli_satirlar = c.execute(
                """
                SELECT id, anahtar, kategori, konu, kaynak_model, kaynak_oturum_id, kaynak_ortam, guncelleme_zamani, icerik
                FROM hafiza
                WHERE COALESCE(katman, 'kayit') = 'kayit' AND anahtar NOT LIKE 'limit.%' AND guncelleme_zamani >= ?
                ORDER BY guncelleme_zamani DESC, id DESC LIMIT ?
                """,
                (sinir, lim),
            ).fetchall()

        canli_anahtarlar = [r["anahtar"] for r in canli_satirlar]
        canli_kume = set(canli_anahtarlar)
        arsiv_eslesme: dict[str, list[dict]] = {}
        if canli_anahtarlar:
            yt = ",".join("?" for _ in canli_anahtarlar)
            if oturum_t:
                arsiv_satirlari = c.execute(
                    f"""
                    SELECT id, anahtar, konu, arsiv_turu, yerine_gecen, arsiv_zamani, degistiren_model,
                           COALESCE(geri_alindi, 0) AS geri_alindi, eski_icerik
                    FROM hafiza_arsiv
                    WHERE (anahtar IN ({yt}) OR yerine_gecen IN ({yt}))
                    ORDER BY id DESC LIMIT ?
                    """,
                    (*canli_anahtarlar, *canli_anahtarlar, lim * 3),
                ).fetchall()
            else:
                arsiv_satirlari = c.execute(
                    f"""
                    SELECT id, anahtar, konu, arsiv_turu, yerine_gecen, arsiv_zamani, degistiren_model,
                           COALESCE(geri_alindi, 0) AS geri_alindi, eski_icerik
                    FROM hafiza_arsiv
                    WHERE (anahtar IN ({yt}) OR yerine_gecen IN ({yt})) AND arsiv_zamani >= ?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (*canli_anahtarlar, *canli_anahtarlar, sinir, lim * 2),
                ).fetchall()
            for a in arsiv_satirlari:
                hedef = a["yerine_gecen"] if a["yerine_gecen"] in canli_kume else a["anahtar"]
                eski_ozet = (a["eski_icerik"] or "")[:140]
                if _gizli_veri_turu(eski_ozet):
                    eski_ozet = "[gizli veri maskelendi]"
                arsiv_eslesme.setdefault(hedef, []).append(
                    {
                        "arsiv_id": int(a["id"]),
                        "anahtar": a["anahtar"],
                        "yerine_gecen": a["yerine_gecen"] or "",
                        "arsiv_turu": a["arsiv_turu"],
                        "arsiv_zamani": a["arsiv_zamani"],
                        "geri_alindi": bool(a["geri_alindi"]),
                        "eski_ozet": eski_ozet,
                    }
                )

        yazimlar: list[dict] = []
        geri_alma_plani: list[dict] = []
        for r in canli_satirlar:
            anahtar = r["anahtar"]
            iliskili_arsiv = arsiv_eslesme.get(anahtar, [])
            ozet = (r["icerik"] or "")[:160]
            if _gizli_veri_turu(ozet):
                ozet = "[gizli veri maskelendi]"
            yazimlar.append(
                {
                    "anahtar": anahtar,
                    "konu": r["konu"] or "",
                    "kategori": r["kategori"],
                    "kaynak_oturum_id": r["kaynak_oturum_id"] or "",
                    "kaynak_model": r["kaynak_model"] or "",
                    "zaman": r["guncelleme_zamani"],
                    "ozet": ozet,
                    "etkilenen_arsiv": iliskili_arsiv,
                }
            )
            aktif_arsiv = [x for x in iliskili_arsiv if not x["geri_alindi"]]
            guncellenenler = [x for x in aktif_arsiv if x["anahtar"] == anahtar and x["arsiv_turu"] == "guncellendi"]
            ezilen_baskalar = [
                x
                for x in aktif_arsiv
                if x["arsiv_turu"] == "ezildi" and x["yerine_gecen"] == anahtar and x["anahtar"] != anahtar
            ]
            adimlar: list[str] = []
            islem_turu = "yeni_kaydi_indir"
            if guncellenenler:
                # Anahtar güncellendi: önce şimdiki sürümü indir, sonra bir önceki sürümü geri al
                son_onceki = guncellenenler[0]
                islem_turu = "once_ez_sonra_geri_al"
                adimlar.append(f"hafiza_ez(anahtarlar=['{anahtar}'], neden='oturum geri alma')")
                adimlar.append(f"hafiza_geri_al(arsiv_id={son_onceki['arsiv_id']})")
                for ez in ezilen_baskalar:
                    adimlar.append(f"hafiza_geri_al(arsiv_id={ez['arsiv_id']}, ezeni_ez=False)")
            elif ezilen_baskalar:
                # Yeni bir anahtarla eski başka kayıt(lar) ezildi: ilkinde ezeni_ez=True ile yeni anahtarı da indir
                islem_turu = "ezeni_ezerek_geri_al"
                for idx, ez in enumerate(ezilen_baskalar):
                    bayrak = "True" if idx == 0 else "False"
                    adimlar.append(f"hafiza_geri_al(arsiv_id={ez['arsiv_id']}, ezeni_ez={bayrak})")
            else:
                adimlar.append(f"hafiza_ez(anahtarlar=['{anahtar}'], neden='oturum geri alma')")
            geri_alma_plani.append({"anahtar": anahtar, "islem": islem_turu, "adimlar": adimlar})

    return {
        "filtre_oturum_id": oturum_t or "(tumu)",
        "son_saat": int(son_saat or 24),
        "yazim_sayisi": len(yazimlar),
        "yazimlar": yazimlar,
        "geri_alma_onizleme": geri_alma_plani,
        "not": "Önizleme hiçbir kaydı değiştirmez; geri almak için adımları açıkça uygula.",
    }
