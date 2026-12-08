"""Merkez Beyin 'Rüya' oturum dökümü tarayıcısı (beyin.db karşılaştırıcısı).

Saf Python 3.11 stdlib: model çağırmaz, ağa çıkmaz, `.claude` veya canlı `beyin.db` içine HİÇBİR ŞEY YAZMAZ.

Ne yapar:
1. Seçilen oturum dökümü klasöründeki (`.jsonl` — hem Claude Code hem Antigravity biçimi desteklenir) son rüya izinden
   sonraki kullanıcı mesajlarını ve asistan metin cevaplarını çıkarır.
2. Symlink ve Windows reparse/junction noktalarını `lstat` ile reddeder/atlar (`atlanan_baglanti`).
3. Araç çıktılarını, kanca enjeksiyonlarını (`MERKEZ BEYİN`, `<system-reminder>`, `<SYSTEM_MESSAGE>`), alt ajan
   (`isSidechain`) ve sıkıştırma (`isCompactSummary`) satırlarını atlar; API anahtarlarını, şifre kalıplarını ve
   anahtar/şifre/kod bağlamlı değerleri ve 13-19 haneli kart benzeri sayıları `[gizlendi]` olarak maskeler.
4. Canlı `beyin.db` (`mode=ro`) ile karşılaştırıp:
   - Sohbette söylenip beyne girmemiş olabilecek **Unutulmuş Karar Adaylarını**,
   - En az 2 ayrı oturumda tekrar eden **Düzeltme / Kural Adaylarını**
   `merkez-beyin/ruya/` altında tarihli inceleme raporuna (`YYYY-MM-DD-<ad>.md`) yazar.
5. İz dosyası (`merkez-beyin/ruya/durum/<ad>-<hash>.json`) tarama sırasında İLERLEMEZ; yalnız `--kapat` ile
   dosya kilidi + `tempfile` + `fsync` + `os.replace` ile atomik güncellenir (`--temizle` vazgeçmedir).

Kullanım:
  python -X utf8 ruya.py --listele [--kok YOL]
  python -X utf8 ruya.py --tara <proje_klasor_adi_veya_yol> [--db beyin.db] [--gun 7]
  python -X utf8 ruya.py --kapat <kosu_isaret_veya_ozet_yolu>
  python -X utf8 ruya.py --temizle <kosu_isaret_veya_ozet_yolu>
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import tempfile

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if BU_KLASOR not in sys.path:
    sys.path.insert(0, BU_KLASOR)

import db  # noqa: E402

ISTANBUL_TZ = timezone(timedelta(hours=3))
VARSAYILAN_RUYA_DIZINI = os.path.join(BU_KLASOR, "ruya")
ILK_KAPSAM_GUN = 7

GIZLI_KALIP = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|AIza[0-9A-Za-z_-]{30,}|AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9-]{10,}"
    r"|(?:şifre|sifre|parola|password|secret|api[_-]?key)\s*[:=]\s*\S+"
    r"|\b(?:\d[ -]?){13,19}\b"
    r"|\b(?:do[ğg]rulama\s+kodu|kod|code|otp)\s*[:=]?\s*\d{4,8}\b)",
    re.IGNORECASE,
)
ETIKET_SIL = re.compile(
    r"<(system-reminder|SYSTEM_MESSAGE|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|"
    r"ide_[a-z_]+|command-[a-z-]+|local-command-[a-z]+)>.*?</\1>",
    re.DOTALL | re.IGNORECASE,
)
USER_REQ_AC = re.compile(r"</?USER_REQUEST>", re.IGNORECASE)
HOOK_ONEKLERI = (
    "stop hook",
    "pretooluse",
    "posttooluse",
    "userpromptsubmit",
    "sessionstart",
    "notification hook",
    "merkez beyin |",
    "merkez beyin ilgili",
    "merkez beyin canli",
    "merkez beyin yeni uyarilar",
    "the following is a <system_message>",
)
BRIF_SATIR_ONEKLERI = (
    "blok:",
    "oturum [",
    "limit:",
    "kullanici'i bekleyen",
    "para kulvari",
    "kanal & icerik",
    "izin bekleyen",
    "uyarilar:",
    "cekirdek:",
    "cekirdek hafiza:",
    "hafiza (",
    "kararlar.md'ye yeni",
)

# Net karar: "*" ile başlayan satır ya da açık karar sözü. "olsun/kalsın/yapalım" yalnız
# kısa mesajda ve satır sonunda sayılır (laf arası "neyse olsun" karar değildir).
KARAR_SINYALI = re.compile(
    r"(^[ \t]*\*[ \t]+\S|\b(?:karar(?:ım|im|ımız|imiz)?|bundan\s+sonra|onaylıyorum|onayliyorum|"
    r"iptal|yasak|kalıcı|kalici|ertelendi|reddedildi)\b)",
    re.IGNORECASE | re.MULTILINE,
)
KARAR_ZAYIF = re.compile(
    r"\b(?:olsun|kalsın|kalsin|yapalım|yapalim|yapmayalım|yapmayalim)[ \t]*[.!]*[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
KARAR_DOLGU = re.compile(r"\b(?:neyse|haberin|bakalım|bakalim|fark\s*etmez|bu\s+da)\b", re.IGNORECASE)


def _net_karar_mi(tam: str) -> bool:
    if KARAR_SINYALI.search(tam):
        return True
    return len(tam) <= 160 and bool(KARAR_ZAYIF.search(tam)) and not KARAR_DOLGU.search(tam)


DUZELTME_SINYALI = re.compile(
    r"\b(?:robotsu|slayt|yapma|sorma|istemiyorum|yanlış|yanlis|bozuk|kötü|kotu|"
    r"saçma|sacma|tekrar\s+etme|bir\s+daha|böyle\s+olmasın|boyle\s+olmasin|düzelt|duzelt)\b",
    re.IGNORECASE,
)


def _duz_dosya_mi(yol: Path) -> bool:
    """Symlink veya Windows reparse/junction noktası olmayan düz dosya mı?"""
    try:
        st = yol.lstat()
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode):
        return False
    if getattr(st, "st_reparse_tag", 0):
        return False
    return True


def _duz_klasor_mu(yol: Path) -> bool:
    try:
        st = yol.lstat()
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode):
        return False
    if getattr(st, "st_reparse_tag", 0):
        return False
    return True


def metin_temizle(ham: str) -> str:
    """Sistem etiketlerini, çok satırlı Merkez Beyin briflerini soyar ve hassas kalıpları `[gizlendi]` ile maskeler."""
    t = ETIKET_SIL.sub(" ", ham or "")
    t = USER_REQ_AC.sub(" ", t)
    t = GIZLI_KALIP.sub("[gizlendi]", t)
    satirlar = []
    brif_icinde = False
    for s in t.splitlines():
        st = s.strip()
        if not st:
            brif_icinde = False
            continue
        kucuk = db._tr_katla(st)
        if any(kucuk.startswith(onek) for onek in HOOK_ONEKLERI) or any(kucuk.startswith(b) for b in BRIF_SATIR_ONEKLERI):
            brif_icinde = True
            continue
        if brif_icinde and (s.startswith("  ") or st.startswith(("-", "*", "!", "#"))):
            continue
        brif_icinde = False
        satirlar.append(st)
    birlesik = " ".join(satirlar).strip()
    if birlesik.startswith("<") and birlesik.endswith(">"):
        return ""
    return birlesik


def _icerik_metni_cikar(icerik) -> str:
    if isinstance(icerik, str):
        return icerik
    if isinstance(icerik, list):
        parcalar = []
        for blok in icerik:
            if isinstance(blok, dict) and blok.get("type") == "text":
                parcalar.append(str(blok.get("text") or ""))
        return "\n".join(parcalar)
    return ""


def _zaman_coz(deger: str) -> datetime | None:
    t = (deger or "").strip()
    if not t:
        return None
    try:
        dt = datetime.fromisoformat(t[:-1] + "+00:00" if t.endswith("Z") else t)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ISTANBUL_TZ)
        return dt.astimezone(ISTANBUL_TZ)
    except ValueError:
        return None


def jsonl_oturum_oku(
    dosya_yolu: Path,
    baslangic_dt: datetime,
    kullanici_sinir: int = 600,
    asistan_sinir: int = 220,
) -> list[dict]:
    """Tek bir `.jsonl` oturum dökümünden temizlenmiş kullanıcı/asistan mesajlarını çıkarır."""
    kayitlar: list[dict] = []
    kullanici_goruldu = False
    oturum_id = dosya_yolu.stem[:12]

    try:
        with open(dosya_yolu, "r", encoding="utf-8", errors="replace") as f:
            for satir in f:
                s = satir.strip()
                if not s:
                    continue
                try:
                    d = json.loads(s)
                except ValueError:
                    continue
                if not isinstance(d, dict):
                    continue
                if d.get("isSidechain") or d.get("isMeta") or d.get("isCompactSummary"):
                    continue

                tur = d.get("type")
                rol = ""
                ham_metin = ""
                zaman_str = str(d.get("timestamp") or d.get("createdAt") or "")

                if tur in ("user", "assistant"):
                    rol = tur
                    msg = d.get("message")
                    if isinstance(msg, dict):
                        ham_metin = _icerik_metni_cikar(msg.get("content"))
                    elif isinstance(d.get("content"), (str, list)):
                        ham_metin = _icerik_metni_cikar(d.get("content"))
                elif tur in ("USER_INPUT", "MODEL_RESPONSE"):
                    if tur == "USER_INPUT" and d.get("source") not in (None, "", "USER_EXPLICIT"):
                        continue
                    rol = "user" if tur == "USER_INPUT" else "assistant"
                    ham_metin = str(d.get("text") or d.get("content") or "")
                else:
                    continue

                dt = _zaman_coz(zaman_str)
                if dt is None or dt <= baslangic_dt:
                    continue

                temiz = metin_temizle(ham_metin)
                if not temiz:
                    continue
                kucuk = db._tr_katla(temiz)
                if any(kucuk.startswith(onek) for onek in HOOK_ONEKLERI):
                    continue
                # İşçi otomatik açılış istemlerini atla
                if rol == "user" and ("sessiz isci" in kucuk[:160] or temiz.startswith("Background (from the session")):
                    continue

                if rol == "user":
                    kullanici_goruldu = True

                sinir = kullanici_sinir if rol == "user" else asistan_sinir
                kesik = temiz if len(temiz) <= sinir else temiz[: sinir - 3] + "..."
                kayitlar.append(
                    {
                        "oturum": oturum_id,
                        "rol": rol,
                        "zaman": dt.isoformat(timespec="seconds"),
                        "metin": kesik,
                        "tam_metin": temiz[:1200],
                    }
                )
    except OSError:
        return []

    return kayitlar if kullanici_goruldu else []


def _iz_dosya_yolu(ruya_dizini: str, proje_kimlik: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", proje_kimlik).strip("-")[-40:] or "proje"
    ozet = hashlib.sha256(proje_kimlik.encode("utf-8")).hexdigest()[:12]
    durum_dizin = os.path.join(ruya_dizini, "durum")
    os.makedirs(durum_dizin, exist_ok=True)
    return os.path.join(durum_dizin, f"{slug}-{ozet}.json")


@contextmanager
def _dosya_kilidi(kilit_yolu: str):
    os.makedirs(os.path.dirname(os.path.abspath(kilit_yolu)), exist_ok=True)
    f = open(kilit_yolu, "a+b")
    try:
        f.seek(0)
        if f.tell() == 0 and os.path.getsize(kilit_yolu) == 0:
            f.write(b"0")
            f.flush()
        f.seek(0)
        if os.name == "nt":
            import msvcrt  # noqa: PLC0415

            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl  # noqa: PLC0415

            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            f.seek(0)
            if os.name == "nt":
                import msvcrt  # noqa: PLC0415

                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl  # noqa: PLC0415

                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        f.close()


def _atomik_json_yaz(hedef_yol: str, veri: dict) -> None:
    klasor = os.path.dirname(os.path.abspath(hedef_yol))
    os.makedirs(klasor, exist_ok=True)
    fd, gecici = tempfile.mkstemp(prefix=".ruya-", suffix=".json", dir=klasor)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(veri, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(gecici, hedef_yol)
    finally:
        if os.path.exists(gecici):
            try:
                os.unlink(gecici)
            except OSError:
                pass


def _beyinde_karsiligi_var_mi(metin: str, canli_kok_kumeleri: list[tuple[str, str, set[str]]]) -> tuple[float, str]:
    """Mesajın canlı beyin kayıtlarıyla en yüksek kök örtüşme oranını döndürür."""
    hedef = db._harfli_kokler(metin)
    if len(hedef) < 3 or not canli_kok_kumeleri:
        return 0.0, ""
    en_iyi = (0.0, "")
    for anahtar, _konu, kume in canli_kok_kumeleri:
        ortak = hedef & kume
        if len(ortak) < 2:
            continue
        oran = len(ortak) / max(min(len(hedef), 8), 1)
        if oran > en_iyi[0]:
            en_iyi = (oran, anahtar)
    return round(en_iyi[0], 2), en_iyi[1]


def adaylari_cikar(mesajlar: list[dict], db_yolu: str | None = None) -> dict:
    """Kullanıcı mesajlarından beyne girmemiş karar adaylarını ve >=2 oturumda tekrar eden düzeltmeleri bulur."""
    canli_kumeler: list[tuple[str, str, set[str]]] = []
    if db_yolu and os.path.isfile(db_yolu):
        uri = Path(os.path.abspath(db_yolu)).as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        try:
            bugun = datetime.now(ISTANBUL_TZ).date().isoformat()
            for r in conn.execute(
                f"SELECT anahtar, konu, icerik FROM hafiza WHERE COALESCE(katman, 'kayit') = 'kayit' AND {db._GECERLI_SQL}",
                (bugun,),
            ):
                canli_kumeler.append(
                    (r["anahtar"], r["konu"] or "", db._harfli_kokler(f"{r['icerik']} {r['anahtar']} {r['konu'] or ''}"))
                )
        finally:
            conn.close()

    unutulan_kararlar: list[dict] = []
    duzeltme_gruplari: dict[str, list[dict]] = {}
    gorulen_karar_imza: set[str] = set()

    for m in mesajlar:
        if m["rol"] != "user":
            continue
        tam = m.get("tam_metin") or m["metin"]
        kokler = db._harfli_kokler(tam)
        if len(kokler) < 3:
            continue

        # 1) Karar adayı kontrolü
        if _net_karar_mi(tam) and "?" not in tam[:120]:
            imza = "-".join(sorted(kokler)[:6])
            if imza not in gorulen_karar_imza:
                gorulen_karar_imza.add(imza)
                oran, yakin_anahtar = _beyinde_karsiligi_var_mi(tam, canli_kumeler)
                if oran < 0.55:
                    unutulan_kararlar.append(
                        {
                            "oturum": m["oturum"],
                            "zaman": m["zaman"],
                            "alinti": m["metin"],
                            "en_yakin_anahtar": yakin_anahtar,
                            "ortusme": oran,
                        }
                    )

        # 2) Düzeltme / kural adayı (en az 2 ayrı oturumda aynı düzeltme sinyali + ortak kök)
        es = DUZELTME_SINYALI.search(tam) if len(tam) <= 220 else None
        if es:
            etiket = db._tr_katla(es.group(0))
            duzeltme_gruplari.setdefault(etiket, []).append(
                {"oturum": m["oturum"], "zaman": m["zaman"], "alinti": m["metin"]}
            )

    kural_adaylari: list[dict] = []
    for etiket, ornekler in sorted(duzeltme_gruplari.items()):
        farkli_oturumlar = {o["oturum"] for o in ornekler}
        if len(farkli_oturumlar) >= 2:
            kural_adaylari.append(
                {
                    "kalip": etiket,
                    "oturum_sayisi": len(farkli_oturumlar),
                    "ornekler": ornekler[:4],
                }
            )

    return {
        "unutulan_karar_adaylari": unutulan_kararlar[:20],
        "kural_adaylari": kural_adaylari[:15],
    }


def tara(
    kaynak_klasor: str,
    db_yolu: str | None = None,
    ruya_dizini: str = VARSAYILAN_RUYA_DIZINI,
    gun: int = ILK_KAPSAM_GUN,
    since_iso: str = "",
) -> dict:
    """Seçilen döküm klasörünü salt-okur tarar, geçici özet ve inceleme notu üretir; izi ilerletmez."""
    kaynak = Path(os.path.abspath(kaynak_klasor))
    if not _duz_klasor_mu(kaynak):
        raise ValueError(f"Geçersiz veya bağlantı (symlink/reparse) klasör reddedildi: {kaynak}")

    os.makedirs(ruya_dizini, exist_ok=True)
    proje_kimlik = str(kaynak)
    iz_yolu = _iz_dosya_yolu(ruya_dizini, proje_kimlik)

    simdi = datetime.now(ISTANBUL_TZ)
    kaynak_turu = "ilk"
    if since_iso.strip():
        baslangic_dt = _zaman_coz(since_iso)
        if baslangic_dt is None:
            raise ValueError(f"Geçersiz --since tarihi: {since_iso}")
        kaynak_turu = "manuel"
    elif os.path.isfile(iz_yolu):
        try:
            with open(iz_yolu, "r", encoding="utf-8") as f:
                iz = json.load(f)
            baslangic_dt = _zaman_coz(str(iz.get("son_zaman") or "")) or (simdi - timedelta(days=gun))
            kaynak_turu = "iz"
        except Exception:  # noqa: BLE001
            baslangic_dt = simdi - timedelta(days=gun)
    else:
        baslangic_dt = simdi - timedelta(days=gun)

    atlanan_baglanti = 0
    tum_mesajlar: list[dict] = []
    okunan_oturum = 0

    for giris in sorted(kaynak.iterdir()):
        if giris.suffix.lower() != ".jsonl":
            continue
        if not _duz_dosya_mi(giris):
            atlanan_baglanti += 1
            continue
        try:
            if giris.stat().st_mtime < baslangic_dt.timestamp() - 60:
                continue
        except OSError:
            continue
        m_list = jsonl_oturum_oku(giris, baslangic_dt)
        if m_list:
            okunan_oturum += 1
            tum_mesajlar.extend(m_list)

    tum_mesajlar.sort(key=lambda x: x["zaman"])
    adaylar = adaylari_cikar(tum_mesajlar, db_yolu=db_yolu or db._varsayilan_db_yolu())

    son_zaman = tum_mesajlar[-1]["zaman"] if tum_mesajlar else simdi.isoformat(timespec="seconds")
    son_oturum = tum_mesajlar[-1]["oturum"] if tum_mesajlar else ""

    # Geçici koşu klasörü
    kosu_dizin = tempfile.mkdtemp(prefix="merkez-ruya-")
    st_kosu = os.stat(kosu_dizin)
    ozet_yolu = os.path.join(kosu_dizin, "ruya-ozet.md")
    isaret_yolu = os.path.join(kosu_dizin, ".ruya-kosu.json")

    ozet_satirlari = [
        f"# Rüya Oturum Özeti ({simdi.date().isoformat()})",
        f"- Kaynak: `{proje_kimlik}` ({kaynak_turu}, başlangıç `{baslangic_dt.isoformat(timespec='seconds')}`)",
        f"- Okunan oturum: {okunan_oturum} | Mesaj: {len(tum_mesajlar)} | Atlanan bağlantı: {atlanan_baglanti}",
        "",
    ]
    for m in tum_mesajlar:
        ozet_satirlari.append(f"[{m['zaman']}] ({m['oturum']}) {m['rol'].upper()}: {m['metin']}")
    ozet_metin = "\n".join(ozet_satirlari) + "\n"
    with open(ozet_yolu, "w", encoding="utf-8") as f:
        f.write(ozet_metin)

    rapor_satir = [
        f"# Rüya İnceleme Notu — {simdi.strftime('%Y-%m-%d %H:%M')}",
        f"Kapsam: `{baslangic_dt.isoformat(timespec='seconds')}` sonrası, {okunan_oturum} oturum, {len(tum_mesajlar)} mesaj.",
        "",
        "> Onaysız hiçbir kayıt değiştirilmedi. Uygun maddeleri `hafiza_yaz` ile işle, işin bitince `--kapat` çalıştır.",
        "",
        f"## 1. Beyne Girmemiş Olabilecek Karar Adayları ({len(adaylar['unutulan_karar_adaylari'])})",
    ]
    if adaylar["unutulan_karar_adaylari"]:
        for idx, k in enumerate(adaylar["unutulan_karar_adaylari"], 1):
            yakin = f" (en yakın canlı kart: `{k['en_yakin_anahtar']}`, örtüşme {k['ortusme']})" if k["en_yakin_anahtar"] else ""
            rapor_satir.append(f"{idx}. `[{k['zaman']}]` (`{k['oturum']}`): \"{k['alinti']}\"{yakin}")
    else:
        rapor_satir.append("- (aday bulunmadı)")

    rapor_satir.append("")
    rapor_satir.append(f"## 2. İki veya Daha Çok Oturumda Tekrar Eden Düzeltmeler ({len(adaylar['kural_adaylari'])})")
    if adaylar["kural_adaylari"]:
        for idx, ka in enumerate(adaylar["kural_adaylari"], 1):
            rapor_satir.append(f"### {idx}. Kalıp: `{ka['kalip']}` ({ka['oturum_sayisi']} ayrı oturum)")
            for o in ka["ornekler"]:
                rapor_satir.append(f"- `[{o['zaman']}]` (`{o['oturum']}`): \"{o['alinti']}\"")
    else:
        rapor_satir.append("- (tekrar eden düzeltme bulunmadı)")

    # İnceleme raporu (ruya_dizini içinde, atomik O_EXCL / 'x' modu ile açılır)
    kisa_ad = re.sub(r"[^a-zA-Z0-9_-]+", "-", kaynak.name).strip("-")[-24:] or "oturumlar"
    baz_ad = f"{simdi.date().isoformat()}-{kisa_ad}"
    rapor_metin = "\n".join(rapor_satir) + "\n"
    sayac = 1
    while True:
        aday_ad = f"{baz_ad}.md" if sayac == 1 else f"{baz_ad}-{sayac}.md"
        rapor_yolu = os.path.join(ruya_dizini, aday_ad)
        try:
            with open(rapor_yolu, "x", encoding="utf-8") as f:
                f.write(rapor_metin)
            break
        except FileExistsError:
            sayac += 1

    isaret = {
        "proje_kimlik": proje_kimlik,
        "ruya_dizini": os.path.abspath(ruya_dizini),
        "iz_yolu": iz_yolu,
        "rapor_yolu": rapor_yolu,
        "ozet_yolu": ozet_yolu,
        "aday_son_zaman": son_zaman,
        "aday_son_oturum": son_oturum,
        "klasor_kimlik": [st_kosu.st_dev, st_kosu.st_ino],
    }
    with open(isaret_yolu, "w", encoding="utf-8") as f:
        json.dump(isaret, f, ensure_ascii=False, indent=2)

    return {
        "durum": "tarandi",
        "kaynak_turu": kaynak_turu,
        "baslangic": baslangic_dt.isoformat(timespec="seconds"),
        "okunan_oturum": okunan_oturum,
        "mesaj_sayisi": len(tum_mesajlar),
        "ozet_karakter": len(ozet_metin),
        "atlanan_baglanti": atlanan_baglanti,
        "unutulan_karar_sayisi": len(adaylar["unutulan_karar_adaylari"]),
        "kural_adayi_sayisi": len(adaylar["kural_adaylari"]),
        "ozet_yolu": ozet_yolu,
        "isaret_yolu": isaret_yolu,
        "rapor_yolu": rapor_yolu,
    }


def _kosu_coz(yol: str) -> tuple[str, dict]:
    p = os.path.abspath(yol)
    kosu_dizin = p if os.path.isdir(p) else os.path.dirname(p)
    isaret_yolu = os.path.join(kosu_dizin, ".ruya-kosu.json")
    if not os.path.isfile(isaret_yolu):
        raise ValueError(f"Geçerli rüya koşu işareti bulunamadı: {isaret_yolu}")
    with open(isaret_yolu, "r", encoding="utf-8") as f:
        isaret = json.load(f)
    st = os.stat(kosu_dizin)
    if list(isaret.get("klasor_kimlik") or []) != [st.st_dev, st.st_ino]:
        raise ValueError("Koşu klasörü kimliği eşleşmiyor; silme reddedildi.")
    return kosu_dizin, isaret


def _gecici_sil(kosu_dizin: str) -> dict:
    izinli = {"ruya-ozet.md", ".ruya-kosu.json"}
    mevcutlar = set(os.listdir(kosu_dizin))
    yabanci = sorted(mevcutlar - izinli)
    if yabanci:
        return {"silindi": False, "kalan_yabanci": yabanci}
    silinen = []
    for ad in ("ruya-ozet.md", ".ruya-kosu.json"):
        hedef = os.path.join(kosu_dizin, ad)
        if os.path.isfile(hedef):
            os.unlink(hedef)
            silinen.append(ad)
    os.rmdir(kosu_dizin)
    return {"silindi": True, "silinen": silinen, "kalan_yabanci": []}


def kapat(yol: str) -> dict:
    """Koşu izini atomik olarak ilerletir ve yalnız geçici özet klasörünü siler (inceleme raporu korunur)."""
    kosu_dizin, isaret = _kosu_coz(yol)
    iz_yolu = isaret["iz_yolu"]
    kilit_yolu = iz_yolu + ".lock"
    ilerledi = False
    with _dosya_kilidi(kilit_yolu):
        eski_zaman = None
        if os.path.isfile(iz_yolu):
            try:
                with open(iz_yolu, "r", encoding="utf-8") as f:
                    eski_zaman = _zaman_coz(str(json.load(f).get("son_zaman") or ""))
            except Exception:  # noqa: BLE001
                eski_zaman = None
        yeni_dt = _zaman_coz(str(isaret.get("aday_son_zaman") or ""))
        if yeni_dt is not None and (eski_zaman is None or yeni_dt > eski_zaman):
            _atomik_json_yaz(
                iz_yolu,
                {
                    "proje_kimlik": isaret["proje_kimlik"],
                    "son_zaman": yeni_dt.isoformat(timespec="seconds"),
                    "son_oturum": isaret.get("aday_son_oturum") or "",
                    "guncelleme": datetime.now(ISTANBUL_TZ).isoformat(timespec="seconds"),
                },
            )
            ilerledi = True

    temizlik = _gecici_sil(kosu_dizin)
    return {"durum": "kapatildi", "iz_ilerledi": ilerledi, "iz_yolu": iz_yolu, **temizlik}


def temizle(yol: str) -> dict:
    """Vazgeçme: izi İLERLETMEZ, yalnız geçici özet klasörünü siler (inceleme raporu korunur)."""
    kosu_dizin, isaret = _kosu_coz(yol)
    temizlik = _gecici_sil(kosu_dizin)
    return {"durum": "temizlendi", "iz_ilerledi": False, "iz_yolu": isaret["iz_yolu"], **temizlik}


def projeleri_listele(kok: str | None = None) -> list[dict]:
    """Oturum dökümü kökündeki proje klasörlerini hiçbir `.jsonl` okumadan listeler."""
    taban = Path(kok) if kok else (Path.home() / ".claude" / "projects")
    if not taban.is_dir():
        return []
    sonuc = []
    for p in sorted(taban.iterdir()):
        if _duz_klasor_mu(p):
            sayi = sum(1 for x in p.iterdir() if x.suffix.lower() == ".jsonl" and _duz_dosya_mi(x))
            sonuc.append({"ad": p.name, "yol": str(p), "oturum_dosyasi": sayi})
    return sonuc


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Merkez Beyin Rüya oturum tarayıcısı (salt-okur)")
    ap.add_argument("--listele", action="store_true", help="Mevcut döküm klasörlerini listele")
    ap.add_argument("--kok", default=None, help="Oturum projeleri kök klasörü")
    ap.add_argument("--tara", default=None, help="Taranacak proje klasör yolu veya adı")
    ap.add_argument("--db", default=None, help="Karşılaştırılacak beyin.db yolu")
    ap.add_argument("--ruya-dizin", default=VARSAYILAN_RUYA_DIZINI)
    ap.add_argument("--gun", type=int, default=ILK_KAPSAM_GUN)
    ap.add_argument("--since", default="")
    ap.add_argument("--kapat", default=None, help="İzi ilerletip geçici özeti temizle")
    ap.add_argument("--temizle", default=None, help="İzi ilerletmeden geçici özeti temizle")
    args = ap.parse_args()

    if args.listele:
        print(json.dumps(projeleri_listele(args.kok), ensure_ascii=False, indent=2))
        return
    if args.kapat:
        print(json.dumps(kapat(args.kapat), ensure_ascii=False, indent=2))
        return
    if args.temizle:
        print(json.dumps(temizle(args.temizle), ensure_ascii=False, indent=2))
        return
    if args.tara:
        hedef = args.tara
        if not os.path.isdir(hedef):
            taban = Path(args.kok) if args.kok else (Path.home() / ".claude" / "projects")
            aday = taban / hedef
            if aday.is_dir():
                hedef = str(aday)
        try:
            sonuc = tara(hedef, db_yolu=args.db, ruya_dizini=args.ruya_dizin, gun=args.gun, since_iso=args.since)
        except (ValueError, OSError, sqlite3.Error) as e:
            print(f"HATA: {e}", file=sys.stderr)
            sys.exit(1)
        print(json.dumps(sonuc, ensure_ascii=False, indent=2))
        return
    ap.print_help()


if __name__ == "__main__":
    main()
