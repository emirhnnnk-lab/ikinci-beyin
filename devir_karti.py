# -*- coding: utf-8 -*-
"""devir_karti.py (v3 Adım 2): yeni şef oturumunun açılış istemi VERİTABANINDAN üretilir (katip devir notu yazmaz,
yeni şef eski devir notlarını zincirleme okumaz). Salt-okur; --yarim verilirse o satırlar "yarım kalan" olarak beyne de yazılır.

  python devir_karti.py --eski-ad "Şef (b)" [--oturum <eski oturum id>] [--yarim "..."] [--yarim "..."]
Çıktıyı olduğu gibi yeni oturumun ilk istemi yap. Kanca "ROL: ŞEF" imzasını görünce şef kartını ve KONULAR kayıtlarını basar.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if BU_KLASOR not in sys.path:
    sys.path.insert(0, BU_KLASOR)

import db  # noqa: E402

KART_TAVAN = 2200


def _kes(m: str, n: int) -> str:
    m = " ".join((m or "").split())
    return m if len(m) <= n else m[: n - 1].rstrip() + "…"


def uret(eski_ad: str = "", oturum_id: str = "", simdi: datetime | None = None, conn=None) -> str:
    simdi = simdi or datetime.now(db.ISTANBUL_TZ)
    bugun = simdi.strftime("%Y-%m-%d")
    dun = (simdi - timedelta(hours=24)).isoformat(timespec="seconds")
    uc_gun = (simdi - timedelta(days=3)).isoformat(timespec="seconds")
    kapat = conn is None
    conn = conn or db.baglan(None)
    try:
        gecerli = db._GECERLI_SQL
        son = [dict(r) for r in conn.execute(
            f"SELECT anahtar, konu, icerik, guncelleme_zamani FROM hafiza WHERE COALESCE(katman,'kayit') = 'kayit' AND anahtar NOT LIKE 'limit.%' "
            f"AND anahtar NOT LIKE 'yarim.%' AND guncelleme_zamani >= ? AND {gecerli} ORDER BY guncelleme_zamani DESC LIMIT 30", (dun, bugun))]
        yarim = [dict(r) for r in conn.execute(
            f"SELECT anahtar, icerik, guncelleme_zamani FROM hafiza WHERE anahtar LIKE 'yarim.%' AND {gecerli} ORDER BY guncelleme_zamani DESC LIMIT 6", (bugun,))]
        isler = [dict(r) for r in conn.execute(
            "SELECT id, kulvar, durum, baslik FROM is_kuyrugu WHERE durum NOT IN ('bitti', 'park', 'konusulacak') AND guncelleme_zamani >= ? "
            "ORDER BY CASE WHEN durum = 'bekliyor_kullanici' THEN 0 ELSE 1 END, CASE WHEN kulvar = 'para' THEN 0 ELSE 1 END, oncelik, id DESC LIMIT 6", (uc_gun,))]
        konular: list[str] = []
        if oturum_id:
            try:
                iz = db.kanca_iz_oku(oturum_id, conn=conn) or {}
                k = str((iz.get("damga") or {}).get("son_konu") or "")
                if k:
                    konular.append(k)
            except Exception:  # noqa: BLE001
                pass
        for r in son:
            if r["konu"] and r["konu"] not in ("tasnifsiz", "yarim-kalan") and r["konu"] not in konular:
                konular.append(r["konu"])
    finally:
        if kapat:
            conn.close()

    s = [
        f"DEVİR KARTI | {simdi.strftime('%d.%m %H:%M')} | ROL: ŞEF | kullanıcının şef oturumu zinciri: bu oturum yeni şef."
        + (f" Önceki şef: {eski_ad}." if eski_ad else ""),
    ]
    if konular:
        s.append("KONULAR: " + ", ".join(konular[:4]) + " |")
    if yarim:
        s.append(f"YARIM KALANLAR ({len(yarim)}):")
        s.extend(f"  - {r['anahtar']} ({r['guncelleme_zamani'][8:10]}.{r['guncelleme_zamani'][5:7]}): {_kes(r['icerik'], 170)}" for r in yarim)
    else:
        s.append("YARIM KALANLAR: kayıtlı yok (eski şef KAYIT(yarim) yazmadıysa kullanıcıya 'nerede kalmıştık' diye sorma; son kayıtlara bak).")
    if son:
        s.append(f"SON 24 SAATTE BEYNE YAZILANLAR ({len(son)}; tam metin: hafiza_ara):")
        s.extend(f"  - {r['anahtar']} [{r['konu'] or 'konusuz'}]: {_kes(r['icerik'], 100)}" for r in son[:8])
    if isler:
        s.append("AÇIK İŞLER (son 3 günde dokunulan):")
        s.extend(f"  - #{r['id']} [{r['kulvar']}|{r['durum']}] {_kes(r['baslik'], 80)}" for r in isler)
    s.append("İLK İŞ: oturum adını ver ve sabitle. Eski devir notlarını zincirleme OKUMA: bu kart ve "
             "kancanın bastığı kart yeter; eksik ayrıntıyı hafiza_ara ile çek, dosyayı ancak o zaman aç.")
    kart = "\n".join(s)
    while len(kart) > KART_TAVAN and len(s) > 6:  # tavanı aşarsa en az önemli satırlardan (son yazılanların sonu) kırp
        for i in range(len(s) - 2, 0, -1):
            if s[i].startswith("  - ") and not s[i].startswith("  - yarim."):
                del s[i]
                break
        else:
            break
        kart = "\n".join(s)
    return kart


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1:]

    def al(ad: str) -> str:
        return a[a.index(ad) + 1] if ad in a and a.index(ad) + 1 < len(a) else ""

    yarimlar = [a[i + 1] for i, x in enumerate(a) if x == "--yarim" and i + 1 < len(a)]
    if yarimlar:
        import kayit_isle  # noqa: PLC0415

        kayit_isle.isle_metin("\n".join(f"KAYIT(yarim): {y}" for y in yarimlar), al("--oturum") or "devir")
    print(uret(al("--eski-ad"), al("--oturum")))
