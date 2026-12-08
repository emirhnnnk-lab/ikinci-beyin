"""Merkez Beyin 'çekme' katmanı: kanca her mesajda beyinden ilgili parçayı çeker. LLM YOK, yalnız kural + FTS.

- aktif_konu: son 3-4 kullanıcı mesajından oturumun konusu (beyindeki konu adları; yedek oy: FTS sonuçlarının konusu).
- konu_kayitlari: konunun en yeni 2 kaydı + kategori=karar kilitli kararlar.
- celiski_*: kural tabanlı çelişki (aynı konuda sayı/tarih/evet-hayır zıtlığı). Yanlış alarmı az tutmak için DAR tutuldu:
  kayıt-kayıt: aynı konu + >=3 ortak kök + (aynı anahtar-sözcüklü farklı sayı | yerel pencerede ortak >=2 kökle zıt sözcük);
  karar-mesaj: aynı kural, ortak >=2 kök. Yakalayamadıkları: dolaylı/anlamsal çelişki, birimsiz sayı, farklı sözcükle anlatılan zıtlık.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3

import db

PENCERE_AGIRLIK = (1.0, 0.7, 0.5, 0.35)  # en yeni mesajdan eskiye
KONU_ESIK = 0.7
AGIRLIK_TABAN = 0.2  # bunun altındaki (genel/zayıf) kök kanıt sayılmaz: toplanıp sahte konu üretmesin
MESAJ_KARAKTER = 300
SATIR_SINIR = 230
SATIR_TAVAN = 5

_GENEL_KOKLER = {
    "aylik", "toplam", "yaklas", "gunluk", "haftal", "minim", "maksi", "tutar", "ucret", "bunun", "sonra",
    "once", "kadar", "icin", "ilk", "son", "yeni", "eski", "sabit", "bundan", "ayrica", "sunun", "olarak",
}
_PARA = {"tl", "lira", "usd", "dolar", "euro", "eur"}
_ZAMAN = {"saat": "saat", "sa": "saat", "dk": "dk", "dakika": "dk", "gun": "gun", "hafta": "hafta", "ay": "ay", "yil": "yil"}
_SAYILIK = {"kisi", "adet", "hesap", "video", "kampanya", "gonderi", "kanal", "kayit", "tur", "mesaj"}
_BUYUKLUK = {"bin": 1000.0, "k": 1000.0, "milyon": 1e6}
_TARIH_ANAHTAR = {"yenileme", "odeme", "baslangic", "baslangici", "bitis", "teslim", "tarih", "deadline"}

# (grup, olumlu sözcükler, olumsuz sözcükler): katlanmış sözcükler
_ZITLAR = (
    ("dogrula", {"dogrulandi", "dogrulanmis", "dogrulandi"}, {"dogrulanmadi", "dogrulanamadi", "dogrulanmamis"}),
    ("onay", {"onayladi", "onaylandi", "onayli"}, {"onaylamadi", "onaysiz", "reddetti", "reddedildi"}),
    ("yap", {"yapilir", "yapilacak", "yapildi", "yapilmali", "yapin"}, {"yapilmaz", "yapilmayacak", "yapilmadi", "yapma", "yapmayin"}),
    ("serbest", {"serbest", "izinli"}, {"yasak", "yasaktir", "yasaklandi"}),
    ("evet", {"evet"}, {"hayir"}),
    ("bitti", {"bitti", "tamamlandi", "kuruldu"}, {"bitmedi", "tamamlanmadi", "kurulmadi"}),
    ("olur", {"olur", "uygundur"}, {"olmaz", "uygun degil"}),
    ("kullan", {"kullanilir", "kullanilacak"}, {"kullanilmaz", "kullanilmayacak"}),
)
_ZIT_SOZLUK: dict[str, tuple[str, int]] = {}
for _g, _p, _n in _ZITLAR:
    for _w in _p:
        _ZIT_SOZLUK[_w] = (_g, 1)
    for _w in _n:
        _ZIT_SOZLUK[_w] = (_g, -1)

_TOK = re.compile(r"\d+(?:[.,:]\d+)*|[a-z]+|%")


def _tok(metin: str) -> list[str]:
    return _TOK.findall(db._tr_katla(metin or ""))


def _icerik_kok(t: str) -> str:
    return t[:5]


def _kokler(tokenler: list[str]) -> set[str]:
    return {
        _icerik_kok(t)
        for t in tokenler
        if len(t) >= 4 and not t[0].isdigit() and t not in db._DURAK_KELIMELER_KATLANMIS and _icerik_kok(t) not in _GENEL_KOKLER
    }


def imza(icerik: str) -> str:
    return hashlib.sha1((icerik or "").encode("utf-8")).hexdigest()[:10]


def tarih_kisa(zaman: str) -> str:
    z = (zaman or "")
    return f"{z[8:10]}.{z[5:7]}" if len(z) >= 10 else "?"


def kisalt(metin: str, n: int = SATIR_SINIR) -> str:
    """Boşlukları sıkıştır; uzunsa SONDAN kes (kayıt başı korunur), sözcük sınırında, '…' ile."""
    t = re.sub(r"\s+", " ", metin or "").strip()
    if len(t) <= n:
        return t
    kes = t[: n - 1]
    sp = kes.rfind(" ")
    if sp >= int(n * 0.6):
        kes = kes[:sp]
    return kes.rstrip(" ,;:-(") + "…"


def kayit_satiri(etiket: str, k: dict, n: int = SATIR_SINIR) -> str:
    return f"{etiket} {k['anahtar']} ({tarih_kisa(k.get('guncelleme_zamani', ''))}): {kisalt(k['icerik'], n)}"


# ------------------------------------------------------------------ aktif konu

def _konu_sozlugu(conn: sqlite3.Connection, bugun: str) -> dict[str, dict[str, float]]:
    """konu -> {kök5: taban ağırlık}. Konu adı belirteçleri 1.0; içerik kökleri (konuda >=2 kayıtta geçen) 0.5, tek kayıtta 0.15.
    Ağırlık, kökün konu DIŞI kayıtlarda ne kadar geçtiğine göre sönümlenir (genel sözcük = zayıf kanıt):
    w = taban / (1 + dışarıda_geçen_kayıt/3)."""
    rows = conn.execute(
        f"SELECT anahtar, konu, icerik FROM hafiza WHERE COALESCE(konu,'') NOT IN ('', 'tasnifsiz') "
        f"AND COALESCE(katman,'kayit') != 'belge' AND anahtar NOT LIKE 'limit.%' AND {db._GECERLI_SQL}",
        (bugun,),
    ).fetchall()
    kayit_kokleri: list[tuple[str, set[str]]] = []
    for r in rows:
        kayit_kokleri.append((r["konu"], _kokler(_tok(r["anahtar"].replace(".", " ").replace("_", " ") + " " + (r["icerik"] or "")))))
    toplam_kok: dict[str, int] = {}
    konu_kok: dict[str, dict[str, int]] = {}
    for konu, ks in kayit_kokleri:
        for k in ks:
            toplam_kok[k] = toplam_kok.get(k, 0) + 1
            konu_kok.setdefault(konu, {})
            konu_kok[konu][k] = konu_kok[konu].get(k, 0) + 1
    sozluk: dict[str, dict[str, float]] = {}
    for konu, sayac in konu_kok.items():
        d: dict[str, float] = {}
        adlar = {_icerik_kok(t) for t in db._belirtecler(konu) if len(t) >= 4}
        for k, ic in sayac.items():
            taban = 1.0 if k in adlar else (0.5 if ic >= 2 else 0.15)
            dis = toplam_kok[k] - ic
            d[k] = taban / (1.0 + dis / 3.0)
        for k in adlar:
            if k not in d:
                d[k] = 1.0
        sozluk[konu] = d
    return sozluk


def aktif_konu(
    conn: sqlite3.Connection,
    mesajlar: list[str],
    bugun: str,
    fts_konulari: list[str] | None = None,
    ayrinti: dict | None = None,
) -> tuple[str, float]:
    """Son 3-4 mesajdan (en yeni sonda) konu adı; yoksa ('', 0). Mesaj başına skor tavanı 1.5."""
    sozluk = _konu_sozlugu(conn, bugun)
    if not sozluk:
        return "", 0.0
    skor = {k: 0.0 for k in sozluk}
    pencere = mesajlar[-4:][::-1]
    for agirlik, m in zip(PENCERE_AGIRLIK, pencere):
        kokler = _kokler(_tok(m))
        for konu, d in sozluk.items():
            skor[konu] += agirlik * min(sum(w for k, w in d.items() if k in kokler and w >= AGIRLIK_TABAN), 1.5)
    for i, kn in enumerate((fts_konulari or [])[:3]):
        if kn in skor:
            skor[kn] += 0.25 * (1.0 - 0.2 * i)
    if ayrinti is not None:
        ayrinti.update({k: round(v, 2) for k, v in sorted(skor.items(), key=lambda x: -x[1])[:4]})
    en = max(skor, key=lambda k: (skor[k], k))
    return (en, skor[en]) if skor[en] >= KONU_ESIK else ("", 0.0)


def konu_kayitlari(conn: sqlite3.Connection, konu: str, bugun: str, yeni_sayi: int = 2, karar_sayi: int = 2) -> list[dict]:
    """Konunun en yeni `yeni_sayi` kaydı + en yeni `karar_sayi` kilitli karar (kategori=karar), tekrarsız, yeniden eskiye."""
    rows = [
        dict(r)
        for r in conn.execute(
            f"SELECT * FROM hafiza WHERE konu = ? AND COALESCE(katman,'kayit') != 'belge' AND anahtar NOT LIKE 'limit.%' "
            f"AND {db._GECERLI_SQL} ORDER BY guncelleme_zamani DESC, id DESC",
            (konu, bugun),
        ).fetchall()
    ]
    secim = rows[:yeni_sayi]
    nk = sum(1 for r in secim if r["kategori"] == "karar")
    for r in rows[yeni_sayi:]:
        if r["kategori"] == "karar" and nk < karar_sayi:
            secim.append(r)
            nk += 1
    return secim


# ------------------------------------------------------------------ çelişki

def _sayi_deger(tok: str) -> float | None:
    if re.fullmatch(r"\d{1,2}[.:]\d{2}", tok) and (":" in tok):
        return None  # saat
    try:
        if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", tok):
            return float(tok.replace(".", "").replace(",", "."))
        return float(tok.replace(",", "."))
    except ValueError:
        return None


def _tarih_deger(tok: str) -> str | None:
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?", tok)
    if m and 1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(2)) <= 12:
        return f"{int(m.group(1)):02d}.{int(m.group(2)):02d}"
    return None


def _onceki_kokler(tokenler: list[str], i: int, adet: int = 2) -> list[str]:
    bulunan: list[str] = []
    for j in range(i - 1, max(i - 7, -1), -1):
        t = tokenler[j]
        if t[0].isdigit() or t in _PARA or t in _BUYUKLUK or t in _ZAMAN or t in _SAYILIK:
            continue
        if len(t) >= 4 and t not in db._DURAK_KELIMELER_KATLANMIS and _icerik_kok(t) not in _GENEL_KOKLER:
            bulunan.append(_icerik_kok(t))
            if len(bulunan) >= adet:
                break
    return bulunan


def slotlar(metin: str) -> dict[tuple[str, str], set]:
    """{(anahtar_kök, birim_sınıfı): {değerler}}: yalnız birimli sayılar (para/süre/adet/%), ve anahtar sözcüklü tarihler."""
    tk = _tok(metin)
    out: dict[tuple[str, str], set] = {}
    for i, t in enumerate(tk):
        if not t[0].isdigit():
            continue
        tarih = _tarih_deger(t)
        if tarih:
            for j in list(range(max(0, i - 3), i)) + list(range(i + 1, min(len(tk), i + 3))):
                if tk[j] in _TARIH_ANAHTAR:
                    out.setdefault((tk[j][:5], "tarih"), set()).add(tarih)
            continue
        v = _sayi_deger(t)
        if v is None:
            continue
        j = i + 1
        if j < len(tk) and tk[j] in _BUYUKLUK:
            v *= _BUYUKLUK[tk[j]]
            j += 1
        birim = ""
        if j < len(tk):
            u = tk[j]
            if u in _PARA:
                birim = "para"
            elif u in _ZAMAN:
                birim = _ZAMAN[u]
            elif u in _SAYILIK:
                birim = u
            elif u == "%":
                birim = "pct"
        if not birim:
            continue
        ks = _onceki_kokler(tk, i)
        if len(ks) == 2:  # dar: iki sözcüklü bağlam birebir aynı olmalı ("rapor limit")
            out.setdefault(("/".join(ks), birim), set()).add(round(v, 2))
    return out


def _sayi_celiskisi(a: str, b: str) -> str:
    sa, sb = slotlar(a), slotlar(b)
    for anahtar, va in sa.items():
        vb = sb.get(anahtar)
        if vb and va.isdisjoint(vb):
            def g(x):
                return ", ".join(str(int(q)) if float(q).is_integer() else str(q) for q in sorted(x, key=str))
            return f"{anahtar[0]}/{anahtar[1]}: {g(va)} ≠ {g(vb)}"
    return ""


def _pencere_kokleri(tk: list[str], i: int, r: int = 10) -> set[str]:
    """Zıt sözcüğün ±r sözcüklük penceresindeki 4 harflik kökler (sebep/sebebi gibi yumuşamayı yutar)."""
    return {
        t[:4]
        for t in (tk[max(0, i - r): i] + tk[i + 1: i + 1 + r])
        if len(t) >= 4 and not t[0].isdigit() and t not in db._DURAK_KELIMELER_KATLANMIS and t[:5] not in _GENEL_KOKLER
    }


def _zit_celiskisi(a: str, b: str, asgari_ortak: int = 2) -> str:
    ta, tb = _tok(a), _tok(b)

    def kutuplar(tk):
        d: dict[str, dict[int, list[int]]] = {}
        for i, t in enumerate(tk):
            gz = _ZIT_SOZLUK.get(t)
            if gz:
                d.setdefault(gz[0], {}).setdefault(gz[1], []).append(i)
        return d

    ka, kb = kutuplar(ta), kutuplar(tb)
    for grup in ka.keys() & kb.keys():
        for kut in (1, -1):
            # a yalnız kut, b yalnız -kut
            if kut in ka[grup] and -kut not in ka[grup] and -kut in kb[grup] and kut not in kb[grup]:
                for i in ka[grup][kut]:
                    for j in kb[grup][-kut]:
                        ortak = _pencere_kokleri(ta, i) & _pencere_kokleri(tb, j)
                        if len(ortak) >= asgari_ortak:
                            return f"{ta[i]} ↔ {tb[j]} ({', '.join(sorted(ortak)[:3])})"
    return ""


def kayit_celiskisi(a: dict, b: dict) -> str:
    """İki canlı kayıt arasında dar kural çelişkisi; yoksa ''. Aynı konu + >=3 ortak kök ön koşuldur."""
    if a["anahtar"] == b["anahtar"] or (a.get("konu") or "") != (b.get("konu") or "") or not (a.get("konu") or ""):
        return ""
    ka, kb = _kokler(_tok(a["icerik"])), _kokler(_tok(b["icerik"]))
    if len(ka & kb) < 3:
        return ""
    return _sayi_celiskisi(a["icerik"], b["icerik"]) or _zit_celiskisi(a["icerik"], b["icerik"])


def mesaj_celiskisi(karar: dict, mesaj: str) -> str:
    """Kilitli karar ile kullanıcının son mesajı arasında çelişki; yoksa ''."""
    if len(_kokler(_tok(karar["icerik"])) & _kokler(_tok(mesaj))) < 2:
        return ""
    return _sayi_celiskisi(karar["icerik"], mesaj) or _zit_celiskisi(karar["icerik"], mesaj)


KARAR_KATEGORILERI = ("karar", "kural", "fiyat")


def celiskileri_bul(
    conn: sqlite3.Connection,
    bugun: str,
    konu_rows: list[dict],
    yeni_rows: list[dict],
    karar_adaylari: list[dict],
    mesaj: str,
    gorulen: set[str],
) -> list[tuple[str, str]]:
    """[(imza, satır)]: çiftler `gorulen` içindeyse (bu oturumda zaten bildirilmiş) atlanır."""
    sonuc: list[tuple[str, str]] = []

    def tum_konu(konu: str) -> list[dict]:
        return [
            dict(r)
            for r in conn.execute(
                f"SELECT * FROM hafiza WHERE konu = ? AND COALESCE(katman,'kayit') != 'belge' AND anahtar NOT LIKE 'limit.%' "
                f"AND {db._GECERLI_SQL} ORDER BY guncelleme_zamani DESC",
                (konu, bugun),
            ).fetchall()
        ]

    # kayıt-kayıt: aktif konu çiftleri + yeni yazılanların aynı konudaki tüm canlı kayıtlarla çiftleri
    havuz: dict[str, list[dict]] = {}
    for r in konu_rows + yeni_rows:
        kn = r.get("konu") or ""
        if kn and kn not in havuz:
            havuz[kn] = tum_konu(kn)
    ciftler: list[tuple[dict, dict]] = []
    for kn, rows in havuz.items():
        yeni_anah = {y["anahtar"] for y in yeni_rows if (y.get("konu") or "") == kn}
        aktif = any((r.get("konu") or "") == kn for r in konu_rows)
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                if aktif or rows[i]["anahtar"] in yeni_anah or rows[j]["anahtar"] in yeni_anah:
                    ciftler.append((rows[i], rows[j]))
    for a, b in ciftler:
        sig = "|".join(sorted([f"{a['anahtar']}@{imza(a['icerik'])}", f"{b['anahtar']}@{imza(b['icerik'])}"]))
        if sig in gorulen:
            continue
        neden = kayit_celiskisi(a, b)
        if neden:
            yeni, eski = (a, b) if (a["guncelleme_zamani"] or "") >= (b["guncelleme_zamani"] or "") else (b, a)
            sonuc.append((sig, f"ÇELİŞKİ: {yeni['anahtar']} ({tarih_kisa(yeni['guncelleme_zamani'])}) ↔ "
                               f"{eski['anahtar']} ({tarih_kisa(eski['guncelleme_zamani'])}) [{neden}], kullanıcıya HEMEN sor"))
    # karar-mesaj
    if mesaj and len(mesaj) >= 8:
        gor_k: set[str] = set()
        for k in karar_adaylari:
            if k["kategori"] not in KARAR_KATEGORILERI or k["anahtar"] in gor_k:
                continue
            gor_k.add(k["anahtar"])
            sig = f"{k['anahtar']}@{imza(k['icerik'])}|m@{imza(mesaj)}"
            if sig in gorulen:
                continue
            neden = mesaj_celiskisi(k, mesaj)
            if neden:
                sonuc.append((sig, f"ÇELİŞKİ: {k['anahtar']} ({tarih_kisa(k['guncelleme_zamani'])}) ↔ "
                                   f"kullanıcının son mesajı (şimdi) [{neden}], kullanıcıya HEMEN sor"))
    return sonuc
