# -*- coding: utf-8 -*-
"""ben.py (v3 Adım 6): ikinci ben döngüsü. Model çağırmaz. ÖNCE YALNIZ ÖLÇER: hiçbir kararı kendisi vermez, yetki yükseltmez.

Dört parça:
  1. Sinyal: kullanıcının her mesajı kancadan geçerken kalıpla sınıflanır (isyan, hüküm, seçim, dur, ilgi) ve ben_sinyal'e yazılır;
     kelime kökleri ben_kok'ta sayılır (ilgi adayı sayacı: kaç ayrı gün, kaç ayrı sohbet).
  2. Tahmin: şef seçenek sunmadan ÖNCE yazar:  KAYIT(tahmin, tür): B ; gerekçe      (A-E, 1-5, evet/hayır, olumlu/olumsuz)
     kullanıcının cevabında seçim açıksa sonuç kendiliğinden işlenir; değilse şef kapatır:  KAYIT(sonuc, #id): tuttu | tutmadı | kısmen
  3. Haftalık ekran:  python ben.py --haftalik   (malzeme; şef en çok 5 madde seçip kullanıcıya tek ekran sunar, "yanlışı söyle")
  4. Ben kartı:  KAYIT(ben, ilgi|kalip|cita|ritim|sinir): metin   = kullanıcı söyledi ya da onayladı
                 KAYIT(ben-aday, bölüm): metin = şefin gözlemi (kararda kullanılmaz)     KAYIT(ben-red, bölüm): metin = kullanıcı "yanlış" dedi
                 KAYIT(ben, onay #id) | KAYIT(ben, red #id) | KAYIT(ben, haftalik): sunuldu
     Ayrıca: KAYIT(hukum, konu): "kullanıcının sözü"   KAYIT(isyan): "sözü"   KAYIT(fikir): park edilen fikir
Komutlar:  --durum | --kart | --haftalik | --topla [--kok klasör] [--gun 30] | --tohum TAHMIN-KAYDI.md
Sınırlar: sağlık ve özel hayat kökleri sayılmaz; gizli veri kalıbı taşıyan mesaj yazılmaz; kelime sayımı ilgiyi KANITLAMAZ, yalnız
aday çıkarır; hiçbir aday kullanıcı onayı olmadan karta "onaylı" girmez; 30 gün yenilenmeyen onaylı satır kullanılmaz.
"""
from __future__ import annotations

import glob
import hashlib
import io
import json
import os

import yollar  # noqa: E402
import re
import sys
from datetime import datetime, timedelta, timezone

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if BU_KLASOR not in sys.path:
    sys.path.insert(0, BU_KLASOR)

TZ = timezone(timedelta(hours=3))
BOLUMLER = ("ilgi", "kalip", "cita", "ritim", "sinir")
BEN_TURLERI = ("tahmin", "sonuc", "ben", "ben-aday", "ben-red", "hukum", "isyan", "fikir")
TAHMIN_PENCERE_SA, TAZE_GUN, ESIK_TAHMIN, HAFTALIK_ASGARI = 6, 30, 10, 10
GIZLI = re.compile(
    r"sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{12,}|AIza[0-9A-Za-z_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abpr]-|eyJ[A-Za-z0-9_-]{20,}"
    r"|(?:\d[ -]?){13,19}|(?:sifre|şifre|parola|password|passwd|token|api[_ -]?key|secret|cvv|cvc|pin)\s*[:=]\s*\S+", re.I)
OZEL_KOK = ("saglik", "hasta", "doktor", "ilac", "adhd", "dehb", "depres", "anksiy", "terapi", "psikol", "psikiy", "sevgil",
            "annem", "babam", "kardes", "karim", "oglum", "kizim", "olum", "cenaze")
_TR = str.maketrans("çğıöşüâîûÇĞİÖŞÜI", "cgiosuaiucgiosui")
_KALIP = {k: re.compile(v) for k, v in {
    # Kalıplar dar tutulur: yalın övgü/yergi sözcükleri tek başına hüküm ya da isyan sayılmaz.
    # İsyanın çoğu kalıba girmez: asıl yol şefin KAYIT(isyan) satırıdır.
    "isyan": r"kac (?:kere|kez|defa)|\byine (?:mi|sor|unut|yanlis)|yine ayni (?:hata|sey|sorun|yer)|hala (?:ayni|sor|yok|yap)|soylemistim|demistim"
             r"|dedim ya|soyledim ya|unuttun|unutmussun|unutuyorsun|hatirlamiyor|bir daha sorma|neden soruyorsun|niye soruyorsun|sormadan yap"
             r"|yakiyorsun|bosuna (?:yak|harca)|sacmalama|sacmaliyorsun|biktim|yeter artik|sinir(?:im|lendim| oldum| bozucu)|yanlis anla"
             r"|anlamiyorsun|okumuyorsun|bakmadan|uyduruyorsun|uydurma|ben sana ne dedim",
    "hukum_arti": r"guzel olmus|iyi olmus|(?<!berbat )(?<!kotu )(?<!cirkin )(?<!vasat )(?<!igrenc )\bolmus\b|begendim|harika|\bsuper\b|mukemmel|bayildim|dogru yol|aynen boyle|iste bu|eline saglik"
                  r"|tam istedigim|cok guzel|guzel (?:calisti|oldu|duruyor)|fikrin guzel",
    "hukum_eksi": r"begenmedim|olmamis|cok kotu|kotu (?:olmus|duruyor|gorunuyor|cikmis)|berbat|rezalet|vasat|cirkin|igrenc|boyle olmaz"
                  r"|hic iyi degil|yapay dur|ucuz dur|sevmedim|istedigim (?:bu )?degil|mide(?:mi)? bulan",
    "dur": r"\bdur\b|simdi (?:bunu|sunu) yap|birak (?:onu|sunu|bunu)|bosver (?:onu|sunu|bunu)|once (?:sunu|bunu) (?:yap|bitir|hallet)|konu disi|sonra bakariz",
    "ilgi": r"https?://|merak ett|izledim|denk geldim|ilginc|aklima (?:soyle )?(?:bir sey )?geldi|bir fikrim var|soyle bir sey",
}.items()}
_SIRA = {"a": 1, "b": 2, "c": 3, "d": 4, "e": 5, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "ilk": 1, "ilki": 1, "ilkini": 1, "birinci": 1,
         "ikinci": 2, "ucuncu": 3, "dorduncu": 4, "besinci": 5}
