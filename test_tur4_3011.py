"""Merkez Beyin 4. duzeltme turu testleri: Y1 cekirdek, Y2 bozuk kod, Y3 sira+kisa icerik, N7 isci, N5 saglik.
Yalniz gecici klasor/db; gercek dosyalar kullanilmaz."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

BU = os.path.dirname(os.path.abspath(__file__))
if BU not in sys.path:
    sys.path.insert(0, BU)

import db  # noqa: E402
import kanca  # noqa: E402
import saglik  # noqa: E402
from test_tur3_3011 import _Taban  # noqa: E402

EKIP = "Ekip (kurgusal): kod işini ModelB işçi yazar, yazı işi ModelA işçisine verilir, yönetici ModelA"
ISE_GORE = "İşe göre model (kurgusal): mekanik ModelC, doğruluk gereken kısa iş ModelA, sistem ve kod ModelB"


class TestY1Cekirdek(_Taban):
    def hazirla(self) -> None:
        self.dolgu()
        self.yaz("orkestrasyon.ekip", EKIP, "orkestrasyon-model")
        self.yaz("orkestrasyon.ise_gore", ISE_GORE, "orkestrasyon-model", kalsin=["orkestrasyon.ekip"])

    def brif(self, istem: str, rol: str = "sef") -> str:
        return db.beyin_durum_ozeti(konu_ipucu=istem, db_path=self.db_yolu, rol=rol, asgari_ilgi=0.5)

    def test_istemli_ilk_brifte_cekirdek_var(self) -> None:
        self.hazirla()
        for istem in ("günaydın kanka bugün ne var", "bülten tasarım şablonu ne durumda"):
            b = self.brif(istem)
            self.assertIn("ÇEKİRDEK:", b)
            self.assertIn("orkestrasyon.ekip", b)
            self.assertIn("orkestrasyon.ise_gore", b)
            self.assertLess(b.index("ÇEKİRDEK:"), b.index("HAFIZA ("))

    def test_cekirdek_tekrar_edilmez(self) -> None:
        self.hazirla()
        b = self.brif("orkestrasyon ekip kod işini kim yazar modelb işçi")
        self.assertEqual(b.count("- orkestrasyon.ekip:"), 1)

    def test_isci_cekirdek_gormez(self) -> None:
        self.hazirla()
        b = self.brif("orkestrasyon ekip kod işini kim yazar", rol="isci")
        self.assertNotIn("ÇEKİRDEK:", b)

    def test_kart_320_karakter(self) -> None:
        self.dolgu()
        self.yaz("orkestrasyon.ekip", "Ekip uzun satır modelb işçi " * 40, "orkestrasyon-model")
        b = self.brif("günaydın kanka")
        satir = [s for s in b.splitlines() if s.startswith("  - orkestrasyon.ekip:")][0]
        self.assertLessEqual(len(satir) - len("  - orkestrasyon.ekip: "), 320)

    def test_liste_kayittan_okunur(self) -> None:
        self.hazirla()
        self.yaz(
            "cekirdek.liste",
            "kurum.arma\norkestrasyon.ekip\n",
            "orkestrasyon-model",
            kalsin=["orkestrasyon.ekip", "orkestrasyon.ise_gore"],
        )
        b = self.brif("günaydın kanka bugün ne var")
        blok = b.split("ÇEKİRDEK:")[1].split("HAFIZA (")[0]
        self.assertIn("kurum.arma", blok)
        self.assertIn("orkestrasyon.ekip", blok)
        self.assertNotIn("orkestrasyon.ise_gore", blok)  # listede yok => cekirdek degil

    def test_kayit_yoksa_varsayilan_iki_anahtar(self) -> None:
        self.hazirla()
        c = db.baglan(self.db_yolu)
        try:
            self.assertEqual(
                db._cekirdek_anahtar_listesi(c, "2026-11-30T12:00:00+03:00"),
                ["orkestrasyon.ekip", "orkestrasyon.ise_gore"],
            )
        finally:
            c.close()


class TestKayitCekirdek(_Taban):
    """KAYIT(cekirdek, konu): metin -> profil kaydi + cekirdek.liste (gecici db)."""

    hazirla = TestY1Cekirdek.hazirla
    brif = TestY1Cekirdek.brif

    def kayit(self, metin: str, konu: str = "kullanici-isleri") -> dict:
        import kayit_isle  # noqa: PLC0415

        sonuc = kayit_isle.isle_metin(f"KAYIT(cekirdek, {konu}, yeni): {metin}", "oturum-cekirdek-test")
        self.assertEqual(len(sonuc), 1)
        return sonuc[0]

    def liste(self) -> list[str]:
        c = db.baglan(self.db_yolu)
        try:
            return db._cekirdek_anahtar_listesi(c, "2026-12-06T12:00:00+03:00")
        finally:
            c.close()

    def test_liste_yok_tohum_ve_ekle(self) -> None:
        self.hazirla()
        r = self.kayit("Bulten tasarimini kullanıcı kendisi yapar, bir daha sorulmaz")
        self.assertEqual(r["durum"], "yazildi", r)
        self.assertTrue(r["anahtar"].startswith("cekirdek."))
        self.assertEqual(self.liste(), ["orkestrasyon.ekip", "orkestrasyon.ise_gore", r["anahtar"]])
        satir = self.sorgula("SELECT kategori, konu FROM hafiza WHERE anahtar = ?", (r["anahtar"],))[0]
        self.assertEqual((satir["kategori"], satir["konu"]), ("profil", "kullanici-isleri"))

    def test_liste_var_sona_eklenir_ve_cift_yok(self) -> None:
        self.hazirla()
        self.yaz("cekirdek.liste", "kurum.arma\norkestrasyon.ekip\n", "orkestrasyon-model", kalsin=["orkestrasyon.ekip", "orkestrasyon.ise_gore"])
        r = self.kayit("Sunum isini kullanıcı uslendi, tekrar sorulmaz")
        self.assertEqual(self.liste(), ["kurum.arma", "orkestrasyon.ekip", r["anahtar"]])
        import kayit_isle  # noqa: PLC0415

        c = db.baglan(self.db_yolu)
        try:
            kayit_isle._cekirdek_listeye_ekle(c, db, r["anahtar"], "o", __import__("datetime").datetime.now())
            c.commit()
        finally:
            c.close()
        self.assertEqual(self.liste().count(r["anahtar"]), 1)

    def test_diger_turler_listeye_dokunmaz_ve_red_mesaji(self) -> None:
        import kayit_isle  # noqa: PLC0415

        self.hazirla()
        s = kayit_isle.isle_metin("KAYIT(karar, orkestrasyon-model): Yeni bir karar metni burada", "oturum-cekirdek-test")
        self.assertEqual(self.liste(), ["orkestrasyon.ekip", "orkestrasyon.ise_gore"], s)
        s = kayit_isle.isle_metin("KAYIT(bilinmeyentur, x): Bir metin burada", "oturum-cekirdek-test")
        self.assertIn("cekirdek", s[0]["mesaj"])

    def test_eklenen_kayit_ilk_brifte_basilir(self) -> None:
        self.hazirla()
        r = self.kayit("Bulten tasarimini kullanıcı kendisi yapar, bir daha sorulmaz")
        b = self.brif("günaydın kanka bugün ne var")
        blok = b.split("ÇEKİRDEK:")[1].split("HAFIZA (")[0]
        self.assertIn(f"- {r['anahtar']}:", blok)
        self.assertIn("orkestrasyon.ekip", blok)

    def test_bes_cekirdek_kaydi_besi_de_basilir(self) -> None:
        self.hazirla()
        anahtarlar = []
        for i in range(5):
            anahtarlar.append(self.kayit(f"kullanıcı isi numara{i} ustlendi, tekrar sorulmaz farkli{i}", konu="kullanici-isleri")["anahtar"])
        b = self.brif("günaydın kanka bugün ne var")
        blok = b.split("ÇEKİRDEK:")[1].split("HAFIZA (")[0]
        for a in anahtarlar:
            self.assertIn(f"- {a}:", blok)
        self.assertEqual(len(self.liste()), 7)

    def test_sure_kalipli_metin_suresiz_yazilir(self) -> None:
        self.hazirla()
        r = self.kayit("Bulten tasarimini simdilik kullanıcı yapar, bu hafta sorulmaz")
        self.assertEqual(r["durum"], "yazildi", r)
        for a in (r["anahtar"], "cekirdek.liste"):
            self.assertEqual(self.sorgula("SELECT COALESCE(gecerlilik_bitis,'') b FROM hafiza WHERE anahtar = ?", (a,))[0]["b"], "")

    def test_bilinmeyen_konu_kabul(self) -> None:
        import kayit_isle  # noqa: PLC0415

        self.hazirla()
        s = kayit_isle.isle_metin("KAYIT(cekirdek, hic-yok-konu): kullanıcı bu isi ustlendi, tekrar sorulmaz", "oturum-cekirdek-test")
        self.assertEqual(s[0]["durum"], "yazildi", s)
        self.assertIn(s[0]["anahtar"], self.liste())

    def test_bos_liste_kaydi_tohumlanir(self) -> None:
        self.hazirla()
        self.yaz("cekirdek.liste", "# sadece yorum\n", "orkestrasyon-model")
        r = self.kayit("Bulten tasarimini kullanıcı kendisi yapar, bir daha sorulmaz")
        self.assertEqual(self.liste(), ["orkestrasyon.ekip", "orkestrasyon.ise_gore", r["anahtar"]])

    def test_tek_mesajda_iki_cekirdek_satiri(self) -> None:
        import kayit_isle  # noqa: PLC0415

        self.hazirla()
        s = kayit_isle.isle_metin(
            "KAYIT(cekirdek, kullanici-isleri, yeni): Bulten tasarimini kullanıcı yapar, sorulmaz\nKAYIT(cekirdek, kullanici-isleri): Sunum isini kullanıcı ustlendi, tekrar sorulmaz",
            "oturum-cekirdek-test",
        )
        self.assertEqual([x["durum"] for x in s], ["yazildi", "yazildi"], s)
        self.assertEqual(self.liste(), ["orkestrasyon.ekip", "orkestrasyon.ise_gore", s[0]["anahtar"], s[1]["anahtar"]])

    def test_liste_hatasinda_ana_kayit_yok(self) -> None:
        import kayit_isle  # noqa: PLC0415

        self.hazirla()
        gercek = db.hafiza_yaz

        def bozuk(anahtar, *a, **kw):
            if anahtar == db.CEKIRDEK_LISTE_ANAHTARI:
                raise RuntimeError("deneme hatasi")
            return gercek(anahtar, *a, **kw)

        db.hafiza_yaz = bozuk
        try:
            s = kayit_isle.isle_metin("KAYIT(cekirdek, kullanici-isleri, yeni): Bulten tasarimini kullanıcı yapar, sorulmaz", "oturum-cekirdek-test")
        finally:
            db.hafiza_yaz = gercek
        self.assertEqual(s[0]["durum"], "red", s)
        self.assertIn("geri alındı", s[0]["mesaj"])
        self.assertEqual(self.sorgula("SELECT anahtar FROM hafiza WHERE anahtar LIKE 'cekirdek.%'"), [])
        self.assertEqual(self.liste(), ["orkestrasyon.ekip", "orkestrasyon.ise_gore"])

    def test_yorum_satiri_korunur(self) -> None:
        self.hazirla()
        self.yaz("cekirdek.liste", "# elle yorum\n- orkestrasyon.ekip\n\nkurum.arma\n", "orkestrasyon-model", kalsin=["orkestrasyon.ekip", "orkestrasyon.ise_gore"])
        r = self.kayit("Sunum isini kullanıcı ustlendi, tekrar sorulmaz")
        icerik = self.sorgula("SELECT icerik FROM hafiza WHERE anahtar = 'cekirdek.liste'")[0]["icerik"]
        self.assertEqual(icerik, "# elle yorum\n- orkestrasyon.ekip\n\nkurum.arma\n" + r["anahtar"] + "\n")

    def test_baska_turde_bilinmeyen_konu_hala_red(self) -> None:
        import kayit_isle  # noqa: PLC0415

        self.hazirla()
        s = kayit_isle.isle_metin("KAYIT(bilgi, hic-yok-konu-xyz): Bu hesap bilgisi bilinmeyen konuya yazilmaz", "oturum-cekirdek-test")
        self.assertEqual(s[0]["durum"], "red", s)
        self.assertIn("konu_bilinmiyor", s[0]["mesaj"])


class TestKayitCift(_Taban):
    """Yinelenme denetimi MESAJA bagli: oturum + mesaj uuid + satir (gecici db)."""

    TAHMIN = "KAYIT(tahmin, konusulacaklar-yeri): evet ; ayni gerekce"

    def isle(self, metin: str, oturum: str, mesaj: str, capa: str = "") -> list[dict]:
        import kayit_isle  # noqa: PLC0415

        return kayit_isle.isle_metin(metin, oturum, capa=capa, mesaj_id=mesaj)

    def say(self) -> int:
        return self.sorgula("SELECT COUNT(*) n FROM ben_tahmin")[0]["n"]

    def test_ayni_mesaj_iki_kez_okunur_tek_kayit_ve_red_bir_kez(self) -> None:
        red = "KAYIT(karar, hic-yok-konu-xyz): Bu konu yok, reddedilir"
        for m in (self.TAHMIN, red):
            self.assertEqual(len(self.isle(m, "oturum-a", "msg-1", "tur1")), 1)
            self.assertEqual(self.isle(m, "oturum-a", "msg-1", "tur2"), [])  # ayni fiziksel mesaj, yeni tur: sessizce atlanir
        self.assertEqual(self.say(), 1)

    def test_ayni_satir_yeni_mesajda_yeniden_islenir(self) -> None:
        self.assertEqual(self.isle(self.TAHMIN, "oturum-a", "msg-1")[0]["durum"], "yazildi")
        self.assertEqual(self.isle(self.TAHMIN, "oturum-a", "msg-2")[0]["durum"], "yazildi")
        self.assertEqual(self.say(), 2)

    def test_once_red_kosul_duzelir_yeni_mesajda_yazilir(self) -> None:
        self.dolgu()
        satir = "KAYIT(ez, durum.bagli_kayit): kosul duzelince eskitildi"
        self.assertEqual(self.isle(satir, "oturum-a", "msg-1")[0]["durum"], "red")  # kayit yok
        self.yaz("durum.bagli_kayit", "Bu kayit sonradan olustu ve eskitilecek", "genel")
        self.assertEqual(self.isle(satir, "oturum-a", "msg-1"), [])  # ayni mesaj: atlanir
        self.assertEqual(self.isle(satir, "oturum-a", "msg-2")[0]["durum"], "yazildi")  # yeni mesaj: yazilir

    def test_islenemedi_yeniden_denenir(self) -> None:
        import kayit_isle  # noqa: PLC0415

        gercek = kayit_isle._isle

        def bozuk(*a, **kw):
            raise RuntimeError("gecici hata")

        kayit_isle._isle = bozuk
        try:
            s = self.isle(self.TAHMIN, "oturum-a", "msg-1")
        finally:
            kayit_isle._isle = gercek
        self.assertTrue(s[0]["mesaj"].startswith("işlenemedi"), s)
        self.assertEqual(self.isle(self.TAHMIN, "oturum-a", "msg-1")[0]["durum"], "yazildi")  # ayni mesaj, yeniden denendi
        self.assertEqual(self.say(), 1)

    def test_farkli_oturum_yazilir(self) -> None:
        self.isle(self.TAHMIN, "oturum-a", "msg-1")
        self.assertEqual(self.isle(self.TAHMIN, "oturum-b", "msg-1")[0]["durum"], "yazildi")
        self.assertEqual(self.say(), 2)

    def test_mesaj_kimligi_yoksa_tur_capasina_duser(self) -> None:
        self.assertEqual(self.isle(self.TAHMIN, "oturum-a", "", "tur1")[0]["durum"], "yazildi")
        self.assertEqual(self.isle(self.TAHMIN, "oturum-a", "", "tur1"), [])
        self.assertEqual(self.isle(self.TAHMIN, "oturum-a", "", "tur2")[0]["durum"], "yazildi")

    def test_kimliksiz_modda_yazilmis_satir_tekrar_yazilmaz_red_denenir(self) -> None:
        self.assertEqual(self.isle(self.TAHMIN, "oturum-a", "")[0]["durum"], "yazildi")
        self.assertEqual(self.isle(self.TAHMIN, "oturum-a", ""), [])
        self.assertEqual(self.say(), 1)
        self.dolgu()
        satir = "KAYIT(ez, durum.kimliksiz): kosul duzelince eskitildi"
        self.assertEqual(self.isle(satir, "oturum-a", "")[0]["durum"], "red")
        self.yaz("durum.kimliksiz", "Bu kayit sonradan olustu ve eskitilecek", "genel")
        self.assertEqual(self.isle(satir, "oturum-a", "")[0]["durum"], "yazildi")

    def test_main_gercek_bicimli_dokum_mesaj_kimlikleri(self) -> None:
        """Cok bloklu, arac arali asistan mesajlari: her fiziksel mesaj kendi uuid'iyle; ayni dokumu yeniden okumak cift yazmaz."""
        import subprocess  # noqa: PLC0415

        def asistan(uuid: str, *bloklar) -> dict:
            return {"type": "assistant", "uuid": uuid, "message": {"id": "msg_" + uuid, "role": "assistant", "content": list(bloklar)}}

        metin = lambda m: {"type": "text", "text": m}  # noqa: E731
        arac = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "x"}}
        satirlar = [
            {"type": "user", "uuid": "u0", "message": {"role": "user", "content": "eski"}},
            {"type": "user", "uuid": "u1", "message": {"role": "user", "content": "gercek mesaj"}},
            asistan("a1", metin("giris\n" + self.TAHMIN), arac),
            {"type": "user", "uuid": "u2", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}},
            asistan("a2", metin("devam\n" + self.TAHMIN)),  # ayni satir, YENI mesaj
            asistan("a3", {"type": "thinking", "thinking": "..."}, metin("son\nKAYIT(tahmin, baska-konu): hayir ; farkli")),
        ]
        yol = os.path.join(self.dizin, "d2.jsonl")
        with open(yol, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(x) for x in satirlar) + "\n")
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        for _ in range(2):  # ikinci calistirma: ayni fiziksel mesajlar yeniden okunur
            subprocess.run([sys.executable, os.path.join(BU, "kayit_isle.py")], input=json.dumps({"transcript_path": yol, "session_id": "oturum-main"}),
                           text=True, encoding="utf-8", env=env, timeout=60, check=True, capture_output=True)
        self.assertEqual(self.say(), 3)  # a1, a2, a3: her biri bir kez

    def test_son_tur_parcalar_uuid_verir(self) -> None:
        import kayit_isle  # noqa: PLC0415

        yol = os.path.join(self.dizin, "d.jsonl")
        satirlar = [
            {"type": "user", "uuid": "u1", "message": {"content": "selam"}},
            {"type": "assistant", "uuid": "a1", "message": {"content": [{"type": "text", "text": "bir"}]}},
            {"type": "assistant", "uuid": "a2", "message": {"content": [{"type": "text", "text": "iki"}]}},
        ]
        with open(yol, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(x) for x in satirlar) + "\n")
        self.assertEqual(kayit_isle.son_tur_parcalar(yol), ([("a1", "bir"), ("a2", "iki")], "u1"))
        self.assertEqual(kayit_isle.son_tur(yol), ("bir\niki", "u1"))

