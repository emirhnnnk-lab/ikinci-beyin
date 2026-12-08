"""Merkez Beyin belge -> hafıza senkronu (tek kaynak ilkesi; saf Python 3.11).

Karar: md satır aynası KALDIRILDI. Üç tür belge:
- Durum dosyası (VARLIKLAR.md): satır aynası `md.varliklar.*` (katman='belge'), BOM temizlenir, çöp parçalar alınmaz.
- Kütük dosyası (KARARLAR.md): beyne karar olarak GİRMEZ; son senkrondan beri EKLENEN ya da düzenlenen satırlar
  `islenmemis` kuyruğuna düşer: dosyanın HER bölümü izlenir (yalnız boş satır, başlık, tablo ayırıcı, <12 karakter
  atlanır; bölüm/oto-katip süzgeci yok). İlk kurulumda (ve v3 öncesi durumda) mevcut satırlar "görüldü" mühürlenir.
  ACIK-ISLER.md hiç aynalanmaz.
- Yaşayan hafıza klasörü (MEMORY.md hariç *.md): DOSYA düzeyinde ayna `not.<slug>` (en çok 1500 karakter).
Silinen/ezilen belge anahtarları `bastirilan` tablosuyla bir daha canlıya alınmaz.

Kancadan `senkronla_hizli()` çağrılır: önce yalnız os.stat (mtime+boyut) bakar; değişen yoksa ~ms'de döner.
CLI: python senkron.py [--json] [--kuru] [--sessiz-kanca] [--kaynak-kok X] [--hafiza-klasoru Y] [--db Z]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os

import yollar  # noqa: E402
import re
import sys
import time

_BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if _BU_KLASOR not in sys.path:
    sys.path.insert(0, _BU_KLASOR)

import db  # noqa: E402

_DURUM_DOSYALARI = ("VARLIKLAR.md",)
_KUTUK_DOSYALARI = ("KARARLAR.md",)
_NOT_ICERIK_MAKS = 1500
_KUTUK_SURUM = 3  # kütük durum biçimi: 3 = her bölümü izleyen ayrıştırıcı
_ATLANAN_NOT_DOSYALARI = frozenset({"memory.md"})
_BAGLANTI_KALIBI = re.compile(
    r"<?https?://\S+>?|\*{0,2}\[[^\]]*\]\([^)]*\)\*{0,2}|\*{0,2}<https?://[^>]*>\*{0,2}"
)
_KALIN_BASLIK_KALIBI = re.compile(r"\*\*[^*]+\*\*\s*:?|\*\*[^*]+:\*\*")


class _KuruSon(Exception):
    """--kuru modunda işlemi geri almak için kullanılan iç işaret."""


def _calisma_kok() -> str:
    """Çalışma kök klasörü: MERKEZ_CALISMA_KOK > BEYIN_CALISMA > BEYIN_KOK (yollar.py)."""
    env = os.environ.get("MERKEZ_CALISMA_KOK")
    if env:
        return os.path.abspath(env)
    return yollar.calisma_kok()


def _hafiza_klasoru_varsayilan() -> str:
    env = os.environ.get("MERKEZ_HAFIZA_KLASORU")
    if env:
        return env
    return yollar.hafiza_klasoru()


def _dosya_kisa_ad(dosya_rel: str) -> str:
    """Göreli Markdown yolundan kararlı, kısa ASCII anahtar öneki üretir."""
    taban = dosya_rel[:-3] if dosya_rel.lower().endswith(".md") else dosya_rel
    kat = db._tr_katla(taban)
    temiz = re.sub(r"[^a-z0-9]+", "_", kat).strip("_")
    return temiz[:40] if temiz else "not"


def _not_slug(dosya_adi: str) -> str:
    taban = dosya_adi[:-3] if dosya_adi.lower().endswith(".md") else dosya_adi
    return re.sub(r"[^a-z0-9]+", "-", db._tr_katla(taban)).strip("-") or "adsiz"


def _hedefleri_bul(kok: str, hafiza_klasoru: str | None) -> list[dict]:
    """Senkrona girecek dosyalar: {'rel', 'tam', 'tur': durum|kutuk|not}."""
    hedefler: list[dict] = []
    for ad in _DURUM_DOSYALARI:
        tam = os.path.join(kok, ad)
        if os.path.isfile(tam):
            hedefler.append({"rel": ad, "tam": tam, "tur": "durum"})
    for ad in _KUTUK_DOSYALARI:
        tam = os.path.join(kok, ad)
        if os.path.isfile(tam):
            hedefler.append({"rel": ad, "tam": tam, "tur": "kutuk"})
    if hafiza_klasoru and os.path.isdir(hafiza_klasoru):
        for ad in sorted(os.listdir(hafiza_klasoru)):
            if ad.lower().endswith(".md") and ad.lower() not in _ATLANAN_NOT_DOSYALARI:
                tam = os.path.join(hafiza_klasoru, ad)
                if os.path.isfile(tam):
                    hedefler.append({"rel": f"not/{ad}", "tam": tam, "tur": "not"})
    return hedefler


def _md_satirlari_ayikla(metin: str, dosya_kisa: str, kutuk: bool = False) -> list[tuple[str, str, int]]:
    """Markdown içeriğinden kararlı (anahtar, icerik, satir_no) listesi çıkarır.

    Varsayılan (durum dosyası, VARLIKLAR.md): 'Geçersiz kılınanlar', 'sorulacak çelişkiler' vb. bölümler,
    `(oto-katip` ve [BAYAT] satırları atlanır.
    `kutuk=True` (KARARLAR.md kuyruğu): dosyanın HER bölümü izlenir; yalnız boş satır, başlık, tablo ayırıcı,
    kod çiti işareti ve 12 karakterden kısa satır atlanır (bölüm/oto-katip/bağlantı/kalın başlık süzgeçleri yok).
    """
    satirlar = metin.lstrip("\ufeff").splitlines()
    sonuclar: list[tuple[str, str, int]] = []
    tekrar_sayaci: dict[str, int] = {}

    i = 0
    n = len(satirlar)
    if n > 0 and satirlar[0].strip() == "---":
        j = 1
        while j < n and satirlar[j].strip() != "---":
            j += 1
        if j < n:
            i = j + 1

    kod_blogu = False
    gecersiz_seviye: int | None = None
    aktif_baslik = ""

    while i < n:
        ham = satirlar[i]
        temiz_ham = ham.strip()
        i += 1
        satir_no = i

        if temiz_ham.startswith("```"):
            if not kutuk:
                kod_blogu = not kod_blogu
            continue
        if kod_blogu:
            continue
        if not temiz_ham or re.fullmatch(r"[-=*_|\s:]+", temiz_ham):
            continue

        baslik_eslesme = re.match(r"^(#{1,6})\s+(.+?)\s*$", temiz_ham)
        if baslik_eslesme:
            seviye = len(baslik_eslesme.group(1))
            baslik_metin = baslik_eslesme.group(2).strip()
            baslik_kat = db._tr_katla(baslik_metin)
            if gecersiz_seviye is not None and seviye <= gecersiz_seviye:
                gecersiz_seviye = None
            if not kutuk and any(
                ibare in baslik_kat
                for ibare in ("gecersiz kilinanlar", "sorulacak celiskiler", "tarihce", "eski kararlar", "park (")
            ):
                gecersiz_seviye = seviye
                aktif_baslik = ""
            elif gecersiz_seviye is None:
                aktif_baslik = baslik_metin
            continue

        if gecersiz_seviye is not None:
            continue

        if temiz_ham.startswith("|") and i < n:
            sonraki = satirlar[i].strip()
            if sonraki.startswith("|") and re.fullmatch(r"[\|\s:\-]+", sonraki):
                continue

        if not kutuk and (temiz_ham.startswith("(oto-katip") or "[BAYAT" in temiz_ham.upper()):
            continue

        if temiz_ham.startswith("|"):
            hucreler = [h.strip() for h in temiz_ham.strip("|").split("|")]
            if not kutuk and any(db._tr_katla(h) in ("gecersiz", "bayat") for h in hucreler):
                continue
            parca = " | ".join(h for h in hucreler if h)
        else:
            parca = re.sub(r"^(?:>+\s*|[-*+]\s+|\d+\.\s+)", "", temiz_ham).strip()

        if len(parca) < 12:
            continue
        if not kutuk:
            if _BAGLANTI_KALIBI.fullmatch(parca) or _KALIN_BASLIK_KALIBI.fullmatch(parca):
                continue
            if parca.endswith(":") and len(parca) < 50:
                continue

        tekrar_sayaci[parca] = tekrar_sayaci.get(parca, 0) + 1
        tekrar_no = tekrar_sayaci[parca]
        hash_girdi = parca if tekrar_no == 1 else f"{parca}#{tekrar_no}"
        kisa_hash = hashlib.sha256(hash_girdi.encode("utf-8")).hexdigest()[:8]
        anahtar = f"md.{dosya_kisa}.{kisa_hash}"

        icerik = f"[{aktif_baslik}] {parca}" if aktif_baslik else parca
        sonuclar.append((anahtar, icerik, satir_no))

    return sonuclar


def _hafiza_notu_icerigi(metin: str) -> str:
    """Hafıza dosyasından frontmatter `description` + gövde (en çok 1500 karakter)."""
    metin = metin.lstrip("\ufeff")
    aciklama = ""
    govde = metin
    satirlar = metin.splitlines()
    if satirlar and satirlar[0].strip() == "---":
        j = 1
        while j < len(satirlar) and satirlar[j].strip() != "---":
            m = re.match(r"^description\s*:\s*(.*)$", satirlar[j].strip())
            if m:
                aciklama = m.group(1).strip().strip("'\"")
            j += 1
        govde = "\n".join(satirlar[j + 1 :]) if j < len(satirlar) else ""
    birlesik = (aciklama + "\n\n" + govde.strip()).strip() if aciklama else govde.strip()
    birlesik = re.sub(r"\n{3,}", "\n\n", birlesik)
    return birlesik[:_NOT_ICERIK_MAKS]


def _anahtarlari_arsivle(conn, anahtarlar: list[str], tur: str, simdi: str) -> int:
    """Kaynağı gitmiş belge anahtarlarını canlıdan arşive indirir."""
    n = 0
    for anahtar in anahtarlar:
        satir = conn.execute("SELECT * FROM hafiza WHERE anahtar = ?", (anahtar,)).fetchone()
        if satir is None:
            continue
        db._canli_indir(conn, satir, tur, "", f"senkron: {tur}", "senkron", simdi)
        n += 1
    return n


def _durum_anahtarlari(satir) -> list[str]:
    """senkron_durumu satırındaki anahtar listesi (eski sürüm: liste; yeni kütük: {'v':2,'karmalar':[]})."""
    try:
        veri = json.loads(satir["anahtarlar_json"])
    except (ValueError, TypeError):
        return []
    if isinstance(veri, dict):
        return list(veri.get("karmalar") or [])
    return list(veri) if isinstance(veri, list) else []


def _kutuk_v3_mu(satir) -> bool:
    """senkron_durumu satırı v3 kütük biçiminde mi? (değilse bir sonraki senkron yeniden mühürler)"""
    try:
        v = json.loads(satir["anahtarlar_json"])
    except (ValueError, TypeError):
        return False
    return isinstance(v, dict) and v.get("v") == _KUTUK_SURUM


def _durum_yaz(conn, rel: str, mtime_ns: int, boyut: int, sha: str, anahtarlar_json: str, simdi: str) -> None:
    conn.execute(
        """
        INSERT INTO senkron_durumu (dosya_rel, mtime_ns, sha256, anahtarlar_json, son_senkron, boyut)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(dosya_rel) DO UPDATE SET
            mtime_ns = excluded.mtime_ns, sha256 = excluded.sha256,
            anahtarlar_json = excluded.anahtarlar_json, son_senkron = excluded.son_senkron,
            boyut = excluded.boyut
        """,
        (rel, mtime_ns, sha, anahtarlar_json, simdi, boyut),
    )


_LEGACY_SQL = (
    "SELECT 1 FROM hafiza WHERE kategori = 'md_senkron' AND anahtar LIKE 'md.%' "
    "AND anahtar NOT LIKE 'md.varliklar.%' LIMIT 1"
)


def _kaynaklari_coz(kaynak_kok: str | None, hafiza_klasoru: str | None) -> tuple[str, str | None]:
    ozel_kok = kaynak_kok is not None
    kok = os.path.abspath(kaynak_kok) if ozel_kok else _calisma_kok()
    if hafiza_klasoru is None and not ozel_kok:
        hafiza_klasoru = _hafiza_klasoru_varsayilan()
    return kok, hafiza_klasoru


def degisiklik_var_mi(
    conn,
    kaynak_kok: str | None = None,
    hafiza_klasoru: str | None = None,
) -> bool:
    """Yalnız os.stat + tek sorguyla: senkrona değer bir değişiklik/temizlik var mı?"""
    kok, hk = _kaynaklari_coz(kaynak_kok, hafiza_klasoru)
    hedefler = _hedefleri_bul(kok, hk)
    durumlar = {r["dosya_rel"]: r for r in conn.execute("SELECT * FROM senkron_durumu").fetchall()}
    gorulen: set[str] = set()
    for h in hedefler:
        gorulen.add(h["rel"])
        satir = durumlar.get(h["rel"])
        if satir is None:
            return True
        if h["tur"] == "kutuk" and not _kutuk_v3_mu(satir):
            return True
        try:
            st = os.stat(h["tam"])
        except OSError:
            return True
        if int(satir["mtime_ns"]) != int(st.st_mtime_ns) or int(satir["boyut"] if satir["boyut"] is not None else -1) != int(st.st_size):
            return True
    if any(rel not in gorulen for rel in durumlar):
        return True
    return conn.execute(_LEGACY_SQL).fetchone() is not None


def senkronla_hizli(
    db_path: str | None = None,
    conn=None,
    kaynak_kok: str | None = None,
    hafiza_klasoru: str | None = None,
) -> dict:
    """Kanca için: değişen yoksa ~ms'de döner; varsa tam senkronu çalıştırır."""
    if conn is None:
        c = db.baglan(db_path)
        try:
            return senkronla_hizli(conn=c, kaynak_kok=kaynak_kok, hafiza_klasoru=hafiza_klasoru)
        finally:
            c.close()
    if not degisiklik_var_mi(conn, kaynak_kok, hafiza_klasoru):
        return {"degisiklik_yok": True, "hizli": True}
    return senkronla(kaynak_kok=kaynak_kok, hafiza_klasoru=hafiza_klasoru, conn=conn)


