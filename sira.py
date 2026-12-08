# -*- coding: utf-8 -*-
"""sira.py (v3 Adım 5, kısmi): sıra bekçisi satırı + ACIK-ISLER.md'deki bitmemiş işlerin iş kuyruğuna göçü.

Sıra bekçisi: şef kartına tek satır. Son 7 günde açılan / kapanan iş, canlı iş ve kullanıcıyı bekleyen iş sayısı.
  Dayanak: iş sırası korunur, işe atlama zorla engellenmez ama görünür kılınır; bekleyen en çok 3.
  Sertlik: yalnız sayıyı söyler; "şimdi bunu yapıyoruz" her zaman kazanır.
Göç: ACIK-ISLER.md SALT-OKUR okunur; bitmemiş her satır kuyruğa "[I-NN] ..." başlığıyla eklenir, tarihi korunur (eski iş kartta
  BAYAT satırına düşer, gündeme kendiliğinden gelmez). Hiçbir iş "bitti" yapılmaz, var olan satıra dokunulmaz, yinelenebilir.
  python sira.py --goc "...\\ACIK-ISLER.md"            kuru koşu (yalnız sayar)
  python sira.py --goc "...\\ACIK-ISLER.md" --uygula   kuyruğa yazar
  python sira.py --satir                               sıra satırını gösterir
"""
from __future__ import annotations

import collections
import io
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if BU_KLASOR not in sys.path:
    sys.path.insert(0, BU_KLASOR)

TZ = timezone(timedelta(hours=3))
BEKLEYEN_SINIRI = 3
_TR = str.maketrans("çğıöşüâîûÇĞİÖŞÜI", "cgiosuaiucgiosui")
_KULVAR = (("icerik", r"video|reels|shorts|youtube|kanal|icerik|senaryo|instagram|tiktok|kurgu|seslendir|post\b"),
           ("para", r"musteri|teklif|satis|mail|basvuru|ilan|fatura|odeme|reklam|portfoy|\bcv\b|demo|is bul"))


def _kat(t: str) -> str:
    return (t or "").translate(_TR).lower()


def _kisa(t: str, sinir: int = 100) -> str:
    """Başlığı sessizce kesmez: uzunsa ilk cümle / kelime sınırında kısaltıp '...' koyar (tam metin brife girer)."""
    t = (t or "").strip()
    if len(t) <= sinir:
        return t
    ilk = re.split(r"(?<=[.;:?!])\s", t, maxsplit=1)[0]
    if 20 <= len(ilk) <= sinir:
        return ilk.rstrip(".;: ")
    return t[:sinir].rsplit(" ", 1)[0].rstrip(" ,;:-") + "..."


def satir(conn, simdi_iso: str) -> str:
    """Şef kartına tek satır. İş yoksa boş."""
    say = dict(conn.execute("SELECT durum, COUNT(*) FROM is_kuyrugu GROUP BY durum").fetchall())
    canli = sum(v for k, v in say.items() if k not in ("bitti", "park", "konusulacak"))  # konusulacak ayrı satır (konusulacak_satiri)
    bekleyen = say.get("bekliyor_kullanici", 0)
    esik = (datetime.fromisoformat(simdi_iso) - timedelta(days=7)).isoformat(timespec="seconds")
    acilan = conn.execute("SELECT COUNT(*) FROM is_kuyrugu WHERE olusturma_zamani >= ?", (esik,)).fetchone()[0]
    kapanan = conn.execute("SELECT COUNT(*) FROM is_kuyrugu WHERE durum = 'bitti' AND guncelleme_zamani >= ?", (esik,)).fetchone()[0]
    if not (canli or acilan or kapanan):
        return ""
    s = f"SIRA (7 gün): açılan {acilan}, kapanan {kapanan}"
    if acilan > kapanan and canli > BEKLEYEN_SINIRI:
        s += " (iş birikiyor)"
    s += f" | canlı {canli}, kullanıcıyı bekleyen {bekleyen} (sınır {BEKLEYEN_SINIRI})"
    if bekleyen > BEKLEYEN_SINIRI:
        s += ". Yeni iş açmadan önce sor: hangisini kapatıyoruz ya da park ediyoruz? (kullanıcı \"şimdi bunu\" derse o kazanır; yeni fikir: KAYIT(fikir): ...)"
    return s


_VADE = re.compile(r"^\s*\[vade:\s*(\d{1,2})\.(\d{1,2})\]\s*", re.I)


