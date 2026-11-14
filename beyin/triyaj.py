# Salt okuma triyaj taraması: Gelen Kutusu 7 günden eski mi, Yarım İşler 14 gündür durağan mı, bekliyor > 3 mü.
# Hiçbir şeye yazmaz. oturum_basi.py içinden çağrılır; elle de çalışır: python triyaj.py
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ortak  # noqa: E402

ACIK_ISLER = os.path.join(ortak.KARIYER, "ACIK-ISLER.md")
TARIH = re.compile(r"(?<![\d.,])(\d{2})\.(\d{2})(?:\.(\d{4}))?(?![\d.]\d)")


def tarihler(metin, bugun):
    sonuc = []
    for g, a, y in TARIH.findall(metin):
        try:
            gun, ay = int(g), int(a)
            yil = int(y) if y else bugun.year
            t = datetime.date(yil, ay, gun)
            if not y and t > bugun + datetime.timedelta(days=60):
                t = datetime.date(yil - 1, ay, gun)
            sonuc.append(t)
        except ValueError:
            pass
    return sonuc


def bolumler(metin):
    """[(başlık, [satırlar])] döndürür; '## ' başlıklarına göre."""
    cikti, baslik, satirlar = [], "", []
    for s in metin.split("\n"):
        if s.startswith("## "):
            cikti.append((baslik, satirlar))
            baslik, satirlar = s[3:].strip(), []
        else:
            satirlar.append(s)
    cikti.append((baslik, satirlar))
    return cikti


def tara(bugun=None, kasa=None):
    bugun = bugun or datetime.date.today()
    kasa = kasa or ortak.KASA
    satirlar = []

    # 1) Gelen Kutusu: "Yeni" altındaki 7 günden eski maddeler
    yol = os.path.join(kasa, "Gelen Kutusu.md")
    metin = ortak.oku(yol)
    dosya_gunu = datetime.date.fromtimestamp(ortak.mtime(yol)) if ortak.mtime(yol) else bugun
    eski = 0
    for baslik, govde in bolumler(metin):
        if baslik.lower() != "yeni":
            continue
        for s in govde:
            if not re.match(r"\s*[-*] ", s):
                continue
            t = tarihler(s, bugun)
            gun = max(t) if t else dosya_gunu
            if (bugun - gun).days > 7:
                eski += 1
    if eski:
        satirlar.append(f"Triyaj: Gelen Kutusu'nda {eski} madde 7 günden eski; işle ya da park et.")

    # 2) Açık işler: ACIK-ISLER.md (tek kaynak, 14.11). 14 gündür dokunulmayan açık satırlar + "bekliyor-sahip" sayısı
    yol = ACIK_ISLER
    metin = ortak.oku(yol)
    dosya_gunu = datetime.date.fromtimestamp(ortak.mtime(yol)) if ortak.mtime(yol) else bugun
    bayat, bekleyen = [], 0
    for s in metin.split("\n"):
        m = re.match(r"\|\s*(I-\d+)\s*\|", s)
        if not m:
            continue
        hucreler = [h.strip() for h in s.strip().strip("|").split("|")]
        durum = hucreler[3] if len(hucreler) > 3 else ""
        if durum == "bitti":
            continue
        if durum == "bekliyor-sahip":
            bekleyen += 1
        t = tarihler(s, bugun)
        gun = max(t) if t else dosya_gunu
        if (bugun - gun).days >= 14:
            bayat.append(m.group(1))
    if bayat:
        satirlar.append("Triyaj: ACIK-ISLER'de 14+ gündür dokunulmayan: " + ", ".join(bayat[:8]) + ".")
    if bekleyen > 3:
        satirlar.append(f"Triyaj: bekliyor-sahip {bekleyen} oldu, kural ≤3 (is-takip); yeni iş açmadan önce birini kapat.")
    return satirlar


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        cikti = tara()
        print("\n".join(cikti) if cikti else "Triyaj: temiz.")
    except Exception:
        pass
