# -*- coding: utf-8 -*-
"""neden.py (v3 Adım 1): "neden gösterdi / neden göstermedi" sorusunun cevabı. Salt-okur; hiçbir şey yazmaz.

  python neden.py "sorgu metni"         kancanın bu mesajda hangi kayıtları basacağı + puanlar + elenen adaylar
  python neden.py --oturum <id öneki>   o oturumda hangi turda ne basıldı (gösterim izi)
  python neden.py --anahtar <anahtar>   kayıt canlı mı, arşivde mi, bastırılmış mı; en son hangi oturumda basıldı
"""
from __future__ import annotations

import glob
import json
import os
import sqlite3
import sys

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if BU_KLASOR not in sys.path:
    sys.path.insert(0, BU_KLASOR)

import db  # noqa: E402


def _salt_okur() -> tuple[sqlite3.Connection, str]:
    yol = os.path.abspath(str(db._db_yolunu_coz(None)))
    con = sqlite3.connect("file:" + yol.replace("\\", "/") + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con, os.path.dirname(yol)


def _iz_satirlari(veri: str):
    for f in sorted(glob.glob(os.path.join(veri, "iz", "gosterim-*.jsonl"))):
        with open(f, encoding="utf-8") as fh:
            for l in fh:
                try:
                    yield json.loads(l)
                except Exception:  # noqa: BLE001
                    continue


def sorgu(q: str) -> list[str]:
    con, _veri = _salt_okur()
    cikti = [f"SORGU: {q}"]
    try:
        gruplar = db._sorgu_gruplari(q, db._hafiza_sozlugu_cikar(con))
        cikti.append("anlamlı kelimeler: " + (", ".join(k for k, _ in gruplar) or "(yok: hepsi durak kelime)"))
        ilgi = 0.5 if db.anlamli_kelime_sayisi(q) >= 2 else 0.0
        if len(q) < 6:
            cikti.append("KANCA: mesaj 6 karakterden kısa, arama yapılmaz")
        skor: dict = {}
        basilan = db.ilgili_hafiza(q, 4, ilgi, 3, con)
        cikti.append(f"KANCANIN BASACAĞI ({len(basilan)}; eşik: kelimelerin en az %{int(ilgi * 100)}'i eşleşmeli):")
        for r in basilan:
            cikti.append(f"  + {r['anahtar']} [{r.get('konu') or 'konusuz'}] {(r['icerik'] or '')[:90]}")
        ham = db.hafiza_ara(sorgu=q, limit=10, asgari_ilgi=0.0, conn=con, skorlar=skor)
        gevsek = ham if isinstance(ham, list) else next((v for v in ham.values() if isinstance(v, list)), [])
        gevsek = [r for r in gevsek if isinstance(r, dict) and r.get("anahtar")]
        basilan_ad = {r["anahtar"] for r in basilan}
        elenen = [r for r in gevsek if r["anahtar"] not in basilan_ad]
        cikti.append(f"EŞİĞE TAKILAN ADAYLAR ({len(elenen)}):")
        for r in elenen[:8]:
            cikti.append(f"  - {r['anahtar']} [{r.get('konu') or 'konusuz'}] puan={skor.get(r['anahtar'], '?')}")
        if not gevsek:
            cikti.append("  (hiç aday yok: kelimeler hafızada geçmiyor ya da yazım farklı)")
    finally:
        con.close()
    return cikti


def oturum(onek: str, son: int = 15) -> list[str]:
    con, veri = _salt_okur()
    con.close()
    satirlar = [s for s in _iz_satirlari(veri) if str(s.get("oturum", "")).startswith(onek[:12])]
    cikti = [f"OTURUM {onek}: {len(satirlar)} kanca çağrısı (son {son})"]
    for s in satirlar[-son:]:
        cikti.append(
            f"  {s.get('z', '')[5:16]} rol={s.get('rol')}({s.get('neden')}) ilk={s.get('ilk')} terfi={s.get('terfi')} "
            f"karakter={s.get('karakter')} sorgu='{s.get('sorgu', '')}' basılan={','.join(s.get('anahtar') or []) or '-'}"
        )
    return cikti


def anahtar(ad: str) -> list[str]:
    con, veri = _salt_okur()
    cikti = [f"ANAHTAR: {ad}"]
    try:
        r = con.execute("SELECT konu, kategori, katman, guncelleme_zamani, gecerlilik_bitis FROM hafiza WHERE anahtar = ?", (ad,)).fetchone()
        if r:
            cikti.append(f"  canlı: konu={r['konu'] or 'konusuz'} kategori={r['kategori']} katman={r['katman']} güncelleme={r['guncelleme_zamani'][:16]} bitiş={r['gecerlilik_bitis'] or '-'}")
        else:
            cikti.append("  canlı tabloda YOK")
        for a in con.execute("SELECT arsiv_zamani, arsiv_turu, yerine_gecen, geri_alindi FROM hafiza_arsiv WHERE anahtar = ? ORDER BY id DESC LIMIT 3", (ad,)):
            cikti.append(f"  arşiv: {a['arsiv_zamani'][:16]} tür={a['arsiv_turu']} yerine={a['yerine_gecen'] or '-'} geri_alındı={a['geri_alindi']}")
        b = con.execute("SELECT neden, yerine_gecen, zaman FROM bastirilan WHERE anahtar = ?", (ad,)).fetchone()
        if b:
            cikti.append(f"  BASTIRILMIŞ: {b['zaman'][:16]} neden={b['neden']} yerine={b['yerine_gecen'] or '-'}")
    finally:
        con.close()
    gorulen = [s for s in _iz_satirlari(veri) if ad in (s.get("anahtar") or [])]
    cikti.append(f"  gösterim izi: {len(gorulen)} kez basıldı" + (f"; son: {gorulen[-1].get('z', '')[:16]} oturum {gorulen[-1].get('oturum')}" if gorulen else ""))
    return cikti


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1:]
    if not a:
        print(__doc__)
    elif a[0] == "--oturum" and len(a) > 1:
        print("\n".join(oturum(a[1])))
    elif a[0] == "--anahtar" and len(a) > 1:
        print("\n".join(anahtar(a[1])))
    else:
        print("\n".join(sorgu(" ".join(a))))
