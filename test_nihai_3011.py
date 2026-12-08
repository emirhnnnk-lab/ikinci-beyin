"""Merkez Beyin nihai tasarım testleri (tasarım belgesi §8, 17 madde + ek).

Yalnız geçici klasörler/db üzerinde çalışır: MERKEZ_BEYIN_DB, MERKEZ_KANCA_LOG, MERKEZ_YEDEK_DIS geçici yola
gider, belge senkronu MERKEZ_SENKRON=0 ile kapalıdır (senkron testleri kendi sahte kökünü verir).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta

MERKEZ_DIR = os.path.dirname(os.path.abspath(__file__))
if MERKEZ_DIR not in sys.path:
    sys.path.insert(0, MERKEZ_DIR)
_ARSIV_DIR = os.path.join(MERKEZ_DIR, "arsiv-betik")
if _ARSIV_DIR not in sys.path:
    sys.path.insert(1, _ARSIV_DIR)

import db  # noqa: E402
import kanca  # noqa: E402
import mcp_beyin  # noqa: E402
import senkron  # noqa: E402

KANCA_YOLU = os.path.join(MERKEZ_DIR, "kanca.py")


def _bugun(delta_gun: int = 0) -> str:
    return (datetime.now(db.ISTANBUL_TZ) + timedelta(days=delta_gun)).date().isoformat()


class _Taban(unittest.TestCase):
    def setUp(self) -> None:
        self._eski_env = {
            k: os.environ.get(k)
            for k in ("MERKEZ_BEYIN_DB", "MERKEZ_KANCA_LOG", "MERKEZ_YEDEK_DIS", "MERKEZ_SENKRON", "MERKEZ_CALISMA_KOK", "MERKEZ_HAFIZA_KLASORU")
        }
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.dizin = self._tmp.name
        self.db_yolu = os.path.join(self.dizin, "n3011.db")
        self.log_yolu = os.path.join(self.dizin, "kanca.log")
        os.environ["MERKEZ_BEYIN_DB"] = self.db_yolu
        os.environ["MERKEZ_KANCA_LOG"] = self.log_yolu
        os.environ["MERKEZ_YEDEK_DIS"] = os.path.join(self.dizin, "yedek-dis")
        os.environ["MERKEZ_SENKRON"] = "0"
        os.environ.pop("MERKEZ_CALISMA_KOK", None)

    def tearDown(self) -> None:
        for k, v in self._eski_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    # --- yardımcılar ---
    def yaz(self, anahtar: str, icerik: str, konu: str = "genel", **kw) -> dict:
        kw.setdefault("yeni_konu", True)
        return db.hafiza_yaz(anahtar=anahtar, kategori="karar", icerik=icerik, konu=konu, db_path=self.db_yolu, **kw)

    def canli_anahtarlar(self) -> set[str]:
        c = db.baglan(self.db_yolu)
        try:
            return {r[0] for r in c.execute("SELECT anahtar FROM hafiza").fetchall()}
        finally:
            c.close()

    def sorgula(self, sql: str, params: tuple = ()):
        c = db.baglan(self.db_yolu)
        try:
            return [dict(r) for r in c.execute(sql, params).fetchall()]
        finally:
            c.close()

    def tur(self, oturum: str, istem: str, simdi: str, **ek) -> str:
        girdi = {"session_id": oturum, "prompt": istem}
        girdi.update(ek)
        metin, _ = kanca.calistir(girdi, simdi_iso=simdi, db_path=self.db_yolu)
        return metin


class TestKonuEzmeSure(_Taban):
    def test_01_konusuz_ve_bilinmeyen_konu_red_yeni_konu_kabul(self) -> None:
        # konusuz: RED, hiçbir şey yazılmaz
        r = db.hafiza_yaz(anahtar="a1", kategori="karar", icerik="Sulama haftada 3", db_path=self.db_yolu)
        self.assertEqual(r["durum"], "konu_gerekli")
        self.assertIn("konular", r)
        self.assertIn("en_yakin_kayitlar", r)
        self.assertEqual(self.canli_anahtarlar(), set())

        # bilinmeyen konu (canlıda hiç yok, yeni_konu yok): RED
        r = db.hafiza_yaz(anahtar="a1", kategori="karar", icerik="Sulama haftada 3", konu="Sulama Takvimi", db_path=self.db_yolu)
        self.assertEqual(r["durum"], "konu_bilinmiyor")
        self.assertEqual(self.canli_anahtarlar(), set())

        # yeni_konu ile kabul; konu biçimi küçük harf-ASCII-tire
        r = db.hafiza_yaz(
            anahtar="a1", kategori="karar", icerik="Sulama haftada 3", konu="Sulama Takvimi", yeni_konu=True, db_path=self.db_yolu
        )
        self.assertEqual(r["durum"], "eklendi")
        self.assertEqual(r["konu"], "sulama-takvimi")

        # artık konu canlıda var: yeni_konu olmadan da kabul (aynı anahtar güncelleme, hüküm gerekmez)
        r = db.hafiza_yaz(
            anahtar="a1", kategori="karar", icerik="Sulama haftada 4", konu="sulama takvimi", db_path=self.db_yolu
        )
        self.assertEqual(r["durum"], "guncellendi_eski_arsivlendi")

        # 'tasnifsiz' sistem etiketidir: elle konu olarak verilemez
        r = db.hafiza_yaz(
            anahtar="t1", kategori="karar", icerik="Herhangi bir içerik", konu="tasnifsiz", yeni_konu=True, db_path=self.db_yolu
        )
        self.assertEqual(r["durum"], "konu_gerekli")

        # RED yanıtı mevcut konuları ve en yakın kaydı listeler
        r = db.hafiza_yaz(anahtar="b1", kategori="karar", icerik="Sulama haftada kaç olacak", db_path=self.db_yolu)
        self.assertEqual(r["durum"], "konu_gerekli")
        self.assertEqual([k["konu"] for k in r["konular"]], ["sulama-takvimi"])
        self.assertEqual(r["en_yakin_kayitlar"][0]["anahtar"], "a1")

    def test_02_hukumsuz_yazma_red_eziyor_ile_eski_arsive_iner(self) -> None:
        self.yaz("sulama.eski", "Sulama haftada 3 olacak", konu="sulama")
        r = self.yaz("sulama.yeni", "Sulama haftada 5 olacak (yeni karar)", konu="sulama", yeni_konu=False)
        self.assertEqual(r["durum"], "hukum_gerekli")
        self.assertEqual([k["anahtar"] for k in r["hukum_bekleyen_kayitlar"]], ["sulama.eski"])
        self.assertNotIn("sulama.yeni", self.canli_anahtarlar())

        r = self.yaz("sulama.yeni", "Sulama haftada 5 olacak (yeni karar)", konu="sulama", yeni_konu=False, eziyor=["sulama.eski"], neden="örnek neden")
        self.assertEqual(r["durum"], "eklendi")
        self.assertEqual(r["ezilenler"], ["sulama.eski"])
        self.assertEqual(self.canli_anahtarlar(), {"sulama.yeni"})
        arsiv = self.sorgula("SELECT * FROM hafiza_arsiv WHERE anahtar = 'sulama.eski'")
        self.assertEqual(len(arsiv), 1)
        self.assertEqual(arsiv[0]["yerine_gecen"], "sulama.yeni")
        self.assertEqual(arsiv[0]["arsiv_turu"], "ezildi")
        self.assertEqual(arsiv[0]["konu"], "sulama")

        sonuc = db.hafiza_ara("sulama kaç", db_path=self.db_yolu)["sonuclar"]
        self.assertEqual([s["anahtar"] for s in sonuc], ["sulama.yeni"])

        # canlıda olmayan anahtar ezmek hata değil, bulunamayan listesinde
        r = self.yaz("sulama.ek", "Sulama kapak görseli sabit", konu="sulama", yeni_konu=False, kalsin=["sulama.yeni"], eziyor=["yok.boyle.bir.anahtar"])
        self.assertEqual(r["bulunamayan"], ["yok.boyle.bir.anahtar"])

    def test_03_kalsin_ile_ikisi_de_canli(self) -> None:
        self.yaz("fiyat.a", "Örnek paket liste fiyatı yüz adet", konu="fiyat")
        r = self.yaz("fiyat.b", "Butik paketi liste fiyatı on beş bin", konu="fiyat", yeni_konu=False, kalsin=["fiyat.a"])
        self.assertEqual(r["durum"], "eklendi")
        self.assertEqual(self.canli_anahtarlar(), {"fiyat.a", "fiyat.b"})

    def test_04_sure_kalibi_red_gecerlilik_bitis_arama_ve_bakim(self) -> None:
        r = self.yaz("kota.gecici", "Büyük model kotası Pazartesi yenilenene kadar geçici olarak orta model kullanılır", konu="kota")
        self.assertEqual(r["durum"], "sure_gerekli")
        self.assertEqual(self.canli_anahtarlar(), set())
        r = self.yaz("kota.bu_hafta", "Bu hafta harita bütçesi sabit kalır", konu="kota")
        self.assertEqual(r["durum"], "sure_gerekli")

        dun, bugun, yarin = _bugun(-1), _bugun(0), _bugun(1)
        # tur2 (O2): geçmiş bitiş tarihi yazma anında RED; yalnız zorla=True (iç betik/test) ile geçer
        self.assertEqual(
            self.yaz("kota.dun", "Dün biten kota kuralı tamamlandı", konu="kota", yeni_konu=True, gecerlilik_bitis=dun)["durum"],
            "gecmis_tarih",
        )
        self.assertEqual(
            self.yaz("kota.dun", "Dün biten kota kuralı tamamlandı", konu="kota", yeni_konu=True, gecerlilik_bitis=dun, zorla=True)["durum"],
            "eklendi",
        )
        self.assertEqual(
            self.yaz("kota.bugun", "Bugün biten kota kuralı tamamlandı", konu="kota", yeni_konu=True, kalsin=["kota.dun"], gecerlilik_bitis=bugun)["durum"],
            "eklendi",
        )
        self.yaz("kota.yarin", "Yarın biten kota kuralı tamamlandı", konu="kota", yeni_konu=False, kalsin=["kota.dun", "kota.bugun"], gecerlilik_bitis=yarin)
        # suresiz=true ile süre kalıbı aşılır
        r = self.yaz("kota.suresiz", "Geçici gibi duran ama kalıcı kural", konu="kota", yeni_konu=False, kalsin=["kota.dun", "kota.bugun", "kota.yarin"], suresiz=True)
        self.assertEqual(r["durum"], "eklendi")

        # arama: dünkü kayıt (bakım henüz çalışmasa da) sonuçtan düşer, bugünkü ve yarınki durur
        sonuc = {s["anahtar"] for s in db.hafiza_ara("kota kuralı tamamlandı", db_path=self.db_yolu)["sonuclar"]}
        self.assertNotIn("kota.dun", sonuc)
        self.assertIn("kota.bugun", sonuc)
        self.assertIn("kota.yarin", sonuc)
        self.assertIn("kota.dun", self.canli_anahtarlar())  # henüz arşive inmedi

        # bakım: yalnız dünküyü arşive indirir (bugünkü hâlâ canlı)
        inenler = db.suresi_dolanlari_arsivle(db_path=self.db_yolu)
        self.assertEqual([i["anahtar"] for i in inenler], ["kota.dun"])
        self.assertIn("kota.bugun", self.canli_anahtarlar())
        self.assertNotIn("kota.dun", self.canli_anahtarlar())
        arsiv = self.sorgula("SELECT arsiv_turu FROM hafiza_arsiv WHERE anahtar = 'kota.dun'")
        self.assertEqual(arsiv[0]["arsiv_turu"], "suresi_doldu")
        # bitiş günü dahil geçerli: yarın (simdi ileri alınınca) bugünkü düşer
        ertesi = (datetime.now(db.ISTANBUL_TZ) + timedelta(days=1)).isoformat(timespec="seconds")
        inenler2 = db.suresi_dolanlari_arsivle(simdi_iso=ertesi, db_path=self.db_yolu)
        self.assertEqual([i["anahtar"] for i in inenler2], ["kota.bugun"])

    def test_05_hafiza_geri_al(self) -> None:
        self.yaz("karar.a", "Eski yapılandırma kararı birinci", konu="yapilandirma")
        self.yaz("karar.b", "Yeni yapılandırma kararı ikinci", konu="yapilandirma", yeni_konu=False, eziyor=["karar.a"])
        arsiv = self.sorgula("SELECT id FROM hafiza_arsiv WHERE anahtar = 'karar.a'")[0]
        r = db.hafiza_geri_al(arsiv["id"], db_path=self.db_yolu)
        self.assertEqual(r["durum"], "geri_alindi")
        self.assertEqual(self.canli_anahtarlar(), {"karar.a", "karar.b"})
        satir = self.sorgula("SELECT geri_alindi FROM hafiza_arsiv WHERE id = ?", (arsiv["id"],))[0]
        self.assertEqual(satir["geri_alindi"], 1)
        with self.assertRaises(ValueError):  # ikinci kez geri alınamaz
            db.hafiza_geri_al(arsiv["id"], db_path=self.db_yolu)
        # anahtar canlıdayken başka arşiv satırı geri alınamaz
        self.yaz("karar.b", "Yapılandırma kararı üçüncü sürüm", konu="yapilandirma", yeni_konu=False, kalsin=["karar.a"])
        eski_b = self.sorgula("SELECT id FROM hafiza_arsiv WHERE anahtar = 'karar.b' AND arsiv_turu = 'guncellendi'")[0]
        with self.assertRaises(ValueError):
            db.hafiza_geri_al(eski_b["id"], db_path=self.db_yolu)

    def test_05b_hafiza_ez_yeni_kayit_yazmadan(self) -> None:
        self.yaz("ez.a", "Bu kayıt artık geçersiz oldu", konu="ez")
        r = db.hafiza_ez(["ez.a", "ez.yok"], neden="kullanıcı geçersiz dedi", db_path=self.db_yolu)
        self.assertEqual(r["ezilenler"], ["ez.a"])
        self.assertEqual(r["bulunamayan"], ["ez.yok"])
        self.assertEqual(self.canli_anahtarlar(), set())
        self.assertEqual(self.sorgula("SELECT arsiv_turu FROM hafiza_arsiv")[0]["arsiv_turu"], "ezildi")

    def test_05c_not_aynasi_ezilince_dosya_uyarisi(self) -> None:
        db.hafiza_yaz(
            anahtar="not.ornek", kategori="md_senkron", icerik="Hafıza dosyası aynası", kanit=r"C:\hafiza\ornek.md",
            katman="belge", db_path=self.db_yolu,
        )
        r = self.yaz("kural.yeni", "Yeni kural eski dosyayı geçersiz kıldı", konu="kural", eziyor=["not.ornek"])
        self.assertIn("uyarilar", r)
        self.assertIn(r"C:\hafiza\ornek.md", r["uyarilar"][0])

    def test_06_belge_anahtari_ezilince_senkron_geri_getirmez(self) -> None:
        kok = os.path.join(self.dizin, "kok")
        os.makedirs(kok)
        vy = os.path.join(kok, "VARLIKLAR.md")
        with open(vy, "w", encoding="utf-8") as f:
            f.write("# V\n\n## Hesaplar\n- Kurum hesabı ornek.tr olarak kullanılır\n- Şahsi hesap ayrı tutulur ve kurum işi yapılmaz\n")
        senkron.senkronla(kaynak_kok=kok, db_path=self.db_yolu)
        belge_anahtarlar = [a for a in self.canli_anahtarlar() if a.startswith("md.varliklar.")]
        self.assertEqual(len(belge_anahtarlar), 2)
        hedef = belge_anahtarlar[0]

        self.yaz("hesap.guncel", "Hesap ayrımı güncel karar şirket ve şahsi", konu="hesap", eziyor=[hedef], neden="yeni karar")
        self.assertNotIn(hedef, self.canli_anahtarlar())
        self.assertEqual(self.sorgula("SELECT anahtar FROM bastirilan")[0]["anahtar"], hedef)

        # dosya değişir (yeni satır): senkron çalışır ama bastırılan satır geri gelmez
        with open(vy, "a", encoding="utf-8") as f:
            f.write("- Yeni eklenen varlık satırı örnek olarak buraya yazıldı\n")
        st = os.stat(vy)
        os.utime(vy, (st.st_atime + 3, st.st_mtime + 3))
        sonuc = senkron.senkronla(kaynak_kok=kok, db_path=self.db_yolu)
        self.assertEqual(sonuc["degisen_dosya"], 1)
        self.assertNotIn(hedef, self.canli_anahtarlar())
        # kaynak hâlâ bu satırı içerdiği için arşive "silindi" olarak ikinci kez inmez
        self.assertEqual(len([a for a in self.canli_anahtarlar() if a.startswith("md.varliklar.")]), 2)

        # geri alınca bastırma kalkar
        arsiv_id = self.sorgula("SELECT id FROM hafiza_arsiv WHERE anahtar = ?", (hedef,))[0]["id"]
        db.hafiza_geri_al(arsiv_id, db_path=self.db_yolu)
        self.assertIn(hedef, self.canli_anahtarlar())
        self.assertEqual(self.sorgula("SELECT * FROM bastirilan"), [])


class TestOturumlarVeKanca(_Taban):
    def test_07_iki_oturum_canli_senkron_yalniz_oturum_kimligiyle(self) -> None:
        self.tur("oturum-A", "merhaba günaydın", "2026-11-30T10:00:00")
        self.tur("oturum-B", "ben de geldim", "2026-11-30T10:00:30")

        # B ortam=claude_code ile yazar (eski sezgi bunu A'dan gizliyordu) -> A görmeli
        db.hafiza_yaz(
            anahtar="canli.b_karari", kategori="karar", icerik="B oturumunun yazdığı yeni canlı karar metni",
            konu="canli", yeni_konu=True, kaynak_model="opus", kaynak_oturum_id="oturum-B", kaynak_ortam="claude_code",
            db_path=self.db_yolu,
        )
        # A'nın KENDİ yazması (kaynak_oturum_id eşit) A'ya geri basılmaz
        db.hafiza_yaz(
            anahtar="canli.a_karari", kategori="karar", icerik="A oturumunun kendi yazdığı karar metni burada",
            konu="canli", yeni_konu=False, kalsin=["canli.b_karari"], kaynak_model="opus", kaynak_oturum_id="oturum-A", kaynak_ortam="claude_code",
            db_path=self.db_yolu,
        )
        # kimliksiz kayıt herkes için yabancıdır (yazana bir kez geri basılması kabul, öteki oturumdan gizlenmemeli)
        db.hafiza_yaz(
            anahtar="canli.kimliksiz", kategori="karar", icerik="Oturum kimliği olmayan sistem kaydı metni",
            konu="canli", yeni_konu=False, kalsin=["canli.b_karari", "canli.a_karari"], kaynak_model="sistem",
            db_path=self.db_yolu,
        )
        a_tur2 = self.tur("oturum-A", "devam edelim", "2026-11-30T10:05:00")
        self.assertIn("CANLI SENKRON", a_tur2)
        self.assertIn("B oturumunun yazdığı yeni canlı karar", a_tur2)
        self.assertIn("Oturum kimliği olmayan sistem kaydı", a_tur2)
        self.assertNotIn("A oturumunun kendi yazdığı karar", a_tur2)

        # aynı değişiklik ikinci kez basılmaz
        a_tur3 = self.tur("oturum-A", "sürdürüyoruz", "2026-11-30T10:06:00")
        self.assertNotIn("B oturumunun yazdığı", a_tur3)

        # ezme satırı: B bir kaydı ezince A "ARŞİVE İNDİ" görür
        db.hafiza_yaz(
            anahtar="canli.b_yeni", kategori="karar", icerik="B yeni sürüm karar metni tamamen farklı",
            konu="canli", yeni_konu=False, eziyor=["canli.kimliksiz"], kalsin=["canli.b_karari", "canli.a_karari"],
            kaynak_model="opus", kaynak_oturum_id="oturum-B", db_path=self.db_yolu,
        )
        a_tur4 = self.tur("oturum-A", "bakalım ne oldu", "2026-11-30T10:07:00")
        self.assertIn("ARŞİVE İNDİ", a_tur4)
        self.assertIn("canli.kimliksiz (yerine canli.b_yeni)", a_tur4)

    def test_08_token_duser_devir_normale_doner_model_transcriptten(self) -> None:
        n = db.oturum_nabiz("tok-1", tahmini_token=410000, db_path=self.db_yolu)
        self.assertEqual(n["devir_durumu"], "sert_devir")
        n = db.oturum_nabiz("tok-1", tahmini_token=30000, db_path=self.db_yolu)
        self.assertEqual(n["tahmini_token"], 30000)
        self.assertEqual(n["devir_durumu"], "normal")
        # token 0 gelirse mevcut korunur
        n = db.oturum_nabiz("tok-1", tahmini_token=0, db_path=self.db_yolu)
        self.assertEqual(n["tahmini_token"], 30000)
        # model bilinmiyor gelirse mevcut korunur
        db.oturum_nabiz("tok-1", model="claude-x", db_path=self.db_yolu)
        n = db.oturum_nabiz("tok-1", model="bilinmiyor", db_path=self.db_yolu)
        self.assertEqual(n["model"], "claude-x")

        # sahte transcript: eski ve yeni assistant satırı + yan zincir; model son ana-zincir satırından
        yol = os.path.join(self.dizin, "t.jsonl")
        usage = lambda i: {"input_tokens": i, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}  # noqa: E731
        with open(yol, "w", encoding="utf-8") as f:
            f.write(json.dumps({"type": "assistant", "message": {"model": "claude-eski-1", "usage": usage(230000)}}) + "\n")
            f.write(json.dumps({"type": "system", "subtype": "compact_boundary"}) + "\n")
            f.write(json.dumps({"type": "assistant", "message": {"model": "claude-fable-test", "usage": usage(30000)}}) + "\n")
            f.write(json.dumps({"type": "assistant", "isSidechain": True, "message": {"model": "claude-yan-zincir", "usage": usage(999)}}) + "\n")
        self.tur("tok-2", "ilk mesaj", "2026-11-30T10:00:00", transcript_path=yol)
        satir = self.sorgula("SELECT model, tahmini_token FROM oturumlar WHERE oturum_id = 'tok-2'")[0]
        self.assertEqual(satir["model"], "claude-fable-test")
        self.assertEqual(satir["tahmini_token"], 30000)
        # ikinci turda model düzelir (ilk tur transcriptsizdi senaryosu)
        db.oturum_nabiz("tok-3", db_path=self.db_yolu)
        self.tur("tok-3", "ikinci mesaj", "2026-11-30T10:01:00", transcript_path=yol)
        self.assertEqual(self.sorgula("SELECT model FROM oturumlar WHERE oturum_id = 'tok-3'")[0]["model"], "claude-fable-test")

        # Antigravity: token ölçülmüyorsa brifte açıkça yazılır
        metin, _ = kanca.calistir(
            {"invocationNum": 0, "conversationId": "agy-tok", "lastUserInput": "merhaba", "workspacePaths": [__import__("yollar").calisma_kok()]},
            simdi_iso="2026-11-30T10:00:00", db_path=self.db_yolu,
        )
        self.assertIn("token ölçülemedi, tur yedeği", metin)  # ölçüm gerçek ya da etiketli yedek

    def test_09_bekleyen_sayisi_listelenenle_ayni_baska_kulvar_dahil(self) -> None:
        for kulvar, baslik in (("para", "Para bekleyeni"), ("kisisel", "Kişisel bekleyen"), ("sistem", "Sistem bekleyeni"), ("icerik", "İçerik bekleyeni")):
            db.is_ekle_veya_guncelle(kulvar=kulvar, baslik=baslik, durum="bekliyor_kullanici", db_path=self.db_yolu)
        db.is_ekle_veya_guncelle(kulvar="para", baslik="Sıradaki para işi", durum="sirada", db_path=self.db_yolu)
        ozet = db.beyin_durum_ozeti(db_path=self.db_yolu)
        self.assertIn("KULLANICIYI BEKLEYEN (tüm kulvarlar): 4/3 [TAVAN AŞILDI >3!]", ozet)
        satirlar = ozet.splitlines()
        bas = next(i for i, s in enumerate(satirlar) if s.startswith("KULLANICIYI BEKLEYEN"))
        listelenen = []
        for s in satirlar[bas + 1:]:
            if not s.startswith("  - #"):
                break
            listelenen.append(s)
        self.assertEqual(len(listelenen), 4)
        for baslik in ("Kişisel bekleyen", "Sistem bekleyeni", "İçerik bekleyeni", "Para bekleyeni"):
            self.assertTrue(any(baslik in s for s in listelenen), baslik)
        # para kulvarı bölümü bekleyenleri tekrar etmez, sıradakini gösterir
        para_bolumu = ozet.split("PARA KULVARI açık işler")[1].split("KANAL")[0]
        self.assertIn("Sıradaki para işi", para_bolumu)
        self.assertNotIn("Para bekleyeni", para_bolumu)

    def test_12_kilit_tutulurken_kanca_3_snde_doner(self) -> None:
        c = db.baglan(self.db_yolu)  # şemayı hazırla
        c.close()
        kilit = sqlite3.connect(self.db_yolu, isolation_level=None)
        kilit.execute("BEGIN IMMEDIATE")
        try:
            env = os.environ.copy()
            t0 = time.perf_counter()
            r = subprocess.run(
                [sys.executable, "-X", "utf8", KANCA_YOLU],
                input=json.dumps({"session_id": "kilitli-1", "prompt": "merhaba kilit testi"}),
                capture_output=True, text=True, encoding="utf-8", env=env, timeout=10,
            )
            sure = time.perf_counter() - t0
        finally:
            kilit.execute("ROLLBACK")
            kilit.close()
        self.assertEqual(r.returncode, 0)
        self.assertLessEqual(sure, 3.0, f"kanca {sure:.2f} sn sürdü")
        cikti = json.loads(r.stdout)  # geçerli JSON: {} ya da elindeki metin
        self.assertIsInstance(cikti, dict)

    def test_13_isci_ilk_tur_kisa_is_listesi_oneri_yok(self) -> None:
        for i in range(3):
            db.is_ekle_veya_guncelle(kulvar="para", baslik=f"Bekleyen iş {i}", durum="bekliyor_kullanici", db_path=self.db_yolu)
        db.is_ekle_veya_guncelle(kulvar="para", baslik="Sıradaki iş", db_path=self.db_yolu)
        db.kanal_ekle_veya_guncelle(kod="kanal1_ig", ad="Kanal1", platform="web", db_path=self.db_yolu)
        db.icerik_ekle_veya_guncelle(kanal_kodu="kanal1_ig", baslik="Hazır içerik", asama="yayina_hazir", db_path=self.db_yolu)
        db.gozlem_veya_oneri_ekle(tur="oneri", kategori="para_firsati", baslik="Yeni fırsat önerisi", detay="detay", ureten_model="x", db_path=self.db_yolu)
        for i in range(4):
            self.yaz(f"rapor.k{i}", f"Rapor hazırlama kuralı numara {i} bütçe ve takvim", konu="rapor", yeni_konu=(i == 0), kalsin=[f"rapor.k{j}" for j in range(i)])

        istem = "Rapor hazırlama kuralı bütçe takvim hakkında bilgi ver"
        sef = self.tur("sef-1", istem, "2026-11-30T10:00:00")
        isci = self.tur("isci-1", "SESSİZ İŞÇİ. " + istem, "2026-11-30T10:00:00")
        isci2 = self.tur("isci-2", "Background (from the session that started this one) " + istem, "2026-11-30T10:00:00")
        self.assertIn("KULLANICIYI BEKLEYEN", sef)
        self.assertIn("İZİN BEKLEYEN", sef)
        for i in (isci, isci2):
            self.assertNotIn("BEKLEYEN", i)
            self.assertNotIn("KANAL", i)
            self.assertNotIn("önerebilirsin", i)
            self.assertNotIn("PARA KULVARI", i)
            self.assertIn("OTURUM [", i)
            self.assertLessEqual(len(i), 0.4 * len(sef), f"işçi {len(i)} / şef {len(sef)}")
        # işçi eşleşen en çok 3 hafıza kaydı alır
        self.assertLessEqual(isci.count("  - rapor."), 3)
        # sonraki turlarda işçiye yalnız devir uyarısı
        self.assertEqual(self.tur("isci-1", "devam rapor hazırlama kuralı bütçe", "2026-11-30T10:01:00"), "")
        rol = json.loads(self.sorgula("SELECT damga_json FROM kanca_izleri WHERE oturum_id = 'isci-1'")[0]["damga_json"])["rol"]
        self.assertEqual(rol, "isci")
        # etiket bloğuyla başlayan mesaj da aranır
        etiketli = self.tur("sef-2", "<system-reminder>gürültü gürültü</system-reminder> Rapor hazırlama kuralı bütçe", "2026-11-30T10:00:00")
        self.assertIn("rapor.k", etiketli)

    def test_15_tur_artis_0_satir_yaratmaz(self) -> None:
        n = db.oturum_nabiz("hayalet", tur_artis=0, db_path=self.db_yolu)
        self.assertEqual(n["tur_sayisi"], 0)
        self.assertEqual(self.sorgula("SELECT * FROM oturumlar"), [])
        db.beyin_durum_ozeti(oturum_id="hayalet-2", db_path=self.db_yolu)
        self.assertEqual(self.sorgula("SELECT * FROM oturumlar"), [])
        # salt okur: başkası yazma kilidi tutarken bile takılmaz
        db.oturum_nabiz("var-olan", db_path=self.db_yolu)
        kilit = sqlite3.connect(self.db_yolu, isolation_level=None)
        kilit.execute("BEGIN IMMEDIATE")
        try:
            t0 = time.perf_counter()
            n = db.oturum_nabiz("var-olan", tur_artis=0, db_path=self.db_yolu)
            self.assertLess(time.perf_counter() - t0, 1.0)
            self.assertEqual(n["tur_sayisi"], 1)
        finally:
            kilit.execute("ROLLBACK")
            kilit.close()


class TestIsKanalMcp(_Taban):
    def test_10_is_yonet_geri_alma_kulvar_oncelik_ve_kanal_kismi_guncelleme(self) -> None:
        j = db.is_ekle_veya_guncelle(kulvar="para", baslik="Test işi", oncelik=1, durum="park", db_path=self.db_yolu)
        jid = j["id"]
        self.assertEqual(j["is"]["atanan_rol"], "sonnet_isci")  # varsayılan carbon_muhendis DEĞİL
        self.assertEqual(j["is"]["denetci_rol"], "opus_denetci")
        r = db.is_ekle_veya_guncelle(is_id=jid, durum="sirada", db_path=self.db_yolu)
        self.assertEqual(r["is"]["durum"], "sirada")  # park -> sirada
        r = db.is_ekle_veya_guncelle(is_id=jid, oncelik=2, db_path=self.db_yolu)
        self.assertEqual(r["is"]["oncelik"], 2)  # 1 -> 2
        r = db.is_ekle_veya_guncelle(is_id=jid, kulvar="sistem", db_path=self.db_yolu)
        self.assertEqual(r["is"]["kulvar"], "sistem")  # para -> sistem
        r = db.is_ekle_veya_guncelle(is_id=jid, brif="Brif metni", db_path=self.db_yolu)
        r = db.is_ekle_veya_guncelle(is_id=jid, brif="", db_path=self.db_yolu)
        self.assertEqual(r["is"]["brif"], "")  # "" boşaltır
        self.assertEqual(r["is"]["baslik"], "Test işi")  # None olanlar korunur
        # atanan kullanici ise denetçi fable_sef; eski rol adı uyarı döner
        r = db.is_ekle_veya_guncelle(kulvar="kisisel", baslik="kullanıcı işi", atanan_rol="kullanici", db_path=self.db_yolu)
        self.assertEqual(r["is"]["denetci_rol"], "fable_sef")
        r = db.is_ekle_veya_guncelle(kulvar="sistem", baslik="Eski rol işi", atanan_rol="carbon_muhendis", db_path=self.db_yolu)
        self.assertIn("uyarilar", r)
        self.assertIn("eski rol adı", r["uyarilar"][0])

        # MCP katmanı: kanal kısmi güncelleme durumu ve formatı ezmez
        mcp_beyin.cagri("icerik_borusu", {"islem": "kanal_kaydet", "kanal_kodu": "kanal2_ig", "ad": "SIRKET", "platform": "web", "durum": "park", "format": "long"})
        mcp_beyin.cagri("icerik_borusu", {"islem": "kanal_kaydet", "kanal_kodu": "kanal2_ig", "ses_profili": "samimi"})
        kanal = self.sorgula("SELECT * FROM kanallar WHERE kod = 'kanal2_ig'")[0]
        self.assertEqual((kanal["durum"], kanal["format"], kanal["ses_profili"]), ("park", "long", "samimi"))
        mcp_beyin.cagri("icerik_borusu", {"islem": "kanal_kaydet", "kanal_kodu": "kanal2_ig", "ses_profili": ""})
        self.assertEqual(self.sorgula("SELECT ses_profili FROM kanallar")[0]["ses_profili"], "")

        # içerik aşama geri alma (tohuma)
        ic = db.icerik_ekle_veya_guncelle(kanal_kodu="kanal2_ig", baslik="İçerik", asama="senaryo", db_path=self.db_yolu)
        geri = db.icerik_ekle_veya_guncelle(icerik_id=ic["id"], asama="tohum", db_path=self.db_yolu)
        self.assertEqual(geri["icerik"]["asama"], "tohum")  # eskiden sessizce yok sayılıyordu
        db.icerik_ekle_veya_guncelle(icerik_id=ic["id"], asama="senaryo", db_path=self.db_yolu)
        geri2 = mcp_beyin.cagri("icerik_borusu", {"islem": "icerik_kaydet", "icerik_id": ic["id"], "asama": "tohum"})
        self.assertEqual(geri2["icerik"]["asama"], "tohum")
        self.assertEqual(geri2["icerik"]["baslik"], "İçerik")  # gönderilmeyen alanlar korunur

    def test_10b_oneri_izin_isle_atomik_ve_tekrarsiz(self) -> None:
        o = db.gozlem_veya_oneri_ekle(tur="oneri", kategori="para_firsati", baslik="Atomik test önerisi", detay="d", ureten_model="x", db_path=self.db_yolu)
        r1 = db.oneri_izin_isle(o["id"], "onayla", db_path=self.db_yolu)
        r2 = db.oneri_izin_isle(o["id"], "onayla", db_path=self.db_yolu)  # ikinci onay yeni iş açmaz
        self.assertEqual(r1["terfi_hedefi"], r2["terfi_hedefi"])
        self.assertEqual(len(self.sorgula("SELECT * FROM is_kuyrugu")), 1)
        # hata olursa hiçbir şey yazılmaz (bulunamayan öneri)
        with self.assertRaises(ValueError):
            db.oneri_izin_isle(9999, "onayla", db_path=self.db_yolu)




class TestSenkronArama(_Taban):
    def test_14_senkron_not_dosyasi_kararlar_islenmemis(self) -> None:
        kok = os.path.join(self.dizin, "kok")
        hk = os.path.join(self.dizin, "hafiza")
        os.makedirs(kok)
        os.makedirs(hk)
        with open(os.path.join(kok, "KARARLAR.md"), "w", encoding="utf-8") as f:
            f.write("# KARARLAR\n\n## 1. Bölüm\n| Karar | Tarih | Durum |\n|---|---|---|\n| Eski karar birinci geçerlidir | 29.11 | GEÇERLİ |\n")
        with open(os.path.join(kok, "ACIK-ISLER.md"), "w", encoding="utf-8") as f:
            f.write("# İşler\n| İş yapılacak mühim görev numarası bir | açık |\n")
        with open(os.path.join(hk, "MEMORY.md"), "w", encoding="utf-8") as f:
            f.write("- dizin dosyası aynalanmaz\n")
        not_a = os.path.join(hk, "ornek-not.md")
        with open(not_a, "w", encoding="utf-8") as f:
            f.write("---\nname: ornek\ndescription: Örnek notun açıklaması\n---\nNotun gövdesi birinci sürüm.\n")

        s1 = senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        self.assertEqual(s1["islenmemis_eklenen"], 0)  # ilk kurulum: mevcut satırlar "görüldü"
        anahtarlar = self.canli_anahtarlar()
        self.assertEqual(anahtarlar, {"not.ornek-not"})  # KARARLAR/ACIK-ISLER/MEMORY aynalanmaz
        satir = self.sorgula("SELECT * FROM hafiza WHERE anahtar = 'not.ornek-not'")[0]
        self.assertEqual(satir["katman"], "belge")
        self.assertEqual(satir["kanit"], not_a)
        self.assertTrue(satir["icerik"].startswith("Örnek notun açıklaması"))
        self.assertIn("gövdesi birinci", satir["icerik"])

        # not dosyası değişince AYNI anahtar güncellenir, eski hâl arşive
        with open(not_a, "w", encoding="utf-8") as f:
            f.write("---\ndescription: Örnek notun açıklaması\n---\nNotun gövdesi ikinci sürüm.\n")
        st = os.stat(not_a)
        os.utime(not_a, (st.st_atime + 3, st.st_mtime + 3))
        senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        self.assertEqual(self.canli_anahtarlar(), {"not.ornek-not"})
        self.assertIn("ikinci sürüm", self.sorgula("SELECT icerik FROM hafiza")[0]["icerik"])
        self.assertEqual(len(self.sorgula("SELECT * FROM hafiza_arsiv WHERE anahtar = 'not.ornek-not' AND arsiv_turu = 'guncellendi'")), 1)

        # KARARLAR.md'ye eklenen satır islenmemis kuyruğuna düşer
        with open(os.path.join(kok, "KARARLAR.md"), "a", encoding="utf-8") as f:
            f.write("| Yeni karar ikinci: harita bütçesi iki katına çıkarıldı | 30.11 | GEÇERLİ |\n")
        k = os.path.join(kok, "KARARLAR.md")
        st = os.stat(k)
        os.utime(k, (st.st_atime + 3, st.st_mtime + 3))
        s2 = senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        self.assertEqual(s2["islenmemis_eklenen"], 1)
        bekleyen = self.sorgula("SELECT * FROM islenmemis WHERE durum = 'bekliyor'")
        self.assertEqual(len(bekleyen), 1)
        self.assertIn("harita bütçesi iki katına", bekleyen[0]["metin"])
        # hâlâ aynalanmadı
        self.assertEqual(self.canli_anahtarlar(), {"not.ornek-not"})
        # şef brifi bunu gösterir
        self.assertIn("beyne işlenmemiş 1 satır", db.beyin_durum_ozeti(db_path=self.db_yolu))

        # kanit=islenmemis:<id> ile hafiza_yaz -> islendi
        r = self.yaz("harita.butce", "Harita bütçesi iki katına çıkarıldı", konu="harita", kanit=f"islenmemis:{bekleyen[0]['id']}")
        self.assertEqual(r["islenen_satirlar"], [bekleyen[0]["id"]])
        durum = self.sorgula("SELECT durum, islenen_anahtar FROM islenmemis")[0]
        self.assertEqual((durum["durum"], durum["islenen_anahtar"]), ("islendi", "harita.butce"))

        # ikinci satır: karar değil diye geçilir
        with open(k, "a", encoding="utf-8") as f:
            f.write("| Başka bir satır karar sayılmaz not düşüldü | 30.11 | ÖNERİ |\n")
        st = os.stat(k)
        os.utime(k, (st.st_atime + 6, st.st_mtime + 6))
        senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        yeni = self.sorgula("SELECT id FROM islenmemis WHERE durum = 'bekliyor'")[0]["id"]
        db.islenmemis_gec(yeni, "karar değil", db_path=self.db_yolu)
        self.assertEqual(self.sorgula("SELECT durum FROM islenmemis WHERE id = ?", (yeni,))[0]["durum"], "gecildi")

        # not dosyası silinince arşive (kaynak_silindi)
        os.remove(not_a)
        senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        self.assertNotIn("not.ornek-not", self.canli_anahtarlar())
        self.assertTrue(self.sorgula("SELECT * FROM hafiza_arsiv WHERE anahtar = 'not.ornek-not' AND arsiv_turu = 'kaynak_silindi'"))

        # --kuru hiçbir şey yazmaz
        with open(not_a, "w", encoding="utf-8") as f:
            f.write("Yeniden doğan not gövdesi yeterince uzun bir metin.\n")
        kuru = senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu, kuru=True)
        self.assertTrue(kuru["kuru"])
        self.assertEqual(kuru["eklenen_kayit"], 1)
        self.assertNotIn("not.ornek-not", self.canli_anahtarlar())

    def test_14b_eski_md_satirlari_temizlenir_ve_hizli_yol(self) -> None:
        kok = os.path.join(self.dizin, "kok")
        os.makedirs(kok)
        with open(os.path.join(kok, "VARLIKLAR.md"), "w", encoding="utf-8-sig") as f:  # BOM'lu
            f.write("# V\n**Hesaplar:**\n[Yalnız bağlantı](https://ornek.com/x)\n- Kısa\n- Gerçek bir varlık satırı burada yazıyor\n")
        c = db.baglan(self.db_yolu)
        c.close()
        # eski sürümden kalan md.kararlar satırı
        db.hafiza_yaz(anahtar="md.kararlar.deadbeef", kategori="md_senkron", icerik="Eski aynalanmış karar satırı metni", katman="belge", db_path=self.db_yolu)
        s = senkron.senkronla(kaynak_kok=kok, db_path=self.db_yolu)
        self.assertEqual(s["temizlenen_kayit"], 1)
        self.assertEqual([a for a in self.canli_anahtarlar()], [a for a in self.canli_anahtarlar() if a.startswith("md.varliklar.")])
        self.assertEqual(len(self.canli_anahtarlar()), 1)  # çöp parçalar alınmadı, BOM temiz
        self.assertEqual(self.sorgula("SELECT arsiv_turu FROM hafiza_arsiv")[0]["arsiv_turu"], "temizlik")
        # hızlı yol: değişen yoksa tam senkrona girmez
        conn = db.baglan(self.db_yolu)
        try:
            self.assertFalse(senkron.degisiklik_var_mi(conn, kaynak_kok=kok))
            t0 = time.perf_counter()
            for _ in range(20):
                senkron.degisiklik_var_mi(conn, kaynak_kok=kok)
            self.assertLess((time.perf_counter() - t0) / 20, 0.02)
        finally:
            conn.close()

    def test_16_arama_tek_ortak_kelime_donmez_katman_karisik_skor(self) -> None:
        self.yaz("kod.stili", "Kod stili Türkçe adlar ve kısa docstring kullanır", konu="kod")
        self.yaz("beyin.denetim", "Merkez beyin denetimi her gün sabah yapılır", konu="beyin")
        # belge katmanı: güçlü eşleşme
        for i, metin in enumerate(
            (
                "Harita bütçesi harita bütçesi harita bütçesi günlük harita bütçesi harita bütçesi dört yüz TL",
                "Sulama hesabı kurum için açıldı ve kullanılıyor",
            )
        ):
            db.hafiza_yaz(anahtar=f"md.test.{i}", kategori="md_senkron", icerik=metin, katman="belge", db_path=self.db_yolu)
        # gerçekçi korpus: ilgisiz dolgu kayıtları (bm25 ölçeği küçük tabloda yapay sıkışır)
        for i in range(60):
            db.hafiza_yaz(
                anahtar=f"md.dolgu.{i}", kategori="md_senkron", icerik=f"Dolgu satırı {i} alakasız kelimeler farklı konular tamamen başka şeyler {i * 7}",
                katman="belge", db_path=self.db_yolu,
            )
        self.yaz("harita.onay", "Harita bütçesi onay bekliyor henüz karar yok", konu="harita")

        # tek ortak kelime ("kod"): alakasız kayıt dönmez (hem asgari ilgisiz hem asgari ilgili)
        for ilgi in (0.0, 0.5):
            sonuc = [s["anahtar"] for s in db.hafiza_ara("kod denetimi yap merkez beyin", asgari_ilgi=ilgi, db_path=self.db_yolu)["sonuclar"]]
            self.assertNotIn("kod.stili", sonuc, ilgi)
            self.assertIn("beyin.denetim", sonuc, ilgi)
        # tek kelimelik sorgu o kelimeyi içeren her kaydı bulur
        self.assertIn("kod.stili", [s["anahtar"] for s in db.hafiza_ara("kod", db_path=self.db_yolu)["sonuclar"]])

        # tur2 (O6/O7): belge katmanı, eşleşme kümesini kapsayan bir `kayit` varken onun önüne GEÇMEZ
        # (eski sürümde güçlü belge eşleşmesi öne geçebiliyordu); konu adı sorgu kelimesini içeren kayıt önde.
        sonuc = db.hafiza_ara("harita bütçesi", db_path=self.db_yolu)["sonuclar"]
        anahtarlar = [s["anahtar"] for s in sonuc]
        self.assertEqual(anahtarlar[0], "harita.onay")
        if "md.test.0" in anahtarlar:
            self.assertGreater(anahtarlar.index("md.test.0"), anahtarlar.index("harita.onay"))
        # sonuç satırında konu, guncelleme_zamani, katman döner
        for alan in ("konu", "guncelleme_zamani", "katman"):
            self.assertIn(alan, sonuc[0])
        sonuc2 = [s["anahtar"] for s in db.hafiza_ara("harita", db_path=self.db_yolu)["sonuclar"]]
        self.assertEqual(sonuc2[0], "harita.onay")

    def test_16b_sozluk_onbellegi_ve_olu_kod_yok(self) -> None:
        self.assertFalse(hasattr(db, "_fts_sorgulari_hazirla"))
        self.yaz("onb.a", "Önbellek denemesi kayıt kelimesi birinci", konu="onb")
        c = db.baglan(self.db_yolu)
        try:
            s1 = db._hafiza_sozlugu_cikar(c)
            s2 = db._hafiza_sozlugu_cikar(c)
            self.assertIs(s1, s2)  # değişmeyen tabloda aynı nesne (önbellek)
            db.hafiza_yaz(anahtar="onb.b", kategori="karar", icerik="Yeni kelime ekleyen kayıt", konu="onb", kalsin=["onb.a"], db_path=self.db_yolu)
            s3 = db._hafiza_sozlugu_cikar(c)
            self.assertIsNot(s1, s3)
        finally:
            c.close()


class TestEskiKodUyumu(_Taban):
    def test_17_eski_kod_uyumu_ham_insert(self) -> None:
        # (a) yeni sütunlar olmadan ham INSERT çalışır, kayıt tasnifsiz listesinde görünür
        c = db.baglan(self.db_yolu)
        try:
            c.execute(
                "INSERT INTO hafiza (anahtar,kategori,icerik,kaynak_model,kanit,kaynak_oturum_id,kaynak_ortam,guncelleme_zamani) "
                "VALUES ('eski.ham','karar','Eski kodla yazılan konusuz kayıt','sistem','','','','2026-11-30T10:00:00+03:00')"
            )
        finally:
            c.close()
        self.assertEqual(db.tasnifsiz_listele(db_path=self.db_yolu), ["eski.ham"])
        self.assertIn("1 kayıt konusuz (tasnifsiz): eski.ham", db.beyin_durum_ozeti(db_path=self.db_yolu))

        # (b) yeni baglan şema göçünü yapar: eksik sütunlar bulunur, bütünlük korunur
        yeni_c = db.baglan(self.db_yolu)
        try:
            sutunlar = {r[1] for r in yeni_c.execute("PRAGMA table_info(hafiza)")}
            self.assertTrue({"konu", "gecerlilik_bitis", "katman"} <= sutunlar)
            self.assertEqual(yeni_c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertIn("eski.ham", db.tasnifsiz_listele(conn=yeni_c))
        finally:
            yeni_c.close()
    def test_18_mcp_kod_tazeleme_ve_hafiza_yaz_araci(self) -> None:
        # MCP hafiza_yaz aracı yeni sözleşmeyle çalışır (liste alanları, RED durumu)
        r = mcp_beyin.cagri("hafiza_yaz", {"anahtar": "m.a", "kategori": "karar", "icerik": "MCP kaydı bir", "konu": "mcp", "yeni_konu": True})
        self.assertEqual(r["durum"], "eklendi")
        r = mcp_beyin.cagri("hafiza_yaz", {"anahtar": "m.b", "kategori": "karar", "icerik": "MCP kaydı iki", "konu": "mcp"})
        self.assertEqual(r["durum"], "hukum_gerekli")
        r = mcp_beyin.cagri("hafiza_yaz", {"anahtar": "m.b", "kategori": "karar", "icerik": "MCP kaydı iki", "konu": "mcp", "eziyor": ["m.a"]})
        self.assertEqual(r["ezilenler"], ["m.a"])
        r = mcp_beyin.cagri("hafiza_ez", {"anahtarlar": ["m.b"], "neden": "test"})
        self.assertEqual(r["ezilenler"], ["m.b"])
        arsiv_id = self.sorgula("SELECT id FROM hafiza_arsiv WHERE anahtar = 'm.b'")[0]["id"]
        self.assertEqual(mcp_beyin.cagri("hafiza_geri_al", {"arsiv_id": arsiv_id})["durum"], "geri_alindi")
        # tazeleme: db.py mtime değişirse modül yeniden yüklenir
        eski_mtime = mcp_beyin._DB_MTIME
        mcp_beyin._DB_MTIME = eski_mtime - 1
        mcp_beyin._db_tazele()
        self.assertEqual(mcp_beyin._DB_MTIME, eski_mtime)
        self.assertEqual(db._AYAR["busy_ms"], mcp_beyin.MCP_BUSY_MS)

    def test_19_bakim_gunluk_yedek_ve_saglik(self) -> None:
        self.yaz("bakim.a", "Bakım testi kaydı", konu="bakim")
        c = db.baglan(self.db_yolu)
        try:
            sonuc = db.bakim_gunluk(c)
            self.assertTrue(sonuc["calisti"])
            self.assertEqual(sonuc["quick_check"], "ok")
            self.assertNotIn("yedek_hata", sonuc)
            self.assertFalse(db.bakim_gunluk(c)["calisti"])  # günde bir
        finally:
            c.close()
        gun = datetime.now().strftime("%Y%m%d")
        ic = os.path.join(self.dizin, "yedekler", "gunluk", f"beyin-{gun}.db")
        dis = os.path.join(os.environ["MERKEZ_YEDEK_DIS"], f"beyin-{gun}.db")
        self.assertTrue(os.path.isfile(ic))
        self.assertTrue(os.path.isfile(dis))
        yc = sqlite3.connect(dis)
        try:
            self.assertEqual(yc.execute("SELECT COUNT(*) FROM hafiza").fetchone()[0], 1)
        finally:
            yc.close()
        # çakışma kopyası şef brifine uyarı olarak düşer
        shutil.copyfile(self.db_yolu, os.path.join(self.dizin, "beyin-DESKTOP-ABC.db"))
        # kendi dosya adımız n3011.db olduğundan 'beyin*.db' deseni yalnız kopyayı yakalar
        c = db.baglan(self.db_yolu)
        try:
            db.bakim_gunluk(c, zorla=True)
        finally:
            c.close()
        self.assertIn("çakışma kopyası", db.beyin_durum_ozeti(db_path=self.db_yolu))

        import saglik  # noqa: PLC0415

        rapor = saglik.topla(self.db_yolu)
        self.assertEqual(rapor["butunluk"], "ok")
        self.assertEqual(rapor["sayilar"]["canli"], 1)
        self.assertIn("bakim", rapor["konular"])
        self.assertEqual(rapor["cakisma_kopyalari"], ["beyin-DESKTOP-ABC.db"])


    def test_20_surec_atasi_oturum_kimligi_ve_mcp_otomatik_doldurma(self) -> None:
        # (a) ata hesabı psutil'in verdiği en yakın claude/node atasıyla aynı (yoksa 0)
        beklenen = 0
        try:
            import psutil  # noqa: PLC0415

            for a in psutil.Process().parents():
                if a.name().lower() in ("claude.exe", "claude", "node.exe", "node"):
                    beklenen = a.pid
                    break
        except Exception:
            self.skipTest("psutil yok; ata doğrulaması yapılamadı")
        db._ATA_ONBELLEK.clear()
        self.assertEqual(db.ata_claude_pid(), beklenen if os.name == "nt" else 0)

        # (b) surec_pid ile oturum bulma: son etkileşimi en yeni oturum
        db.oturum_nabiz("eski-oturum", surec_pid=4242, simdi_iso="2026-11-30T09:00:00", db_path=self.db_yolu)
        db.oturum_nabiz("yeni-oturum", surec_pid=4242, simdi_iso="2026-11-30T10:00:00", db_path=self.db_yolu)
        db.oturum_nabiz("baska-oturum", surec_pid=999, simdi_iso="2026-11-30T11:00:00", db_path=self.db_yolu)
        self.assertEqual(db.oturum_id_bul_ata(db_path=self.db_yolu, surec_pid=4242), "yeni-oturum")
        self.assertEqual(db.oturum_id_bul_ata(db_path=self.db_yolu, surec_pid=1), "")
        self.assertEqual(db.oturum_id_bul_ata(db_path=self.db_yolu, surec_pid=0), "")

        # (c) kanca iz damgasına ata yazar; MCP hafiza_yaz kimlik verilmezse otomatik doldurur
        if beklenen:
            self.tur("ata-oturum", "merhaba", "2026-11-30T12:00:00")
            self.assertEqual(
                self.sorgula("SELECT surec_pid FROM oturumlar WHERE oturum_id = 'ata-oturum'")[0]["surec_pid"], beklenen
            )
            r = mcp_beyin.cagri("hafiza_yaz", {"anahtar": "ata.kayit", "kategori": "karar", "icerik": "Kimlik verilmeden yazıldı", "konu": "ata", "yeni_konu": True})
            self.assertEqual(r["durum"], "eklendi")
            self.assertEqual(self.sorgula("SELECT kaynak_oturum_id FROM hafiza WHERE anahtar = 'ata.kayit'")[0]["kaynak_oturum_id"], "ata-oturum")
            # verilen kimlik her zaman önceliklidir
            mcp_beyin.cagri("hafiza_yaz", {"anahtar": "ata.kayit2", "kategori": "karar", "icerik": "Kimlikli yazı", "konu": "ata", "kalsin": ["ata.kayit"], "kaynak_oturum_id": "elle-verilen"})
            self.assertEqual(self.sorgula("SELECT kaynak_oturum_id FROM hafiza WHERE anahtar = 'ata.kayit2'")[0]["kaynak_oturum_id"], "elle-verilen")


    def test_21_yedek_ayri_surec_ve_14_gun_tutma(self) -> None:
        import yedek  # noqa: PLC0415

        self.yaz("yedek.a", "Yedek testi kaydı bir", konu="yedek")
        # eski yedekler (14 günden eski) silinir, yenisi kalır
        ic = os.path.join(self.dizin, "yedekler", "gunluk")
        os.makedirs(ic, exist_ok=True)
        for gun in ("20260101", "20261120"):
            with open(os.path.join(ic, f"beyin-{gun}.db"), "wb") as f:
                f.write(b"x")
        yedek.yedek_al(self.db_yolu, "2026-11-30")
        adlar = sorted(os.listdir(ic))
        self.assertIn("beyin-20261130.db", adlar)
        self.assertIn("beyin-20261120.db", adlar)  # 10 gün: kalır
        self.assertNotIn("beyin-20260101.db", adlar)  # >14 gün: silinir

        # kancadan kopuk alt süreç: kanca beklemeden başlatır, dosya sonradan belirir
        yedek.ayri_surec_baslat(self.db_yolu, "2026-12-05")
        hedef = os.path.join(ic, "beyin-20261205.db")
        t0 = time.time()
        while not os.path.isfile(hedef) and time.time() - t0 < 15:
            time.sleep(0.2)
        self.assertTrue(os.path.isfile(hedef), "kopuk yedek süreci dosyayı üretmedi")
        t0 = time.time()
        satir = None
        while time.time() - t0 < 10:
            satir = self.sorgula("SELECT son_yedek, yedek_ms FROM bakim_durumu WHERE id = 1")
            if satir and satir[0]["son_yedek"] == "2026-12-05":
                break
            time.sleep(0.2)
        self.assertTrue(satir and satir[0]["son_yedek"] == "2026-12-05")

        # yedek_ms sınırı aşılmışsa bakim_gunluk yedeği ayrı süreçle başlatır
        c = db.baglan(self.db_yolu)
        try:
            db._bakim_yaz(c, yedek_ms=900.0, son_gunluk="")
            sonuc = db.bakim_gunluk(c)
        finally:
            c.close()
        self.assertEqual(sonuc["yedek"], "ayri_surec")

    def test_22_kanca_belge_senkronunu_tetikler(self) -> None:
        kok = os.path.join(self.dizin, "kok")
        hk = os.path.join(self.dizin, "hafiza")
        os.makedirs(kok)
        os.makedirs(hk)
        with open(os.path.join(kok, "VARLIKLAR.md"), "w", encoding="utf-8") as f:
            f.write("# V\n- Kurum hesabı ornek.tr olarak kullanılır\n")
        nota = os.path.join(hk, "durum-notu.md")
        with open(nota, "w", encoding="utf-8") as f:
            f.write("Birinci sürüm not metni yeterince uzun.\n")
        os.environ["MERKEZ_CALISMA_KOK"] = kok
        os.environ["MERKEZ_HAFIZA_KLASORU"] = hk
        os.environ.pop("MERKEZ_SENKRON", None)
        try:
            self.tur("senk-1", "merhaba", "2026-11-30T10:00:00")
            self.assertIn("not.durum-notu", self.canli_anahtarlar())
            self.assertEqual(len([a for a in self.canli_anahtarlar() if a.startswith("md.varliklar.")]), 1)
            # dosya değişir -> bir sonraki tur aynası günceller (en çok bir tur gecikme)
            with open(nota, "w", encoding="utf-8") as f:
                f.write("İkinci sürüm not metni yeterince uzun.\n")
            st = os.stat(nota)
            os.utime(nota, (st.st_atime + 3, st.st_mtime + 3))
            self.tur("senk-1", "devam", "2026-11-30T10:01:00")
            self.assertIn("İkinci sürüm", self.sorgula("SELECT icerik FROM hafiza WHERE anahtar = 'not.durum-notu'")[0]["icerik"])
            # değişiklik yoksa hızlı yol: tam senkrona girmez
            conn = db.baglan(self.db_yolu)
            try:
                self.assertFalse(senkron.degisiklik_var_mi(conn))
            finally:
                conn.close()
        finally:
            os.environ.pop("MERKEZ_HAFIZA_KLASORU", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
