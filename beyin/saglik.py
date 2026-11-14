# Haftalık kasa sağlık betiği (model yok, ağ yok, silme yok). Raporu kasaya "Sağlık Raporu.md" olarak yazar (üzerine yazar).
# Elle: python saglik.py   |  Oturum başında haftada bir otomatik (oturum_basi.py -> haftalik()).
import datetime
import difflib
import io
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ortak  # noqa: E402

ATLA = {".obsidian", ".git", ".trash", "node_modules", ".venv", "venv", "__pycache__", "site-packages", ".next", ".cache", "dist", "build"}
CAKISMA = re.compile(r"(-DESKTOP-\w+|-LAPTOP-\w+|\(\d+\)(\.\w+)?$|sync-conflict)", re.I)
LINK = re.compile(r"!?\[\[([^\[\]]+?)\]\]")
KOD = re.compile(r"```.*?```|`[^`\n]*`", re.S)
ESKI_GUN = 60


def dosyalar(kok):
    for dp, dn, fn in os.walk(kok):
        dn[:] = [d for d in dn if d not in ATLA]
        for f in fn:
            yield os.path.join(dp, f)


def kirik_linkler(kok):
    adlar, yollar = set(), set()
    for y in dosyalar(kok):
        rel = os.path.relpath(y, kok).replace("\\", "/").lower()
        yollar.add(rel)
        yollar.add(os.path.splitext(rel)[0])
        ad = os.path.basename(rel)
        adlar.add(ad)
        adlar.add(os.path.splitext(ad)[0])
    kirik = []
    for y in dosyalar(kok):
        if not y.lower().endswith(".md") or "Şablonlar" in y.split(os.sep) or os.path.basename(y) == "Sağlık Raporu.md":
            continue
        metin = KOD.sub("", ortak.oku(y))
        for m in LINK.finditer(metin):
            hedef = re.split(r"[|#^]", m.group(1))[0].strip().replace("\\", "/").lower()
            if not hedef:
                continue
            if hedef in adlar or hedef in yollar or os.path.splitext(hedef)[0] in yollar:
                continue
            kirik.append(f"{os.path.relpath(y, kok)} → [[{m.group(1)}]]")
    return kirik


def yakin_kopya(kok):
    notlar = []
    for y in dosyalar(kok):
        if y.lower().endswith(".md") and "Şablonlar" not in y.split(os.sep):
            notlar.append(os.path.splitext(os.path.basename(y))[0])
    notlar = sorted(set(n for n in notlar if not re.match(r"^\d{4}-\d{2}-\d{2}$", n)))[:400]
    norm = {n: re.sub(r"[\W_]+", " ", n.lower()).strip() for n in notlar}
    bulgu = []
    for i, a in enumerate(notlar):
        for b in notlar[i + 1:]:
            if difflib.SequenceMatcher(None, norm[a], norm[b]).ratio() >= 0.85:
                bulgu.append(f"'{a}' ~ '{b}'")
    return bulgu


def eski_klasorler(kok):
    son = {}
    for dp, dn, fn in os.walk(kok):
        dn[:] = [d for d in dn if d not in ATLA]
        for f in fn:
            t = ortak.mtime(os.path.join(dp, f))
            # klasörün kendisi ve tüm üst klasörleri (kök hariç) bu dosyayla "dokunulmuş" sayılır
            yol = dp
            while len(yol) > len(kok):
                son[yol] = max(son.get(yol, 0), t)
                yol = os.path.dirname(yol)
    sinir = time.time() - ESKI_GUN * 86400
    return [
        f"{os.path.relpath(k, kok)} (son dokunuş {datetime.date.fromtimestamp(t):%d.%m.%Y})"
        for k, t in sorted(son.items())
        if t < sinir
    ]


def cakisma_kopyalari(*kokler):
    bulgu = []
    for kok in kokler:
        for y in dosyalar(kok):
            if CAKISMA.search(os.path.basename(y)):
                bulgu.append(y)
    return bulgu


def hafiza_denetimi():
    bulgu = []
    mem = os.path.join(ortak.MEMORY, "MEMORY.md")
    metin = ortak.oku(mem)
    if not metin:
        return ["MEMORY.md okunamadı: " + mem]
    gecen = set()
    for s in metin.split("\n"):
        for ad in re.findall(r"\]\(([^)]+\.md)\)", s):
            gecen.add(ad)
            if not os.path.isfile(os.path.join(ortak.MEMORY, ad)):
                bulgu.append(f"MEMORY.md var olmayan dosyaya işaret ediyor: {ad}")
    try:
        for f in sorted(os.listdir(ortak.MEMORY)):
            if f.endswith(".md") and f != "MEMORY.md" and f not in gecen:
                bulgu.append(f"MEMORY.md'de yok: {f}")
    except OSError:
        pass
    return bulgu


def rapor(kok=None):
    kok = kok or ortak.KASA
    bolumler = [
        ("Kırık [[link]]ler", kirik_linkler(kok)),
        ("Yakın kopya not başlıkları (benzerlik ≥ %85)", yakin_kopya(kok)),
        (f"{ESKI_GUN}+ gün dokunulmamış klasörler", eski_klasorler(kok)),
        ("OneDrive çakışma kopyaları (kasa + kariyer klasörü)", cakisma_kopyalari(kok, ortak.KARIYER)),
        ("Hafıza dizini (MEMORY.md ↔ dosyalar)", hafiza_denetimi()),
    ]
    simdi = datetime.datetime.now()
    satirlar = [
        "# Sağlık Raporu",
        f"> Otomatik üretildi: {simdi:%d.%m.%Y %H:%M}. Salt okuma taraması, model yok. Üzerine yazılır; elle düzenleme.",
        "",
    ]
    toplam = 0
    for baslik, liste in bolumler:
        toplam += len(liste)
        satirlar.append(f"## {baslik} ({len(liste)})")
        satirlar += [f"- {x}" for x in liste[:50]] or ["- temiz"]
        if len(liste) > 50:
            satirlar.append(f"- …(+{len(liste) - 50} daha)")
        satirlar.append("")
    ozet = (
        f"Sağlık ({simdi:%d.%m}): {len(bolumler[0][1])} kırık link, {len(bolumler[1][1])} yakın kopya, "
        f"{len(bolumler[2][1])} soğuk klasör, {len(bolumler[3][1])} çakışma kopyası, {len(bolumler[4][1])} hafıza sapması"
        + (" → Sağlık Raporu.md" if toplam else " (hepsi temiz)")
    )
    with io.open(os.path.join(kok, "Sağlık Raporu.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(satirlar))
    return ozet


def haftalik():
    """7 günde bir çalışır; çalıştıysa tek satır özet döndürür, değilse ''."""
    isaret = os.path.join(ortak.DURUM, "saglik.json")
    try:
        with io.open(isaret, encoding="utf-8") as f:
            son = json.load(f).get("zaman", 0)
    except Exception:
        son = 0
    if time.time() - son < 7 * 86400:
        return ""
    ozet = rapor()
    os.makedirs(ortak.DURUM, exist_ok=True)
    with io.open(isaret, "w", encoding="utf-8") as f:
        json.dump({"zaman": time.time(), "ozet": ozet}, f, ensure_ascii=False)
    return ozet


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        t0 = time.time()
        print(rapor())
        print(f"({time.time() - t0:.2f} sn)")
    except Exception as e:
        print("hata:", e)