def vade_gunu(baslik: str, bugun, yazim=None):
    """Başlık `[vade: GG.AA]` ile başlıyorsa tarih (yılsız vade: kaydın yazım tarihinden (yoksa bugünden) SONRAKİ ilk tarih; tek istisna yazımdan en çok 30 gün önceki tarih geçmiş sayılır), yoksa None."""
    m = _VADE.match(baslik or "")
    if not m:
        return None
    ref = yazim or bugun
    aday = []
    for yil in (ref.year - 1, ref.year, ref.year + 1):
        try:
            aday.append(ref.replace(year=yil, month=int(m.group(2)), day=int(m.group(1))))
        except ValueError:  # 29.02 gibi o yılda olmayan gün
            continue
    if not aday:
        return None
    yakin_gecmis = [d for d in aday if 0 < (ref - d).days <= 30]  # yazımdan en çok 30 gün önce: geçmiş sayılır
    if yakin_gecmis:
        return max(yakin_gecmis)
    gelecek = [d for d in aday if d >= ref]  # aksi halde yazımdan sonraki ilk tarih
    return min(gelecek) if gelecek else None


def konusulacak_satiri(conn, simdi_iso: str) -> str:
    """Kart satırı: `KONUŞULACAK: N madde` + yalnız vadesi bugün/geçmiş olanların başlığı. N=0 ise boş (tam liste is_listele durum=konusulacak)."""
    satirlar = conn.execute("SELECT id, baslik, olusturma_zamani FROM is_kuyrugu WHERE durum = 'konusulacak' ORDER BY id").fetchall()
    if not satirlar:
        return ""
    bugun = datetime.fromisoformat(simdi_iso).date()
    vadeli = []
    for r in satirlar:
        try:  # yazım zamanı yoksa/bozuksa yazim=None: bugüne göre çöz
            yazim = datetime.fromisoformat(str(r[2])[:10]).date()
        except (TypeError, ValueError):
            yazim = None
        d = vade_gunu(r[1], bugun, yazim)
        if d is not None and d <= bugun:
            vadeli.append(f"#{r[0]} {_kisa(_VADE.sub('', r[1]), 70)} (vade {d.day:02d}.{d.month:02d})")
    s = f"KONUŞULACAK: {len(satirlar)} madde"
    if vadeli:
        s += " | vadesi gelen: " + " · ".join(vadeli)
    return s + " (liste: is_listele durum=konusulacak)"


def md_oku(yol: str, simdi: datetime | None = None) -> list[dict]:
    """ACIK-ISLER.md tablo satırları: id, iş, sahibi, durum, sonraki adım, tarih."""
    simdi = simdi or datetime.now(TZ)
    isler = []
    for l in io.open(yol, encoding="utf-8-sig", errors="replace"):
        h = [x.strip() for x in l.strip().strip("|").split("|")]
        if len(h) < 6 or not re.fullmatch(r"I-\d+[a-z]?", h[0]):
            continue
        d = _kat(h[-3])
        durum = ("bitti" if d.startswith(("bitti", "tamam", "iptal", "kapandi", "birlesti")) else "bekliyor_kullanici" if d.startswith("bekliyor-kullanici")
                 else "park" if d.startswith("park") else "sirada" if d.startswith("acik") else "")
        m = re.search(r"(\d\d)\.(\d\d)", h[-1])
        z = ""
        if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(1)) <= 31:
            yil = simdi.year - (1 if int(m.group(2)) > simdi.month else 0)
            z = f"{yil}-{m.group(2)}-{m.group(1)}T12:00:00+03:00"
        isler.append({"id": h[0], "is": " | ".join(h[1:-4]), "sahibi": h[-4], "durum": durum, "ham_durum": h[-3], "sonraki": h[-2], "zaman": z})
    return isler


