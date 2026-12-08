# Merkez Beyin Faz 1 otomatik test paketi (yalnizca gecici SQLite uzerinde calisir).
import json
import os
import subprocess
import sys
import tempfile
import unittest

MERKEZ_DIR = os.path.dirname(os.path.abspath(__file__))
if MERKEZ_DIR not in sys.path:
    sys.path.insert(0, MERKEZ_DIR)

import db  # noqa: E402

MCP_BEYIN_YOLU = os.path.join(MERKEZ_DIR, "mcp_beyin.py")


def _tr_norm(metin: str) -> str:
    donusum = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosucgiosu")
    return metin.translate(donusum).lower()


def _liste_cikar(sonuc, *olasi_anahtarlar) -> list:
    if isinstance(sonuc, list):
        return sonuc
    if isinstance(sonuc, dict):
        for anahtar in olasi_anahtarlar:
            deger = sonuc.get(anahtar)
            if isinstance(deger, list):
                return deger
        for deger in sonuc.values():
            if isinstance(deger, list):
                return deger
    return []


def _id_cikar(kayit: dict, *olasi_anahtarlar) -> int:
    for anahtar in olasi_anahtarlar:
        if anahtar in kayit and kayit[anahtar] is not None:
            return int(kayit[anahtar])
    raise AssertionError(f"Kayit icinde ID alani bulunamadi: {kayit}")


class MerkezBeyinFaz1TestBase(unittest.TestCase):
    def setUp(self):
        self._eski_db_env = os.environ.get("MERKEZ_BEYIN_DB")
        self._gecici_klasor = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_yolu = os.path.join(self._gecici_klasor.name, "test_beyin.db")
        os.environ["MERKEZ_BEYIN_DB"] = self.db_yolu

    def tearDown(self):
        if self._eski_db_env is None:
            os.environ.pop("MERKEZ_BEYIN_DB", None)
        else:
            os.environ["MERKEZ_BEYIN_DB"] = self._eski_db_env
        self._gecici_klasor.cleanup()