_EVET = r"(?:evet|olur|tamam|onay\w*|aynen|yap|yapalim|basla|devam|ok|okey|tm|tmm|kabul|yayinla|gonder|olsun)"
_HAYIR = r"(?:hayir|yok|olmaz|yapma|dur|bekle|istemiyorum|gerek yok|bosver|vazgec|iptal)"
_DURAK6: set[str] | None = None


def katla(t: str) -> str:
    return (t or "").translate(_TR).lower()


# ---------------------------------------------------------------- hassas konu süzgeci (haftalık malzemeye girmez)
SOZLUK_YOLU = os.path.join(BU_KLASOR, "ben_konu_sozluk.json")
HASSAS_ISARET = "#hassas"  # ben_sinyal.kokler sütununda: yazım anında TAM metinde hassas konu bulundu (satırdaki metin 300 karakterde kesik)
_SOZLUK: dict | None = None


def _kelimeler(metin: str) -> list[str]:
    t = katla(metin)
    for c in "'’‘`´":
        t = t.replace(c, "")
    return re.findall(r"[a-z0-9]+", t)


def _norm_ifade(x: str) -> str:
    return " ".join(_kelimeler(x))


def sozluk() -> dict:
    """ben_konu_sozluk.json'u yükler (bir kez). Yüklenemezse hata verir: sessizce süzmemek güvenli değil."""
    global _SOZLUK
    if _SOZLUK is None:
        with open(SOZLUK_YOLU, encoding="utf-8-sig") as f:
            ham = json.load(f)
        konular = {}
        for ad, k in ham["konular"].items():
            kok, tam, ifade, bel = set(), set(), set(), set()
            for x in k.get("kok", []):
                n = _norm_ifade(x)
                (ifade if " " in n else kok).add(n)
            for x in k.get("tam", []):
                n = _norm_ifade(x)
                (ifade if " " in n else tam).add(n)
            ifade |= {n for n in (_norm_ifade(x) for x in k.get("ifade", [])) if n}
            bel = {n for n in (_norm_ifade(x) for x in k.get("belirsiz", [])) if n}
            zk = tuple(sorted({n for n in (_norm_ifade(x) for x in k.get("zayif_kok", [])) if n}))
            zt = frozenset(n for n in (_norm_ifade(x) for x in k.get("zayif_tam", [])) if n)
            konular[ad] = (tuple(sorted(x for x in kok if x)), frozenset(x for x in tam if x), tuple(sorted(x for x in ifade if x)), tuple(sorted(bel)), zk, zt)
        _SOZLUK = {"konular": konular, "haric": tuple(_norm_ifade(x) for x in ham.get("haric_ifade", [])),
                   "teknik": tuple(_norm_ifade(x) for x in ham.get("teknik_baglam", [])), "komsu_dk": int(ham.get("komsu_dakika", 20)),
                   "is": tuple(_norm_ifade(x) for x in ham.get("is_baglami", []))}
    return _SOZLUK


def _teknik_mi(kel: str, teknik) -> bool:
    return any(kel == w or (len(w) >= 5 and kel.startswith(w)) for w in teknik)


def hassas_konu(metin: str) -> str:
    """Mesaj inanç/siyaset/sağlık/özel hayat konusuysa konu adını, değilse boş döner. Ek, büyük/küçük harf ve ı/i farkına dayanıklı kök eşleşmesi."""
    if not metin:
        return ""
    s = sozluk()
    kel = _kelimeler(metin)
    govde = " " + " ".join(kel) + " "
    for h in s["haric"]:
        if h:
            govde = govde.replace(" " + h + " ", " ")
    kel = govde.split()
    govde = " " + " ".join(kel) + " "
    zayif: dict[str, str] = {}  # zayıf isabet: kelime -> konu. Tek başına tetiklemez; 2 farklı zayıf kelime gerekir (güçlü isabet zaten döner)
    for ad, (kok, tam, ifade, bel, zk, zt) in s["konular"].items():
        if any(" " + x in govde for x in ifade):  # son kelime ek alabilir: baş sınırı yeter
            return ad
        for i, w in enumerate(kel):
            if w in tam or any(w.startswith(x) for x in kok):
                return ad
            if bel and any(w.startswith(x) for x in bel):
                cevre = kel[max(0, i - 4):i] + kel[i + 1:i + 5]
                if not any(_teknik_mi(c, s["teknik"]) for c in cevre):
                    return ad
            if w in zt or any(w.startswith(x) for x in zk):
                zayif.setdefault(w, ad)
    if len(zayif) >= 2 and not any(_teknik_mi(w, s["is"]) for w in kel):  # iş bağlamı varsa yalnız-zayıf isabet süzülmez
        return next(iter(zayif.values()))
    return ""


def _sinyal_hassas(metin: str, kokler: str) -> bool:
    """Sinyal satırı hassas mı: saklanan (300 karakterlik) metne bakar; yazım anında tam metinde işaretlendiyse kokler sütunundaki işarete de."""
    return HASSAS_ISARET in (kokler or "").split() or bool(hassas_konu(metin))


def suzulen_kume(satirlar) -> tuple[set, set]:
    """satirlar: (zaman, tur, metin, oturum, kokler). Döner (doğrudan, komşu) = (oturum, metin) kümeleri. Komşu: aynı oturumda ±komsu_dakika, zincirleme yok."""
    pay = timedelta(minutes=sozluk()["komsu_dk"])

    def an(z):
        d = datetime.fromisoformat(z)
        return d if d.tzinfo else d.replace(tzinfo=TZ)

    dogrudan = {(o, m) for _, t, m, o, k in satirlar if t != "haftalik" and _sinyal_hassas(m, k)}
    ankor: dict[str, list] = {}
    for z, t, m, o, k in satirlar:
        if t != "haftalik" and (o, m) in dogrudan:
            ankor.setdefault(o, []).append(an(z))
    komsu = {(o, m) for z, t, m, o, k in satirlar
             if t != "haftalik" and (o, m) not in dogrudan and any(abs(an(z) - a) <= pay for a in ankor.get(o, ()))}
    return dogrudan, komsu


def _karma(*p: str) -> str:
    return hashlib.sha1("|".join(p).encode("utf-8")).hexdigest()[:20]


