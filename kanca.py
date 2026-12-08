"""Merkez Beyin ortak kancası (Claude UserPromptSubmit + Antigravity PreInvocation).

Davranış:
- Oturumun İLK turunda: ŞEF ise tam canlı durum özeti (`beyin_durum_ozeti`); İŞÇİ ("SESSİZ İŞÇİ" ya da
  "Background (from the session that started this one)" ile açılan oturum) ise yalnız tarih/oturum satırı
  ve istemle eşleşen en çok 3 hafıza kaydı. Rol iz kaydına yazılır, sonraki turlarda da geçerlidir.
- Sonraki turlarda (token tasarrufu): Her turda aynı listeyi tekrar basmaz; YALNIZCA:
  1) Kullanıcının yeni mesajıyla eşleşen ve bu oturumda henüz gösterilmemiş hafıza kayıtlarını (işçiye değil),
  2) Son turdan bu yana BAŞKA oturumların canlı değişikliklerini (kendi yazması yalnız kaynak_oturum_id eşitse atlanır; işçiye değil),
  3) Oturum devir uyarısını (300k/50 tur yumuşak, 400k/75 tur sert; tur = yalnız kullanıcının mesajı; >60 dk mola ve >=10 tur bedava devir) fısıldar.
- Oturum izleri `beyin.db` içindeki `kanca_izleri` tablosunda `son_gorulme_sira` sırasıyla tutulur (en çok 200 oturum).
- Aktif bağlam token tahmini yöntemi — Seçilen yöntem: `transcript_path` JSONL dosyasında en son sıkıştırma/özet sınırından (`compact_boundary`, `isCompactSummary`, `/compact` veya `type=='summary'`) sonraki bayt uzunluğu 7'ye bölünerek aktif bağlam tokenı tahmin edilir; birincil yöntem son assistant usage'ıdır; böylece sıkıştırma sonrası eski şişkin dosya boyutu sahte `sert_devir` üretmez. Model adı aynı transcript'teki son ana-zincir assistant satırından okunur.
- Bakım (her çağrıda ucuz): süresi dolan kayıtları arşivle, belge senkronu (yalnız os.stat), günde bir yedek/bütünlük/budama.
- Her çağrıda süre `time.perf_counter()` ile milisaniye ölçülür ve dönen `kanca.log` dosyasına tek satır yazılır.
- Kilit: kendi bağlantısında busy_timeout 1200 ms, tek deneme; toplam 3 sn'yi geçerse kalan adımları atlar.
- Süre: kanca içi (`calistir`) kısa tutulur; süreç başlatma süresi ayrıca eklenir.
  Hata olursa sessizce `{}` döner, sohbeti asla kilitlemez.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata

_META_SATIR = re.compile(rb'\s*\{\s*"type"\s*:\s*"(?:api-request|queue-operation|last-prompt)')
_ETIKET_BLOGU = re.compile(r"<([A-Za-z][\w:.-]*)(?:\s[^>]*)?>.*?</\1\s*>", re.DOTALL)

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if BU_KLASOR not in sys.path:
    sys.path.insert(0, BU_KLASOR)

try:
    import yollar  # noqa: E402
except Exception:  # noqa: BLE001  yollar.py eksikse kanca yine sohbeti kilitlemez
    class yollar:  # noqa: N801
        @staticmethod
        def kok() -> str:
            return os.path.abspath(os.path.expanduser(os.environ.get("BEYIN_KOK") or os.path.join("~", ".ikinci-beyin")))

        @staticmethod
        def calisma_kok() -> str:
            return os.path.abspath(os.path.expanduser(os.environ.get("BEYIN_CALISMA") or yollar.kok()))

UYARI_ARALIK_SN = 600  # Y2: aynı "kod bozuk" uyarısı en çok 10 dakikada bir


def _bozuk_kod_cikisi(hata: BaseException) -> None:
    """`import db`/`import senkron` patladığında (db modülüne ihtiyaç duymadan): kanca.log'a tek satır,
    10 dakikada bir stdout'a kısa uyarı bağlamı (geçerli JSON), çıkış 0."""
    try:
        log_yol = os.environ.get("MERKEZ_KANCA_LOG") or os.path.join(yollar.kok(), "kanca.log")
        hata_t = f"{type(hata).__name__}:{str(hata)[:120]}".replace(chr(13), " ").replace(chr(10), " ")
        zaman = datetime.now(timezone(timedelta(hours=3))).isoformat(timespec="seconds")
        ust = os.path.dirname(os.path.abspath(log_yol))
        os.makedirs(ust, exist_ok=True)
        with io.open(log_yol, "a", encoding="utf-8") as f:
            f.write(
                f"[{zaman}] ms=0.00 ortam=bilinmiyor oturum=- ilk_tur=0 rol=- ata=0 karakter=0 hata={hata_t}" + chr(10)
            )
        damga_yol = os.path.join(ust, "kanca_uyari.damga")
        simdi = time.time()
        son = 0.0
        try:
            with io.open(damga_yol, "r", encoding="utf-8") as f:
                son = float(f.read().strip() or 0)
        except Exception:
            son = 0.0
        if simdi - son >= UYARI_ARALIK_SN:
            try:
                with io.open(damga_yol, "w", encoding="utf-8") as f:
                    f.write(str(simdi))
            except Exception:
                pass
            metin = (
                f"MERKEZ BEYİN ÇALIŞMIYOR: kod dosyası bozuk ({hata_t}). "
                "Şefe/kullanıcıya söyle; yedek: merkez-beyin" + chr(92) + "yedekler" + chr(92)
            )
            gravity = False
            try:
                ham = sys.stdin.read()
                g = json.loads(ham) if ham.strip() else {}
                gravity = isinstance(g, dict) and ("invocationNum" in g or "lastUserInput" in g)
            except Exception:
                gravity = False
            if gravity:
                paket = {"injectSteps": [{"systemMessage": {"systemMessage": metin}}]}
            else:
                paket = {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": metin}}
            sys.stdout.write(json.dumps(paket, ensure_ascii=False) + chr(10))
            sys.stdout.flush()
            sys.exit(0)
    except SystemExit:
        raise
    except Exception:
        pass
    sys.stdout.write("{}" + chr(10))
    sys.stdout.flush()
    sys.exit(0)


try:
    import db  # noqa: E402
except Exception as _imp_hata:  # yarım kopyalanmış/bozuk db/senkron: sohbeti asla kilitleme, çıkış 0
    _bozuk_kod_cikisi(_imp_hata)

try:  # çekme katmanı (aktif konu, çelişki, YENİ etiketi); yoksa/bozuksa kanca onsuz çalışır, sohbeti kilitlemez
    import cekme  # noqa: E402
except Exception:  # noqa: BLE001
    cekme = None

def _calisma_kok_kucuk() -> str:
    return yollar.calisma_kok().replace("/", "\\").lower().rstrip("\\")
LOG_MAKS_BAYT = 512_000
TRANSCRIPT_PENCERE_BAYT = 4 * 1024 * 1024
KANCA_BUSY_MS = 1200
TOPLAM_SURE_SN = 3.0
TEK_KELIME_SINIRI = 3  # geriye uyum: `db.ilgili_hafiza` kabul eder ama KULLANMAZ (genel kelimeyi puanlayıcı eler)
ISCI_ONEKI = "Background (from the session that started this one)"


def _log_yolunu_coz() -> str:
    return os.environ.get("MERKEZ_KANCA_LOG") or os.path.join(yollar.kok(), "kanca.log")


def _log_yaz(
    ms: float,
    ortam: str,
    oturum_id: str,
    ilk_tur: bool,
    karakter: int,
    hata: str = "-",
    zaman_iso: str = "",
    rol: str = "-",
    ata: int = 0,
) -> None:
    """Her kanca çağrısının süre ve özet bilgisini dönen kanca.log dosyasına tek satır yazar."""
    try:
        log_yol = _log_yolunu_coz()
        ust = os.path.dirname(os.path.abspath(log_yol))
        if ust:
            os.makedirs(ust, exist_ok=True)
        if os.path.isfile(log_yol) and os.path.getsize(log_yol) > LOG_MAKS_BAYT:
            os.replace(log_yol, log_yol + ".1")

        zaman = (
            zaman_iso.strip()
            if zaman_iso and zaman_iso.strip()
            else datetime.now(db.ISTANBUL_TZ).isoformat(timespec="seconds")
        )
        ortam_t = (ortam or "bilinmiyor").replace("\r", "").replace("\n", " ").strip() or "bilinmiyor"
        oturum_t = (oturum_id or "-").replace("\r", "").replace("\n", " ").strip() or "-"
        hata_t = (hata or "-").replace("\r", "").replace("\n", " ").strip() or "-"
        satir = (
            f"[{zaman}] ms={ms:.2f} ortam={ortam_t} oturum={oturum_t} "
            f"ilk_tur={1 if ilk_tur else 0} rol={rol} ata={ata} karakter={karakter} hata={hata_t}\n"
        )
        with io.open(log_yol, "a", encoding="utf-8") as f:
            f.write(satir)
    except Exception:
        pass


def _cikti_bas(metin: str, gravity_mi: bool) -> None:
    if not metin or not metin.strip():
        sys.stdout.write("{}\n")
        sys.stdout.flush()
        return
    if gravity_mi:
        paket = {"injectSteps": [{"systemMessage": {"systemMessage": metin}}]}
    else:
        paket = {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": metin,
            }
        }
    sys.stdout.write(json.dumps(paket, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _son_usage_baglam(blok: bytes) -> int:
    """Bloktaki SON ana-zincir assistant usage kaydının bağlam büyüklüğü.

    input_tokens + cache_read_input_tokens + cache_creation_input_tokens.
    Usage birikimli toplanmaz; yalnız en son kayıt alınır. Bulunamazsa 0.
    """
    for satir in reversed(blok.split(b"\n")):
        if b'"usage"' not in satir:
            continue
        try:
            o = json.loads(satir.decode("utf-8", "replace"))
        except Exception:
            continue
        if not isinstance(o, dict) or o.get("isSidechain") is True:
            continue
        msg = o.get("message")
        u = msg.get("usage") if isinstance(msg, dict) else None
        if not isinstance(u, dict):
            continue
        try:
            t = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        except Exception:
            continue
        if t > 0:
            return t
    return 0


def _son_model(blok: bytes) -> str:
    """Bloktaki SON ana-zincir assistant satırının `message.model` alanı; yoksa boş metin."""
    for satir in reversed(blok.split(b"\n")):
        if b'"model"' not in satir:
            continue
        try:
            o = json.loads(satir.decode("utf-8", "replace"))
        except Exception:
            continue
        if not isinstance(o, dict) or o.get("isSidechain") is True:
            continue
        msg = o.get("message")
        m = msg.get("model") if isinstance(msg, dict) else None
        if isinstance(m, str) and m.strip() and not m.startswith("<"):
            return m.strip()
    return ""


def _transcript_bilgi(girdi: dict) -> tuple[int, str]:
    """(aktif bağlam tokenı, model adı) çifti; transcript yoksa (0, '').

    Tek dosya okumasıyla ikisini de çıkarır. Token: sınırdan sonraki son assistant usage'ı; yoksa bayt/7.
    """
    t_yol = girdi.get("transcript_path")
    if not t_yol or not isinstance(t_yol, str) or not os.path.isfile(t_yol):
        return 0, ""
    try:
        boyut = os.path.getsize(t_yol)
        if boyut <= 0:
            return 0, ""
        baslangic = max(0, boyut - TRANSCRIPT_PENCERE_BAYT)
        with open(t_yol, "rb") as f:
            if baslangic > 0:
                f.seek(baslangic)
            blok = f.read()

        sinir_ofseti = 0
        konum = 0
        for satir in blok.splitlines(keepends=True):
            konum += len(satir)
            if (
                b"compact_boundary" in satir
                or b'"type":"summary"' in satir
                or b'"type": "summary"' in satir
                or b"<command-name>/compact</command-name>" in satir
                or (
                    b"isCompactSummary" in satir
                    and b'"isCompactSummary":false' not in satir
                    and b'"isCompactSummary": false' not in satir
                )
            ):
                sinir_ofseti = baslangic + konum

        model = _son_model(blok)
        aktif_blok = blok[max(0, sinir_ofseti - baslangic):]
        gercek = _son_usage_baglam(aktif_blok)
        if gercek > 0:
            return gercek, model
        aktif_bayt = 0
        for satir in aktif_blok.splitlines():
            if _META_SATIR.match(satir):
                continue
            aktif_bayt += len(satir)
        return int(aktif_bayt // 7), model
    except Exception:
        return 0, ""


GRAVITY_PENCERE_BAYT = 512 * 1024
_GRAVITY_KIMLIK = re.compile(r"^[A-Za-z0-9_-]{8,80}$")


def _gravity_transcript_yolu(girdi: dict) -> str:
    """Gravity transcript yolu: payload `transcriptPath` (dosya varsa), yoksa brain\\<conversationId>\\.system_generated\\logs.

    Kök MERKEZ_GRAVITY_BRAIN ile değiştirilebilir (test). Yol bulunamazsa ''.
    """
    t_yol = girdi.get("transcriptPath")
    if isinstance(t_yol, str) and t_yol and os.path.isfile(t_yol):
        return t_yol
    kimlik = str(girdi.get("conversationId") or "")
    if not _GRAVITY_KIMLIK.match(kimlik):
        return ""
    kok = os.environ.get("MERKEZ_GRAVITY_BRAIN") or os.path.join(os.path.expanduser("~"), ".gemini", "antigravity", "brain")
    yol = os.path.join(kok, kimlik, ".system_generated", "logs", "transcript.jsonl")
    return yol if os.path.isfile(yol) else ""


def _gravity_transcript_bilgi(girdi: dict) -> tuple[int, str]:
    """(bağlam tokenı, model) çifti, Gravity transcript'inden: son MODEL satırının input_tokens + cache_read_tokens.

    Claude dalıyla aynı mantık (son adımın girdi + önbellekten okunan toplamı); cache_creation alanı Gravity'de yok.
    Gerçek veri bulunamazsa (0, '') döner: tahmin/bayt kestirmesi YOK, çağıran 'tur yedeği' etiketler.
    """
    try:
        yol = _gravity_transcript_yolu(girdi)
        if not yol:
            return 0, ""
        boyut = os.path.getsize(yol)
        if boyut <= 0:
            return 0, ""
        baslangic = max(0, boyut - GRAVITY_PENCERE_BAYT)
        with open(yol, "rb") as f:
            if baslangic:
                f.seek(baslangic)
            satirlar = f.read().splitlines()
        if baslangic and satirlar:
            satirlar = satirlar[1:]  # pencere ortasında kesilmiş ilk satır
        for ham in reversed(satirlar):
            if b"input_tokens" not in ham:
                continue
            try:
                s = json.loads(ham.decode("utf-8", "replace"))
            except ValueError:
                continue
            if not isinstance(s, dict) or s.get("source") != "MODEL":
                continue
            try:
                girdi_tok = int(s.get("input_tokens") or 0)
                onbellek = int(s.get("cache_read_tokens") or 0)
            except (TypeError, ValueError):
                continue
            if girdi_tok + onbellek > 0:
                return girdi_tok + onbellek, str(s.get("model") or "")
        return 0, ""
    except Exception:  # noqa: BLE001  kanca asla bozulmaz
        return 0, ""


def _tahmini_token_hesapla(girdi: dict) -> int:
    """Claude transcript_path dosyasından aktif bağlam tokenını tahmin eder.

    Birincil yöntem: sınırdan sonraki son assistant mesajının
    usage'ı (input + cache_read + cache_creation). Usage yoksa yedek yöntem:
    `transcript_path` JSONL dosyasında en son sıkıştırma/özet
    sınırından (`compact_boundary`, `isCompactSummary`, `/compact` veya
    `type=='summary'`) sonraki bayt uzunluğu 7'ye bölünerek aktif bağlam
    tokenı tahmin edilir; böylece sıkıştırma sonrası eski şişkin dosya boyutu
    sahte `sert_devir` üretmez.
    """
    return _transcript_bilgi(girdi)[0]


def _istem_temizle(istem: str) -> str:
    """`<system-reminder>…</system-reminder>` gibi etiket bloklarını ayıklar; kalan metni döndürür."""
    t = istem
    for _ in range(4):
        yeni = _ETIKET_BLOGU.sub(" ", t)
        if yeni == t:
            break
        t = yeni
    t = re.sub(r"^\s*(?:<[^>]{0,80}>\s*)+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _senkron_izinli(db_path: str | None) -> bool:
    """Belge senkronu yalnız GERÇEK db'de (argümansız, MERKEZ_BEYIN_DB'siz) gerçek klasörlerle çalışır.

    Özel/geçici db (test, kopya üstünde deneme) gerçek çalışma klasörünü ve hafıza klasörünü okumaz;
    yine de istenirse MERKEZ_CALISMA_KOK ortam değişkeniyle açık kök verilir. MERKEZ_SENKRON=0 kapatır.
    """
    if os.environ.get("MERKEZ_SENKRON") == "0":
        return False
    if os.environ.get("MERKEZ_CALISMA_KOK"):
        return True
    return db_path is None and not os.environ.get("MERKEZ_BEYIN_DB")


ISCI_ISARETLERI = ("SESSİZ İŞÇİ", "SESSIZ ISCI")
ISCI_PENCERE = 200
_TR_ASCII = str.maketrans("İŞÇĞÖÜ", "ISCGOU")
_ISCI_ISARET_DESENI = re.compile(r"SESS[İI]Z\s+[İI][ŞS][ÇC][İI]")
_BAS_BUYUK_KOSU = re.compile(r"^\s*(?:[A-ZÇĞİÖŞÜ]{2,}[.,:;!]*(?:\s+|$))+")


def _rol_belirle(istem: str) -> str:
    """İlk tur isteminden rol: 'isci' ya da 'sef'. İşçi tespiti YALNIZ istemin BAŞINDA yapılır:

    istem `Background (from the session that started this one)` ile başlıyorsa ya da (etiket blokları
    ayıklanmış istemin) ilk 200 karakterinde BÜYÜK HARFLİ `SESSİZ İŞÇİ` (ya da ASCII `SESSIZ ISCI`; virgül/nokta
    ve `TAZE DENETÇİ` gibi ek rol sözcükleri tespiti bozmaz) geçiyorsa. Metnin ortasında geçen küçük harfli
    "sessiz işçi" şefi işçi yapmaz.
    """
    if istem.lstrip().startswith(ISCI_ONEKI):
        return "isci"
    temiz = _istem_temizle(istem)
    if temiz.startswith(ISCI_ONEKI):
        return "isci"
    bas = unicodedata.normalize("NFC", temiz[:ISCI_PENCERE])
    if any(i in bas for i in ISCI_ISARETLERI) or _ISCI_ISARET_DESENI.search(bas):
        return "isci"
    return "sef"


# ---------------------------------------------------------------- v3 (Adım 1): rol, saat, sağlık, gösterim izi
TAZE_GUN = 3            # bu kadar gündür güncellenmemiş iş/öneri/not satırı kartta "canlı" diye basılmaz, sayıya iner
SAAT_ARALIK_DK = 10     # sonraki turlarda saat satırı en sık bu aralıkla basılır (şef saat ölçmek için komut koşmasın)
SEF_IMZA_PENCERE = 600
# İsteğe bağlı: şef oturumuna verdiğin özel ad (ör. BEYIN_SEF_OTURUM_ADI="ANA OTURUM"); verilirse imzaya eklenir.
_SEF_OZEL_AD = (os.environ.get("BEYIN_SEF_OTURUM_ADI") or "").strip()
_SEF_IMZASI = re.compile(
    r"şef oturumu zinciri|tek şef oturumu|şef oturumu|Önceki şef|ROL:\s*ŞEF|DEVİR KARTI"
    + ("|" + re.escape(_SEF_OZEL_AD) if _SEF_OZEL_AD else ""),
    re.IGNORECASE,
)
_KONULAR_SATIRI = re.compile(r"KONULAR:\s*([^|.\n]{2,200})")
_GUNLER = ("Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz")
_GIZLI = re.compile(
    r"sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{12,}|AIza[0-9A-Za-z_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abpr]-|eyJ[A-Za-z0-9_-]{20,}"
    r"|(?:\d[ -]?){13,19}|(?:sifre|şifre|parola|password|passwd|token|api[_ -]?key|secret|cvv|cvc|pin)\s*[:=]\s*\S+",
    re.IGNORECASE,
)


def _rol_coz(istem: str) -> tuple[str, str]:
    """İlk tur isteminden (rol, gerekçe). v3: arka plan önekiyle açılan her oturum işçi DEĞİLDİR.

    - gövdenin başında BÜYÜK HARFLİ `SESSİZ İŞÇİ` -> ('isci', 'sessiz_isci')  [kesin işçi, terfi etmez]
    - arka plan öneki + gövdenin ilk 600 karakterinde şef zinciri imzası -> ('sef', 'devir_imzasi')
    - arka plan öneki, imza yok -> ('isci', 'arka_plan')  [kullanıcının ilk gerçek mesajında şefe terfi eder]
    - öneksiz -> ('sef', 'dogrudan')
    """
    temiz = _istem_temizle(istem)
    arka = istem.lstrip().startswith(ISCI_ONEKI) or temiz.startswith(ISCI_ONEKI)
    govde = temiz[len(ISCI_ONEKI):].lstrip(" :") if temiz.startswith(ISCI_ONEKI) else temiz
    bas = unicodedata.normalize("NFC", govde[:ISCI_PENCERE])
    if any(i in bas for i in ISCI_ISARETLERI) or _ISCI_ISARET_DESENI.search(bas):
        return "isci", "sessiz_isci"
    if arka and _SEF_IMZASI.search(unicodedata.normalize("NFC", govde[:SEF_IMZA_PENCERE])):
        return "sef", "devir_imzasi"
    if arka:
        return "isci", "arka_plan"
    return "sef", "dogrudan"


def _konular_cek(temiz: str) -> list[str]:
    """Devir kartındaki `KONULAR: a, b, c |` satırından konu adları (en çok 4)."""
    m = _KONULAR_SATIRI.search(temiz or "")
    if not m:
        return []
    return [k.strip().lower() for k in m.group(1).split(",") if k.strip()][:4]


def _veri_klasoru(db_path: str | None) -> str:
    """Veritabanının durduğu klasör: iz, sağlık ve günlük damga dosyaları burada tutulur (testte geçici klasör)."""
    try:
        return os.path.dirname(os.path.abspath(str(db._db_yolunu_coz(db_path))))
    except Exception:  # noqa: BLE001
        return BU_KLASOR


def _saat_satiri(simdi_str: str, onceki_damga: dict) -> tuple[str, str]:
    """(satır, damgaya yazılacak zaman). Son basımdan beri SAAT_ARALIK_DK geçmediyse satır boş döner."""
    try:
        dt = db._iso_coz(simdi_str)
        son = str(onceki_damga.get("saat") or "")
        if son:
            fark = (dt - db._iso_coz(son)).total_seconds() / 60.0
            if 0 <= fark < SAAT_ARALIK_DK:
                return "", son
        return f"SAAT: {dt.strftime('%H:%M')} ({dt.strftime('%d.%m')} {_GUNLER[dt.weekday()]})", simdi_str
    except Exception:  # noqa: BLE001
        return "", str(onceki_damga.get("saat") or "")


def _saglik_satiri(db_path: str | None, simdi_str: str) -> tuple[str, bool]:
    """gunluk.py'nin yazdığı saglik.json'dan (satır, sorun_mu). Günlük bakım hiç kurulmadıysa sessiz."""
    try:
        kl = _veri_klasoru(db_path)
        yol = os.path.join(kl, "saglik.json")
        damga_var = os.path.isfile(os.path.join(kl, "gunluk.damga"))
        if not os.path.isfile(yol):
            return ("SAĞLIK: günlük kontrol tetiklendi ama sonuç dosyası yok (python gunluk.py ile elle koş)", True) if damga_var else ("", False)
        with io.open(yol, encoding="utf-8") as f:
            d = json.load(f)
        z = str(d.get("zaman") or "")
        yas_saat = (db._iso_coz(simdi_str) - db._iso_coz(z)).total_seconds() / 3600.0
        if yas_saat > 48:
            return f"SAĞLIK: günlük kontrol {int(yas_saat // 24)} gündür koşmadı (son {z[:16]}); elle: python gunluk.py", True
        if d.get("sorun"):
            return f"SAĞLIK SORUNU ({z[5:16]}): " + "; ".join(str(s) for s in d["sorun"][:3]), True
        return f"SAĞLIK: tamam ({z[8:10]}.{z[5:7]} {z[11:16]}: {d.get('ozet', '')})", False
    except Exception:  # noqa: BLE001
        return "", False


def _gunluk_tetikle(db_path: str | None, simdi_str: str) -> bool:
    """Günde bir kez gunluk.py'yi ayrı süreçte başlatır (yalnız GERÇEK veritabanında; test/kopyada çalışmaz)."""
    try:
        if not (db_path is None and not os.environ.get("MERKEZ_BEYIN_DB")) and os.environ.get("MERKEZ_GUNLUK") != "1":
            return False
        betik = os.path.join(BU_KLASOR, "gunluk.py")
        if not os.path.isfile(betik):
            return False
        kl = _veri_klasoru(db_path)
        damga = os.path.join(kl, "gunluk.damga")
        bugun = simdi_str[:10]
        if os.path.isfile(damga):
            with io.open(damga, encoding="utf-8") as f:
                if f.read().strip() == bugun:
                    return False
        with io.open(damga, "w", encoding="utf-8") as f:
            f.write(bugun)
        import subprocess  # noqa: PLC0415

        bayrak = 0x00000008 | 0x08000000 | 0x00000200 if os.name == "nt" else 0  # DETACHED | NO_WINDOW | NEW_GROUP
        subprocess.Popen(
            [sys.executable, "-X", "utf8", "-B", betik],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=bayrak, close_fds=True, cwd=BU_KLASOR,
        )
        return True
    except Exception:  # noqa: BLE001
        return False


def _iz_yaz(db_path: str | None, kayit: dict) -> None:
    """Gösterim izi: her kanca çağrısında ne basıldığının tek satırı (neden.py bunu okur). Hata sızdırmaz."""
    try:
        kl = os.path.join(_veri_klasoru(db_path), "iz")
        os.makedirs(kl, exist_ok=True)
        ay = str(kayit.get("z") or "")[:7].replace("-", "") or "bilinmiyor"
        with io.open(os.path.join(kl, f"gosterim-{ay}.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(kayit, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


def _devir_konu_satirlari(conn: sqlite3.Connection, konular: list[str], bugun: str, imza_harita: dict) -> list[str]:
    """Devir kartındaki KONULAR için konu başına en yeni 2 kayıt + 1 kilitli karar (en çok 8 satır)."""
    satirlar: list[str] = []
    if cekme is None:
        return satirlar
    for konu in konular:
        try:
            rows = cekme.konu_kayitlari(conn, konu, bugun, 2, 1)
        except Exception:  # noqa: BLE001
            rows = []
        for r in rows:
            if len(satirlar) >= 8:
                return satirlar
            if r["anahtar"] in imza_harita and imza_harita[r["anahtar"]] == cekme.imza(r["icerik"]):
                continue
            satirlar.append(cekme.kayit_satiri("KONU " + konu + ("/karar" if r["kategori"] == "karar" else ""), r))
            imza_harita[r["anahtar"]] = cekme.imza(r["icerik"])
    return satirlar


# ---------------------------------------------------------------- v3 (Adım 2): KAYIT sonucu, yarım kalanlar, yakım satırı
def _kayit_geri(db_path: str | None, oturum_id: str) -> str:
    """kayit_isle.py'nin bu oturum için bıraktığı sonuçları (yazıldı/reddedildi) bir kez basar ve dosyadan düşer."""
    try:
        yol = os.path.join(_veri_klasoru(db_path), "kayit-geri.jsonl")
        if not os.path.isfile(yol) or os.path.getsize(yol) == 0:
            return ""
        benim: list[str] = []
        kalan: list[str] = []
        with io.open(yol, encoding="utf-8") as f:
            for l in f:
                try:
                    j = json.loads(l)
                except Exception:  # noqa: BLE001
                    continue
                if j.get("oturum") == oturum_id:
                    benim.append(str(j.get("mesaj") or ""))
                else:
                    kalan.append(l if l.endswith("\n") else l + "\n")
        if not benim:
            return ""
        with io.open(yol + ".tmp", "w", encoding="utf-8") as f:
            f.writelines(kalan[-200:])
        os.replace(yol + ".tmp", yol)
        return "KAYIT SONUCU: " + " | ".join(benim[:8]) + (f" | +{len(benim) - 8}" if len(benim) > 8 else "")
    except Exception:  # noqa: BLE001
        return ""


def _yarim_satirlari(conn: sqlite3.Connection, bugun: str) -> list[str]:
    """Şef kartı için: KAYIT(yarim) ile bırakılmış, süresi dolmamış yarım işler (en çok 5)."""
    try:
        rows = conn.execute(
            f"SELECT anahtar, icerik, guncelleme_zamani FROM hafiza WHERE anahtar LIKE 'yarim.%' AND {db._GECERLI_SQL} "
            "ORDER BY guncelleme_zamani DESC LIMIT 5",
            (bugun,),
        ).fetchall()
    except sqlite3.Error:
        return []
    if not rows:
        return []
    return [f"YARIM KALANLAR ({len(rows)}; bitince KAYIT(bitti, anahtar): not):"] + [
        f"  - {r['anahtar']} ({(r['guncelleme_zamani'] or '')[8:10]}.{(r['guncelleme_zamani'] or '')[5:7]}): "
        + (cekme.kisalt(r["icerik"], 200) if cekme is not None else (r["icerik"] or "")[:200])
        for r in rows
    ]


def _yakim_satiri(db_path: str | None, simdi_str: str) -> str:
    """gunluk.py'nin ürettiği yakim.json'dan tek satır (8 günden eskiyse basılmaz)."""
    try:
        yol = os.path.join(_veri_klasoru(db_path), "yakim.json")
        if not os.path.isfile(yol) or (time.time() - os.path.getmtime(yol)) > 8 * 86400:
            return ""
        with io.open(yol, encoding="utf-8") as f:
            return str(json.load(f).get("satir") or "")
    except Exception:  # noqa: BLE001
        return ""


def _isci_istem_arama(temiz: str) -> str:
    """İşçi ilk isteminden ARAMA metni: `Background (...)` öneki, `SESSİZ İŞÇİ` işareti ve baştaki BÜYÜK HARFLİ rol
    etiketleri (`TAZE DENETÇİ`, `GÖREV`…) atılır; yoksa rol sözcükleri aramayı `not.iscilik-arkada` gibi kartlara çeker."""
    t = unicodedata.normalize("NFC", temiz)
    if t.startswith(ISCI_ONEKI):
        t = t[len(ISCI_ONEKI):]
    bas, geri = t[:ISCI_PENCERE], t[ISCI_PENCERE:]
    bas = _ISCI_ISARET_DESENI.sub(" ", bas)
    bas = re.sub(r"\s+", " ", bas).strip(" .,:;")
    bas = _BAS_BUYUK_KOSU.sub("", bas + " ", count=1)
    return (re.sub(r"\s+", " ", bas + geri)).strip()


def _db_damgasi_al(conn: sqlite3.Connection) -> dict:
    """Oturum izine yazılacak veritabanı damgası (sınırdaki satırlar tekrar basılmasın diye izlenir)."""
    h_id = conn.execute("SELECT COALESCE(MAX(id), 0) FROM hafiza").fetchone()[0]
    h_zaman = conn.execute("SELECT COALESCE(MAX(guncelleme_zamani), '') FROM hafiza").fetchone()[0]
    a_id = conn.execute("SELECT COALESCE(MAX(id), 0) FROM hafiza_arsiv").fetchone()[0]
    i_id = conn.execute("SELECT COALESCE(MAX(id), 0) FROM is_kuyrugu").fetchone()[0]
    i_zaman = conn.execute("SELECT COALESCE(MAX(guncelleme_zamani), '') FROM is_kuyrugu").fetchone()[0]
    h_goruldu = [
        f"{r['anahtar']}|{r['guncelleme_zamani']}"
        for r in conn.execute(
            "SELECT anahtar, guncelleme_zamani FROM hafiza WHERE guncelleme_zamani = ? LIMIT 50", (h_zaman,)
        ).fetchall()
    ] if h_zaman else []
    i_goruldu = [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM is_kuyrugu WHERE guncelleme_zamani = ? LIMIT 50", (i_zaman,)
        ).fetchall()
    ] if i_zaman else []
    isl_id = conn.execute("SELECT COALESCE(MAX(id), 0) FROM islenmemis").fetchone()[0]
    tas = db.tasnifsiz_listele(conn=conn)[:50]
    return {
        "isl_id": isl_id,
        "tas": tas,
        "h_id": h_id,
        "h_zaman": h_zaman,
        "h_goruldu": h_goruldu,
        "a_id": a_id,
        "i_id": i_id,
        "i_zaman": i_zaman,
        "i_goruldu": i_goruldu,
    }


def _kendi_yazmasi_mi(kaynak_oturum_id: str | None, oturum_id: str) -> bool:
    """Değişiklik bu oturumun kendi yazması mı? YALNIZ kaynak_oturum_id eşitse. Kimliksiz kayıt yabancıdır."""
    k_oturum = (kaynak_oturum_id or "").strip()
    return bool(k_oturum) and k_oturum == (oturum_id or "").strip()


def _yeni_hafiza_kayitlari(onceki_damga: dict, oturum_id: str, conn: sqlite3.Connection, en_cok: int = 4) -> list[dict]:
    """Başka oturum/ortamın (Antigravity dahil) son turdan beri yazdığı/güncellediği canlı hafıza kayıtları
    (kendi yazması yalnız kaynak_oturum_id eşitse atlanır). Etiket "YENİ" olarak basılır (cekme katmanı)."""
    if not onceki_damga:
        return []
    h_zaman = str(onceki_damga.get("h_zaman") or "")
    if "h_zaman" in onceki_damga:
        gorulen = set(onceki_damga.get("h_goruldu") or [])
        adaylar = conn.execute(
            """
            SELECT * FROM hafiza
            WHERE guncelleme_zamani >= ? AND COALESCE(katman, 'kayit') != 'belge' AND anahtar NOT LIKE 'limit.%'
            ORDER BY guncelleme_zamani DESC, id DESC LIMIT 40
            """,
            (h_zaman,),
        ).fetchall()
        adaylar = [h for h in adaylar if f"{h['anahtar']}|{h['guncelleme_zamani']}" not in gorulen]
    else:
        adaylar = conn.execute(
            """
            SELECT * FROM hafiza WHERE id > ? AND COALESCE(katman, 'kayit') != 'belge' AND anahtar NOT LIKE 'limit.%'
            ORDER BY id DESC LIMIT 40
            """,
            (int(onceki_damga.get("h_id", 0)),),
        ).fetchall()
    return [dict(h) for h in adaylar if not _kendi_yazmasi_mi(h["kaynak_oturum_id"], oturum_id)][:en_cok]


def _son_degisiklikleri_bul(
    onceki_damga: dict,
    oturum_id: str,
    conn: sqlite3.Connection,
) -> list[str]:
    """Başka oturumların son turdan beri yaptığı hafıza/arşiv/iş güncellemelerini yakalar."""
    if not onceki_damga:
        return []
    farklar: list[str] = []

    # --- arşive inenler (ezilen / süresi dolan / temizlik) ---
    eski_a_id = int(onceki_damga.get("a_id", 0))
    arsivler = conn.execute(
        """
        SELECT anahtar, yerine_gecen, arsiv_turu FROM hafiza_arsiv
        WHERE id > ? AND arsiv_turu IN ('ezildi', 'suresi_doldu', 'temizlik')
          AND anahtar NOT LIKE 'md.%' AND anahtar NOT LIKE 'not.%'
        ORDER BY id DESC LIMIT 12
        """,
        (eski_a_id,),
    ).fetchall()
    sayi = 0
    for a in arsivler:
        yerine = (a["yerine_gecen"] or "").strip()
        if yerine:
            sahip = conn.execute("SELECT kaynak_oturum_id FROM hafiza WHERE anahtar = ?", (yerine,)).fetchone()
            if sahip is not None and _kendi_yazmasi_mi(sahip["kaynak_oturum_id"], oturum_id):
                continue
            ek = f"(yerine {yerine})"
        else:
            ek = "(süresi doldu)" if a["arsiv_turu"] == "suresi_doldu" else f"({a['arsiv_turu']})"
        farklar.append(f"  * [ARŞİVE İNDİ] {a['anahtar']} {ek}")
        sayi += 1
        if sayi >= 4:
            break

    # --- iş kuyruğu: >= ve (id) izi ile saniye çözünürlüğü kaçırmaz ---
    eski_i_id = int(onceki_damga.get("i_id", 0))
    eski_i_zaman = str(onceki_damga.get("i_zaman", ""))
    i_gorulen = set(onceki_damga.get("i_goruldu") or [])
    yeni_isler = conn.execute(
        """
        SELECT id, kulvar, durum, baslik, atanan_rol, kaynak_oturum_id, guncelleme_zamani
        FROM is_kuyrugu
        WHERE id > ? OR ( ? != '' AND guncelleme_zamani >= ? )
        ORDER BY id DESC LIMIT 40
        """,
        (eski_i_id, eski_i_zaman, eski_i_zaman),
    ).fetchall()
    sayi = 0
    for i in yeni_isler:
        if i["id"] <= eski_i_id and i["guncelleme_zamani"] == eski_i_zaman and i["id"] in i_gorulen:
            continue
        if _kendi_yazmasi_mi(i["kaynak_oturum_id"], oturum_id):
            continue
        farklar.append(
            f"  * [İş Kuyruğu] #{i['id']} [{i['kulvar']}|{i['durum']}] {i['baslik']} -> {i['atanan_rol']}"
        )
        sayi += 1
        if sayi >= 4:
            break
    return farklar


def _log_hata_uyarisi(simdi_iso: str = "", saat: int = 24) -> str:
    """Son `saat` saatteki hatalı kanca çağrılarını (`hata=` dolu satırlar) sayar; yoksa ''.
    Log'un son ~256 KB'ı okunur. Kanca hataları sessiz `{}` ile yutulur; bu satır görünür kılar."""
    try:
        yol = _log_yolunu_coz()
        if not os.path.isfile(yol):
            return ""
        boyut = os.path.getsize(yol)
        with open(yol, "rb") as f:
            if boyut > 262144:
                f.seek(boyut - 262144)
            metin = f.read().decode("utf-8", "replace")
        simdi = db._iso_coz(db._simdi_iso(simdi_iso))
        sinir = simdi - db.timedelta(hours=saat)
        n = 0
        son = ""
        for satir in metin.splitlines():
            m = re.match(r"\[([^\]]+)\].*? hata=(.*)$", satir)
            if not m or m.group(2).strip() in ("", "-"):
                continue
            try:
                if db._iso_coz(m.group(1)) < sinir:
                    continue
            except ValueError:
                continue
            n += 1
            son = m.group(2).strip()
        if not n:
            return ""
        return f"KANCA: son {saat} saatte {n} hatalı çağrı (kanca.log); sonuncu: {son[:80]}"
    except Exception:  # noqa: BLE001
        return ""


def _yeni_kuyruk_ozetleri(onceki_damga: dict, conn: sqlite3.Connection, oturum_id: str = "") -> list[str]:
    """Şef için SONRAKİ turlarda DELTA: son turdan beri kuyruğa YENİ düşen KARARLAR satırları ve yeni konusuz
    kayıtlar bir kez basılır (damgada `isl_id`/`tas` yoksa — eski oturum — basılmaz). Yeni süresi dolan karar
    zaten `[ARŞİVE İNDİ] ... (süresi doldu)` satırıyla bir kez gelir."""
    satirlar: list[str] = []
    if "isl_id" in onceki_damga:
        yeni = conn.execute(
            "SELECT id, metin FROM islenmemis WHERE durum = 'bekliyor' AND id > ? AND dosya <> 'Gelen Kutusu.md' AND substr(dosya, 1, 13) <> 'yakalananlar/' "
            "ORDER BY id LIMIT 4",
            (int(onceki_damga.get("isl_id") or 0),),
        ).fetchall()
        yeni_tel = conn.execute(
            "SELECT id, metin FROM islenmemis WHERE durum = 'bekliyor' AND id > ? AND dosya = 'Gelen Kutusu.md' "
            "ORDER BY id LIMIT 4",
            (int(onceki_damga.get("isl_id") or 0),),
        ).fetchall()
        if yeni_tel:
            toplam_tel = conn.execute(
                "SELECT COUNT(*) FROM islenmemis WHERE durum = 'bekliyor' AND id > ? AND dosya = 'Gelen Kutusu.md'",
                (int(onceki_damga.get("isl_id") or 0),),
            ).fetchone()[0]
            satirlar.append(f"işlenmemiş {toplam_tel} telefon notu (Gelen Kutusu; karar ise hafiza_yaz kanit=islenmemis:<id>):")
            for y in yeni_tel:
                m = y["metin"] if len(y["metin"]) <= 200 else y["metin"][:197] + "..."
                satirlar.append(f"    #{y['id']} {m}")
        yeni_yak = conn.execute(
            "SELECT id, metin FROM islenmemis WHERE durum = 'bekliyor' AND id > ? AND substr(dosya, 1, 13) = 'yakalananlar/' "
            "ORDER BY id LIMIT 4",
            (int(onceki_damga.get("isl_id") or 0),),
        ).fetchall()
        if yeni_yak:
            satirlar.append("YENİ Yakala (Ctrl+Alt+B) kartı beyne düştü (fikir/karar ise hafiza_yaz kanit=islenmemis:<id>, değilse islenmemis_gec):")
            for y in yeni_yak:
                m = y["metin"] if len(y["metin"]) <= 160 else y["metin"][:157] + "..."
                satirlar.append(f"    #{y['id']} {m}")
        if yeni:
            toplam = conn.execute(
                "SELECT COUNT(*) FROM islenmemis WHERE durum = 'bekliyor' AND id > ? AND dosya <> 'Gelen Kutusu.md' AND substr(dosya, 1, 13) <> 'yakalananlar/'",
                (int(onceki_damga.get("isl_id") or 0),),
            ).fetchone()[0]
            satirlar.append(f"KARARLAR.md'ye YENİ düşen, beyne işlenmemiş {toplam} satır (karar ise hafiza_yaz kanit=islenmemis:<id>):")
            for y in yeni:
                m = y["metin"] if len(y["metin"]) <= 200 else y["metin"][:197] + "..."
                satirlar.append(f"    #{y['id']} {m}")
    if "tas" in onceki_damga:
        gorulen = set(onceki_damga.get("tas") or [])
        yeni_tas = [
            r["anahtar"]
            for r in conn.execute(
                "SELECT anahtar, kaynak_oturum_id FROM hafiza WHERE COALESCE(katman, 'kayit') = 'kayit' "
                "AND COALESCE(konu, '') IN ('', 'tasnifsiz') ORDER BY id DESC"
            ).fetchall()
            if r["anahtar"] not in gorulen and not _kendi_yazmasi_mi(r["kaynak_oturum_id"], oturum_id)
        ]
        if yeni_tas:
            satirlar.append(f"YENİ konusuz (tasnifsiz) {len(yeni_tas)} kayıt: " + ", ".join(yeni_tas[:8]))
    return satirlar


_KULLANICI_DISI = re.compile(
    r"^\s*(?:Another Claude session sent a message|\[Subagent hand-back\]|Background \(from the session|<task-notification|<agent-message"
    r"|Base directory for this skill|Stop hook feedback|\[Request interrupted|Caveat: The messages below)",
    re.IGNORECASE,
)


def _kullanici_mesaji_mi(temiz: str) -> bool:
    """Alt ajan dönüşü / başka oturum mesajı kullanıcının sözü değildir: sorguya ve konu penceresine girmez."""
    return bool(temiz) and not _KULLANICI_DISI.match(temiz)


def _imza_haritasi(onceki_damga: dict, anahtar_liste: list[str]) -> dict:
    """anahtar -> içerik imzası. Eski iz (imza alanı yok): listedeki anahtarlar 'görüldü' (imza None) sayılır."""
    h = dict(onceki_damga.get("imza") or {})
    for a in anahtar_liste:
        h.setdefault(a, None)
    return h


def _goruldu_mu(imza_harita: dict, kayit: dict) -> bool:
    """Bu içerik bu oturumda zaten gösterildi mi? İçerik değiştiyse (imza farklı) HAYIR."""
    if kayit["anahtar"] not in imza_harita:
        return False
    eski = imza_harita[kayit["anahtar"]]
    return eski is None or eski == cekme.imza(kayit["icerik"])


def _cekme_blogu(
    conn: sqlite3.Connection,
    oturum_id: str,
    istem_arama: str,
    mesajlar: list[str],
    onceki_damga: dict,
    imza_harita: dict,
    yeni_rows: list[dict],
    eslesen: list[dict],
    simdi_iso: str,
    ilk_tur: bool,
) -> dict:
    """Mesaj başı hafıza satırları (en çok SATIR_TAVAN): ÇELİŞKİ > YENİ > KONU > İLGİLİ.

    Döner: {'celiski': [...], 'yeni': [...], 'diger': [...], 'konu': str, 'celiski_gorulen': [...]}.
    `imza_harita` yerinde güncellenir (yalnız BASILAN ve kendi yazılan kayıtlar işaretlenir; sığmayanlar sonraki mesaja kalır)."""
    bugun = db._bugun(simdi_iso)
    sonuc = {"celiski": [], "yeni": [], "diger": [], "konu": str(onceki_damga.get("konu") or ""), "celiski_gorulen": []}
    konu, _skor = cekme.aktif_konu(conn, mesajlar, bugun, [str(e.get("konu") or "") for e in eslesen])
    sonuc["konu"] = konu
    onceki_son = str(onceki_damga.get("son_konu") or onceki_damga.get("konu") or "")
    zorla = bool(konu) and konu != onceki_son  # kısa kopuş (konu boşa düşüp dönme) tekrar basma sayılmaz
    sonuc["son_konu"] = konu or onceki_son
    konu_rows = cekme.konu_kayitlari(conn, konu, bugun) if konu else []

    basilan: set[str] = set()
    kalan = cekme.SATIR_TAVAN

    # ÇELİŞKİ (en önemli; kullanıcıya o mesajda sorulur)
    gorulen = set(onceki_damga.get("celiski") or [])
    karar_adaylari = [r for r in konu_rows if r["kategori"] == "karar"] + list(eslesen)
    for sig, satir in cekme.celiskileri_bul(conn, bugun, konu_rows, yeni_rows, karar_adaylari, istem_arama, gorulen)[:2]:
        sonuc["celiski"].append(satir)
        gorulen.add(sig)
        kalan -= 1
    sonuc["celiski_gorulen"] = list(gorulen)[-60:]

    # YENİ: başka oturum/ortamın yazdığı (içerik daha önce aynen gösterilmediyse)
    for r in yeni_rows:
        if kalan <= 0 or len(sonuc["yeni"]) >= 3:
            break
        if _goruldu_mu(imza_harita, r):
            continue
        sonuc["yeni"].append(cekme.kayit_satiri(f"  * YENİ [{r.get('kaynak_model') or '?'}]", r))
        imza_harita[r["anahtar"]] = cekme.imza(r["icerik"])
        basilan.add(r["anahtar"])
        kalan -= 1

    # KONU: konunun en yeni 2 kaydı + kilitli kararlar (konu değişince hepsi, yoksa yalnız yeni/değişen)
    for r in konu_rows:
        if r["anahtar"] in basilan:
            continue
        if _kendi_yazmasi_mi(r.get("kaynak_oturum_id"), oturum_id):
            imza_harita[r["anahtar"]] = cekme.imza(r["icerik"])
            continue
        if _goruldu_mu(imza_harita, r) and (ilk_tur or not zorla):  # ilk turda özet zaten bastı: tekrar yok
            continue
        if kalan <= 0:
            break
        etiket = "KONU " + konu + "/karar" if r["kategori"] == "karar" else "KONU " + konu
        sonuc["diger"].append(cekme.kayit_satiri(etiket, r))
        imza_harita[r["anahtar"]] = cekme.imza(r["icerik"])
        basilan.add(r["anahtar"])
        kalan -= 1

    # İLGİLİ (son mesajdan FTS): ilk turda özet zaten basıyor
    if not ilk_tur:
        for r in eslesen:
            if kalan <= 0:
                break
            if r["anahtar"] in basilan or _goruldu_mu(imza_harita, r):
                continue
            sonuc["diger"].append(cekme.kayit_satiri("İLGİLİ", r))
            imza_harita[r["anahtar"]] = cekme.imza(r["icerik"])
            basilan.add(r["anahtar"])
            kalan -= 1
    return sonuc


def _damga_cekme_alanlari(damga: dict, cb: dict | None, mesajlar: list[str], imza_harita: dict) -> None:
    damga["mesajlar"] = mesajlar[-4:]
    damga["imza"] = dict(list(imza_harita.items())[-80:])
    if cb is not None:
        damga["konu"] = cb["konu"]
        damga["son_konu"] = cb.get("son_konu", "")
        damga["celiski"] = cb["celiski_gorulen"]


def calistir(girdi: dict, simdi_iso: str = "", db_path: str | None = None) -> tuple[str, bool]:
    """Girdi sözlüğünü işler, (enjekte_edilecek_metin, gravity_mi) döndürür."""
    baslangic = time.perf_counter()
    ortam = "bilinmiyor"
    oturum_id = "-"
    ilk_tur_mu = False
    metin = ""
    hata_tur = "-"
    rol = "-"
    rol_neden = "-"
    terfi = False
    istem_arama = ""
    anahtar_liste: list[str] = []
    iz_once: set[str] = set()
    ata_pid = 0
    conn = None

    def sure_var() -> bool:
        return (time.perf_counter() - baslangic) < TOPLAM_SURE_SN

    try:
        gravity_mi = False
        if "invocationNum" in girdi or "lastUserInput" in girdi:
            gravity_mi = True
            ortam = "antigravity"
            oturum_id = str(girdi.get("conversationId") or "gravity-varsayilan")
            yollar = [
                str(x).replace("/", "\\").lower().rstrip("\\")
                for x in (girdi.get("workspacePaths") or [])
                if str(x).strip()
            ]
            # Antigravity'de yalnız kullanıcının yeni mesajında (invocationNum == 0) ve çalışma alanında çalış
            if girdi.get("invocationNum", 0) != 0:
                metin = ""
                return metin, True
            if not yollar or not any(y.startswith(_calisma_kok_kucuk()) for y in yollar):
                metin = ""
                return metin, True
            istem_ham = (girdi.get("lastUserInput") or "").strip()
            model_girdi = str(girdi.get("modelName") or girdi.get("model") or "")
            transcript_token, transcript_model = _gravity_transcript_bilgi(girdi)
        else:
            istem_ham = (girdi.get("prompt") or girdi.get("user_prompt") or "").strip()
            oturum_id = str(girdi.get("session_id") or "claude-varsayilan")
            ortam = "claude_code"
            model_girdi = str(girdi.get("model") or "")
            transcript_token, transcript_model = _transcript_bilgi(girdi)

        istem_temiz = _istem_temizle(istem_ham)
        kullanici_mesaji = _kullanici_mesaji_mi(istem_temiz)
        # SORGU her mesajda kullanıcının SON mesajından kurulur (alt ajan dönüşü/başka oturum mesajı sorgu olmaz)
        istem_arama = istem_temiz[:350] if kullanici_mesaji else ""
        model = transcript_model or model_girdi or "bilinmiyor"

        try:
            conn = db.baglan(db_path, busy_ms=KANCA_BUSY_MS, deneme=1)
        except db.BeyinDbYok as exc:
            # Sessizce boş beyin KURMA: tek satır uyarı bas, çık (çıkış kodu 0)
            hata_tur = "db_yok"
            metin = str(exc)
            return metin, gravity_mi
        oturum_iz = db.kanca_iz_oku(oturum_id, conn=conn)
        ilk_tur_mu = oturum_iz is None
        onceki_damga = (oturum_iz or {}).get("damga") or {}
        anahtar_liste = list((oturum_iz or {}).get("anahtarlar") or [])
        gosterilen_anahtarlar = set(anahtar_liste)
        iz_once = set(anahtar_liste)
        rol = str(onceki_damga.get("rol") or "")
        rol_neden = str(onceki_damga.get("rol_neden") or "")
        if not rol:
            rol, rol_neden = _rol_coz(istem_ham) if ilk_tur_mu else ("sef", "iz_yok")
        # v3: arka planla açılmış ama kullanıcının konuştuğu oturum şeftir; ilk gerçek mesajında tam kart basılır.
        # (rol_neden boş = v3 öncesi açılmış oturum: canlıya alındığı anda açık duran şef oturumu da terfi eder)
        terfi = (not ilk_tur_mu) and rol == "isci" and rol_neden in ("", "arka_plan") and kullanici_mesaji
        if terfi:
            rol, rol_neden = "sef", "terfi"
        kart_turu = ilk_tur_mu or terfi
        devir_konulari: list[str] = []
        if ilk_tur_mu and rol == "isci":
            istem_arama = _isci_istem_arama(istem_temiz)[:350]
        elif ilk_tur_mu and rol_neden == "devir_imzasi":
            istem_arama = ""  # devir metni serbest sorgu olmaz (uzun metin rastgele kayıt çeker); yalnız KONULAR satırı
            devir_konulari = _konular_cek(istem_temiz)
        mesajlar = list(onceki_damga.get("mesajlar") or [])
        if kullanici_mesaji and istem_temiz:
            mesajlar.append(istem_temiz[:300])
        mesajlar = mesajlar[-4:]
        imza_harita = _imza_haritasi(onceki_damga, anahtar_liste)

        kilitli = False
        # claude atası yalnız oturumda bir kez aranır (ctypes yüklemesi görece pahalı); damgada saklanır (-1 = bulunamadı)
        ata_degeri = int(onceki_damga.get("ata") or 0)
        if ortam == "claude_code" and ata_degeri == 0:
            bulunan = db.ata_claude_pid()
            ata_degeri = bulunan if bulunan > 0 else -1
        ata_pid = max(ata_degeri, 0)
        try:
            nabiz = db.oturum_nabiz(
                oturum_id=oturum_id,
                ortam=ortam,
                model=model,
                tur_artis=1,
                tur_sayilsin=bool(kullanici_mesaji),  # alt ajan dönüşü / sistem bildirimi tur sayılmaz
                tahmini_token=transcript_token,
                simdi_iso=simdi_iso,
                conn=conn,
                surec_pid=ata_pid,
            )
        except sqlite3.OperationalError:
            kilitli = True
            nabiz = db.oturum_nabiz(
                oturum_id=oturum_id, ortam=ortam, model=model, tur_artis=0,
                tahmini_token=transcript_token, simdi_iso=simdi_iso, conn=conn,
            )

        # BAKIM: her çağrıda ucuz; kilit/süre sorununda sessizce atlanır
        bakim_hata = ""
        if not kilitli and sure_var():
            try:
                db.suresi_dolanlari_arsivle(simdi_iso, conn=conn)
                if sure_var() and _senkron_izinli(db_path):
                    import senkron  # noqa: PLC0415

                    senkron.senkronla_hizli(conn=conn)
                    try:
                        import kasa_kopru  # noqa: PLC0415

                        if kasa_kopru.ayna_acik_mi(db_path):
                            kasa_kopru.hata_logla(kasa_kopru.yenile(conn=conn), "kanca")  # hata sızmaz, kanca.log'a
                    except Exception:  # noqa: BLE001
                        pass
                if sure_var():
                    db.bakim_gunluk(conn, simdi_iso)
                if sure_var():
                    _gunluk_tetikle(db_path, nabiz["son_etkilesim_zamani"])
            except sqlite3.OperationalError:
                kilitli = True
            except Exception as exc:  # noqa: BLE001
                bakim_hata = f"bakim:{type(exc).__name__}:{str(exc)[:60]}"
        if bakim_hata:
            hata_tur = bakim_hata

        # İLK TUR (ya da v3 terfi turu: arka planla açılmış oturumda kullanıcının ilk gerçek mesajı)
        if kart_turu:
            ilgi = 0.5 if db.anlamli_kelime_sayisi(istem_arama) >= 2 else 0.0
            gosterilenler: list[str] = []
            on_uyari: list[str] = []
            saglik_metni = ""
            if rol != "isci":
                if (u := _log_hata_uyarisi(simdi_iso)):
                    on_uyari.append(u)
                saglik_metni, saglik_sorun = _saglik_satiri(db_path, nabiz["son_etkilesim_zamani"])
                if saglik_sorun:
                    on_uyari.append(saglik_metni)
                    saglik_metni = ""
            metin = db.beyin_durum_ozeti(
                taze_gun=TAZE_GUN,
                konu_ipucu=istem_arama,
                ortam=ortam,
                oturum_id=oturum_id,
                simdi_iso=nabiz["son_etkilesim_zamani"],
                rol=rol,
                asgari_ilgi=ilgi,
                gosterilen=gosterilenler,
                tek_kelime_siniri=TEK_KELIME_SINIRI,
                conn=conn,
                uyarilar=on_uyari or None,
            )
            if ortam == "antigravity" and not nabiz["tahmini_token"]:
                metin = metin.replace("token=ölçülmüyor", "token ölçülemedi, tur yedeği", 1)
            if saglik_metni:
                metin = metin + chr(10) + saglik_metni
            if devir_konulari and sure_var():
                try:
                    ek_konu = _devir_konu_satirlari(conn, devir_konulari, db._bugun(nabiz["son_etkilesim_zamani"]), imza_harita)
                    if ek_konu:
                        metin = metin + chr(10) + "DEVİR KONULARI:" + chr(10) + chr(10).join(ek_konu)
                except sqlite3.OperationalError:
                    kilitli = True
            for a in gosterilenler:
                if a not in gosterilen_anahtarlar:
                    gosterilen_anahtarlar.add(a)
                    anahtar_liste.append(a)
            cb = None
            if rol != "isci" and cekme is not None and sure_var():
                try:
                    for r in conn.execute(
                        f"SELECT anahtar, icerik FROM hafiza WHERE anahtar IN ({','.join('?' * len(gosterilenler))})",
                        gosterilenler,
                    ).fetchall() if gosterilenler else []:
                        imza_harita[r["anahtar"]] = cekme.imza(r["icerik"])
                    eslesen0 = db.ilgili_hafiza(istem_arama, 3, 0.5, TEK_KELIME_SINIRI, conn) if len(istem_arama) >= 6 else []
                    cb = _cekme_blogu(conn, oturum_id, istem_arama, mesajlar, onceki_damga, imza_harita, [], eslesen0,
                                      simdi_iso or nabiz["son_etkilesim_zamani"], True)
                    ek = cb["celiski"] + cb["diger"]
                    if ek:
                        metin = metin + chr(10) + chr(10).join(ek)
                except sqlite3.OperationalError:
                    kilitli = True
            for a in imza_harita:
                if a not in gosterilen_anahtarlar:
                    gosterilen_anahtarlar.add(a)
                    anahtar_liste.append(a)
            if not kilitli and sure_var():
                try:
                    damga = _db_damgasi_al(conn)
                    damga["rol"] = rol
                    damga["rol_neden"] = rol_neden
                    damga["saat"] = nabiz["son_etkilesim_zamani"]
                    damga["ata"] = ata_degeri
                    _damga_cekme_alanlari(damga, cb, mesajlar, imza_harita)
                    db.kanca_iz_yaz(
                        oturum_id=oturum_id,
                        damga=damga,
                        anahtarlar=anahtar_liste[-50:],
                        maks_oturum=200,
                        conn=conn,
                    )
                except sqlite3.OperationalError:
                    pass
            if rol != "isci":
                ekler = _yarim_satirlari(conn, db._bugun(nabiz["son_etkilesim_zamani"]))
                if (y := _yakim_satiri(db_path, nabiz["son_etkilesim_zamani"])):
                    ekler.append(y)
                # Devirle açılan oturumun ilk istemini önceki şef yazar: kullanıcının sözü değildir, sinyal sayılmaz.
                if not kilitli and sure_var():  # veritabanı kilitliyken ek bekleme yok: kancanın 3 sn sınırı korunur
                    ekler.extend(_ben_satirlari(conn, oturum_id, kullanici_mesaji and rol_neden != "devir_imzasi", istem_temiz,
                                                nabiz["son_etkilesim_zamani"], True))
                if ekler:
                    metin = metin + chr(10) + chr(10).join(ekler)
            if (g := _kayit_geri(db_path, oturum_id)):
                metin = metin + chr(10) + g
            return metin, gravity_mi

        # SONRAKİ TURLAR: yalnızca delta
        parcalar: list[str] = []

        if nabiz["devir_durumu"] != "normal":
            if ortam == "antigravity" and not nabiz["tahmini_token"]:
                token_metni = "ölçülemedi, tur yedeği"
            else:
                token_metni = f"token={nabiz['tahmini_token']}"
            parcalar.append(
                f"[OTURUM BEKÇİSİ - {nabiz['devir_durumu'].upper()}] "
                f"tur={nabiz['tur_sayisi']} {token_metni} mola={nabiz['mola_dakika']}dk -> {nabiz['devir_notu']}"
            )

        cb = None
        if rol != "isci":
            canli_farklar = _son_degisiklikleri_bul(onceki_damga, oturum_id, conn)
            yeni_kuyruk = _yeni_kuyruk_ozetleri(onceki_damga, conn, oturum_id)
            yeni_rows = _yeni_hafiza_kayitlari(onceki_damga, oturum_id, conn)
            eslesen: list[dict] = []
            if len(istem_arama) >= 6 and sure_var():
                ilgi = 0.5 if db.anlamli_kelime_sayisi(istem_arama) >= 2 else 0.0
                eslesen = db.ilgili_hafiza(istem_arama, 4, ilgi, TEK_KELIME_SINIRI, conn)
            if cekme is not None and sure_var():
                cb = _cekme_blogu(conn, oturum_id, istem_arama, mesajlar, onceki_damga, imza_harita, yeni_rows, eslesen,
                                  simdi_iso or nabiz["son_etkilesim_zamani"], False)
            if cb and cb["celiski"]:
                parcalar.append("\n".join(cb["celiski"]))
            if canli_farklar or (cb and cb["yeni"]):
                parcalar.append(
                    "MERKEZ BEYİN CANLI SENKRON (son turdan beri değişenler):\n"
                    + "\n".join((cb["yeni"] if cb else []) + canli_farklar)
                )
            if yeni_kuyruk:
                parcalar.append("MERKEZ BEYİN YENİ UYARILAR:\n" + "\n".join(yeni_kuyruk))
            if cb and cb["diger"]:
                parcalar.append("\n".join(cb["diger"]))
            for a in imza_harita:
                if a not in gosterilen_anahtarlar:
                    gosterilen_anahtarlar.add(a)
                    anahtar_liste.append(a)

        saat_metni, saat_damga = _saat_satiri(nabiz["son_etkilesim_zamani"], onceki_damga)
        if rol != "isci" and saat_metni:
            parcalar.insert(0, saat_metni)

        if not kilitli and sure_var():
            try:
                damga = _db_damgasi_al(conn)
                damga["rol"] = rol
                damga["rol_neden"] = rol_neden
                damga["saat"] = saat_damga
                damga["ata"] = ata_degeri
                _damga_cekme_alanlari(damga, cb, mesajlar, imza_harita)
                db.kanca_iz_yaz(
                    oturum_id=oturum_id,
                    damga=damga,
                    anahtarlar=anahtar_liste[-50:],
                    maks_oturum=200,
                    conn=conn,
                )
            except sqlite3.OperationalError:
                pass

        if rol != "isci" and not kilitli and sure_var():
            parcalar.extend(_ben_satirlari(conn, oturum_id, kullanici_mesaji, istem_temiz, nabiz["son_etkilesim_zamani"], False))
        if (g := _kayit_geri(db_path, oturum_id)):
            parcalar.append(g)
        metin = "\n".join(parcalar) if parcalar else ""
        return metin, gravity_mi
    except Exception as exc:
        hata_tur = f"{type(exc).__name__}: {str(exc)[:120]}"
        raise
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        ms = (time.perf_counter() - baslangic) * 1000.0
        _log_yaz(
            ms=ms,
            ortam=ortam,
            oturum_id=oturum_id,
            ilk_tur=ilk_tur_mu,
            karakter=len(metin),
            hata=hata_tur,
            zaman_iso=simdi_iso,
            rol=rol,
            ata=ata_pid,
        )
        if rol != "-":  # erken çıkışlar (Antigravity ara çağrısı, çalışma alanı dışı) ize yazılmaz
            _iz_yaz(db_path, {
                "z": simdi_iso.strip() or datetime.now(db.ISTANBUL_TZ).isoformat(timespec="seconds"),
                "oturum": oturum_id[:12], "ortam": ortam, "rol": rol, "neden": rol_neden,
                "ilk": int(ilk_tur_mu), "terfi": int(terfi), "karakter": len(metin), "ms": round(ms, 1), "hata": hata_tur,
                "sorgu": "" if _GIZLI.search(istem_arama or "") else (istem_arama or "")[:80],
                "anahtar": [a for a in anahtar_liste if a not in iz_once][:20],
            })


def _ben_satirlari(conn, oturum_id: str, kullanici_mesaji: bool, istem_temiz: str, simdi_str: str, kart: bool) -> list[str]:
    """v3 Adım 5-6: sıra bekçisi satırı (sira.py), ben kartı satırları ve kullanıcı mesajından sinyal + tahmin sonucu (ben.py).

    Modül kurulu değilse ya da hata olursa sessizce boş döner: kanca bu yüzden asla düşmez."""
    cikti: list[str] = []
    try:
        if kart:
            try:
                import sira  # noqa: PLC0415

                if (s := sira.satir(conn, simdi_str)):
                    cikti.append(s)
            except Exception:  # noqa: BLE001  (sıra satırı hata verirse konuşulacak/müşteri satırı ve ben sinyali yine çalışsın)
                pass
            try:  # ayrı try: biri patlayınca öbürü yine basılsın
                import sira  # noqa: PLC0415

                if (k := sira.konusulacak_satiri(conn, simdi_str)):
                    cikti.append(k)
            except Exception:  # noqa: BLE001
                pass
        import ben  # noqa: PLC0415

        if kullanici_mesaji and istem_temiz:
            if (g := ben.mesaj_isle(conn, oturum_id, istem_temiz, simdi_str)):
                cikti.append(g)
        if kart:
            cikti.extend(ben.kart_satirlari(conn, simdi_str))
    except Exception:  # noqa: BLE001
        pass
    return cikti


def kapali_mi() -> bool:
    """Acil kapatma: kanca.py'nin yanında KAPALI adlı dosya varsa kanca hiçbir şey basmaz (veritabanına da dokunmaz)."""
    return os.path.exists(os.path.join(BU_KLASOR, "KAPALI"))


def main() -> None:
    baslangic = time.perf_counter()
    calistir_cagrildi = False
    if kapali_mi():
        sys.stdout.write("{}\n")
        sys.stdout.flush()
        return
    try:
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8")
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        ham = sys.stdin.read()
        girdi = json.loads(ham) if ham.strip() else {}
        calistir_cagrildi = True
        metin, gravity_mi = calistir(girdi)
        _cikti_bas(metin, gravity_mi)
    except Exception as exc:
        if not calistir_cagrildi:
            ms = (time.perf_counter() - baslangic) * 1000.0
            _log_yaz(
                ms=ms,
                ortam="bilinmiyor",
                oturum_id="-",
                ilk_tur=False,
                karakter=0,
                hata=f"{type(exc).__name__}: {str(exc)[:120]}",
            )
        sys.stdout.write("{}\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