class TestBekciEsik(_Taban):
    """Esikler tek yerde (db.DEVIR_*); alt ajan donusu tur saymaz ama zaman/token tazelenir."""

    def test_esik_sabitleri_ve_durumlar(self) -> None:
        self.assertEqual((db.DEVIR_YUMUSAK_TOKEN, db.DEVIR_SERT_TOKEN, db.DEVIR_YUMUSAK_TUR, db.DEVIR_SERT_TUR), (200_000, 400_000, 50, 75))
        self.assertEqual(db._devir_durumu_hesapla(1, 199_999, 0)[0], "normal")
        self.assertEqual(db._devir_durumu_hesapla(1, 200_000, 0)[0], "yumusak_devir")
        self.assertEqual(db._devir_durumu_hesapla(1, 399_999, 0)[0], "yumusak_devir")
        d, m = db._devir_durumu_hesapla(1, 400_000, 0)
        self.assertEqual(d, "sert_devir")
        self.assertIn("400k", m)

    def test_tur_sayilmayan_nabiz_tur_artirmaz_zamani_tazeler(self) -> None:
        db.oturum_nabiz("o-tur", tur_artis=1, tahmini_token=1000, simdi_iso="2026-12-06T10:00:00+03:00", db_path=self.db_yolu)
        n = db.oturum_nabiz("o-tur", tur_artis=1, tur_sayilsin=False, tahmini_token=2000, simdi_iso="2026-12-06T10:30:00+03:00", db_path=self.db_yolu)
        self.assertEqual((n["tur_sayisi"], n["tahmini_token"], n["son_etkilesim_zamani"][:16]), (1, 2000, "2026-12-06T10:30"))
        n = db.oturum_nabiz("o-tur", tur_artis=1, simdi_iso="2026-12-06T10:31:00+03:00", db_path=self.db_yolu)
        self.assertEqual(n["tur_sayisi"], 2)

