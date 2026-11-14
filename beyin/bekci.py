# Oturum sonu bekçisi. Kullanım: bekci.py stop | bekci.py bitis  (Claude Code hook'u stdin'e JSON verir)
# Dosya değişti ama DEVAM / Günlük Rota / Yarım İşler'e not düşülmediyse oturum başına TEK sefer hatırlatır.
# Model yok, ağ yok. Hata olursa sessiz çıkar.
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ortak  # noqa: E402

EDIT_ARACLARI = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
BASH_DUZENLEME = re.compile(
    r"(\bsed\s+-[a-zA-Z]*i|\btee\b|\bSet-Content\b|\bAdd-Content\b|\bOut-File\b"
    r"|(^|[^>\d&\-=<])>>?\s*[\w\"'/\\.~$]|\bcp\s|\bmv\s|\bgit\s+(commit|apply)"
    r"|write_text|\.write\(|open\([^)]*['\"][wa]b?['\"])",
    re.I,
)
SINIR = 30 * 1024 * 1024


def tara(d, yol):
    """Dökümü kaldığı yerden okur; düzenleme izi varsa d['degisiklik']=True yapar."""
    if not yol or not os.path.isfile(yol):
        return
    boyut = os.path.getsize(yol)
    ofset = d.get("ofset", 0)
    if ofset > boyut:
        ofset = 0
    if boyut - ofset > SINIR:
        ofset = boyut - SINIR
    with io.open(yol, "rb") as f:
        f.seek(ofset)
        ham = f.read()
    son_nl = ham.rfind(b"\n")
    if son_nl < 0:
        return
    ham = ham[: son_nl + 1]
    d["ofset"] = ofset + len(ham)
    if d.get("degisiklik"):
        return
    for satir in ham.split(b"\n"):
        if b"tool_use" not in satir:
            continue
        try:
            o = json.loads(satir.decode("utf-8", "replace"))
        except Exception:
            continue
        icerik = (o.get("message") or {}).get("content")
        if not isinstance(icerik, list):
            continue
        for p in icerik:
            if not isinstance(p, dict) or p.get("type") != "tool_use":
                continue
            ad, girdi = p.get("name"), p.get("input") or {}
            if ad in EDIT_ARACLARI:
                fp = str(girdi.get("file_path") or girdi.get("notebook_path") or "").lower()
                if "temp\\claude" in fp or "temp/claude" in fp:
                    continue
                d["degisiklik"] = True
                return
            if ad in ("Bash", "PowerShell"):
                if BASH_DUZENLEME.search(str(girdi.get("command") or "")):
                    d["degisiklik"] = True
                    return


def notlar_degisti(d):
    esik = d.get("basla", 0) - 2
    return any(ortak.mtime(y) > esik for y in ortak.IZLENEN)


def bayrak_yolu(sid):
    return os.path.join(ortak.DURUM, "notsuz-" + ortak.kisa(sid) + ".flag")


def stop():
    veri = ortak.stdin_json()
    sid = veri.get("session_id")
    if not sid:
        return
    tp = veri.get("transcript_path")
    d = ortak.durum_oku(sid)
    if not d:
        try:
            basla = os.path.getctime(tp) if tp else ortak.simdi()
        except OSError:
            basla = ortak.simdi()
        d = {"sid": sid, "basla": basla, "degisiklik": False, "uyari_verildi": False}
    d["son"] = ortak.simdi()
    tara(d, tp)
    notsuz = bool(d.get("degisiklik")) and not notlar_degisti(d)
    d["notsuz"] = notsuz
    bayrak = bayrak_yolu(sid)
    if notsuz:
        try:
            os.makedirs(ortak.DURUM, exist_ok=True)
            with io.open(bayrak, "w", encoding="utf-8") as f:
                json.dump({"sid": ortak.kisa(sid), "zaman": ortak.saat(ortak.simdi())}, f)
        except OSError:
            pass
    elif os.path.exists(bayrak):
        try:
            os.remove(bayrak)  # kendi işaretimiz: not düşüldü, temizle
        except OSError:
            pass
    gonder = notsuz and not d.get("uyari_verildi") and not veri.get("stop_hook_active")
    if gonder:
        d["uyari_verildi"] = True
    ortak.durum_yaz(sid, d)
    if gonder:
        msg = (
            "Bu oturumda dosya değiştirdin ama " + ortak.IZLENEN_AD + " dosyalarının hiçbirine not düşmedin. "
            "Kapanmadan kısaca güncelle: Rota'yı işaretle, Yarım İşler'e ya da DEVAM'a bir iki satır yaz "
            "(yalnız ekle, mevcut satırı silme). Bu hatırlatma oturumda bir kez gelir."
        )
        print(json.dumps({"decision": "block", "reason": msg}, ensure_ascii=True))


def bitis():
    veri = ortak.stdin_json()
    sid = veri.get("session_id")
    if not sid:
        return
    d = ortak.durum_oku(sid)
    if d:
        d["son"] = ortak.simdi()
        d["kapandi"] = True
        ortak.durum_yaz(sid, d)


try:
    mod = sys.argv[1] if len(sys.argv) > 1 else "stop"
    {"stop": stop, "bitis": bitis}.get(mod, stop)()
except Exception:
    pass
sys.exit(0)