def secim_cek(metin: str) -> str:
    """Mesajdaki açık seçim: '1'..'5' | 'evet' | 'hayir' | ''. Emin değilse boş döner."""
    k = katla(metin)[:400]
    m = re.match(r"\s*(?:bence\s+)?([a-d]|[1-5])\s*(?:$|[.),:;!]|\s+(?:olsun|olur|diyelim|ile|yapalim|sikki|secenegi|numara)\b)", k)
    if m:
        return str(_SIRA[m.group(1)])
    m = re.search(r"\b(?:secenek|sik|plan|numara)\s*([a-e]|[1-5])\b|\b([a-e])\s+(?:secenegi|sikki|plani)\b|\b([a-e])['’](?:y[iu]|[yn]?[ae]|d[ae]n)\b", k)
    if m:
        return str(_SIRA[next(g for g in m.groups() if g)])
    # Sıra sayısı yalnız adıl ya da "ilk fikir" gibi kullanımda seçimdir: "ikinci beyin" bir proje adıdır, seçim değil.
    m = (re.search(r"\b(ilkini|ilki)\b|\b(birinci|ikinci|ucuncu|dorduncu|besinci)(?:si|su|yi|yu|sini|sunu)\b", k)
         or re.search(r"\b(ilk|birinci|ikinci|ucuncu)\s+(?:fikir|fikrin|secenek|secenegi|olan|onerin|oneri|plan|versiyon|aday)", k))
    if m:
        return str(_SIRA[next(g for g in m.groups() if g)])
    if re.match(r"\s*" + _HAYIR + r"\b", k):
        return "hayir"
    if re.match(r"\s*" + _EVET + r"\b", k):
        return "evet"
    return ""


def tahmin_norm(tahmin: str) -> str:
    """Tahmini karşılaştırılabilir biçime getirir: '1'..'5' | evet | hayir | olumlu | olumsuz | '' (serbest metin)."""
    k = katla(tahmin).strip()
    ilk = (re.findall(r"[a-z0-9]+", k) or [""])[0]
    if ilk in _SIRA:
        return str(_SIRA[ilk])
    if ilk.startswith(("olumsuz", "begenmez", "itiraz")):
        return "olumsuz"
    if ilk.startswith(("olumlu", "begenir")):
        return "olumlu"
    if ilk.startswith(("hayir", "red", "olmaz", "istemez", "yapma")):
        return "hayir"
    if ilk.startswith(("evet", "onay", "kabul", "olur", "yapar")):
        return "evet"
    return ""


def siniflandir(metin: str) -> list[tuple[str, str]]:
    """Mesajın taşıdığı sinyal türleri: [(tür, eşleşen yerin çevresi)]. Gizli veri kalıbı varsa boş."""
    if not metin or GIZLI.search(metin):
        return []
    k = katla(metin)[:1200]
    sonuc = []
    for tur, r in _KALIP.items():
        m = r.search(k)
        if m:
            a = max(0, m.start() - 45)
            sonuc.append((tur, k[a:a + 115].replace("\n", " ")))
    if len(k.split()) <= 8 and secim_cek(metin).isdigit():
        sonuc.append(("secim", k[:115].replace("\n", " ")))
    return sonuc


def _durak6() -> set[str]:
    global _DURAK6
    if _DURAK6 is None:
        try:
            import db  # noqa: PLC0415

            _DURAK6 = {w[:6] for w in db._DURAK_KELIMELER_KATLANMIS}
        except Exception:  # noqa: BLE001
            _DURAK6 = set()
    return _DURAK6


def kokler(metin: str) -> set[str]:
    """İlgi sayacı için kelime kökleri (ilk 6 harf; kaba). Bağlantılar, durak sözcükler, sağlık/özel hayat kökleri girmez."""
    if not metin or len(metin) > 1200:
        return set()
    durak, cikti = _durak6(), set()
    for w in re.findall(r"[a-z]{5,}", katla(re.sub(r"https?://\S+", " ", metin))):
        k = w[:6]
        if k not in durak and w not in durak and not k.startswith(OZEL_KOK):
            cikti.add(k)
    return cikti


def kok_say(satirlar) -> dict:
    """(gün, oturum, metin) satırlarından kök -> (günler, oturumlar). Veritabanı gerektirmez (keşif ve test için)."""
    tablo: dict[str, tuple[set, set]] = {}
    for gun, oturum, metin in satirlar:
        for k in kokler(metin):
            g, o = tablo.setdefault(k, (set(), set()))
            g.add(gun)
            o.add(oturum)
    return tablo


def is_kokleri(conn) -> set[str]:
    """İş listesinde, konu adlarında ya da kanal adlarında geçen kökler: bunlar ilgi değil iştir."""
    parca = [r[0] or "" for r in conn.execute("SELECT baslik FROM is_kuyrugu")]
    parca += [r[0] or "" for r in conn.execute("SELECT DISTINCT konu FROM hafiza")]
    try:
        parca += [r[0] or "" for r in conn.execute("SELECT ad FROM kanallar")]
    except Exception:  # noqa: BLE001
        pass
    return {w[:6] for w in re.findall(r"[a-z]{5,}", katla(" ".join(parca)))}


def _var(conn) -> bool:
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ben_kart'").fetchone())


def tablolari_kur(conn) -> None:
    if _var(conn):
        return
    conn.executescript(
        "CREATE TABLE IF NOT EXISTS ben_sinyal (id INTEGER PRIMARY KEY, zaman TEXT NOT NULL, oturum TEXT NOT NULL, tur TEXT NOT NULL,"
        " metin TEXT NOT NULL, kokler TEXT NOT NULL DEFAULT '', kaynak TEXT NOT NULL DEFAULT 'kanca', karma TEXT NOT NULL UNIQUE);"
        "CREATE TABLE IF NOT EXISTS ben_kok (kok TEXT NOT NULL, gun TEXT NOT NULL, oturum TEXT NOT NULL, ornek TEXT NOT NULL DEFAULT '',"
        " PRIMARY KEY (kok, gun, oturum));"
        "CREATE TABLE IF NOT EXISTS ben_tahmin (id INTEGER PRIMARY KEY, zaman TEXT NOT NULL, oturum TEXT NOT NULL, tur TEXT NOT NULL,"
        " tahmin TEXT NOT NULL, gerekce TEXT NOT NULL DEFAULT '', sonuc TEXT NOT NULL DEFAULT '', sonuc_zaman TEXT NOT NULL DEFAULT '',"
        " cevap TEXT NOT NULL DEFAULT '', kaynak TEXT NOT NULL DEFAULT 'sef', karma TEXT UNIQUE);"
        "CREATE TABLE IF NOT EXISTS ben_kart (id INTEGER PRIMARY KEY, bolum TEXT NOT NULL, metin TEXT NOT NULL, durum TEXT NOT NULL DEFAULT 'aday',"
        " kanit INTEGER NOT NULL DEFAULT 1, son_tarih TEXT NOT NULL, kaynak TEXT NOT NULL DEFAULT '', karma TEXT NOT NULL UNIQUE);")
    conn.commit()