class TestKonusulacak(_Taban):
    """Ayri is durumu `konusulacak`: bekleyen/tavan/SIRA sayilarina girmez; kart tek satir; eski sema goc eder."""

    def kayit(self, metin: str, oturum: str = "oturum-konus") -> list[dict]:
        import kayit_isle  # noqa: PLC0415

        return kayit_isle.isle_metin(metin, oturum, mesaj_id="m-" + metin[:20])

    def test_kisa_ekleme_ve_durum_gecisi(self) -> None:
        s = self.kayit("KAYIT(konus, para): K1 mimarlara sunum goruselim")
        self.assertEqual(s[0]["durum"], "yazildi", s)
        satir = self.sorgula("SELECT kulvar, durum, baslik FROM is_kuyrugu")[0]
        self.assertEqual((satir["kulvar"], satir["durum"]), ("para", "konusulacak"))
        self.assertEqual(self.kayit("KAYIT(konus): kulvarsiz madde yazildi sistem")[0]["durum"], "yazildi")
        self.assertEqual(self.sorgula("SELECT kulvar FROM is_kuyrugu ORDER BY id DESC")[0]["kulvar"], "sistem")
        self.assertEqual(self.kayit("KAYIT(konus, yanlis): hatali kulvar madde")[0]["durum"], "red")
        i = self.sorgula("SELECT id FROM is_kuyrugu ORDER BY id")[0]["id"]
        self.assertEqual(self.kayit(f"KAYIT(is#{i}, konusulacak): durum notu")[0]["durum"], "yazildi")

    def test_bekleyen_tavan_ve_sira_sayilarina_girmez(self) -> None:
        for n in range(5):
            db.is_ekle_veya_guncelle(kulvar="sistem", baslik=f"konus {n}", durum="konusulacak", atanan_rol="sef", db_path=self.db_yolu)
        r = db.is_ekle_veya_guncelle(kulvar="sistem", baslik="gercek", durum="bekliyor_kullanici", atanan_rol="sef", db_path=self.db_yolu)
        self.assertEqual(r["bekliyor_kullanici_sayisi"], 1)
        self.assertEqual(r["tavan_uyarisi"], "")
        self.assertEqual(db.is_listele(db_path=self.db_yolu)["bekliyor_kullanici_sayisi"], 1)
        self.assertEqual(len(db.is_listele(durum="konusulacak", db_path=self.db_yolu)["isler"]), 5)
        import sira  # noqa: PLC0415

        c = db.baglan(self.db_yolu)
        try:
            s = sira.satir(c, "2026-12-06T12:00:00+03:00")
        finally:
            c.close()
        self.assertIn("canlı 1,", s)
        self.assertIn("bekleyen 1", s)

    def test_kart_satiri_n_ve_yalniz_vadesi_gelenler(self) -> None:
        import sira  # noqa: PLC0415

        c = db.baglan(self.db_yolu)
        try:
            self.assertEqual(sira.konusulacak_satiri(c, "2026-12-06T12:00:00+03:00"), "")  # N=0: satir yok
        finally:
            c.close()
        for b in ("[vade: 05.12] Gecmis vadeli madde", "[vade: 06.12] Bugun vadeli madde", "[vade: 20.12] Gelecek vadeli madde", "Vadesiz madde"):
            db.is_ekle_veya_guncelle(kulvar="para", baslik=b, durum="konusulacak", atanan_rol="sef", db_path=self.db_yolu)
        c = db.baglan(self.db_yolu)
        try:
            s = sira.konusulacak_satiri(c, "2026-12-06T12:00:00+03:00")
        finally:
            c.close()
        self.assertTrue(s.startswith("KONUŞULACAK: 4 madde"), s)
        self.assertIn("Gecmis vadeli madde", s)
        self.assertIn("Bugun vadeli madde", s)
        self.assertNotIn("Gelecek vadeli", s)
        self.assertNotIn("Vadesiz", s)

    def test_eski_sema_goc_eder_satirlar_ve_sayac_korunur(self) -> None:
        import sqlite3  # noqa: PLC0415

        yol = os.path.join(self.dizin, "eski.db")
        c = sqlite3.connect(yol)
        c.executescript(
            "CREATE TABLE is_kuyrugu (id INTEGER PRIMARY KEY AUTOINCREMENT, kulvar TEXT NOT NULL CHECK(kulvar IN ('para','icerik','sistem','kisisel')),"
            " baslik TEXT NOT NULL, brif TEXT DEFAULT '', kabul_olcutleri TEXT DEFAULT '', atanan_rol TEXT NOT NULL, denetci_rol TEXT NOT NULL,"
            " oncelik INTEGER NOT NULL DEFAULT 2, durum TEXT NOT NULL DEFAULT 'sirada' CHECK(durum IN ('sirada','calisiyor','denetimde','bekliyor_kullanici','bitti','park')),"
            " cikti_yolu TEXT DEFAULT '', denetim_notu TEXT DEFAULT '', kaynak_oturum_id TEXT DEFAULT '', kaynak_ortam TEXT DEFAULT '',"
            " olusturma_zamani TEXT NOT NULL, guncelleme_zamani TEXT NOT NULL, raf TEXT DEFAULT '');"
            "INSERT INTO is_kuyrugu (kulvar, baslik, atanan_rol, denetci_rol, olusturma_zamani, guncelleme_zamani) VALUES ('para','a','sef','x','z','z');"
            "INSERT INTO is_kuyrugu (kulvar, baslik, atanan_rol, denetci_rol, olusturma_zamani, guncelleme_zamani) VALUES ('para','b','sef','x','z','z');"
            "DELETE FROM is_kuyrugu WHERE id = 2; PRAGMA user_version = 3013;"
        )
        c.close()
        r = db.is_ekle_veya_guncelle(kulvar="sistem", baslik="yeni", durum="konusulacak", atanan_rol="sef", db_path=yol)
        self.assertEqual(r["id"], 3)  # sayac korundu (silinen id 2 yeniden kullanilmaz)
        c = sqlite3.connect(yol)
        try:
            self.assertEqual([x[0] for x in c.execute("SELECT baslik FROM is_kuyrugu ORDER BY id")], ["a", "yeni"])
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], db.SEMA_SURUMU)
            self.assertIn("idx_is_kulvar_durum", [x[1] for x in c.execute("PRAGMA index_list(is_kuyrugu)")])
        finally:
            c.close()