def senkronla(
    kaynak_kok: str | None = None,
    db_path: str | None = None,
    hafiza_klasoru: str | None = None,
    kuru: bool = False,
    conn=None,
) -> dict:
    """Belgelerden hafızaya senkron: tek işlemde; `kuru=True` ne değişeceğini yazmadan gösterir (geri alır)."""
    kok, hk = _kaynaklari_coz(kaynak_kok, hafiza_klasoru)
    hedefler = _hedefleri_bul(kok, hk)
    simdi_ns = time.time_ns()
    simdi_iso = db._simdi_iso()

    sayac = {
        "degisen_dosya": 0,
        "atlanan_dosya": 0,
        "silinen_dosya": 0,
        "eklenen_kayit": 0,
        "degismeyen_kayit": 0,
        "silinen_kayit": 0,
        "bastirilan_atlanan": 0,
        "islenmemis_eklenen": 0,
        "oto_eslesen": 0,
        "temizlenen_kayit": 0,
    }
    ayrinti: list[str] = []

    with db._baglanti(db_path, conn) as c:
        try:
            with db._yazma_tx(c):
                durumlar = {r["dosya_rel"]: r for r in c.execute("SELECT * FROM senkron_durumu").fetchall()}
                bulunan_reller = {h["rel"] for h in hedefler}

                for h in hedefler:
                    rel, tam, tur = h["rel"], h["tam"], h["tur"]
                    st = os.stat(tam)
                    mtime_ns, boyut = int(st.st_mtime_ns), int(st.st_size)
                    onceki = durumlar.get(rel)

                    yeniden_muhurle = tur == "kutuk" and onceki is not None and not _kutuk_v3_mu(onceki)
                    if (
                        onceki is not None
                        and not yeniden_muhurle
                        and int(onceki["mtime_ns"]) == mtime_ns
                        and int(onceki["boyut"] if onceki["boyut"] is not None else -1) == boyut
                        and (simdi_ns - mtime_ns) > 1_000_000_000
                    ):
                        sayac["atlanan_dosya"] += 1
                        continue

                    with open(tam, "rb") as f:
                        ham_bayt = f.read()
                    sha = hashlib.sha256(ham_bayt).hexdigest()
                    if onceki is not None and onceki["sha256"] == sha and not yeniden_muhurle:
                        if int(onceki["mtime_ns"]) != mtime_ns or onceki["boyut"] != boyut:
                            c.execute(
                                "UPDATE senkron_durumu SET mtime_ns = ?, boyut = ?, son_senkron = ? WHERE dosya_rel = ?",
                                (mtime_ns, boyut, simdi_iso, rel),
                            )
                        sayac["atlanan_dosya"] += 1
                        continue

                    sayac["degisen_dosya"] += 1
                    metin = ham_bayt.decode("utf-8-sig", errors="replace")
                    onceki_anahtarlar = _durum_anahtarlari(onceki) if onceki is not None else []

                    if tur == "durum":
                        kayitlar = _md_satirlari_ayikla(metin, _dosya_kisa_ad(rel))
                        yeni_anahtarlar = [a for a, _, _ in kayitlar]
                        for anahtar, icerik, _no in kayitlar:
                            sonuc = db._hafiza_yaz_core(
                                c, anahtar, "md_senkron", icerik, "senkron", rel, "kaynak_md_senkron",
                                "", "", "", None, None, "", False, False, True, "belge", simdi_iso,
                            )
                            if sonuc["durum"] == "degisiklik_yok":
                                sayac["degismeyen_kayit"] += 1
                            elif sonuc["durum"] == "bastirilmis":
                                sayac["bastirilan_atlanan"] += 1
                            else:
                                sayac["eklenen_kayit"] += 1
                        yeni_set = set(yeni_anahtarlar)
                        kaldirilacak = [a for a in onceki_anahtarlar if a not in yeni_set]
                        sayac["silinen_kayit"] += _anahtarlari_arsivle(c, kaldirilacak, "kaynak_silindi", simdi_iso)
                        _durum_yaz(c, rel, mtime_ns, boyut, sha, json.dumps(yeni_anahtarlar, ensure_ascii=False), simdi_iso)

                    elif tur == "kutuk":
                        kayitlar = _md_satirlari_ayikla(metin, _dosya_kisa_ad(rel), kutuk=True)
                        karmalar = [a for a, _, _ in kayitlar]
                        # Yalnız v3 durum (her bölümü izleyen ayrıştırıcı) güvenilir; eski (v1/v2, bölüm süzgeçli)
                        # durumla karşılaştırma ~170 eski satırı kuyruğa boca ederdi: o durumda yeniden MÜHÜRLE.
                        v3 = False
                        if onceki is not None:
                            try:
                                v = json.loads(onceki["anahtarlar_json"])
                                v3 = isinstance(v, dict) and v.get("v") == _KUTUK_SURUM
                            except (ValueError, TypeError):
                                v3 = False
                        if v3:
                            gorulen = set(onceki_anahtarlar)
                            for anahtar, icerik, satir_no in kayitlar:
                                if anahtar in gorulen:
                                    continue
                                c.execute(
                                    "INSERT INTO islenmemis (dosya, satir_no, metin, karma, eklenme) VALUES (?, ?, ?, ?, ?)",
                                    (rel, satir_no, icerik, anahtar, simdi_iso),
                                )
                                sayac["islenmemis_eklenen"] += 1
                            if sayac["islenmemis_eklenen"]:
                                # son 30 dk içinde yazılmış/güncellenmiş bir `kayit` ile güçlü sözcük örtüşmesi (ya da
                                # "-> beyin: <anahtar>" işareti) varsa satır zaten işlenmiştir: sahte alarm verme
                                oto = db.islenmemis_oto_esle(c, simdi_iso)
                                sayac["oto_eslesen"] += len(oto)
                                ayrinti.extend(f"oto_eslesme: kuyruk #{o['id']} -> {o['anahtar']} ({o['islem']})" for o in oto)
                        _durum_yaz(
                            c, rel, mtime_ns, boyut, sha,
                            json.dumps({"v": _KUTUK_SURUM, "karmalar": karmalar}, ensure_ascii=False), simdi_iso,
                        )

                    else:  # not
                        slug = _not_slug(os.path.basename(tam))
                        anahtar = f"not.{slug}"
                        icerik = _hafiza_notu_icerigi(metin)
                        sonuc = db._hafiza_yaz_core(
                            c, anahtar, "md_senkron", icerik, "senkron", tam, "kaynak_not_senkron",
                            "", "", "", None, None, "", False, False, True, "belge", simdi_iso,
                        )
                        if sonuc["durum"] == "degisiklik_yok":
                            sayac["degismeyen_kayit"] += 1
                        elif sonuc["durum"] == "bastirilmis":
                            sayac["bastirilan_atlanan"] += 1
                        else:
                            sayac["eklenen_kayit"] += 1
                        _durum_yaz(c, rel, mtime_ns, boyut, sha, json.dumps([anahtar], ensure_ascii=False), simdi_iso)

                # Kaynağı artık hedef olmayan dosyaların izleri: arşive + durum satırını sil
                for rel, satir in durumlar.items():
                    if rel in bulunan_reller:
                        continue
                    anahtarlar = _durum_anahtarlari(satir)
                    if rel.startswith("not/") or rel in _DURUM_DOSYALARI:
                        tur_a = "kaynak_silindi"
                    else:
                        tur_a = "temizlik"
                    sayac["silinen_kayit"] += _anahtarlari_arsivle(c, anahtarlar, tur_a, simdi_iso)
                    c.execute("DELETE FROM senkron_durumu WHERE dosya_rel = ?", (rel,))
                    sayac["silinen_dosya"] += 1

                # Eski sürümden kalan, artık aynalanmayan md.* satırları (KARARLAR, ACIK-ISLER, beyin/ben, beyin/notlar)
                eski_satirlar = [
                    r["anahtar"]
                    for r in c.execute(
                        "SELECT anahtar FROM hafiza WHERE kategori = 'md_senkron' AND anahtar LIKE 'md.%' "
                        "AND anahtar NOT LIKE 'md.varliklar.%'"
                    ).fetchall()
                ]
                if eski_satirlar:
                    sayac["temizlenen_kayit"] = _anahtarlari_arsivle(c, eski_satirlar, "temizlik", simdi_iso)

                if kuru:
                    raise _KuruSon()
        except _KuruSon:
            ayrinti.append("kuru: hiçbir şey yazılmadı (geri alındı)")

    degisiklik_yok = (
        sayac["degisen_dosya"] == 0 and sayac["silinen_dosya"] == 0 and sayac["temizlenen_kayit"] == 0
    )
    return {
        "taranan_dosya": len(hedefler),
        **sayac,
        "degisiklik_yok": degisiklik_yok,
        "kuru": kuru,
        "ayrinti": ayrinti,
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Merkez Beyin belge senkronu")
    parser.add_argument("--kaynak-kok", default=None, help="Özel kaynak klasörü (varsayılan: çalışma kökü)")
    parser.add_argument("--hafiza-klasoru", default=None, help="Yaşayan hafıza klasörü (özel kökte varsayılan: yok)")
    parser.add_argument("--db", default=None, help="Özel veritabanı dosya yolu")
    parser.add_argument("--json", action="store_true", help="JSON özet basar (varsayılan davranış)")
    parser.add_argument("--kuru", action="store_true", help="Ne değişeceğini yazmadan göster")
    parser.add_argument("--sessiz-kanca", action="store_true", help="Kanca modunda '{}' döndürür")
    args = parser.parse_args()

    if args.sessiz_kanca:
        try:
            senkronla_hizli(db_path=args.db, kaynak_kok=args.kaynak_kok, hafiza_klasoru=args.hafiza_klasoru)
        except Exception:
            pass
        print("{}")
        return

    ozet = senkronla(
        kaynak_kok=args.kaynak_kok, db_path=args.db, hafiza_klasoru=args.hafiza_klasoru, kuru=args.kuru
    )
    print(json.dumps(ozet, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