def _once(simdi_iso: str, **fark) -> str:
    return (datetime.fromisoformat(simdi_iso) - timedelta(**fark)).isoformat(timespec="seconds")


# ---------------------------------------------------------------- sinyal

def sinyal_yaz(conn, oturum: str, metin: str, simdi_iso: str, kaynak: str = "kanca") -> list[str]:
    """Bir kullanıcı mesajını sınıflar ve yazar. Aynı oturumda aynı metin ikinci kez yazılmaz. Döner: sinyal türleri."""
    metin = (metin or "").strip()
    if not metin or GIZLI.search(metin):
        return []
    o8, kisa = (oturum or "")[:8], re.sub(r"\s+", " ", metin)[:300]
    turler = [t for t, _ in siniflandir(metin)]
    # Sayaç YALNIZ bağlantı alan adlarını sayar. Kelime kökü saymak işe yaramadı: en sık kökler genel
    # sözcükler çıkıyor. İlgiyi şef haftalık okumada kendi çıkarır.
    kk = sorted({"@" + d for d in re.findall(r"https?://(?:www\.)?([a-z0-9.-]+)", metin.lower())})
    try:
        hassas = bool(hassas_konu(metin))  # TAM metne bakılır (satıra 300 karakter yazılır); sözlük okunamazsa okuma anında yine süzülür
    except Exception:  # noqa: BLE001
        hassas = False
    if hassas:
        turler = turler or ["hassas"]  # sınıfsız olsa da komşu kuralı için çapa satırı kalsın
    kokcol = " ".join(kk[:20] + ([HASSAS_ISARET] if hassas else []))
    if hassas:
        kk = []  # hassas mesajın bağlantıları alan sayımına girmez
    for t in turler:
        conn.execute("INSERT OR IGNORE INTO ben_sinyal (zaman, oturum, tur, metin, kokler, kaynak, karma) VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (simdi_iso, o8, t, kisa, kokcol, kaynak, _karma(o8, t, katla(kisa)[:200])))
    conn.executemany("INSERT OR IGNORE INTO ben_kok (kok, gun, oturum, ornek) VALUES (?, ?, ?, ?)",
                     [(k, simdi_iso[:10], o8, kisa[:90]) for k in kk[:40]])
    return turler


def mesaj_isle(conn, oturum: str, metin: str, simdi_iso: str, kaynak: str = "kanca") -> str:
    """Kancanın her kullanıcı mesajında çağırdığı tek giriş. Döner: şefe gidecek tek satır (tahmin sonucu) ya da boş."""
    tablolari_kur(conn)
    geri = tahmin_cevapla(conn, oturum, metin, simdi_iso)
    sinyal_yaz(conn, oturum, metin, simdi_iso, kaynak)
    conn.commit()
    return geri


def topla_dokum(conn, kok: str = "", gun: int = 2, simdi: datetime | None = None, hepsi: bool = False) -> dict:
    """Yedek yol ve ilk tohum: oturum dökümlerinden (salt-okur) kullanıcı mesajlarını okuyup sinyal tablosuna işler.

    Temkinli: brifle açılmış oturumlar ve 1.500 karakterden uzun mesajlar atlanır. Yazılan satırların kaynağı 'dokum'dur;
    gürültülü çıkarsa topluca silinebilir: DELETE FROM ben_sinyal WHERE kaynak = 'dokum'."""
    import kanca  # noqa: PLC0415

    simdi = simdi or datetime.now(TZ)
    kok = kok or yollar.claude_proje_klasoru()
    tablolari_kur(conn)
    esik, n_dosya, n_mesaj, n_sinyal = simdi.timestamp() - gun * 86400, 0, 0, 0
    for yol in glob.glob(os.path.join(kok, "*.jsonl")):
        try:
            if os.path.getmtime(yol) < esik:
                continue
            n_dosya += 1
            sid, ilk = os.path.basename(yol)[:-6], True
            with open(yol, "rb") as f:
                for ham in f:
                    if b'"type":"user"' not in ham or b'"tool_result"' in ham[:4000]:
                        continue
                    try:
                        o = json.loads(ham)
                    except Exception:  # noqa: BLE001
                        continue
                    if o.get("type") != "user" or o.get("isSidechain") or o.get("isMeta"):
                        continue
                    ic = (o.get("message") or {}).get("content")
                    if isinstance(ic, list):
                        ic = "\n".join(b.get("text", "") for b in ic if isinstance(b, dict) and b.get("type") == "text")
                    temiz = kanca._istem_temizle(str(ic or "")).strip()
                    if not temiz:
                        continue
                    ilk_mi, ilk = ilk, False
                    rol_ilk = kanca._rol_coz(str(ic or "")) if ilk_mi else ("", "")
                    if rol_ilk[0] == "isci":
                        if not hepsi:
                            break  # brifle açılmış işçi oturumu tohumda tümüyle atlanır: şefin takip mesajı kullanıcı sanılmasın
                        continue  # --hepsi: yalnız brif (ilk mesaj) atlanır
                    if rol_ilk[1] == "devir_imzasi":
                        continue  # devir kartı: ilk istemi önceki şef yazdı, kullanıcının sözü değil
                    if len(temiz) > 1500 or not kanca._kullanici_mesaji_mi(temiz):
                        continue
                    try:
                        z = datetime.fromisoformat(str(o.get("timestamp", "")).replace("Z", "+00:00")).astimezone(TZ).isoformat(timespec="seconds")
                    except Exception:  # noqa: BLE001
                        z = simdi.isoformat(timespec="seconds")
                    n_mesaj += 1
                    n_sinyal += len(sinyal_yaz(conn, sid, temiz, z, "dokum"))
        except Exception:  # noqa: BLE001
            continue
    conn.commit()
    return {"dosya": n_dosya, "mesaj": n_mesaj, "sinyal": n_sinyal}


# ---------------------------------------------------------------- tahmin

def isabet(conn) -> dict[str, tuple[int, int]]:
    """tür -> (tutan, tutmayan). 'kısmen' ve 'hüküm yok' paydaya girmez."""
    c: dict[str, list[int]] = {}
    for tur, sonuc, n in conn.execute("SELECT tur, sonuc, COUNT(*) FROM ben_tahmin WHERE sonuc IN ('tuttu', 'tutmadi') GROUP BY tur, sonuc"):
        c.setdefault(tur, [0, 0])[0 if sonuc == "tuttu" else 1] += n
    return {k: (v[0], v[1]) for k, v in c.items()}


def basamak(tutan: int, tutmayan: int) -> str:
    """Yetki merdiveni GÖSTERGESİ (kendiliğinden yükseltmez): 10 tahminden az veride oran yok sayılır."""
    n = tutan + tutmayan
    if n < ESIK_TAHMIN:
        return f"basamak 1 (ölçüm: {n}/{ESIK_TAHMIN} tahmin)"
    return "basamak 2'ye aday: kullanıcıya sor" if tutan / n >= 0.9 else "basamak 1 (isabet yetmiyor)"


def tahmin_ac(conn, oturum: str, tur: str, govde: str, simdi_iso: str) -> tuple[int, str]:
    tahmin, _, gerekce = govde.partition(";")
    tur_adi = re.sub(r"[^a-z0-9]+", "-", katla(tur)).strip("-") or "genel"
    cur = conn.execute("INSERT INTO ben_tahmin (zaman, oturum, tur, tahmin, gerekce) VALUES (?, ?, ?, ?, ?)",
                       (simdi_iso, (oturum or "")[:8], tur_adi, tahmin.strip()[:120], gerekce.strip()[:300]))
    return int(cur.lastrowid), tahmin_norm(tahmin)


def _karsilastir(tn: str, cevap: str, metin: str) -> str:
    if not tn:
        return ""
    if tn in ("olumlu", "olumsuz"):
        t = {x for x, _ in siniflandir(metin)}
        arti, eksi = "hukum_arti" in t, "hukum_eksi" in t
        if arti == eksi:
            return ""
        return "tuttu" if (tn == "olumlu") == arti else "tutmadi"
    if tn.isdigit():
        return ("tuttu" if cevap == tn else "tutmadi") if cevap.isdigit() else ""
    return ("tuttu" if cevap == tn else "tutmadi") if cevap in ("evet", "hayir") else ""


def tahmin_cevapla(conn, oturum: str, metin: str, simdi_iso: str) -> str:
    """Oturumdaki son açık tahmini kullanıcının mesajıyla karşılaştırır. Emin değilse sonucu yazmaz, şefe bir kez sorar."""
    r = conn.execute("SELECT id, tur, tahmin, cevap FROM ben_tahmin WHERE oturum = ? AND sonuc = '' AND zaman >= ? ORDER BY id DESC LIMIT 1",
                     ((oturum or "")[:8], _once(simdi_iso, hours=TAHMIN_PENCERE_SA))).fetchone()
    if not r:
        return ""
    tid, tur, tahmin, cevap = r
    s = _karsilastir(tahmin_norm(tahmin), secim_cek(metin), metin)
    if s:
        conn.execute("UPDATE ben_tahmin SET sonuc = ?, sonuc_zaman = ?, cevap = ? WHERE id = ?", (s, simdi_iso, re.sub(r"\s+", " ", metin)[:200], tid))
        a, b = isabet(conn).get(tur, (0, 0))
        return f"TAHMİN #{tid} ({tur}): {'TUTTU' if s == 'tuttu' else 'TUTMADI'}. Bu türde {a}/{a + b}; {basamak(a, b)}."
    if cevap:
        return ""
    conn.execute("UPDATE ben_tahmin SET cevap = '?' WHERE id = ?", (tid,))
    return f"TAHMİN #{tid} ({tur}: {tahmin[:40]}) açık: kullanıcının cevabından sonuç çıkmadı. Belliyse kapat: KAYIT(sonuc, #{tid}): tuttu | tutmadı"


def sonuc_yaz(conn, hedef: str, deger: str, oturum: str, simdi_iso: str) -> dict:
    d = katla(deger)
    sonuc = "tutmadi" if d.startswith("tutmadi") else "tuttu" if d.startswith("tuttu") else "kismen" if d.startswith("kismen") else "yok" if d.startswith(("yok", "hukum yok")) else ""
    if not sonuc:
        return {"durum": "red", "mesaj": "sonuç tuttu | tutmadı | kısmen | yok olmalı"}
    m = re.search(r"\d+", hedef or "")
    if m:
        r = conn.execute("SELECT id, tur FROM ben_tahmin WHERE id = ?", (int(m.group(0)),)).fetchone()
    else:
        r = conn.execute("SELECT id, tur FROM ben_tahmin WHERE oturum = ? AND sonuc = '' ORDER BY id DESC LIMIT 1", ((oturum or "")[:8],)).fetchone()
    if not r:
        return {"durum": "red", "mesaj": "kapatılacak açık tahmin yok"}
    conn.execute("UPDATE ben_tahmin SET sonuc = ?, sonuc_zaman = ?, cevap = CASE WHEN cevap IN ('', '?') THEN ? ELSE cevap END WHERE id = ?",
                 (sonuc, simdi_iso, deger.partition(";")[2].strip()[:200], r[0]))
    a, b = isabet(conn).get(r[1], (0, 0))
    return {"durum": "yazildi", "anahtar": f"tahmin #{r[0]} -> {sonuc}", "ek": f"{r[1]}: {a}/{a + b}; {basamak(a, b)}"}


def tohum(conn, yol: str, simdi: datetime | None = None) -> int:
    """TAHMIN-KAYDI.md satırlarını (salt-okur) tahmin tablosuna tohum olarak alır. Yinelenebilir (aynı satır iki kez girmez)."""
    simdi = simdi or datetime.now(TZ)
    tablolari_kur(conn)
    n = 0
    for l in io.open(yol, encoding="utf-8-sig", errors="replace"):
        m = re.match(r"(\d\d)\.(\d\d) (\d\d):(\d\d) \| (.+)", l.strip())
        if not m:
            continue
        p = [x.strip() for x in m.group(5).split(" | ")]
        if len(p) < 3:
            continue
        son = katla(p[-1])
        sonuc = "tutmadi" if "tutmadi" in son else "tuttu" if "tuttu" in son else "kismen" if "kismen" in son else "yok" if "hukum yok" in son else ""
        tah = next((x for x in p if katla(x).startswith("sef tahmini")), "")
        hukum = next((x for x in p if katla(x).startswith("kullanici hukmu")), "")
        tk = katla(tah)[:60]
        yon = "olumsuz" if "olumsuz" in tk else "olumlu" if "olumlu" in tk else tah[:60]
        yil = simdi.year - (1 if int(m.group(2)) > simdi.month else 0)
        z = f"{yil}-{m.group(2)}-{m.group(1)}T{m.group(3)}:{m.group(4)}:00+03:00"
        cur = conn.execute(
            "INSERT OR IGNORE INTO ben_tahmin (zaman, oturum, tur, tahmin, gerekce, sonuc, sonuc_zaman, cevap, kaynak, karma) VALUES (?, 'tohum', 'cikti-hukmu', ?, ?, ?, ?, ?, 'tohum:TAHMIN-KAYDI', ?)",
            (z, yon, p[0][:200], sonuc, z if sonuc else "", hukum[:200], _karma("tohum", z, p[0][:80])))
        n += cur.rowcount
    conn.commit()
    return n


# ---------------------------------------------------------------- ben kartı

def kart_ekle(conn, bolum: str, metin: str, durum: str, kaynak: str, simdi_iso: str) -> tuple[int, int, str]:
    """Kart satırı ekler; aynı satır varsa kanıtını artırır. kullanıcının hükmü (onaylı/red) şefin 'aday'ını ezer, tersi olmaz."""
    karma = _karma(bolum, katla(re.sub(r"\s+", " ", metin))[:160])
    r = conn.execute("SELECT id, kanit, durum FROM ben_kart WHERE karma = ?", (karma,)).fetchone()
    if r:
        yeni = durum if durum in ("onayli", "red") else r[2]
        conn.execute("UPDATE ben_kart SET kanit = kanit + 1, son_tarih = ?, durum = ?, kaynak = CASE WHEN ? IN ('onayli', 'red') THEN 'kullanici' ELSE kaynak END WHERE id = ?",
                     (simdi_iso[:10], yeni, durum, r[0]))
        return r[0], r[1] + 1, yeni
    cur = conn.execute("INSERT INTO ben_kart (bolum, metin, durum, kanit, son_tarih, kaynak, karma) VALUES (?, ?, ?, 1, ?, ?, ?)",
                       (bolum, metin[:300], durum, simdi_iso[:10], kaynak, karma))
    return int(cur.lastrowid), 1, durum


def kart_metni(conn, simdi_iso: str, tavan: int = 40) -> str:
    """Ben kartı (en çok 40 satır): her satırda kanıt sayısı ve son tarih. 30 gün yenilenmeyen onaylı satır 'eskidi' diye gösterilir."""
    tablolari_kur(conn)
    taze = _once(simdi_iso, days=TAZE_GUN)[:10]
    s = ["BEN KARTI (kanıt sayısı ve son tarihle; 'aday' satır kararda kullanılmaz)"]
    for bolum in BOLUMLER:
        rr = conn.execute("SELECT id, metin, durum, kanit, son_tarih FROM ben_kart WHERE bolum = ? AND durum != 'red' ORDER BY durum DESC, kanit DESC, son_tarih DESC LIMIT 8", (bolum,)).fetchall()
        if rr:
            s.append(f"{bolum.upper()}:")
            for i, m, d, k, t in rr:
                etiket = "onaylı" if d == "onayli" and t >= taze else "onaylı ama eskidi" if d == "onayli" else "aday"
                s.append(f"  #{i} [{etiket}; kanıt {k}; son {t[8:10]}.{t[5:7]}] {m[:150]}")
    isb = isabet(conn)
    if isb:
        s.append("YETKİ (tahmin isabeti; hiçbir tür kendiliğinden basamak atlamaz):")
        s += [f"  {t}: {a}/{a + b}; {basamak(a, b)}" for t, (a, b) in sorted(isb.items())]
    acik = conn.execute("SELECT COUNT(*) FROM ben_tahmin WHERE sonuc = ''").fetchone()[0]
    if acik:
        s.append(f"  sonucu yazılmamış tahmin: {acik}")
    return "\n".join(s[:tavan]) if len(s) > 1 else "BEN KARTI boş: henüz onaylı satır ve tahmin yok."


def haftalik_vakti(conn, simdi_iso: str) -> bool:
    """Son 7 günde haftalık ekran sunulmadıysa ve yeterli sinyal biriktiyse doğru."""
    esik = _once(simdi_iso, days=7)
    if conn.execute("SELECT 1 FROM ben_sinyal WHERE tur = 'haftalik' AND zaman >= ?", (esik,)).fetchone():
        return False
    try:  # eşik sayımına hassas mesaj (ve komşuları) girmez; sözlük okunamazsa ham sayıma düşülür
        tum = conn.execute("SELECT zaman, tur, metin, oturum, kokler FROM ben_sinyal WHERE zaman >= ?", (_once(esik, minutes=sozluk()["komsu_dk"]),)).fetchall()
        dogrudan, komsu = suzulen_kume(tum)
        return sum(1 for z, t, m, o, _k in tum if z >= esik and t != "haftalik" and (o, m) not in dogrudan and (o, m) not in komsu) >= HAFTALIK_ASGARI
    except Exception:  # noqa: BLE001
        return conn.execute("SELECT COUNT(*) FROM ben_sinyal WHERE tur != 'haftalik' AND zaman >= ?", (esik,)).fetchone()[0] >= HAFTALIK_ASGARI


def kart_satirlari(conn, simdi_iso: str) -> list[str]:
    """Şef giriş kartına eklenecek satırlar (en çok 3). Veri yoksa hiçbir şey basmaz."""
    if not _var(conn):
        return []
    s, taze = [], _once(simdi_iso, days=TAZE_GUN)[:10]
    rr = conn.execute("SELECT bolum, metin, kanit FROM ben_kart WHERE durum = 'onayli' AND son_tarih >= ? AND (kanit >= 3 OR kaynak = 'kullanici') "
                      "ORDER BY kanit DESC, son_tarih DESC LIMIT 5", (taze,)).fetchall()
    if rr:
        s.append("BEN KARTI (kullanıcı onaylı; öneri ve kararda kullan): " + " | ".join(f"{b}: {m[:90]} (kanıt {k})" for b, m, k in rr))
    isb = [(t, a, b) for t, (a, b) in sorted(isabet(conn).items()) if a + b >= 3]
    if isb:
        s.append("TAHMİN İSABETİ: " + ", ".join(f"{t} {a}/{a + b}" for t, a, b in isb[:4])
                 + f" ({ESIK_TAHMIN} tahminden önce oran sayılmaz). Seçenek sunmadan önce: KAYIT(tahmin, tür): seçenek ; gerekçe")
    if haftalik_vakti(conn, simdi_iso):
        s.append(f"BEN HAFTALIĞI bekliyor: python \"{os.path.join(BU_KLASOR, 'ben.py')}\" --haftalik çıktısından en çok 5 madde seç, "
                 "kullanıcıya tek ekran sun (\"bu hafta senden öğrendiğim 5 şey; yanlışı söyle\"); sonra KAYIT(ben, haftalik): sunuldu")
    return s


def haftalik(conn, simdi_iso: str, gun: int = 7) -> str:
    """Haftalık ekranın MALZEMESİ (en çok 30 satır). Şef buradan en çok 5 madde seçer; hiçbir satır kendiliğinden karta girmez."""
    tablolari_kur(conn)
    esik = _once(simdi_iso, days=gun)
    tum = conn.execute("SELECT zaman, tur, metin, oturum, kokler FROM ben_sinyal WHERE zaman >= ? ORDER BY zaman DESC",
                       (_once(esik, minutes=sozluk()["komsu_dk"]),)).fetchall()
    # Hassas mesaj + komşuları (aynı oturum, ±komsu_dakika; zincirleme yok): hiçbir bölümde alıntılanmaz, sayıma girmez
    dogrudan, komsu = suzulen_kume(tum)
    suz = dogrudan | komsu
    icinde = [(z, t, m, o) for z, t, m, o, _k in tum if z >= esik]
    n_sozluk = len({(o, m) for _, t, m, o in icinde if (o, m) in dogrudan})
    n_komsu = len({(o, m) for _, t, m, o in icinde if (o, m) in komsu})
    suz_n = n_sozluk + n_komsu
    kal = [(z, t, m) for z, t, m, o in icinde if (o, m) not in suz]
    s = [f"BEN HAFTALIĞI {esik[8:10]}.{esik[5:7]} - {simdi_iso[8:10]}.{simdi_iso[5:7]} (malzeme, hüküm değil; kelime sayımı ilgiyi kanıtlamaz) | süzülen: {suz_n}"]  # (sözlük + komşu)
    rr = [(z, m) for z, t, m in kal if t == "ilgi"]
    s.append(f"KENDİLİĞİNDEN AÇTIKLARI (bağlantı, \"aklıma geldi\", \"izledim\"; {len(rr)}):")
    s += [f"  {z[8:10]}.{z[5:7]} \"{m[:110]}\"" for z, m in rr[:6]]
    suz_ornek = {(o, m[:90]) for o, m in suz}
    gunler: dict[str, set] = {}
    for kok, gun, o, ornek in conn.execute("SELECT kok, gun, oturum, ornek FROM ben_kok WHERE kok LIKE '@%'"):
        if (o, ornek) in suz_ornek or hassas_konu(ornek):
            continue
        gunler.setdefault(kok, set()).add(gun)
    aday = [f"{kok[1:]} ({len(g)} gün)" for kok, g in sorted(gunler.items(), key=lambda x: (-len(x[1]), x[0]))
            if len(g) >= 2 and max(g) >= esik[:10]][:10]
    s.append("  2+ ayrı günde bağlantı attığı yerler: " + (", ".join(aday) or "yok"))
    for tur, baslik in (("isyan", "İSYAN"), ("hukum_eksi", "OLUMSUZ HÜKÜM"), ("hukum_arti", "OLUMLU HÜKÜM"), ("hukum_sef", "ŞEFİN KAYDETTİĞİ HÜKÜM")):
        rr = [(z, m) for z, t, m in kal if t == tur]
        if tur == "hukum_sef" and not rr:
            continue
        s.append(f"{baslik} ({len(rr)}):")
        s += [f"  {z[8:10]}.{z[5:7]} \"{m[:110]}\"" for z, m in rr[:3]]
    say: dict[str, int] = {}
    for _, t, _m in kal:
        say[t] = say.get(t, 0) + 1
    s.append(f"DİĞER: \"dur / şimdi bunu\" {say.get('dur', 0)}, açık seçim {say.get('secim', 0)}, merak/bağlantı {say.get('ilgi', 0)}")
    isb = isabet(conn)
    acik = conn.execute("SELECT COUNT(*) FROM ben_tahmin WHERE sonuc = ''").fetchone()[0]
    s.append("TAHMİN: " + (", ".join(f"{t} {a}/{a + b}" for t, (a, b) in sorted(isb.items())) or "henüz yok") + f" | sonucu yazılmamış {acik}")
    s.append("ŞEFE: en çok 5 madde seç, kullanıcıya TEK ekran sun: \"Bu hafta senden öğrendiğim 5 şey; yanlışı söyle.\" Sağlık, özel hayat, inanç ve siyaset hakkında çıkarım yazma.")
    s.append("  Doğru dediği: KAYIT(ben, ilgi|kalip|cita|ritim|sinir): madde   Yanlış dediği: KAYIT(ben-red, bölüm): madde   Bitince: KAYIT(ben, haftalik): sunuldu")
    return "\n".join(s[:30])


# ---------------------------------------------------------------- KAYIT satırları (kayit_isle.py buraya yollar)

def kayit(s: dict, oturum: str, conn, simdi: datetime) -> dict:
    tur, konu, metin, z = katla(s["tur"]), (s.get("konu") or "").strip(), s["metin"], simdi.isoformat(timespec="seconds")
    if GIZLI.search(metin):
        return {"durum": "red", "mesaj": "gizli veri kalıbı: yazılmaz"}
    tablolari_kur(conn)
    kk = katla(konu)
    if tur == "tahmin":
        tid, norm = tahmin_ac(conn, oturum, konu or "genel", metin, z)
        return {"durum": "yazildi", "anahtar": f"tahmin #{tid}", "ek": "" if norm else f"serbest metin: sonucu KAYIT(sonuc, #{tid}): tuttu | tutmadı ile kapat"}
    if tur == "sonuc":
        return sonuc_yaz(conn, konu, metin, oturum, z)
    if tur in ("hukum", "isyan"):
        kisa = ((konu + ": ") if konu else "") + re.sub(r"\s+", " ", metin)[:280]
        conn.execute("INSERT OR IGNORE INTO ben_sinyal (zaman, oturum, tur, metin, kaynak, karma) VALUES (?, ?, ?, ?, 'sef', ?)",
                     (z, (oturum or "")[:8], "hukum_sef" if tur == "hukum" else "isyan", kisa, _karma((oturum or "")[:8], tur, katla(kisa)[:200])))
        return {"durum": "yazildi", "anahtar": f"ben sinyali ({tur})"}
    if tur == "fikir":
        import db  # noqa: PLC0415

        conn.commit()
        r = db.is_ekle_veya_guncelle(kulvar=kk if kk in ("para", "icerik", "sistem", "kisisel") else "kisisel", baslik=metin[:200] + ("..." if len(metin) > 200 else ""), brif="park edilen fikir (KAYIT)" + (": " + metin if len(metin) > 200 else ""),
                                     atanan_rol="sef", oncelik=3, durum="park", kaynak_oturum_id=oturum, kaynak_ortam="claude_code")
        return {"durum": "yazildi", "anahtar": f"fikir park edildi: iş #{r.get('id', '?')}"}
    if tur == "ben" and kk.startswith("haftalik"):
        conn.execute("INSERT OR IGNORE INTO ben_sinyal (zaman, oturum, tur, metin, kaynak, karma) VALUES (?, ?, 'haftalik', ?, 'sef', ?)",
                     (z, (oturum or "")[:8], metin[:200], _karma("haftalik", z[:10])))
        return {"durum": "yazildi", "anahtar": "haftalık ekran sunuldu (7 gün hatırlatılmaz)"}
    m = re.fullmatch(r"(onay|red)\s*#?\s*(\d+)", kk)
    if tur == "ben" and m:
        if not conn.execute("SELECT 1 FROM ben_kart WHERE id = ?", (int(m.group(2)),)).fetchone():
            return {"durum": "red", "mesaj": f"ben kartında #{m.group(2)} yok"}
        yeni = "onayli" if m.group(1) == "onay" else "red"
        conn.execute("UPDATE ben_kart SET durum = ?, son_tarih = ?, kaynak = 'kullanici' WHERE id = ?", (yeni, z[:10], int(m.group(2))))
        return {"durum": "yazildi", "anahtar": f"ben kartı #{m.group(2)} -> {yeni}"}
    if kk not in BOLUMLER:
        return {"durum": "red", "mesaj": f"ben kartı bölümü bilinmiyor: '{konu}' ({' | '.join(BOLUMLER)})"}
    durum = {"ben": "onayli", "ben-aday": "aday", "ben-red": "red"}[tur]
    kid, kanit, son = kart_ekle(conn, kk, metin, durum, "sef" if tur == "ben-aday" else "kullanici", z)
    return {"durum": "yazildi", "anahtar": f"ben kartı #{kid} [{kk}; {son}; kanıt {kanit}]"}


# ---------------------------------------------------------------- tur sonu denetçisi (GÖLGE: yalnız sayar, asla durdurmaz)

_SECENEK = re.compile(r"^[ \t]*(?:[-*][ \t]*)?\**\(?([A-Ea-e]|[1-5])[).:]\**[ \t]+\S", re.M)
_SORU = re.compile(r"hangi|sec(?:iyorsun|ersin|elim|im)|tercih|karar ver|onayl\w* m[iı]|ne dersin|hangisi", re.I)


def secenek_var(metin: str) -> bool:
    """Asistanın son metninde kullanıcıya seçenek sunulmuş mu (en az iki ardışık şık + soru). Kaba; gölge sayım için."""
    t = re.sub(r"```.*?```", " ", metin or "", flags=re.S)
    isaret = {_SIRA[m.group(1).lower()] for m in _SECENEK.finditer(t)}
    return {1, 2} <= isaret and "?" in t[-700:] and bool(_SORU.search(katla(t[-900:])))


def golge(metin: str, oturum: str, veri: str, simdi: datetime | None = None) -> str:
    """Seçenek sunulan turu sayar: tahmin satırı var mı yok mu. iz\\golge-YYYYAA.jsonl. Döner: '' | 'tahminli' | 'tahminsiz'."""
    if not secenek_var(metin):
        return ""
    simdi = simdi or datetime.now(TZ)
    olay = "tahminli" if re.search(r"KAYIT\s*\(\s*tahmin", metin, re.I) else "tahminsiz"
    kl = os.path.join(veri, "iz")
    os.makedirs(kl, exist_ok=True)
    with io.open(os.path.join(kl, f"golge-{simdi.strftime('%Y%m')}.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"z": simdi.isoformat(timespec="seconds"), "oturum": (oturum or "")[:8], "olay": "secenek_" + olay}, ensure_ascii=False) + "\n")
    return olay


def durum(conn) -> str:
    tablolari_kur(conn)
    say = dict(conn.execute("SELECT tur, COUNT(*) FROM ben_sinyal GROUP BY tur").fetchall())
    kart = dict(conn.execute("SELECT durum, COUNT(*) FROM ben_kart GROUP BY durum").fetchall())
    kok = conn.execute("SELECT COUNT(DISTINCT kok), COUNT(DISTINCT gun) FROM ben_kok").fetchone()
    isb = isabet(conn)
    return (f"sinyal: {say or 'yok'} | kök: {kok[0]} ({kok[1]} gün) | ben kartı: {kart or 'boş'} | tahmin: "
            + (", ".join(f"{t} {a}/{a + b}" for t, (a, b) in sorted(isb.items())) or "yok"))


def main() -> int:
    for akis in (sys.stdout, sys.stderr):
        if hasattr(akis, "reconfigure"):
            akis.reconfigure(encoding="utf-8")
    import db  # noqa: PLC0415

    a = sys.argv[1:]
    simdi = datetime.now(TZ)
    conn = db.baglan(None, busy_ms=3000)
    try:
        if "--topla" in a:
            print(json.dumps(topla_dokum(conn, a[a.index("--kok") + 1] if "--kok" in a else "", int(a[a.index("--gun") + 1]) if "--gun" in a else 2, simdi, "--hepsi" in a), ensure_ascii=False))
        elif "--tohum" in a:
            print("tohum olarak alınan tahmin:", tohum(conn, a[a.index("--tohum") + 1], simdi))
        elif "--haftalik" in a:
            print(haftalik(conn, simdi.isoformat(timespec="seconds")))
        elif "--kart" in a:
            print(kart_metni(conn, simdi.isoformat(timespec="seconds")))
        else:
            print(durum(conn))
        conn.commit()
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
