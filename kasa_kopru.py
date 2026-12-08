"""Merkez Beyin <-> Obsidian kasası köprüsü.

İKİ YÖN, İKİ AYRI İŞ:
1) AYNA (beyin -> kasa, tek yönlü): beyin tek gerçek. Kasada `Beyin (otomatik)\\` klasörüne beyinden üretilmiş
   okunur notlar yazılır; içerik değişmediyse dosyaya DOKUNULMAZ (eşitleme/Obsidian gereksiz yenilenmez).
2) GELEN KUTUSU (kasa -> beyin): `Gelen Kutusu.md` "## Yeni" bölümündeki işlenmemiş satırlar `islenmemis`
   kuyruğuna (dosya='Gelen Kutusu.md') alınır, satır sonuna `✓beyne#<id>` işareti düşülür (silinmez); aynı satır
   iki kez alınmaz (karma + işaret).

Tetik: kanca.py (her istemde), mcp_beyin.py (yazan araçlardan sonra), Stop kancası (`python kasa_kopru.py --yenile`).
Gizli veri (kart/kimlik/IP/anahtar) taşıyan kayıt aynalanmaz.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os

import yollar  # noqa: E402
import re
import shutil
import sys
import time
from datetime import datetime, timedelta

_BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if _BU_KLASOR not in sys.path:
    sys.path.insert(0, _BU_KLASOR)

import db  # noqa: E402

AYNA_KLASORU = "Beyin (otomatik)"
ARSIV_KLASORU = "Arşiv (bayat)"

# Kasa görünümü kısa tutulur; beyindeki veri değişmez.
NOT_SATIR_SINIRI = 40  # dosyanın toplam satırı (başlık+üstbilgi dahil)
NOT_ICERIK_SATIRI = NOT_SATIR_SINIRI - 4  # başlık, boş, OTOMATİK satırı, boş
SON_GUN = 14
KISA_METIN = 160
SON7_GUN = 7
SON7_SATIR = 60  # "Son 7 gün.md" içerik satırı (diğer notlar NOT_ICERIK_SATIRI)
GELEN_KUTUSU = "Gelen Kutusu.md"
GELEN_DOSYA_ETIKETI = "Gelen Kutusu.md"
BAYAT_NOTLAR = (
    os.path.join("Ben", "Profil.md"),
    "Günlük Düzen.md",
    "00 Başla.md",
    "Çalışma sistemi.md",
    "Yönlendirme yetkisi.md",
)
_ISARET_DESENI = re.compile(r"\s*✓beyne#(\d+)\s*$")
_IP_DESENI = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_TARIH_SATIRI = re.compile(r"^> OTOMATİK.*$", re.MULTILINE)


def kasa_klasoru() -> str:
    env = os.environ.get("MERKEZ_KASA_KLASORU")
    if env:
        return env
    return yollar.kasa_klasoru()


# ŞALTER: bu dosya varsa gerçek kasaya ne yazılır ne de oradan okunur.
# Yeniden bağlamak için dosyayı silmek yeter. Test/özel kasa (MERKEZ_KASA_KLASORU ya da kasa= verilen çağrı) etkilenmez.
KAPALI_BAYRAK = os.path.join(yollar.kok(), "kasa_baglanti_kapali")


def baglanti_kesik_mi() -> bool:
    return not os.environ.get("MERKEZ_KASA_KLASORU") and os.path.exists(KAPALI_BAYRAK)


def _kasa_kapali(kasa: str | None) -> bool:
    """Şalter kapalıyken gerçek kasaya giden HER yazma/taşıma yolu durur (kasa=None ya da gerçek kasa yolu verilmiş)."""
    if not baglanti_kesik_mi():
        return False
    if kasa is None:
        return True
    try:
        return os.path.normcase(os.path.abspath(kasa)) == os.path.normcase(os.path.abspath(kasa_klasoru()))
    except Exception:  # noqa: BLE001
        return True


def hata_logla(sonuc, kaynak: str) -> None:
    """yenile() sonucundaki hataları kanca.log'a tek satır yazar (sohbete/ekrana basmaz, hiç hata sızdırmaz).
    Anahtar `kasa_hata=` (başında boşluklu ` hata=` yok): kancanın sohbete basan hata sayacına girmez."""
    try:
        if not isinstance(sonuc, dict):
            return
        parca = [f"{k}={sonuc[k]}" for k in ("hata", "gelen_hata", "ayna_hata") if sonuc.get(k)]
        if not parca:
            return
        log_yol = os.environ.get("MERKEZ_KANCA_LOG") or os.path.join(yollar.kok(), "kanca.log")
        zaman = datetime.now().astimezone().isoformat(timespec="seconds")
        metin = " | ".join(parca).replace("\r", " ").replace("\n", " ")
        with open(log_yol, "a", encoding="utf-8") as f:
            f.write(f"[{zaman}] kasa_kopru kaynak={kaynak} kasa_hata={metin}\n")
    except Exception:  # noqa: BLE001
        pass


def ayna_acik_mi(db_path: str | None = None) -> bool:
    """Gerçek db + gerçek kasada çalışır; özel/geçici db (test) gerçek kasaya yazmaz. MERKEZ_KASA_AYNA=0 kapatır."""
    if os.environ.get("MERKEZ_KASA_AYNA") == "0":
        return False
    if os.environ.get("MERKEZ_KASA_KLASORU"):
        return True
    if baglanti_kesik_mi():
        return False
    return db_path is None and not os.environ.get("MERKEZ_BEYIN_DB")


# --------------------------------------------------------------------------------------
# AYNA
# --------------------------------------------------------------------------------------

_GRUP_KONU_ADI = {"park-listesi": "Park"}


def _gizli_mi(icerik: str) -> bool:
    try:
        if db._gizli_veri_turu(icerik):
            return True
    except Exception:  # noqa: BLE001
        return True  # süzgeç çalışmadıysa gizli say: kasaya yazılmaz
    return bool(_IP_DESENI.search(icerik))


_SON_GIZLI = [0]  # son _kayitlari_al çağrısında süzgece takılan kayıt sayısı (içerik hiçbir yerde gösterilmez)


def _kayitlari_al(conn, kategoriler=(), konular=(), konu_haric=(), bugun: str = "") -> list:
    kosul = ["COALESCE(katman, 'kayit') = 'kayit'", "(COALESCE(gecerlilik_bitis, '') = '' OR gecerlilik_bitis >= ?)"]
    params: list = [bugun]
    if kategoriler:
        kosul.append("kategori IN (%s)" % ",".join("?" * len(kategoriler)))
        params.extend(kategoriler)
    if konular:
        kosul.append("COALESCE(konu, '') IN (%s)" % ",".join("?" * len(konular)))
        params.extend(konular)
    if konu_haric:
        kosul.append("COALESCE(konu, '') NOT IN (%s)" % ",".join("?" * len(konu_haric)))
        params.extend(konu_haric)
    sql = (
        "SELECT anahtar, kategori, icerik, COALESCE(konu,'') AS konu, guncelleme_zamani, COALESCE(gecerlilik_bitis,'') AS gecerlilik_bitis FROM hafiza WHERE "
        + " AND ".join(kosul)
        + " ORDER BY konu, anahtar"
    )
    tum = conn.execute(sql, params).fetchall()
    gorunen = [r for r in tum if not _gizli_mi(r["icerik"] or "")]
    _SON_GIZLI[0] = len(tum) - len(gorunen)
    return gorunen


def _tek_satir(metin: str, sinir: int = KISA_METIN) -> str:
    s = " ".join((metin or "").split())
    return (s[:sinir].rstrip() + "...") if len(s) > sinir else s


def _kes(satirlar: list, atilan: int, ne: str, gizli: int = 0, butce: int = 0) -> list:
    """Satır bütçesine sığdır; sığmayanı '+N <ne> beyinde', süzgece takılanı '+N gizlendi' satırıyla bildir."""
    butce = (butce or NOT_ICERIK_SATIRI) - (1 if gizli else 0)
    if len(satirlar) + (1 if atilan else 0) > butce:
        fazla = len(satirlar) + 1 - butce
        atilan += fazla
        satirlar = satirlar[: len(satirlar) - fazla]
    if atilan:
        satirlar = satirlar + [f"+{atilan} {ne} beyinde"]
    if gizli:
        satirlar = satirlar + [f"+{gizli} gizlendi"]
    return satirlar

def _kayit_govdesi(kayitlar, baslik: str, bugun: str = "", gizli: int = 0) -> str:
    """Kısa görünüm: geçerlilik süresi olanlar + son SON_GUN günün kayıtları, kayıt başına tek satır."""
    bugun = bugun or datetime.now().strftime("%Y-%m-%d")
    try:
        sinir_gun = (datetime.strptime(bugun, "%Y-%m-%d") - timedelta(days=SON_GUN)).strftime("%Y-%m-%d")
    except ValueError:
        sinir_gun = ""
    secilen, atilan = [], 0
    for r in kayitlar:
        tarih = (r["guncelleme_zamani"] or "")[:10]
        suresiz_degil = bool((r["gecerlilik_bitis"] or "").strip()) if "gecerlilik_bitis" in r.keys() else False
        if suresiz_degil or tarih >= sinir_gun:
            secilen.append(r)
        else:
            atilan += 1
    secilen.sort(key=lambda r: ((r["guncelleme_zamani"] or ""), r["anahtar"]), reverse=True)
    satirlar = []
    for r in secilen:
        konu = f", {r['konu']}" if r["konu"] else ""
        satirlar.append(
            f"- **{r['anahtar']}** ({(r['guncelleme_zamani'] or '')[:10]}{konu}): {_tek_satir(r['icerik'])}"
        )
    if not satirlar and not atilan:
        return "\n".join([f"# {baslik}", "", "_Şu an kayıt yok._"] + ([f"+{gizli} gizlendi"] if gizli else []))
    if not satirlar:
        satirlar = [f"_Son {SON_GUN} günde kayıt yok._"]
    return "\n".join([f"# {baslik}", ""] + _kes(satirlar, atilan, "kayıt", gizli))


def _is_govdesi(conn) -> str:
    sira = ("bekliyor_kullanici", "calisiyor", "denetimde", "sirada", "konusulacak", "park")
    ad = {
        "bekliyor_kullanici": "kullanıcıyı bekliyor",
        "calisiyor": "Çalışıyor",
        "denetimde": "Denetimde",
        "sirada": "Sırada",
        "konusulacak": "Konuşulacak",
        "park": "Park",
    }
    rows = conn.execute(
        "SELECT id, kulvar, baslik, brif, atanan_rol, oncelik, durum FROM is_kuyrugu WHERE durum <> 'bitti' "
        "ORDER BY CASE WHEN kulvar = 'para' THEN 0 ELSE 1 END, oncelik, id"
    ).fetchall()
    # başlığı gizli veri taşıyan iş hiç gösterilmez, yalnız "+N gizlendi" sayısına girer
    gizli_baslik = [r for r in rows if _gizli_mi(r["baslik"] or "")]
    rows = [r for r in rows if not _gizli_mi(r["baslik"] or "")]
    if not rows and not gizli_baslik:
        return "# Açık işler\n\n_Açık iş yok._"
    if not rows:
        return f"# Açık işler\n\n_Gösterilebilir iş yok._\n+{len(gizli_baslik)} gizlendi"
    gizli = len(gizli_baslik) + sum(1 for r in rows if (r["brif"] or "").strip() and _gizli_mi(" ".join(r["brif"].split())[:KISA_METIN]))
    satirlar, atilan, doldu = [], 0, False
    for d in sira:
        grup = [r for r in rows if r["durum"] == d]
        if not grup:
            continue
        for i, r in enumerate(grup):
            ek = 0 if i else 1  # grup başlığı
            if doldu or len(satirlar) + ek + 1 > NOT_ICERIK_SATIRI - 1 - (1 if gizli else 0):
                doldu = True
                atilan += 1
                continue
            if i == 0:
                satirlar.append(f"## {ad[d]} ({len(grup)})")
            brif = _tek_satir(r["brif"])
            satir = f"- [{r['kulvar']}] #{r['id']} {r['baslik']} ({r['atanan_rol']}, öncelik {r['oncelik']})"
            if brif and not _gizli_mi(brif):
                satir += f": {brif}"
            satirlar.append(satir)
    if atilan:
        satirlar.append(f"+{atilan} iş beyinde")
    if gizli:
        satirlar.append(f"+{gizli} gizlendi")
    return "\n".join(["# Açık işler", ""] + satirlar)

# Müşteri konuları (Müşteriler.md notuna gider): BEYIN_MUSTERI_KONULARI="konu-1,konu-2"
MUSTERI_KONULARI = tuple(k.strip() for k in os.environ.get("BEYIN_MUSTERI_KONULARI", "musteri-a,musteri-b").split(",") if k.strip())


def _son7_govdesi(conn, bugun: str) -> str:
    """Son SON7_GUN günde beyne yazılan her şey (hafıza + iş kuyruğu), yeniden eskiye, kayıt başına tek satır."""
    sinir = (datetime.strptime(bugun, "%Y-%m-%d") - timedelta(days=SON7_GUN - 1)).strftime("%Y-%m-%d")  # bugün dahil tam 7 gün
    girdiler: list[tuple[str, str]] = []
    for r in conn.execute(
        "SELECT anahtar, kategori, COALESCE(konu,'') AS konu, icerik, guncelleme_zamani FROM hafiza "
        "WHERE COALESCE(katman, 'kayit') = 'kayit' AND substr(guncelleme_zamani, 1, 10) >= ?",
        (sinir,),
    ).fetchall():
        girdiler.append((r["guncelleme_zamani"] or "", f"[{r['kategori']}/{r['konu'] or '-'}] {r['anahtar']}: {r['icerik'] or ''}"))
    for r in conn.execute(
        "SELECT id, kulvar, baslik, brif, durum, guncelleme_zamani FROM is_kuyrugu WHERE substr(guncelleme_zamani, 1, 10) >= ?",
        (sinir,),
    ).fetchall():
        girdiler.append((r["guncelleme_zamani"] or "", f"[is/{r['kulvar']}] #{r['id']} {r['baslik']} ({r['durum']}): {r['brif'] or ''}"))
    girdiler.sort(key=lambda g: g[0], reverse=True)
    satirlar, gizli = [], 0
    for zaman, metin in girdiler:
        if _gizli_mi(metin):
            gizli += 1
            continue
        try:
            z = datetime.strptime(zaman[:16], "%Y-%m-%dT%H:%M").strftime("%d.%m %H:%M")
        except ValueError:
            z = zaman[:10]
        satirlar.append(f"{z} {_tek_satir(metin)}")
    if not satirlar and not gizli:
        return "# Son 7 gün\n\n_Son 7 günde kayıt yok._"
    if not satirlar:
        satirlar = ["_Gösterilebilir kayıt yok._"]
    return "\n".join(["# Son 7 gün", ""] + _kes(satirlar, 0, "kayıt", gizli, SON7_SATIR))


def ayna_notlari(conn, bugun: str = "") -> dict[str, str]:
    """{dosya_adi: govde} (başlık satırı hariç). Saf okuma."""
    bugun = bugun or datetime.now().strftime("%Y-%m-%d")
    notlar: dict[str, str] = {}

    def kayit_notu(baslik, **kw):
        kayitlar = _kayitlari_al(conn, bugun=bugun, **kw)
        return _kayit_govdesi(kayitlar, baslik, bugun, _SON_GIZLI[0])

    notlar["Profil ve para.md"] = kayit_notu("Profil ve para", kategoriler=("profil", "fiyat"), konu_haric=MUSTERI_KONULARI)
    notlar["Kurallar.md"] = kayit_notu(
        "Kurallar ve çalışma düzeni", kategoriler=("kural", "calisma_duzeni", "zevk_ret_onay"), konu_haric=("park-listesi",)
    )
    notlar["Park edilenler.md"] = kayit_notu("Park edilenler", konular=("park-listesi",))
    notlar["Müşteriler.md"] = kayit_notu("Müşteriler", konular=MUSTERI_KONULARI)
    notlar["Kararlar.md"] = kayit_notu(
        "Kararlar, içerik, varlıklar, orkestrasyon",
        kategoriler=("karar", "icerik", "hesap_varlik", "orkestrasyon"),
        konu_haric=MUSTERI_KONULARI + ("park-listesi",),
    )
    notlar["Açık işler.md"] = _is_govdesi(conn)
    notlar["Son 7 gün.md"] = _son7_govdesi(conn, bugun)
    return notlar


def _baslik_satiri(simdi: str) -> str:
    return (
        f"> OTOMATİK, elle düzenleme (bir sonraki yenilemede silinir). Kaynak: Merkez Beyin. Tarih: {simdi}. "
        "Değiştirmek için beyne yaz (hafiza_yaz / is_yonet)."
    )


def _tam_metin(govde: str, simdi: str) -> str:
    satirlar = govde.split("\n", 1)
    ust = satirlar[0]
    alt = satirlar[1] if len(satirlar) > 1 else ""
    return f"{ust}\n\n{_baslik_satiri(simdi)}\n{alt}\n"


def _tarihsiz(metin: str) -> str:
    return _TARIH_SATIRI.sub("", metin.replace("\r\n", "\n")).strip()


def _atomik_yaz(yol: str, metin: str, newline: str = "\n") -> None:
    """Aynı klasörde eşsiz geçici dosya + os.replace; hata olursa geçici silinir, hata yukarı atılır."""
    import tempfile  # noqa: PLC0415

    klasor = os.path.dirname(os.path.abspath(yol))
    fd, gecici = tempfile.mkstemp(prefix="." + os.path.basename(yol) + ".", suffix=".tmp", dir=klasor)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as f:
            f.write(metin)
        os.replace(gecici, yol)
    except BaseException:
        try:
            os.remove(gecici)
        except OSError:
            pass
        raise


def ayna_yaz(conn, kasa: str | None = None, simdi: str = "") -> dict:
    """Aynayı üretir; yalnız içerik değişen dosyayı yazar. {'yazilan': [...], 'ayni': n}"""
    if _kasa_kapali(kasa):
        return {"yazilan": [], "ayni": 0, "kapali": True}
    kasa_arg = kasa
    kasa = kasa or kasa_klasoru()
    if not os.path.isdir(kasa):
        return {"yazilan": [], "ayni": 0, "hata": "kasa klasörü yok"}
    klasor = os.path.join(kasa, AYNA_KLASORU)
    os.makedirs(klasor, exist_ok=True)
    simdi = simdi or datetime.now().strftime("%d.%m.%Y %H:%M")
    yazilan, ayni = [], 0
    for ad, govde in ayna_notlari(conn).items():
        yol = os.path.join(klasor, ad)
        yeni_tam = _tam_metin(govde, simdi)
        try:
            with open(yol, "r", encoding="utf-8-sig") as f:
                eski = f.read()
        except OSError:
            eski = None
        if eski is not None and _tarihsiz(eski) == _tarihsiz(yeni_tam):
            ayni += 1
            continue
        if _kasa_kapali(kasa_arg):  # şalter döngü ortasında kapanmış olabilir: her yazımdan hemen önce bak
            return {"yazilan": yazilan, "ayni": ayni, "kapali": True}
        _atomik_yaz(yol, yeni_tam)
        yazilan.append(ad)
    return {"yazilan": yazilan, "ayni": ayni}


def bayat_arsivle(kasa: str | None = None) -> list[str]:
    """Bayat notları silmeden `Arşiv (bayat)\\` klasörüne taşır (idempotent: kaynak yoksa atlar)."""
    if _kasa_kapali(kasa):
        return []
    kasa = kasa or kasa_klasoru()
    hedef_klasor = os.path.join(kasa, ARSIV_KLASORU)
    tasinan = []
    for rel in BAYAT_NOTLAR:
        kaynak = os.path.join(kasa, rel)
        if not os.path.isfile(kaynak):
            continue
        os.makedirs(hedef_klasor, exist_ok=True)
        ad = os.path.basename(rel)
        hedef = os.path.join(hedef_klasor, ad)
        if os.path.exists(hedef):
            taban, uz = os.path.splitext(ad)
            hedef = os.path.join(hedef_klasor, f"{taban} ({datetime.now().strftime('%d%m%H%M%S')}){uz}")
        shutil.move(kaynak, hedef)
        tasinan.append(rel)
    return tasinan


# --------------------------------------------------------------------------------------
# GELEN KUTUSU -> BEYIN
# --------------------------------------------------------------------------------------


def _satir_karmasi(metin: str) -> str:
    norm = " ".join(_ISARET_DESENI.sub("", metin).split()).lower()
    return "gk." + hashlib.sha256(norm.encode("utf-8")).hexdigest()[:10]


def _yeni_satirlari_bul(govde_satirlari: list[str]) -> list[tuple[int, str]]:
    """(satir_indeksi, temiz_metin): '## Yeni' bölümündeki aday satırlar (işaretli olanlar dahil, çağıran ayıklar)."""
    sonuc = []
    icinde = False
    for i, ham in enumerate(govde_satirlari):
        s = ham.strip()
        if re.match(r"^##\s+", s):
            icinde = db._tr_katla(s.lstrip("# ").strip()) == "yeni"
            continue
        if not icinde or not s or s.startswith(">") or s.startswith("#"):
            continue
        temiz = re.sub(r"^[-*+]\s+(\[[ xX]\]\s+)?", "", s).strip()
        if len(temiz) < 6:
            continue
        sonuc.append((i, s))
    return sonuc


def gelen_kutusu_al(conn, kasa: str | None = None, simdi: str = "") -> dict:
    """İşlenmemiş Gelen Kutusu satırlarını `islenmemis`e alır, dosyada işaretler. {'alinan': n, 'yeni_idler': [...]}"""
    if _kasa_kapali(kasa):
        return {"alinan": 0, "yeni_idler": [], "isaretlenen": 0, "kapali": True}
    kasa = kasa or kasa_klasoru()
    yol = os.path.join(kasa, GELEN_KUTUSU)
    if not os.path.isfile(yol):
        return {"alinan": 0, "yeni_idler": [], "isaretlenen": 0}
    simdi = simdi or db._simdi_iso()
    st0 = os.stat(yol)
    with open(yol, "r", encoding="utf-8-sig", newline="") as f:
        metin = f.read()
    satirlar = metin.splitlines(keepends=True)
    bos_satirlar = [s.rstrip("\r\n") for s in satirlar]
    adaylar = _yeni_satirlari_bul(bos_satirlar)
    alinan, yeni_idler, isaretlenecek = 0, [], {}
    with db._yazma_tx(conn):
        for idx, s in adaylar:
            karma = _satir_karmasi(s)
            isaret = _ISARET_DESENI.search(s)
            mevcut = conn.execute(
                "SELECT id FROM islenmemis WHERE dosya = ? AND karma = ? ORDER BY id LIMIT 1",
                (GELEN_DOSYA_ETIKETI, karma),
            ).fetchone()
            if mevcut is not None:
                if not isaret:
                    isaretlenecek[idx] = mevcut["id"]  # işaret kaybolmuş: aynı id ile geri koy, ÇİFT ALMA
                continue
            if isaret:
                continue  # işaretli ama kuyruğa kaydı yok (db sıfırlanmış): elle işlenmiş sayılır
            temiz = _ISARET_DESENI.sub("", s)
            temiz = re.sub(r"^[-*+]\s+", "", temiz).strip()
            cur = conn.execute(
                "INSERT INTO islenmemis (dosya, satir_no, metin, karma, eklenme) VALUES (?, ?, ?, ?, ?)",
                (GELEN_DOSYA_ETIKETI, idx + 1, temiz, karma, simdi),
            )
            alinan += 1
            yeni_idler.append(cur.lastrowid)
            isaretlenecek[idx] = cur.lastrowid
    isaretlenen = 0
    if isaretlenecek:
        # dosya aradan değiştiyse (telefon/eşitleme/kullanıcı) yazma; sonraki çağrı işareti tamamlar, çift alma yok
        try:
            st1 = os.stat(yol)
            degismedi = st1.st_mtime_ns == st0.st_mtime_ns and st1.st_size == st0.st_size
        except OSError:
            degismedi = False
        if degismedi:
            for idx, kid in isaretlenecek.items():
                ham = satirlar[idx]
                son = ham[len(ham.rstrip("\r\n")):]
                satirlar[idx] = f"{ham.rstrip(chr(13) + chr(10))} ✓beyne#{kid}{son}"
            if _kasa_kapali(kasa):  # şalter iş ortasında kapandıysa yazma
                return {"alinan": alinan, "yeni_idler": yeni_idler, "isaretlenen": 0}
            _atomik_yaz(yol, "".join(satirlar), newline="")
            isaretlenen = len(isaretlenecek)
    return {"alinan": alinan, "yeni_idler": yeni_idler, "isaretlenen": isaretlenen}


# --------------------------------------------------------------------------------------
# GİRİŞ NOKTALARI
# --------------------------------------------------------------------------------------


def yenile(db_path: str | None = None, conn=None, kasa: str | None = None) -> dict:
    """Ayna + gelen kutusu. Hiçbir hata dışarı sızmaz (kanca/MCP'yi bozmasın)."""
    if _kasa_kapali(kasa):
        return {"kapali": True}
    kendi = conn is None
    sonuc: dict = {}
    try:
        if kendi:
            conn = db.baglan(db_path)
        try:
            sonuc["gelen"] = gelen_kutusu_al(conn, kasa)
        except Exception as exc:  # noqa: BLE001
            sonuc["gelen_hata"] = f"{type(exc).__name__}: {str(exc)[:80]}"
        try:
            sonuc["ayna"] = ayna_yaz(conn, kasa)
        except Exception as exc:  # noqa: BLE001
            sonuc["ayna_hata"] = f"{type(exc).__name__}: {str(exc)[:80]}"
    except Exception as exc:  # noqa: BLE001
        sonuc["hata"] = f"{type(exc).__name__}: {str(exc)[:80]}"
    finally:
        if kendi and conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
    return sonuc


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Merkez Beyin <-> kasa köprüsü")
    p.add_argument("--yenile", action="store_true", help="ayna + gelen kutusu (varsayılan)")
    p.add_argument("--bayat-arsivle", action="store_true", help="bayat kasa notlarını Arşiv (bayat)'a taşı")
    p.add_argument("--sessiz", action="store_true", help="Stop kancası: çıktı yok, hata yok, çıkış 0")
    p.add_argument("--kasa", default=None)
    p.add_argument("--db", default=None)
    a = p.parse_args()
    if a.sessiz:
        try:
            if ayna_acik_mi(a.db):
                hata_logla(yenile(db_path=a.db, kasa=a.kasa), "stop")
        except Exception as exc:  # noqa: BLE001
            hata_logla({"hata": f"{type(exc).__name__}: {str(exc)[:80]}"}, "stop")
        return
    if a.bayat_arsivle:
        print(json.dumps({"tasinan": bayat_arsivle(a.kasa)}, ensure_ascii=False))
    print(json.dumps(yenile(db_path=a.db, kasa=a.kasa), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