class TestHafizaVeIzinAkisi(MerkezBeyinFaz1TestBase):
    def test_1_celiskisiz_ezen_hafiza(self):
        db.hafiza_yaz(
            zorla=True,
            anahtar="kurulum_fiyat_karari",
            kategori="fiyat",
            icerik="10.000 adet",
            kaynak_model="opus",
            kanit="ilk fiyat notu",
            neden="baslangic fiyati",
        )
        db.hafiza_yaz(
            zorla=True,
            anahtar="kurulum_fiyat_karari",
            kategori="fiyat",
            icerik="15.000 adet",
            kaynak_model="opus",
            kanit="guncel fiyat karari",
            neden="fiyat guncellendi",
        )

        aktif_sonuc = db.hafiza_ara("fiyat", arsiv_dahil=False)
        self.assertIsInstance(aktif_sonuc, dict)
        aktif_liste = _liste_cikar(aktif_sonuc, "sonuclar", "aktif", "kayitlar", "items")
        self.assertGreaterEqual(len(aktif_liste), 1)

        aktif_metin = json.dumps(aktif_sonuc, ensure_ascii=False)
        self.assertIn("15.000 adet", aktif_metin)
        self.assertNotIn("10.000 adet", aktif_metin)

        arsivli_sonuc = db.hafiza_ara("fiyat", arsiv_dahil=True)
        self.assertIsInstance(arsivli_sonuc, dict)
        arsivli_metin = json.dumps(arsivli_sonuc, ensure_ascii=False)
        self.assertIn("15.000 adet", arsivli_metin)
        self.assertIn("10.000 adet", arsivli_metin)

    def test_2_izinli_gozlem_oneri_ve_ret_hafizasi(self):
        # 2a. Gozlem eklenir -> henuz hafizada gorunmez -> onaylaninca hafizaya terfi eder
        gozlem = db.gozlem_veya_oneri_ekle(
            tur="gozlem",
            kategori="profil_ogrenimi",
            baslik="Kisa ve net yanit tercihi",
            detay="Ornek gozlem: uzun tablo yerine kisa ozet istenir.",
            ureten_model="opus",
            dayanak_veri="AGENTS.md gozlemi",
        )
        gozlem_id = _id_cikar(gozlem, "id", "oneri_id")
        if "durum" in gozlem:
            self.assertIn(gozlem["durum"], ("izin_bekliyor", "izin_bekliyor_eklendi"))

        bekleyenler = db.oneri_listele(durum="izin_bekliyor")
        self.assertIsInstance(bekleyenler, list)
        self.assertTrue(any(_id_cikar(k, "id", "oneri_id") == gozlem_id for k in bekleyenler))

        onceki_arama = json.dumps(db.hafiza_ara("kisa ozet istenir"), ensure_ascii=False)
        self.assertNotIn("kisa ozet istenir", onceki_arama)

        onay_sonuc = db.oneri_izin_isle(
            oneri_id=gozlem_id,
            karar="onayla",
            kullanici_notu="Dogru tespit",
            hedef_anahtar="kullanici_yanit_uzunlugu",
        )
        self.assertIsInstance(onay_sonuc, dict)

        sonraki_arama = json.dumps(db.hafiza_ara("kullanici_yanit_uzunlugu"), ensure_ascii=False)
        if "kisa ozet istenir" not in sonraki_arama:
            sonraki_arama = json.dumps(db.hafiza_ara("kisa ozet istenir"), ensure_ascii=False)
        self.assertIn("kisa ozet istenir", sonraki_arama)

        # 2b. Icerik fikri onaylaninca icerik_hatti tablosuna 'tohum' olarak duser
        db.kanal_ekle_veya_guncelle(
            kod="kanal1_ig",
            ad="Kanal1 Ana",
            platform="web",
            format="short",
            durum="aktif",
        )
        fikir = db.gozlem_veya_oneri_ekle(
            tur="oneri",
            kategori="icerik_fikri",
            baslik="Merkez Beyin v1 sahne arkasi",
            detay="Claude ve Antigravity modellerinin tek SQLite hafizada bulusma hikayesi.",
            ureten_model="carbon",
            dayanak_veri="Faz 1 gelistirme sureci",
        )
        fikir_id = _id_cikar(fikir, "id", "oneri_id")
        db.oneri_izin_isle(
            oneri_id=fikir_id,
            karar="onayla",
            kullanici_notu="Cekelim",
            kanal_kodu="kanal1_ig",
        )
        icerikler = db.icerik_listele(kanal_kodu="kanal1_ig", asama="tohum")
        icerik_liste = _liste_cikar(icerikler, "icerikler", "sonuclar", "kayitlar")
        self.assertTrue(
            any("Merkez Beyin v1 sahne arkasi" in json.dumps(i, ensure_ascii=False) for i in icerik_liste),
            f"Onaylanan icerik fikri tohum olarak bulunamadi: {icerikler}",
        )

        # 2c. Reddedilen oneri ayni baslikla tekrar onerilirse engellenir
        ret_oneri = db.gozlem_veya_oneri_ekle(
            tur="oneri",
            kategori="para_firsati",
            baslik="Kripto al sat botu paketi",
            detay="Ornek katalog fikri anlatimi",
            ureten_model="neon",
            dayanak_veri="genel fikir",
        )
        ret_id = _id_cikar(ret_oneri, "id", "oneri_id")
        db.oneri_izin_isle(
            oneri_id=ret_id,
            karar="reddet",
            kullanici_notu="Ilgilenmiyorum",
        )

        tekrar = db.gozlem_veya_oneri_ekle(
            tur="oneri",
            kategori="para_firsati",
            baslik="Kripto al sat botu paketi",
            detay="Farkli aciklama ile tekrar oneri",
            ureten_model="carbon",
            dayanak_veri="tekrar deneme",
        )
        self.assertIn("reddedilmis_tekrar_engellendi", json.dumps(tekrar, ensure_ascii=False))
        bekleyenler_sonra = db.oneri_listele(durum="izin_bekliyor")
        self.assertFalse(
            any(k.get("baslik") == "Kripto al sat botu paketi" for k in bekleyenler_sonra)
        )