class TestY2BozukKod(unittest.TestCase):
    def kur(self, db_icerik: str) -> str:
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        shutil.copy(os.path.join(BU, "kanca.py"), os.path.join(tmp, "kanca.py"))
        with open(os.path.join(tmp, "db.py"), "w", encoding="utf-8") as f:
            f.write(db_icerik)
        return tmp

    def calistir(self, tmp: str, stdin: str = '{"prompt":"selam","session_id":"s1"}'):
        env = dict(os.environ, MERKEZ_KANCA_LOG=os.path.join(tmp, "kanca.log"), PYTHONIOENCODING="utf-8")
        return subprocess.run(
            [sys.executable, "-X", "utf8", os.path.join(tmp, "kanca.py")],
            input=stdin, capture_output=True, text=True, encoding="utf-8", env=env,
        )

    def log(self, tmp: str) -> str:
        with open(os.path.join(tmp, "kanca.log"), encoding="utf-8") as f:
            return f.read()

    def test_yarim_db_py_log_uyari_bir_kez(self) -> None:
        tmp = self.kur("import sqlite3\ndef yarim(:\n")  # SyntaxError
        r = self.calistir(tmp)
        self.assertEqual(r.returncode, 0)
        metin = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("MERKEZ BEYİN ÇALIŞMIYOR: kod dosyası bozuk", metin)
        self.assertIn("yedekler", metin)
        self.assertEqual(len(self.log(tmp).strip().splitlines()), 1)
        self.assertIn("hata=SyntaxError:", self.log(tmp))
        # 10 dakika icinde ikinci cagri: uyari tekrarlanmaz, log satiri yazilir
        r2 = self.calistir(tmp)
        self.assertEqual(r2.returncode, 0)
        self.assertEqual(json.loads(r2.stdout), {})
        self.assertEqual(len(self.log(tmp).strip().splitlines()), 2)

    def test_importerror_bos_stdin_ve_eski_damga(self) -> None:
        tmp = self.kur("import bu_modul_yok_xyz\n")
        r = self.calistir(tmp, stdin="")
        self.assertEqual(r.returncode, 0)
        self.assertIn("MERKEZ BEYİN ÇALIŞMIYOR", r.stdout)
        self.assertIn("hata=ModuleNotFoundError:", self.log(tmp))
        with open(os.path.join(tmp, "kanca_uyari.damga"), "w") as f:  # damga 11 dk eski: yeniden bas
            f.write(str(time.time() - 660))
        self.assertIn("MERKEZ BEYİN ÇALIŞMIYOR", self.calistir(tmp).stdout)

    def test_log_satiri_importerror_adi(self) -> None:
        tmp = self.kur("raise ImportError('cannot import name x')\n")
        self.calistir(tmp)
        self.assertIn("hata=ImportError:cannot import name x", self.log(tmp))


