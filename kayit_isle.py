# -*- coding: utf-8 -*-
"""kayit_isle.py (v3 Adım 2): Stop kancası. Şefin GÖRÜNÜR cevabındaki KAYIT satırlarını beyne yazar; alt ajan (katip) açılmaz.

Satır biçimi (cevabın içinde, tek satır):
  KAYIT(karar, konu): metin              karar | kural | bilgi | onay | fiyat | icerik | profil | duzen | orkestrasyon
  KAYIT(cekirdek, konu): metin           profil kaydı yazar + anahtarı `cekirdek.liste`ye ekler (şefin her ilk kartına basılır)
  KAYIT(karar): metin                    konu verilmezse metinden bulunur; bulunamazsa reddedilir ve şefe söylenir
  KAYIT(fiyat, konu, ezer=eski.anahtar): metin      eski kaydı arşive indirir
  KAYIT(karar, yeni-konu-adi, yeni): metin          yeni konu açar
  KAYIT(is, para): iş başlığı            yeni iş (kulvar: para | icerik | sistem | kisisel)
  KAYIT(is#12, bitti): not               iş durumunu değiştirir (sirada | calisiyor | denetimde | bekliyor_kullanici | konusulacak | bitti | park)
  KAYIT(konus, kulvar): madde            kuyruğa durum=konusulacak satırı (kulvar para|icerik|sistem|kisisel; yoksa sistem); başlık "[vade: GG.AA]" ile başlarsa vade sayılır
  KAYIT(yarim): yarım kalan iş           3 gün sonraki şef kartlarında "YARIM KALANLAR" altında görünür
  KAYIT(bitti, yarim.anahtar): not       yarım kalanı kapatır
  KAYIT(ez, anahtar): neden              kaydı arşive indirir
Kurallar: sohbeti ASLA durdurmaz (her hata yutulur, çıkış kodu 0). Aynı satır aynı oturumda ikinci kez yazılmaz.
Sonuç bir sonraki mesajda kanca tarafından tek satırla şefe bildirilir (yazıldı / reddedildi + neden).
Saat ölçmek gerekmez: zamanı kanca kendi koyar. Elle deneme: python kayit_isle.py --metin "KAYIT(...): ..." --oturum deneme
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
from datetime import datetime, timedelta

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if BU_KLASOR not in sys.path:
    sys.path.insert(0, BU_KLASOR)

SATIR = re.compile(r"^[ \t]*(?:[-*>][ \t]*)?\**KAYIT[ \t]*(?:\(([^)\n]{0,200})\))?[ \t]*\**[ \t]*:[ \t]*(.+?)[ \t]*$", re.M)
CIT = re.compile(r"```.*?```", re.S)
TURLER = {
    "karar": "karar", "soz": "karar", "kural": "kural", "bilgi": "hesap_varlik", "varlik": "hesap_varlik", "onay": "zevk_ret_onay",
    "zevk": "zevk_ret_onay", "fiyat": "fiyat", "icerik": "icerik", "profil": "profil", "duzen": "calisma_duzeni",
    "orkestrasyon": "orkestrasyon",
}
KULVARLAR = ("para", "icerik", "sistem", "kisisel")
IS_DURUM = ("sirada", "calisiyor", "denetimde", "bekliyor_kullanici", "konusulacak", "bitti", "park")
RED = {"gizli_veri", "konu_gerekli", "konu_bilinmiyor", "konu_cakisiyor", "hukum_gerekli", "benzer_kayit_hukmu", "sure_gerekli",
       "baska_oturum_degistirdi"}
YARIM_KONU, YARIM_GUN, SURE_VARSAYILAN_GUN = "yarim-kalan", 3, 30
BEN_TURLERI = ("tahmin", "sonuc", "ben", "ben-aday", "ben-red", "hukum", "isyan", "fikir")  # ben.py işler
GIZLI = re.compile(
    r"sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{12,}|AIza[0-9A-Za-z_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abpr]-|eyJ[A-Za-z0-9_-]{20,}"
    r"|(?:\d[ -]?){13,19}|(?:sifre|şifre|parola|password|passwd|token|api[_ -]?key|secret|cvv|cvc|pin)\s*[:=]\s*\S+", re.I)


def satirlari_bul(metin: str) -> list[dict]:
    """Metindeki KAYIT satırları (kod bloğu içindekiler sayılmaz)."""
    sonuc = []
    for m in SATIR.finditer(CIT.sub(" ", metin or "")):
        govde = m.group(2).strip().strip("*").strip()
        parca = [p.strip() for p in (m.group(1) or "").split(",") if p.strip()]
        tur = parca[0].lower() if parca else "karar"
        # Hafıza kaydı en az 8 karakter ister; işlem satırları kısa olabilir: "KAYIT(sonuc, #7): tuttu", "KAYIT(is#12, bitti): bitti"
        kisa_olur = tur.startswith(("sonu", "ben", "tahmin", "is#", "ez", "bitti", "isyan", "hukum", "hüküm", "musteri", "müşteri", "paylas", "paylaş"))
        if len(govde) < (1 if kisa_olur else 8):
            continue
        konu, bayrak = "", {}
        for p in parca[1:]:
            if "=" in p:
                k, v = p.split("=", 1)
                bayrak[k.strip().lower()] = v.strip()
            elif not konu and p.lower() not in ("yeni", "suresiz"):
                konu = p
            else:
                bayrak[p.lower()] = "1"
        sonuc.append({"ham": m.group(0).strip(), "tur": tur, "konu": konu, "bayrak": bayrak, "metin": govde})
    return sonuc


def son_tur_metni(yol: str, pencere: int = 2_000_000) -> str:
    """Dökümün sonundan, son kullanıcı satırından beri asistanın yazdığı görünür metin."""
    return son_tur(yol, pencere)[0]


def son_tur(yol: str, pencere: int = 2_000_000) -> tuple[str, str]:
    """(son turun görünür asistan metni, turun çapası). Çapa = son kullanıcı satırının kimliği: aynı satır BAŞKA turda yeniden yazılırsa ayırt eder."""
    parcalar, capa = son_tur_parcalar(yol, pencere)
    return "\n".join(m for _u, m in parcalar), capa


def son_tur_parcalar(yol: str, pencere: int = 2_000_000) -> tuple[list[tuple[str, str]], str]:
    """([(asistan mesajının transkript uuid'si, metin) ...], turun çapası). Aynı fiziksel mesaj yeniden okunursa uuid aynı kalır."""
    capa = ""
    boyut = os.path.getsize(yol)
    with open(yol, "rb") as f:
        f.seek(max(0, boyut - pencere))
        blok = f.read()
    metinler: list[tuple[str, str]] = []
    for s in blok.split(b"\n"):
        if not s.startswith(b"{"):
            continue
        try:
            o = json.loads(s)
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(o, dict) or o.get("isSidechain"):
            continue
        if o.get("type") == "user":
            ic = (o.get("message") or {}).get("content")
            arac = isinstance(ic, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in ic)
            if not arac and not o.get("isMeta"):
                metinler = []
                capa = str(o.get("uuid") or o.get("timestamp") or "")
        elif o.get("type") == "assistant":
            for b in (o.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "text" and b.get("text"):
                    metinler.append((str(o.get("uuid") or (o.get("message") or {}).get("id") or ""), b["text"]))
    return metinler, capa


def _veri(db_mod) -> str:
    return os.path.dirname(os.path.abspath(str(db_mod._db_yolunu_coz(None))))


def _anahtar_uret(conn, db_mod, on: str, metin: str, simdi: datetime) -> str:
    kelimeler = [k for k in re.findall(r"[a-z0-9]+", db_mod._tr_katla(metin)) if len(k) >= 3 and not k.isdigit() and k not in db_mod._DURAK_KELIMELER_KATLANMIS]
    govde = "_".join(kelimeler[:4])[:44] or "kayit"
    taban = f"{on}.{govde}_{simdi.strftime('%d%m')}"
    aday, n = taban, 2
    while conn.execute("SELECT 1 FROM hafiza WHERE anahtar = ?", (aday,)).fetchone():
        aday = f"{taban}_{n}"
        n += 1
    return aday


def _isle(s: dict, oturum: str, conn, db_mod, simdi: datetime) -> dict:
    tur, konu, b, metin = s["tur"], s["konu"], s["bayrak"], s["metin"]
    bugun = simdi.strftime("%Y-%m-%d")
    if GIZLI.search(s.get("ham") or metin):  # satırın tamamı: konu ve bayrak alanları da denetlenir
        return {"durum": "red", "mesaj": "gizli veri kalıbı (şifre/anahtar/kart): beyne yazılmaz"}
    if db_mod._tr_katla(tur) in BEN_TURLERI:  # v3 Adım 6: ikinci ben satırları (tahmin, sonuç, ben kartı, hüküm, isyan, fikir)
        import ben  # noqa: PLC0415

        return ben.kayit(s, oturum, conn, simdi)
    m = re.fullmatch(r"is#(\d+)", tur)
    if m:
        durum = konu.lower()
        if durum not in IS_DURUM:
            return {"durum": "red", "mesaj": f"iş durumu bilinmiyor: '{konu}' ({' | '.join(IS_DURUM)})"}
        if not conn.execute("SELECT 1 FROM is_kuyrugu WHERE id = ?", (int(m.group(1)),)).fetchone():
            return {"durum": "red", "mesaj": f"iş #{m.group(1)} yok"}
        conn.commit()
        db_mod.is_ekle_veya_guncelle(is_id=int(m.group(1)), durum=durum, denetim_notu=metin, kaynak_oturum_id=oturum, kaynak_ortam="claude_code")
        return {"durum": "yazildi", "anahtar": f"iş #{m.group(1)} -> {durum}"}
    if tur == "is":
        kulvar = (konu or "sistem").lower()
        if kulvar not in KULVARLAR:
            return {"durum": "red", "mesaj": f"kulvar bilinmiyor: '{konu}' ({' | '.join(KULVARLAR)})"}
        conn.commit()
        r = db_mod.is_ekle_veya_guncelle(kulvar=kulvar, baslik=(metin if len(metin) <= 200 else metin[:197].rstrip() + "..."), brif=(metin if len(metin) > 200 else ""), atanan_rol="sef", oncelik=int(b.get("p", 2) or 2),
                                         durum=b.get("durum", "sirada"), kaynak_oturum_id=oturum, kaynak_ortam="claude_code")
        return {"durum": "yazildi", "anahtar": f"iş #{r.get('id', r.get('is_id', '?'))} [{kulvar}]"}
    if db_mod._tr_katla(tur) in ("konus", "konusulacak"):
        kulvar = (konu or "sistem").lower()
        if kulvar not in KULVARLAR:
            return {"durum": "red", "mesaj": f"kulvar bilinmiyor: '{konu}' ({' | '.join(KULVARLAR)})"}
        conn.commit()
        r = db_mod.is_ekle_veya_guncelle(kulvar=kulvar, baslik=(metin if len(metin) <= 200 else metin[:197].rstrip() + "..."), brif=(metin if len(metin) > 200 else ""),
                                         atanan_rol="sef", durum="konusulacak", kaynak_oturum_id=oturum, kaynak_ortam="claude_code")
        return {"durum": "yazildi", "anahtar": f"iş #{r.get('id', '?')} [{kulvar}] konusulacak"}
    if tur in ("ez", "bitti"):
        hedef = konu or metin.split()[0]
        if not conn.execute("SELECT 1 FROM hafiza WHERE anahtar = ?", (hedef,)).fetchone():
            return {"durum": "red", "mesaj": f"kayıt yok: '{hedef}'"}
        conn.commit()
        db_mod.hafiza_ez([hedef], neden=metin[:200], kaynak_model="sef-kayit")
        return {"durum": "yazildi", "anahtar": f"{hedef} arşive indi"}
    if tur == "yarim":
        anahtar = _anahtar_uret(conn, db_mod, "yarim", metin, simdi)
        bitis = (simdi + timedelta(days=int(b.get("gun", YARIM_GUN) or YARIM_GUN))).strftime("%Y-%m-%d")
        r = db_mod.hafiza_yaz(anahtar, "calisma_duzeni", metin, kaynak_model="sef-kayit", kanit=f"KAYIT satırı; oturum {oturum[:8]}",
                              kaynak_oturum_id=oturum, kaynak_ortam="claude_code", konu=YARIM_KONU, gecerlilik_bitis=bitis,
                              yeni_konu=True, zorla=True, conn=conn)
        return {"durum": "yazildi", "anahtar": anahtar, "ek": f"{bitis} gününe kadar şef kartında"} if r.get("durum") not in RED else {"durum": "red", "mesaj": str(r.get("mesaj", r.get("durum")))[:200]}

    cekirdek = db_mod._tr_katla(tur) == "cekirdek"  # KAYIT(cekirdek, konu): metin -> profil kaydı + `cekirdek.liste`ye anahtar
    kategori = "profil" if cekirdek else TURLER.get(db_mod._tr_katla(tur))
    if not kategori:
        return {"durum": "red", "mesaj": f"tür bilinmiyor: '{tur}' ({' | '.join(sorted(set(TURLER)))} | cekirdek | is | yarim | ez)"}
    konu_t = db_mod._konu_norm(konu)
    konu_otomatik = not konu_t
    if not konu_t:
        try:
            import cekme  # noqa: PLC0415

            konu_t, _skor = cekme.aktif_konu(conn, [metin], bugun)
        except Exception:  # noqa: BLE001
            konu_t = ""
        if not konu_t:  # yedek: metinde adı açıkça geçen TEK konu (ör. "HaritaB ..." -> haritab)
            sozcukler = set(re.findall(r"[a-z0-9]+", db_mod._tr_katla(metin)))
            puan: dict[str, float] = {}
            for (ad,) in conn.execute("SELECT DISTINCT konu FROM hafiza WHERE COALESCE(konu,'') NOT IN ('', 'tasnifsiz', 'yarim-kalan')"):
                parcalar = [p for p in ad.split("-") if len(p) >= 5]
                n = sum(1 for p in parcalar if any(w.startswith(p[:7]) for w in sozcukler))
                if n:
                    puan[ad] = n / len(parcalar)  # adının TAMAMI geçen konu, yarısı geçenden önde
            en = sorted(puan.items(), key=lambda x: -x[1])
            if en and (len(en) == 1 or en[0][1] > en[1][1]):
                konu_t = en[0][0]
        if not konu_t:
            adlar = [r[0] for r in conn.execute("SELECT konu FROM hafiza WHERE COALESCE(konu,'') NOT IN ('', 'tasnifsiz') GROUP BY konu ORDER BY MAX(guncelleme_zamani) DESC LIMIT 10")]
            return {"durum": "red", "mesaj": "konu bulunamadı; KAYIT(tür, konu): ... diye yaz. Son konular: " + ", ".join(adlar)}
    anahtar = _anahtar_uret(conn, db_mod, "cekirdek" if cekirdek else konu_t.replace("-", "_"), metin, simdi)
    ortak = dict(kaynak_model="sef-kayit", kanit=f"KAYIT satırı; oturum {oturum[:8]}", kaynak_oturum_id=oturum, kaynak_ortam="claude_code",
                 konu=konu_t, yeni_konu=("yeni" in b or cekirdek), conn=conn)  # cekirdek: bilinmeyen konu da kabul
    eziyor = [a.strip() for a in b.get("ezer", "").replace("+", " ").split() if a.strip()] or None
    kalsin = [a.strip() for a in b.get("kalsin", "").replace("+", " ").split() if a.strip()] or None
    bitis, suresiz, ek = ("" if cekirdek else b.get("bitis", "")), ("suresiz" in b or cekirdek), []  # cekirdek her zaman süresiz
    r = {}
    for _ in range(4):
        r = db_mod.hafiza_yaz(anahtar, kategori, metin, eziyor=eziyor, kalsin=kalsin, gecerlilik_bitis=bitis, suresiz=suresiz, **ortak)
        d = r.get("durum")
        if d == "benzer_kayit_hukmu" and not konu_otomatik:  # konuyu şef seçti: yaz, benzerleri yan yana bırak, şefe bildir
            benzer = [x.get("anahtar") for x in r.get("benzer_kayitlar", []) if isinstance(x, dict) and x.get("anahtar") not in (eziyor or [])]
            kalsin = sorted(set((kalsin or []) + [x for x in benzer if x]))
            ek.append("başka konuda benzer kayıt var (" + ", ".join(benzer[:4]) + "): yanlış konuya yazdıysan KAYIT(ez, anahtar): neden")
            continue
        if d == "hukum_gerekli":  # hüküm verilmemiş: hiçbir şeyi ezme, yan yana bırak, şefe bildir
            bekleyen = [x["anahtar"] for x in r.get("hukum_bekleyen_kayitlar", []) if x["anahtar"] not in (eziyor or [])]
            kalsin = sorted(set((kalsin or []) + bekleyen))
            ek.append(f"aynı konuda {len(bekleyen)} kayıt yan yana bırakıldı (eskiyen varsa KAYIT(ez, anahtar): neden)")
            continue
        if d == "sure_gerekli" and not bitis and not suresiz:
            bitis = (simdi + timedelta(days=SURE_VARSAYILAN_GUN)).strftime("%Y-%m-%d")
            ek.append(f"süreli göründü: bitiş {bitis} varsayıldı (kalıcıysa aynı satırı 'suresiz' ile yaz)")
            continue
        break
    if r.get("durum") in RED or not conn.execute("SELECT 1 FROM hafiza WHERE anahtar = ?", (anahtar,)).fetchone():
        aday = [x.get("anahtar") for x in (r.get("benzer_kayitlar") or r.get("hukum_bekleyen_kayitlar") or []) if isinstance(x, dict)][:5]
        konular = ", ".join(str(k.get("konu", k)) if isinstance(k, dict) else str(k) for k in (r.get("konular") or [])[:12])
        mesaj = str(r.get("durum")) + (": benzer kayıt var (" + ", ".join(aday) + "); ezer=... ya da kalsin=... ekle" if aday else "")
        if r.get("durum") in ("konu_bilinmiyor", "konu_cakisiyor"):
            mesaj += f": '{konu_t}' yok. Var olanlardan seç ya da 'yeni' ekle. Konular: {konular}"
        return {"durum": "red", "mesaj": mesaj[:400]}
    if cekirdek:
        try:
            ek.append(_cekirdek_listeye_ekle(conn, db_mod, anahtar, oturum, simdi))
        except Exception as exc:  # noqa: BLE001  bütünlük: liste yazılamadıysa ana kayıt da geri alınır
            geri = "ana kayıt geri alındı"
            try:
                conn.commit()
                db_mod.hafiza_ez([anahtar], neden="KAYIT(cekirdek): listeye eklenemedi, geri alındı", kaynak_model="sef-kayit")
            except Exception:  # noqa: BLE001
                geri = f"ana kayıt GERİ ALINAMADI, elle KAYIT(ez, {anahtar}): neden"
            return {"durum": "red", "mesaj": f"çekirdek listesine eklenemedi ({type(exc).__name__}: {str(exc)[:100]}); {geri}"}
    return {"durum": "yazildi", "anahtar": anahtar, "ek": "; ".join(e for e in ek if e)}


def _cekirdek_listeye_ekle(conn, db_mod, anahtar: str, oturum: str, simdi: datetime) -> str:
    """`cekirdek.liste` kaydına anahtarı ekler. Kayıt varsa metin yeniden üretilmez, sonuna satır eklenir (yorum/biçim korunur).
    Kayıt yoksa/boşsa/süresi geçmişse geçerli listeyle (varsayılan iki orkestrasyon anahtarı) tohumlanıp eklenir. Hata fırlatır."""
    simdi_s = simdi.isoformat(timespec="seconds")
    mevcut = db_mod._cekirdek_anahtar_listesi(conn, simdi_s)
    if anahtar in mevcut:
        return ""
    satir = conn.execute(f"SELECT icerik FROM hafiza WHERE anahtar = ? AND {db_mod._GECERLI_SQL}",
                         (db_mod.CEKIRDEK_LISTE_ANAHTARI, db_mod._bugun(simdi_s))).fetchone()
    ham = (satir["icerik"] or "") if satir is not None else ""
    if satir is not None and any(l.strip().strip("-*,").strip() and not l.strip().startswith("#") for l in ham.splitlines()):
        yeni_icerik = ham.rstrip("\n") + "\n" + anahtar + "\n"
    else:
        yeni_icerik = "\n".join(mevcut + [anahtar]) + "\n"
    r = db_mod.hafiza_yaz(db_mod.CEKIRDEK_LISTE_ANAHTARI, "profil", yeni_icerik, kaynak_model="sef-kayit",
                          kanit=f"KAYIT(cekirdek) satırı; oturum {oturum[:8]}", kaynak_oturum_id=oturum, kaynak_ortam="claude_code",
                          konu="cekirdek-liste", yeni_konu=True, zorla=True, suresiz=True, conn=conn)
    if r.get("durum") in RED:
        raise RuntimeError(str(r.get("mesaj", r.get("durum")))[:120])
    return "çekirdek listesine eklendi"


def isle_metin(metin: str, oturum: str, simdi: datetime | None = None, capa: str = "", mesaj_id: str = "") -> list[dict]:
    """Metindeki KAYIT satırlarını işler; günlük ve geri bildirim dosyalarını yazar. Döner: satır başına sonuç.
    Yinelenme denetimi MESAJA bağlıdır: karma = oturum + mesaj_id (transkript uuid) + satır. Aynı fiziksel mesaj yeniden okunursa
    (yazılmış ya da reddedilmiş) satırlar atlanır; aynı metin YENİ mesajda yazılırsa işlenir. "işlenemedi" görülmüş sayılmaz.
    mesaj_id yoksa tur çapası; o da yoksa aynı oturumda daha önce YAZILMIŞ aynı satır tekrar yazılmaz (reddedilmiş olan yeniden denenir)."""
    satirlar = satirlari_bul(metin)
    if not satirlar:
        return []
    import db as db_mod  # noqa: PLC0415  (KAYIT satırı yoksa veritabanı hiç açılmaz)

    simdi = simdi or datetime.now(db_mod.ISTANBUL_TZ)
    veri = _veri(db_mod)
    gunluk = os.path.join(veri, "kayit-gunlugu.jsonl")
    gorulen: set[str] = set()
    yazilan: set[str] = set()  # kimliksiz modda yalnız YAZILMIŞ satır tekrarlanmaz (red durumu değişebilir)
    ic_gorulen: set[str] = set()  # yalnız bu çağrı içinde
    if os.path.isfile(gunluk):
        with io.open(gunluk, encoding="utf-8") as f:
            for l in f.readlines()[-600:]:
                try:
                    j = json.loads(l)
                except Exception:  # noqa: BLE001
                    continue
                # yazılmış YA DA reddedilmiş satır (aynı oturum + aynı mesaj) ikinci kez işlenmez (geçici "işlenemedi" hariç: yeniden denenir)
                if j.get("oturum") == oturum and (j.get("durum") == "yazildi" or (j.get("durum") == "red" and not str(j.get("mesaj", "")).startswith("işlenemedi"))):
                    gorulen.add(j.get("karma"))
                    if j.get("durum") == "yazildi":
                        yazilan.add(j.get("karma"))
    sonuclar = []
    conn = db_mod.baglan(None, busy_ms=3000)
    try:
        for s in satirlar:
            kimlik = ("m:" + mesaj_id) if mesaj_id else ("t:" + capa) if capa else ""
            karma = hashlib.sha1((oturum + "|" + kimlik + "|" + re.sub(r"\s+", " ", s["ham"])).encode("utf-8")).hexdigest()[:16]
            if karma in (gorulen if kimlik else yazilan) or karma in ic_gorulen:
                continue
            ic_gorulen.add(karma)
            try:
                r = _isle(s, oturum, conn, db_mod, simdi)
                conn.commit()
            except Exception as exc:  # noqa: BLE001
                r = {"durum": "red", "mesaj": f"işlenemedi ({type(exc).__name__}: {str(exc)[:120]})"}
            r.update({"z": simdi.isoformat(timespec="seconds"), "oturum": oturum, "karma": karma,
                      "ham": "[gizli veri kalıbı: satır saklanmadı]" if GIZLI.search(s["ham"]) else s["ham"][:600]})
            sonuclar.append(r)
    finally:
        conn.close()
    if sonuclar:
        with io.open(gunluk, "a", encoding="utf-8") as f:
            for r in sonuclar:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        with io.open(os.path.join(veri, "kayit-geri.jsonl"), "a", encoding="utf-8") as f:
            for r in sonuclar:
                if r["durum"] == "yazildi":
                    m = f"yazıldı: {r.get('anahtar')}" + (f" ({r['ek']})" if r.get("ek") else "")
                else:
                    m = f"REDDEDİLDİ: \"{r['ham'][:70]}\" -> {r.get('mesaj')}"
                f.write(json.dumps({"oturum": oturum, "z": r["z"], "mesaj": m}, ensure_ascii=False) + "\n")
    return sonuclar


def main() -> None:
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if os.path.exists(os.path.join(BU_KLASOR, "KAPALI")):
            return
        if "--metin" in sys.argv:
            oturum = sys.argv[sys.argv.index("--oturum") + 1] if "--oturum" in sys.argv else "elle"
            for r in isle_metin(sys.argv[sys.argv.index("--metin") + 1], oturum):
                print(json.dumps(r, ensure_ascii=False))
            return
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8")
        ham = sys.stdin.read()
        girdi = json.loads(ham) if ham.strip() else {}
        yol = girdi.get("transcript_path")
        if not yol or not os.path.isfile(yol):
            return
        parcalar, capa = son_tur_parcalar(yol)
        metin = "\n".join(m for _u, m in parcalar)
        try:  # v3 Adım 6: tur sonu denetçisi, GÖLGE (seçenek sunulan turu sayar; asla durdurmaz, ben.py yoksa sessiz)
            import ben  # noqa: PLC0415

            if ben.secenek_var(metin):
                import db as _db  # noqa: PLC0415

                ben.golge(metin, str(girdi.get("session_id") or ""), _veri(_db))
        except Exception:  # noqa: BLE001
            pass
        if "KAYIT" not in metin:
            return
        for uuid_, m_ in parcalar:  # her fiziksel mesaj kendi kimliğiyle
            if "KAYIT" in m_:
                isle_metin(m_, str(girdi.get("session_id") or "bilinmiyor"), capa=capa, mesaj_id=uuid_)
    except Exception:  # noqa: BLE001  Stop kancası sohbeti asla durdurmaz
        return


if __name__ == "__main__":
    main()
    sys.exit(0)