class TestOrkestrasyonVeRitim(MerkezBeyinFaz1TestBase):
    def test_3_capraz_denetim_ve_para_onceligi(self):
        with self.assertRaises(ValueError):
            db.is_ekle_veya_guncelle(
                kulvar="sistem",
                baslik="Kendi isini denetleme hatasi",
                brif="Ayni rol denetci olmamali",
                atanan_rol="carbon_muhendis",
                denetci_rol="carbon_muhendis",
            )

        otomatik_denetci = db.is_ekle_veya_guncelle(
            kulvar="sistem",
            baslik="Otomatik denetci atama testi",
            brif="Denetci bos birakilirsa opus_denetci atanmali",
            atanan_rol="carbon_muhendis",
            denetci_rol="",
            oncelik=1,
        )
        denetci_rol = otomatik_denetci.get("denetci_rol") or (
            otomatik_denetci.get("kayit") or {}
        ).get("denetci_rol")
        if not denetci_rol:
            mevcut = _liste_cikar(db.is_listele(), "isler", "sonuclar", "kayitlar")
            for is_kaydi in mevcut:
                if is_kaydi.get("baslik") == "Otomatik denetci atama testi":
                    denetci_rol = is_kaydi.get("denetci_rol")
                    break
        self.assertEqual(denetci_rol, "opus_denetci")

        db.is_ekle_veya_guncelle(
            kulvar="para",
            baslik="Ilk okuyucu anketi",
            brif="Para getiren is her zaman ustte olmali",
            atanan_rol="sonnet_muhendis",
            oncelik=3,
        )

        isler_sonuc = db.is_listele()
        isler = _liste_cikar(isler_sonuc, "isler", "sonuclar", "kayitlar")
        self.assertGreaterEqual(len(isler), 2)
        self.assertEqual(isler[0].get("kulvar"), "para")

    def test_4_oturum_devir_ve_calisma_ritmi(self):
        # Mola > 60 dk -> mola_bedava_devir
        db.oturum_nabiz(
            oturum_id="oturum-mola",
            ortam="antigravity",
            model="carbon",
            tur_artis=12,
            tahmini_token=15000,
            simdi_iso="2026-11-29T14:00:00",
        )
        mola_sonuc = db.oturum_nabiz(
            oturum_id="oturum-mola",
            ortam="antigravity",
            model="carbon",
            tur_artis=1,
            tahmini_token=16000,
            simdi_iso="2026-11-29T15:05:00",
        )
        self.assertIn("mola_bedava_devir", json.dumps(mola_sonuc, ensure_ascii=False))

        # 310k token -> yumusak_devir
        yumusak_sonuc = db.oturum_nabiz(
            oturum_id="oturum-token",
            ortam="claude_code",
            model="sonnet",
            tur_artis=10,
            tahmini_token=310000,
            simdi_iso="2026-11-29T14:00:00",
        )
        self.assertIn("yumusak_devir", json.dumps(yumusak_sonuc, ensure_ascii=False))

        # 410k token -> sert_devir
        sert_sonuc = db.oturum_nabiz(
            oturum_id="oturum-token",
            ortam="claude_code",
            model="sonnet",
            tur_artis=5,
            tahmini_token=410000,
            simdi_iso="2026-11-29T14:15:00",
        )
        self.assertIn("sert_devir", json.dumps(sert_sonuc, ensure_ascii=False))

        # Calisma ritmi bloklari
        ozet_gece = db.beyin_durum_ozeti(konu_ipucu="", simdi_iso="2026-11-29T04:00:00")
        ozet_ogle = db.beyin_durum_ozeti(konu_ipucu="", simdi_iso="2026-11-29T14:00:00")
        ozet_aksam = db.beyin_durum_ozeti(konu_ipucu="", simdi_iso="2026-11-29T20:00:00")

        self.assertIsInstance(ozet_gece, str)
        self.assertNotEqual(ozet_gece, ozet_ogle)
        self.assertNotEqual(ozet_ogle, ozet_aksam)

        norm_gece = _tr_norm(ozet_gece)
        norm_ogle = _tr_norm(ozet_ogle)
        norm_aksam = _tr_norm(ozet_aksam)

        self.assertTrue(
            any(k in norm_gece for k in ("gece", "uyku", "yeni buyuk")),
            f"04:00 ozetinde gece uyarisi bekleniyordu: {ozet_gece}",
        )
        self.assertTrue(
            any(k in norm_ogle for k in ("para", "uretim")),
            f"14:00 ozetinde para/uretim blogu bekleniyordu: {ozet_ogle}",
        )
        self.assertTrue(
            any(k in norm_aksam for k in ("aksam", "karar", "paylasim")),
            f"20:00 ozetinde aksam karar/paylasim blogu bekleniyordu: {ozet_aksam}",
        )