class TestY3SiraVeKisaIcerik(_Taban):
    def hazirla(self) -> str:
        self.dolgu()
        self.yaz("hesap.kendi_harita_cizimi", "Kendi harita çizimi: HaritaB oturumunda hazırlanan taslak üstünden sade düzenleme yapılır", "cizim-taslak")
        self.yaz("varlik.tarayici_profilleri", "Tarayıcı profili: HaritaB oturumu için ayrı profil açılır, giriş orada kalır", "tarayici-profil")
        self.yaz("varlik.haritab", "HaritaB projesi: sayfa düzeni ve yönetim ekranı; güncelleme aylık", "haritab")
        self.yaz(
            "fiyat.haritab",
            "HaritaB aylık sabit bakım ücreti 500, ilk ödeme 01.01.2030",
            "haritab",
            kalsin=["varlik.haritab"],
            suresiz=True,
        )
        return self.sorgula("SELECT guncelleme_zamani AS z FROM hafiza WHERE anahtar='fiyat.haritab'")[0]["z"]

    def test_kisa_icerik_yanlis_alarm_vermez(self) -> None:
        self.hazirla()
        kokler = db._harfli_kokler("HaritaB ücreti 550 (B oturumu).")
        self.assertLessEqual(len(kokler), db.BENZER_KISA_KOK)
        r = self.yaz(
            "fiyat.haritab2",
            "HaritaB ücreti 550 (B oturumu).",
            "haritab",
            kalsin=["varlik.haritab", "fiyat.haritab"],
            suresiz=True,
        )
        self.assertEqual(r["durum"], "eklendi", r)

    def test_beklenen_zaman_benzerlikten_once(self) -> None:
        from unittest import mock

        self.hazirla()
        eski = "2000-01-01T00:00:00+03:00"  # B oturumunun okudugu, sonradan degisen damga
        # Kisa icerik esigi eski haline (2 ortak kok, 0.6) getirilse BILE once eszamanlilik kontrolu RED vermeli
        with mock.patch.object(db, "BENZER_KISA_MIN_ORTAK", 2), mock.patch.object(db, "BENZER_KISA_ESIK", 0.6):
            r_b = self.yaz(
                "fiyat.haritab", "HaritaB ücreti 550 (B oturumu).", "haritab",
                kalsin=["varlik.haritab"], suresiz=True, beklenen_zaman=eski,
            )
        self.assertEqual(r_b["durum"], "baska_oturum_degistirdi", r_b)
        # dogru damgayla ayni yazis (benzerlik de tetiklenmiyor) gecer
        simdiki = self.sorgula("SELECT guncelleme_zamani AS z FROM hafiza WHERE anahtar='fiyat.haritab'")[0]["z"]
        r_c = self.yaz(
            "fiyat.haritab", "HaritaB ücreti 550 (B oturumu).", "haritab",
            kalsin=["varlik.haritab"], suresiz=True, beklenen_zaman=simdiki,
        )
        self.assertNotIn(r_c["durum"], ("baska_oturum_degistirdi", "benzer_kayit_hukmu"), r_c)

    def test_uzun_icerik_hala_yakalanir(self) -> None:
        self.katalog_orkestrasyon()
        r = self.yaz("katalog.yeni_model", "katalog raporunda model ÖrnekC", "ornekc-plan")
        self.assertEqual(r["durum"], "benzer_kayit_hukmu")