def goc(md_yolu: str, db_path: str | None = None, uygula: bool = False, simdi: datetime | None = None) -> dict:
    """Bitmemiş satırları kuyruğa taşır. Döner: sayılar, bilinmeyen durumlar, olası kopyalar (elle bakılacak)."""
    import db  # noqa: PLC0415

    simdi = simdi or datetime.now(TZ)
    isler = md_oku(md_yolu, simdi)
    conn = db.baglan(db_path, busy_ms=3000)
    try:
        var = set()  # kuyrukta zaten olan ACIK-ISLER kimlikleri: başta "[I-NN]" ya da sonda "(I-NN)"
        for r in conn.execute("SELECT baslik FROM is_kuyrugu"):
            var.update(x for g in re.findall(r"^\[(I-\d+[a-z]?)\]|\((I-\d+[a-z]?)\)\s*$", r[0] or "") for x in g if x)
        eski = [(r[0], r[1], set(re.findall(r"[a-z0-9]{5,}", _kat(r[1])))) for r in conn.execute(
            "SELECT id, baslik FROM is_kuyrugu WHERE durum != 'bitti' AND baslik NOT LIKE '[I-%'")]
    finally:
        conn.close()
    sonuc = {"md_toplam": len(isler), "md_bitmemis": 0, "zaten": 0, "eslesen": 0, "eklenen": 0, "bilinmeyen": [], "eslesme": [], "kopya_adayi": [],
             "durumlar": dict(collections.Counter(i["durum"] or "?" for i in isler))}
    for i in isler:
        if not i["durum"]:
            sonuc["bilinmeyen"].append(f"{i['id']}: '{i['ham_durum'][:40]}'")
            continue
        if i["durum"] == "bitti":
            continue
        sonuc["md_bitmemis"] += 1
        if i["id"] in var:
            sonuc["zaten"] += 1
            continue
        kelime = set(re.findall(r"[a-z0-9]{5,}", _kat(i["is"])))
        ayni = False
        for eid, ebas, ek in eski:
            ortak = kelime & ek
            oran = len(ortak) / max(1, min(len(kelime), len(ek)))
            if len(ortak) >= 3 and oran >= 0.8:  # neredeyse aynı başlık: kuyrukta var say, ikinci kez ekleme
                ayni = True
                sonuc["eslesme"].append(f"{i['id']} = kuyruk #{eid} \"{ebas[:60]}\"")
            elif len(ortak) >= 2 and oran >= 0.6:
                sonuc["kopya_adayi"].append(f"{i['id']} \"{i['is'][:60]}\" ~ kuyruk #{eid} \"{ebas[:60]}\"")
        if ayni:
            sonuc["eslesen"] += 1
            continue
        if not uygula:
            continue
        k = _kat(i["is"])
        kulvar = next((ad for ad, kalip in _KULVAR if re.search(kalip, k)), "sistem")
        r = db.is_ekle_veya_guncelle(kulvar=kulvar, baslik=f"[{i['id']}] {_kisa(i['is'])}",
                                     brif=(f"TAM METİN: {i['is']} | " if len(i["is"]) > 100 else "") + f"sonraki adım:{i['sonraki']} | sahibi: {i['sahibi']} | kaynak: ACIK-ISLER.md {i['id']} (göç)",
                                     atanan_rol="sef", oncelik=2, durum=i["durum"], kaynak_oturum_id="goc-acik-isler", kaynak_ortam="claude_code",
                                     db_path=db_path)
        if i["zaman"] and r.get("id"):
            c2 = db.baglan(db_path, busy_ms=3000)
            try:
                c2.execute("UPDATE is_kuyrugu SET olusturma_zamani = ?, guncelleme_zamani = ? WHERE id = ?", (i["zaman"], i["zaman"], r["id"]))
                c2.commit()
            finally:
                c2.close()
        sonuc["eklenen"] += 1
    return sonuc


def goc_geri(db_path: str | None = None) -> dict:
    """Göçün eklediği ve o günden beri DOKUNULMAMIŞ satırları siler. Sonradan güncellenen satır silinmez, listelenir."""
    import db  # noqa: PLC0415

    conn = db.baglan(db_path, busy_ms=3000)
    try:
        kalan = [f"#{r[0]} {r[1][:60]}" for r in conn.execute(
            "SELECT id, baslik FROM is_kuyrugu WHERE kaynak_oturum_id = 'goc-acik-isler' AND guncelleme_zamani != olusturma_zamani")]
        n = conn.execute("DELETE FROM is_kuyrugu WHERE kaynak_oturum_id = 'goc-acik-isler' AND guncelleme_zamani = olusturma_zamani").rowcount
        conn.commit()
        return {"silinen": n, "dokunulmus_kalan": kalan}
    finally:
        conn.close()


def main() -> int:
    for akis in (sys.stdout, sys.stderr):
        if hasattr(akis, "reconfigure"):
            akis.reconfigure(encoding="utf-8")
    import db  # noqa: PLC0415

    a = sys.argv[1:]
    if "--goc-geri" in a:
        print(json.dumps(goc_geri(), ensure_ascii=False))
        return 0
    if "--goc" in a:
        r = goc(a[a.index("--goc") + 1], uygula="--uygula" in a)
        print(json.dumps({k: v for k, v in r.items() if k != "kopya_adayi"}, ensure_ascii=False))
        for x in r["kopya_adayi"]:
            print("olası kopya:", x)
        if "--uygula" not in a:
            print("KURU KOŞU: hiçbir şey yazılmadı. Yazmak için --uygula ekle.")
        return 0
    conn = db.baglan(None, busy_ms=1500)
    try:
        print(satir(conn, datetime.now(TZ).isoformat(timespec="seconds")) or "iş kuyruğu boş")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