class TestMcpStdioJsonRpc(MerkezBeyinFaz1TestBase):
    def _istek_gonder(self, proc, mesaj: dict) -> dict:
        proc.stdin.write(json.dumps(mesaj, ensure_ascii=False) + "\n")
        proc.stdin.flush()
        satir = proc.stdout.readline()
        self.assertTrue(satir, "MCP sunucusu yanit vermeden kapandi")
        return json.loads(satir)

    def test_5_canli_mcp_stdio_uc_uca(self):
        env = os.environ.copy()
        env["MERKEZ_BEYIN_DB"] = self.db_yolu

        proc = subprocess.Popen(
            [sys.executable, "-X", "utf8", MCP_BEYIN_YOLU],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
        )
        try:
            # 1. initialize
            init_resp = self._istek_gonder(
                proc,
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05"},
                },
            )
            self.assertEqual(init_resp["id"], 1)
            self.assertEqual(init_resp["result"]["serverInfo"]["name"], "merkez-beyin")

            # 2. id'siz bildirim (sessizce yoksayilmali) + ping
            proc.stdin.write(
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
            )
            proc.stdin.flush()
            ping_resp = self._istek_gonder(proc, {"jsonrpc": "2.0", "id": 2, "method": "ping"})
            self.assertEqual(ping_resp["id"], 2)
            self.assertEqual(ping_resp["result"], {})

            # 3. tools/list (tam 12 arac: 9 eski + hafiza_ez, hafiza_geri_al, islenmemis_gec)
            list_resp = self._istek_gonder(
                proc, {"jsonrpc": "2.0", "id": 3, "method": "tools/list"}
            )
            araclar = list_resp["result"]["tools"]
            beklenen_araclar = {
                "beyin_durum_ozeti",
                "hafiza_yaz",
                "hafiza_ara",
                "gozlem_veya_oneri_ekle",
                "oneri_izin_isle",
                "is_yonet",
                "is_listele",
                "icerik_borusu",
                "oturum_nabiz",
                "hafiza_ez",
                "hafiza_geri_al",
                "limit_yaz",
                "islenmemis_gec",
            }
            self.assertEqual(len(araclar), 13)
            self.assertEqual({a["name"] for a in araclar}, beklenen_araclar)

            # 4. tools/call -> hafiza_yaz
            yaz_resp = self._istek_gonder(
                proc,
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "hafiza_yaz",
                        "arguments": {
                            "anahtar": "mcp_test_karari",
                            "kategori": "karar",
                            "icerik": "MCP uzerinden yazilan guncel karar",
                            "kaynak_model": "carbon",
                            "konu": "mcp-test",
                            "yeni_konu": True,
                        },
                    },
                },
            )
            self.assertFalse(yaz_resp["result"].get("isError", False))
            self.assertIn("mcp_test_karari", yaz_resp["result"]["content"][0]["text"])

            # 5. tools/call -> beyin_durum_ozeti
            ozet_resp = self._istek_gonder(
                proc,
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "beyin_durum_ozeti",
                        "arguments": {
                            "konu_ipucu": "mcp_test_karari",
                            "ortam": "antigravity",
                            "oturum_id": "mcp-test-oturum",
                        },
                    },
                },
            )
            self.assertFalse(ozet_resp["result"].get("isError", False))
            ozet_metin = ozet_resp["result"]["content"][0]["text"]
            self.assertTrue(len(ozet_metin.strip()) > 0)

            # 6. tools/call -> gozlem_veya_oneri_ekle
            ekle_resp = self._istek_gonder(
                proc,
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {
                        "name": "gozlem_veya_oneri_ekle",
                        "arguments": {
                            "tur": "gozlem",
                            "kategori": "profil_ogrenimi",
                            "baslik": "MCP uzerinden gozlem testi",
                            "detay": "kullanıcı net kanit ve dosya yolu ister.",
                            "ureten_model": "carbon",
                        },
                    },
                },
            )
            self.assertFalse(ekle_resp["result"].get("isError", False))
            ekle_veri = json.loads(ekle_resp["result"]["content"][0]["text"])
            ekle_id = _id_cikar(ekle_veri, "id", "oneri_id")

            # 7. tools/call -> oneri_izin_isle (listele ve onayla)
            bekleyen_resp = self._istek_gonder(
                proc,
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {
                        "name": "oneri_izin_isle",
                        "arguments": {"karar": "listele"},
                    },
                },
            )
            self.assertFalse(bekleyen_resp["result"].get("isError", False))
            self.assertIn("MCP uzerinden gozlem testi", bekleyen_resp["result"]["content"][0]["text"])

            onayla_resp = self._istek_gonder(
                proc,
                {
                    "jsonrpc": "2.0",
                    "id": 8,
                    "method": "tools/call",
                    "params": {
                        "name": "oneri_izin_isle",
                        "arguments": {
                            "karar": "onayla",
                            "oneri_id": ekle_id,
                            "kullanici_notu": "MCP testi onaylandi",
                            "hedef_anahtar": "mcp_kanit_tercihi",
                        },
                    },
                },
            )
            self.assertFalse(onayla_resp["result"].get("isError", False))

            # 8. Capraz denetim ihlalinde sunucu cokmeden isError=True donmeli
            hata_resp = self._istek_gonder(
                proc,
                {
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {
                        "name": "is_yonet",
                        "arguments": {
                            "kulvar": "sistem",
                            "baslik": "Gecersiz denetci testi",
                            "atanan_rol": "carbon_muhendis",
                            "denetci_rol": "carbon_muhendis",
                        },
                    },
                },
            )
            self.assertTrue(hata_resp["result"].get("isError", False))

            proc.stdin.close()
            donus_kodu = proc.wait(timeout=5)
            stderr_cikti = proc.stderr.read()
            proc.stdout.close()
            proc.stderr.close()
            self.assertEqual(donus_kodu, 0, f"Sunucu hatali kapandi: {stderr_cikti}")
            self.assertEqual(stderr_cikti.strip(), "")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