class TestN7Isci(unittest.TestCase):
    def test_rol_yazimlari(self) -> None:
        for p in (
            "SESSİZ İŞÇİ. Mimar işinde açık noktaları özetle.",
            "SESSİZ İŞÇİ, TAZE DENETÇİ. Mimar işinde açık noktaları özetle.",
            "SESSIZ ISCI, TAZE DENETCI. Mimar isinde acik noktalari ozetle",
            "TAZE DENETÇİ, SESSİZ İŞÇİ. Mimar",
            "Background (from the session that started this one) Mimar işinde",
            "<system-reminder>x</system-reminder> SESSİZ İŞÇİ, Türkçe. Brif",
        ):
            self.assertEqual(kanca._rol_belirle(p), "isci", p)
        for p in ("sessiz işçi gibi çalış, mimar", "Günaydın kanka, mimar işi ne durumda", "x " * 150 + "SESSİZ İŞÇİ"):
            self.assertEqual(kanca._rol_belirle(p), "sef", p)

    def test_arama_metni_rol_etiketsiz(self) -> None:
        temiz = kanca._istem_temizle("SESSİZ İŞÇİ, TAZE DENETÇİ. Mimar işinde açık noktaları özetle.")
        self.assertEqual(kanca._isci_istem_arama(temiz), "Mimar işinde açık noktaları özetle")
        self.assertEqual(
            kanca._isci_istem_arama(kanca._istem_temizle("SESSİZ İŞÇİ. Mimar işinde açık noktaları özetle.")),
            "Mimar işinde açık noktaları özetle",
        )


