# -*- coding: utf-8 -*-
"""yakim.py (v3 Adım 2): son 7 günün token yakımı, oturum dökümlerinden (salt-okur, yerel, API kredisi yemez).

Ağırlık: girdi 1, önbellek yazma 1,25, önbellek okuma 0,1, çıktı 5 (liste fiyatı oranı; abonelikteki gerçek ağırlık BİLİNMİYOR).
Model fiyat farkı katılmaz: yüzdeler "ağırlıklı token" payıdır.
  python yakim.py [--gun 7] [--kok <dökümler klasörü>]     tek satır özet + yakim.json (veritabanının yanına)
gunluk.py bunu günde bir kez çağırır; kanca şef kartına tek satır basar.
"""
from __future__ import annotations

import glob
import io
import json
import os

import yollar  # noqa: E402
import sys
import time

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if BU_KLASOR not in sys.path:
    sys.path.insert(0, BU_KLASOR)
VARSAYILAN_KOK = yollar.claude_proje_klasoru()
TOREN = ("ccd_turn", "ccd_session", "ToolSearch")


def _agirlik(u: dict) -> float:
    return ((u.get("input_tokens") or 0) + 1.25 * (u.get("cache_creation_input_tokens") or 0)
            + 0.1 * (u.get("cache_read_input_tokens") or 0) + 5 * (u.get("output_tokens") or 0))


def _aile(model: str) -> str:
    m = (model or "").lower()
    for ad in ("fable", "opus", "sonnet", "haiku"):
        if ad in m:
            return ad
    return "diger"


def _dosya(yol: str, sinir: float) -> dict:
    """Bir dökümdeki çağrılar (message.id ile tekilleştirilmiş). Döner: aile -> ağırlık, çağrı, tören çağrısı, insan mesajı."""
    d = {"aile": {}, "cagri": 0, "toren": 0, "insan": 0}
    gor: set[str] = set()
    with io.open(yol, encoding="utf-8", errors="replace") as f:
        for l in f:
            if '"usage"' not in l and '"type":"user"' not in l:
                continue
            try:
                o = json.loads(l)
            except Exception:  # noqa: BLE001
                continue
            if o.get("type") == "user":
                if not o.get("isMeta") and o.get("turnOrigin") not in ("host_synthetic", "peer", "task_notification") and isinstance((o.get("message") or {}).get("content"), str):
                    d["insan"] += 1
                continue
            m = o.get("message") or {}
            u = m.get("usage")
            if not isinstance(u, dict) or m.get("id") in gor:
                continue
            gor.add(m.get("id"))
            a = _aile(m.get("model", ""))
            d["aile"][a] = d["aile"].get(a, 0.0) + _agirlik(u)
            d["cagri"] += 1
            icerik = m.get("content") or []
            araclar = [b.get("name", "") for b in icerik if isinstance(b, dict) and b.get("type") == "tool_use"]
            if araclar and all(any(t in ad for t in TOREN) for ad in araclar):
                d["toren"] += 1
    return d


def hesapla(kok: str = "", gun: int = 7, sure_siniri: float = 60.0) -> dict:
    kok = kok or VARSAYILAN_KOK
    sinir = time.time() - gun * 86400
    t0 = time.time()
    sef: dict[str, float] = {}
    isci: dict[str, float] = {}
    cagri = toren = insan = oturum = 0
    for yol in glob.glob(os.path.join(kok, "*.jsonl")):
        if os.path.getmtime(yol) < sinir or time.time() - t0 > sure_siniri:
            continue
        d = _dosya(yol, sinir)
        if not d["cagri"]:
            continue
        oturum += 1
        cagri += d["cagri"]
        toren += d["toren"]
        insan += d["insan"]
        for a, v in d["aile"].items():
            sef[a] = sef.get(a, 0.0) + v
        for alt in glob.glob(os.path.join(yol[:-6], "subagents", "*.jsonl")):
            for a, v in _dosya(alt, sinir)["aile"].items():
                isci[a] = isci.get(a, 0.0) + v
    toplam = sum(sef.values()) + sum(isci.values())
    if not toplam:
        return {"zaman": time.strftime("%Y-%m-%dT%H:%M:%S"), "satir": "", "oturum": 0}
    pay = lambda v: round(100 * v / toplam)  # noqa: E731
    parca = [f"ana oturumlar %{pay(sum(sef.values()))}"] + [f"{a} işçi %{pay(v)}" for a, v in sorted(isci.items(), key=lambda x: -x[1]) if pay(v) >= 1]
    satir = (f"YAKIM ({gun} gün, {oturum} oturum): " + ", ".join(parca) + f" | kullanıcı mesajı başına {cagri / max(insan, 1):.1f} çağrı"
             f" | tören çağrısı %{round(100 * toren / max(cagri, 1))}")
    return {"zaman": time.strftime("%Y-%m-%dT%H:%M:%S"), "satir": satir, "oturum": oturum, "cagri": cagri, "insan": insan, "toren": toren,
            "ana": {k: round(v) for k, v in sef.items()}, "isci": {k: round(v) for k, v in isci.items()}, "sure_sn": round(time.time() - t0, 1)}


def yaz(veri_klasoru: str, kok: str = "", gun: int = 7) -> dict:
    r = hesapla(kok, gun)
    with io.open(os.path.join(veri_klasoru, "yakim.json"), "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False)
    return r


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1:]
    kok = a[a.index("--kok") + 1] if "--kok" in a else ""
    gun = int(a[a.index("--gun") + 1]) if "--gun" in a else 7
    if "--dosyasiz" in a:  # yalnız ekrana bas, yakim.json yazma
        r = hesapla(kok, gun)
    else:
        import db  # noqa: E402

        r = yaz(os.path.dirname(os.path.abspath(str(db._db_yolunu_coz(None)))), kok, gun)
    print(r.get("satir") or "veri yok", "| hesap süresi", r.get("sure_sn"), "sn")