class TestN7KancaUcTan(_Taban):
    def test_ek_etiket_aramayi_kirletmez(self) -> None:
        self.dolgu()
        self.yaz("not.iscilik-arkada", "Üretim işini hep arka plan alt ajanına ver, işçi sessiz çalışır, kullanıcıya yalnız karar sorulur", "not")
        self.yaz("mimar.acik_noktalar", "Mimar işinde açık noktalar: ölçü belirsiz, malzeme listesi eksik, görüşme yapılacak", "mimar", suresiz=True)

        def kanca_brif(istem: str, sid: str) -> str:
            metin, _ = kanca.calistir({"prompt": istem, "session_id": sid}, db_path=self.db_yolu)
            return metin

        a = kanca_brif("SESSİZ İŞÇİ. Mimar işinde açık noktaları özetle.", "i-a")
        b = kanca_brif("SESSİZ İŞÇİ, TAZE DENETÇİ. Mimar işinde açık noktaları özetle.", "i-b")
        self.assertIn("mimar.acik_noktalar", a)
        self.assertIn("mimar.acik_noktalar", b)
        self.assertNotIn("not.iscilik-arkada", b.split("mimar.acik_noktalar")[0])


class TestN5Saglik(_Taban):
    def test_ata_eslesme_salt_okur_ve_sozluk_doner(self) -> None:
        self.dolgu()
        r = saglik._mcp_ata_eslesme(self.db_yolu)
        self.assertTrue("durum" in r or ("mcp_ata_sayi" in r and "oturum_pid_eslesen" in r), r)


if __name__ == "__main__":
    unittest.main()
