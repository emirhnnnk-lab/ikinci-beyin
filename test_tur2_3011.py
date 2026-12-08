"""Merkez Beyin 2. düzeltme turu testleri (B1, O1..O5, kanca içe aktarma koruması, arama kabul ölçütü, limit satırı).

Yalnız geçici klasör/db üstünde çalışır. Hiçbir gerçek dosyaya dokunmaz.
Arama kabul testi, yedek db kopyası + VERI-PLAN.json varsa çalışır (yoksa atlanır).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

BU = os.path.dirname(os.path.abspath(__file__))
if BU not in sys.path:
    sys.path.insert(0, BU)

import db  # noqa: E402
import kanca  # noqa: E402
import senkron  # noqa: E402

import test_yollari  # noqa: E402

# N1: klasör adından bağımsız (kurulum klasörü ya da geçici kopya + MERKEZ_TEST_KAYNAK_KOK)
MERKEZ_BEYIN = test_yollari.merkez_beyin_kok() or BU
CALISMA = test_yollari.calisma_kok() or BU
ENV_ANAHTARLARI = ("MERKEZ_BEYIN_DB", "MERKEZ_KANCA_LOG", "MERKEZ_YEDEK_DIS", "MERKEZ_SENKRON", "MERKEZ_CALISMA_KOK",
                   "MERKEZ_HAFIZA_KLASORU", "MERKEZ_BEYIN_KUR")


def _bugun(delta: int = 0) -> str:
    return (datetime.now(db.ISTANBUL_TZ) + timedelta(days=delta)).date().isoformat()


def _dokun(yol: str) -> None:
    st = os.stat(yol)
    os.utime(yol, (st.st_atime + 3, st.st_mtime + 3))


class _Taban(unittest.TestCase):
    def setUp(self) -> None:
        self._eski_env = {k: os.environ.get(k) for k in ENV_ANAHTARLARI}
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.dizin = self._tmp.name
        self.db_yolu = os.path.join(self.dizin, "t2.db")
        os.environ["MERKEZ_BEYIN_DB"] = self.db_yolu
        os.environ["MERKEZ_KANCA_LOG"] = os.path.join(self.dizin, "kanca.log")
        os.environ["MERKEZ_YEDEK_DIS"] = os.path.join(self.dizin, "yedek-dis")
        os.environ["MERKEZ_SENKRON"] = "0"
        for k in ("MERKEZ_CALISMA_KOK", "MERKEZ_HAFIZA_KLASORU", "MERKEZ_BEYIN_KUR"):
            os.environ.pop(k, None)

    def tearDown(self) -> None:
        for k, v in self._eski_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def yaz(self, anahtar: str, icerik: str, konu: str = "genel", **kw) -> dict:
        kw.setdefault("yeni_konu", True)
        return db.hafiza_yaz(anahtar=anahtar, kategori="karar", icerik=icerik, konu=konu, db_path=self.db_yolu, **kw)

    def sorgula(self, sql: str, params: tuple = ()):
        c = db.baglan(self.db_yolu)
        try:
            return c.execute(sql, params).fetchall()
        finally:
            c.close()

    def alt_surec_env(self, **ek) -> dict:
        env = os.environ.copy()
        env.update({k: v for k, v in ek.items() if v is not None})
        for k, v in ek.items():
            if v is None:
                env.pop(k, None)
        return env


class TestB1KararlarKuyrugu(_Taban):
    def _kok(self) -> tuple[str, str]:
        kok = os.path.join(self.dizin, "kok")
        os.makedirs(kok)
        return kok, os.path.join(kok, "KARARLAR.md")


    def test_02_her_bolum_izlenir_gecersiz_ve_sorulacak_bolumleri_dahil(self) -> None:
        kok, k = self._kok()
        with open(k, "w", encoding="utf-8") as f:
            f.write(
                "# KARARLAR\n\n## 1. Geçerli kararlar\n- Birinci geçerli karar satırı metni\n\n"
                "## Geçersiz kılınanlar\n| Eski geçersiz karar satırı birinci | GEÇERSİZ |\n|---|---|\n\n"
                "## kullanıcıya sorulacak çelişkiler\n- Eski çelişki sorusu birinci satır\n"
            )
        senkron.senkronla(kaynak_kok=kok, db_path=self.db_yolu)
        with open(k, "a", encoding="utf-8") as f:
            f.write("(oto-katip 01.01) Yeni otomatik kayıt satırı kuyruğa düşer\n- [BAYAT] bayat etiketli ama yeni satır\n")
            f.write("| Geçersiz bölüme eklenen yeni satır ikinci | GEÇERSİZ |\n")
        _dokun(k)
        s = senkron.senkronla(kaynak_kok=kok, db_path=self.db_yolu)
        self.assertEqual(s["islenmemis_eklenen"], 3)
        # kısa satır, boş satır, başlık, tablo ayırıcı atlanır
        with open(k, "a", encoding="utf-8") as f:
            f.write("\nKısa\n|---|---|\n## Yeni başlık satırı atlanır\n")
        _dokun(k)
        self.assertEqual(senkron.senkronla(kaynak_kok=kok, db_path=self.db_yolu)["islenmemis_eklenen"], 0)

    def test_03_eski_v2_durum_yeniden_muhurlenir_kuyruga_bosalmaz(self) -> None:
        kok, k = self._kok()
        with open(k, "w", encoding="utf-8") as f:
            f.write("# K\n- Eski satır bir: bölüm süzgeçli dönemden kalma\n- Eski satır iki: ikinci satır burada\n")
        senkron.senkronla(kaynak_kok=kok, db_path=self.db_yolu)
        # tur1 sürümünün bıraktığı v2 durumunu benzet (yalnız bir satır "görülmüş")
        c = db.baglan(self.db_yolu)
        try:
            c.execute(
                "UPDATE senkron_durumu SET anahtarlar_json = ? WHERE dosya_rel = 'KARARLAR.md'",
                (json.dumps({"v": 2, "karmalar": ["md.kararlar.00000000"]}),),
            )
        finally:
            c.close()
        # dosya DEĞİŞMEDEN bile ilk senkron yeniden mühürler (kuyruğa 0)
        s = senkron.senkronla(kaynak_kok=kok, db_path=self.db_yolu)
        self.assertEqual(s["islenmemis_eklenen"], 0)
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM islenmemis")[0]["n"], 0)
        with open(k, "a", encoding="utf-8") as f:
            f.write("- Gerçekten yeni satır buraya eklendi\n")
        _dokun(k)
        self.assertEqual(senkron.senkronla(kaynak_kok=kok, db_path=self.db_yolu)["islenmemis_eklenen"], 1)


class TestO1Goc(_Taban):
    def test_01_yarim_goc_tekrarlaninca_md_ve_not_satirlari_belge_kalir(self) -> None:
        yol = os.path.join(self.dizin, "eski.db")
        c = db.baglan(yol)
        try:
            for anahtar, kategori, icerik in (
                ("md.varliklar.abcd1234", "md_senkron", "Varlık satırı bir"),
                ("not.bir-not", "md_senkron", "Not aynası bir"),
                ("profil.kimlik", "profil", "Elle yazılmış kayıt"),
            ):
                c.execute(
                    "INSERT INTO hafiza (anahtar, kategori, icerik, kaynak_model, katman, konu, guncelleme_zamani) VALUES (?, ?, ?, 'sistem', 'kayit', 'x', '2026-11-01T00:00:00+03:00')",
                    (anahtar, kategori, icerik),
                )
            # önceki göç ALTER'ı yaptı ama katman UPDATE'inden ÖNCE öldürüldü: sütun var (hepsi 'kayit'), user_version eski
            c.execute("PRAGMA user_version = 0")
        finally:
            c.close()
        db._HAZIR_DBLER.discard(os.path.abspath(yol))  # yeni süreç gibi
        conn = db.baglan(yol)  # göç tekrarlanır
        try:
            d = {r["anahtar"]: r["katman"] for r in conn.execute("SELECT anahtar, katman FROM hafiza")}
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.SEMA_SURUMU)
        finally:
            conn.close()
        self.assertEqual(d["md.varliklar.abcd1234"], "belge")
        self.assertEqual(d["not.bir-not"], "belge")
        self.assertEqual(d["profil.kimlik"], "kayit")


class TestO2Tarih(_Taban):
    def test_01_tarih_bicimi_ve_gecmis_tarih(self) -> None:
        yarin = _bugun(1)
        for kotu in ("20261201", "1.12.2026", "yarın", "2026-13-01", "2026/12/01", "2026-12"):
            r = self.yaz("t.kotu", "Süreli test kaydı", konu="t", gecerlilik_bitis=kotu)
            self.assertEqual(r["durum"], "tarih_bicimi", kotu)
        r = self.yaz("t.gecmis", "Geçmiş tarihli kayıt", konu="t", gecerlilik_bitis=_bugun(-1))
        self.assertEqual(r["durum"], "gecmis_tarih")
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM hafiza")[0]["n"], 0)
        # biçim zorla ile de geçmez; geçmiş tarih zorla ile geçer
        self.assertEqual(self.yaz("t.z1", "Zorla biçim", konu="t", gecerlilik_bitis="20261201", zorla=True)["durum"], "tarih_bicimi")
        self.assertEqual(self.yaz("t.z2", "Zorla geçmiş", konu="t", gecerlilik_bitis=_bugun(-1), zorla=True)["durum"], "eklendi")
        # kabul edilenler: YYYY-MM-DD ve tam ISO damga (bugün dahil)
        self.assertEqual(self.yaz("t.ok1", "Yarın biten kayıt", konu="t", gecerlilik_bitis=yarin)["durum"], "eklendi")
        self.assertEqual(
            self.yaz("t.ok2", "ISO damgalı kayıt", konu="t", yeni_konu=False, kalsin=["t.ok1"], gecerlilik_bitis=yarin + "T10:00:00+03:00")["durum"],
            "eklendi",
        )
        self.assertEqual(
            self.yaz("t.ok3", "Bugün biten kayıt", konu="t", yeni_konu=False, kalsin=["t.ok1", "t.ok2"], gecerlilik_bitis=_bugun(0))["durum"],
            "eklendi",
        )
        self.assertTrue(db._tarih_gecerli_mi("2026-12-01"))
        self.assertTrue(db._tarih_gecerli_mi("2026-12-01T10:30:00+03:00"))
        self.assertFalse(db._tarih_gecerli_mi("20261201"))


class TestO3Rol(unittest.TestCase):
    def test_01_rol_yalniz_istemin_basinda(self) -> None:
        self.assertEqual(kanca._rol_belirle("Background (from the session that started this one) iş yap"), "isci")
        self.assertEqual(kanca._rol_belirle("SESSİZ İŞÇİ. Türkçe. Ara anlatım yok. GÖREV: kod yaz"), "isci")
        # etiket blokları (system-reminder) önde olsa da işçi brifi işçi sayılır
        self.assertEqual(kanca._rol_belirle("<system-reminder>\nKurallar...\n</system-reminder>\nSESSİZ İŞÇİ. GÖREV: x"), "isci")
        # metnin ortasında / şef cümlesinde "sessiz işçi" şefi işçi YAPMAZ
        self.assertEqual(kanca._rol_belirle("Kanka bugün sessiz işçi kuralını konuşalım, nasıl çalışıyor bir bakalım"), "sef")
        uzun = "Günaydın, " + "uzun bir şef istemi yazıyorum. " * 12 + "Bu arada SESSİZ İŞÇİ brifini sonra yazarız."
        self.assertGreater(uzun.index("SESSİZ İŞÇİ"), 200)
        self.assertEqual(kanca._rol_belirle(uzun), "sef")
        self.assertEqual(kanca._rol_belirle("Selam, durum nedir"), "sef")


class TestO4DbYok(_Taban):
    def test_01_baglan_db_yoksa_kurmaz_acik_izinle_kurar(self) -> None:
        os.environ.pop("MERKEZ_BEYIN_DB", None)
        eksik = os.path.join(self.dizin, "yok", "beyin.db")
        # yol varsayılan çözülürse (argümansız, ortam değişkeni yok): KURMAZ, açık hata
        ozel = os.path.join(self.dizin, "varsayilan.db")
        eski = db._db_yolunu_coz
        db._db_yolunu_coz = lambda p=None: ozel if p is None else p
        try:
            with self.assertRaises(db.BeyinDbYok) as cm:
                db.baglan()
            self.assertIn("merkez beyin veritabanı bulunamadı", str(cm.exception))
            self.assertIn("varsayilan.db", str(cm.exception))
            self.assertFalse(os.path.exists(ozel))
            # açık bayrak: kur=True ya da MERKEZ_BEYIN_KUR=1 kurar
            db.baglan(kur=True).close()
            self.assertTrue(os.path.isfile(ozel))
            os.remove(ozel)
            os.environ["MERKEZ_BEYIN_KUR"] = "1"
            db.baglan().close()
            self.assertTrue(os.path.isfile(ozel))
        finally:
            db._db_yolunu_coz = eski
        # açık db_path verilmişse (testler, betikler, --db) mevcut davranış: kurulur
        db.baglan(eksik).close()
        self.assertTrue(os.path.isfile(eksik))

    def test_02_uzun_yasayan_surec_dosya_silinince_bos_beyin_kurmaz(self) -> None:
        os.environ.pop("MERKEZ_BEYIN_DB", None)
        ozel = os.path.join(self.dizin, "canli.db")
        eski = db._db_yolunu_coz
        db._db_yolunu_coz = lambda p=None: ozel if p is None else p
        try:
            db.baglan(kur=True).close()
            db.baglan().close()  # dosya var: normal
            db._HAZIR_DBLER.add(os.path.abspath(ozel))
            for ek in ("", "-wal", "-shm"):
                if os.path.exists(ozel + ek):
                    os.remove(ozel + ek)
            with self.assertRaises(db.BeyinDbYok):
                db.baglan()
            self.assertFalse(os.path.exists(ozel))
        finally:
            db._db_yolunu_coz = eski

    def test_03_kanca_db_yoksa_tek_satir_uyari_cikis_0_ve_mcp_acik_hata(self) -> None:
        # kanca.py + db.py kopyası: yanında beyin.db YOK, MERKEZ_BEYIN_DB verilmemiş
        klasor = os.path.join(self.dizin, "kopya")
        os.makedirs(klasor)
        for ad in ("kanca.py", "db.py", "mcp_beyin.py", "senkron.py", "yedek.py", "yollar.py"):
            shutil.copyfile(os.path.join(BU, ad), os.path.join(klasor, ad))
        env = self.alt_surec_env(MERKEZ_BEYIN_DB=None, MERKEZ_BEYIN_KUR=None, MERKEZ_KANCA_LOG=os.path.join(self.dizin, "k.log"))
        r = subprocess.run(
            [sys.executable, "-X", "utf8", os.path.join(klasor, "kanca.py")],
            input=json.dumps({"session_id": "s1", "prompt": "merhaba"}), capture_output=True, text=True, encoding="utf-8", env=env, timeout=30,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        ek = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("merkez beyin veritabanı bulunamadı:", ek)
        self.assertEqual(len(ek.strip().splitlines()), 1)
        self.assertFalse(os.path.exists(os.path.join(klasor, "beyin.db")))
        # MCP: araç çağrısı açık hata (isError), db kurulmaz; sunucu ayakta kalır
        giris = "\n".join(
            json.dumps(x) for x in (
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "hafiza_ara", "arguments": {"sorgu": "x"}}},
                {"jsonrpc": "2.0", "id": 3, "method": "ping"},
            )
        ) + "\n"
        r = subprocess.run([sys.executable, "-X", "utf8", os.path.join(klasor, "mcp_beyin.py")], input=giris, capture_output=True,
                           text=True, encoding="utf-8", env=env, timeout=30)
        yanit = [json.loads(s) for s in r.stdout.splitlines() if s.strip()]
        self.assertEqual(len(yanit), 3)
        self.assertTrue(yanit[1]["result"]["isError"])
        self.assertIn("merkez beyin veritabanı bulunamadı", yanit[1]["result"]["content"][0]["text"])
        self.assertFalse(os.path.exists(os.path.join(klasor, "beyin.db")))


class TestO5ve7(_Taban):
    def test_01_tasnifsiz_en_yeni_basta_ve_brif_tek_dolan_satiri(self) -> None:
        for i in range(12):
            db.hafiza_yaz(anahtar=f"eski.{i:02d}", kategori="karar", icerik=f"Konusuz kayıt numara {i}", zorla=True, db_path=self.db_yolu)
        liste = db.tasnifsiz_listele(db_path=self.db_yolu)
        self.assertEqual(liste[0], "eski.11")
        self.assertEqual(liste[-1], "eski.00")
        # süresi dolup arşive inen karar satırı brifte TEK kez
        self.yaz("kota.biten", "Kota kuralı", konu="kota", zorla=True, gecerlilik_bitis=_bugun(-1))
        db.suresi_dolanlari_arsivle(db_path=self.db_yolu)
        brif = db.beyin_durum_ozeti(db_path=self.db_yolu)
        self.assertEqual(brif.count("süresi dolup arşive inen karar"), 1)
        self.assertIn("eski.11", brif)
        self.assertNotIn("eski.00", brif.split("tasnifsiz):")[1].split("\n")[0])

    def test_02_kanca_ice_aktarma_basarisiz_cikis_0_ve_bos_json(self) -> None:
        klasor = os.path.join(self.dizin, "yarim")
        os.makedirs(klasor)
        shutil.copyfile(os.path.join(BU, "kanca.py"), os.path.join(klasor, "kanca.py"))
        with open(os.path.join(klasor, "db.py"), "w", encoding="utf-8") as f:
            f.write("def baglan(:\n    yarim kopyalanmış dosya\n")
        r = subprocess.run(
            [sys.executable, "-X", "utf8", os.path.join(klasor, "kanca.py")],
            input=json.dumps({"session_id": "s1", "prompt": "merhaba"}), capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        # TUR4 (Y2): `{}` yerine geçerli JSON içinde kısa uyarı bağlamı (10 dk'da bir)
        self.assertIn("MERKEZ BEYİN ÇALIŞMIYOR", json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])
        # içe aktarma sırasında NameError (geçerli ama yarım kesik dosya) da aynı
        with open(os.path.join(klasor, "db.py"), "w", encoding="utf-8") as f:
            f.write("import yok_boyle_bir_modul\n")
        r = subprocess.run(
            [sys.executable, "-X", "utf8", os.path.join(klasor, "kanca.py")],
            input="{}", capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "{}"))  # TUR4: aynı uyarı 10 dk içinde tekrar basılmaz


class TestLimit(_Taban):
    def _simdi(self, saat: int, dk: int = 0) -> str:
        return f"2026-12-01T{saat:02d}:{dk:02d}:00+03:00"

    def test_01_limit_yaz_tek_satir_arsive_inmez_hukumden_muaf(self) -> None:
        r1 = db.limit_yaz(55.5, 20, "ilk", simdi_iso=self._simdi(10), db_path=self.db_yolu)
        self.assertEqual(r1["durum"], "eklendi")
        satir = self.sorgula("SELECT * FROM hafiza WHERE anahtar = 'limit.son_olcum'")[0]
        self.assertEqual((satir["konu"], satir["katman"]), ("orkestrasyon-model", "kayit"))
        # aynı değer bile olsa zaman güncellenir; eski hâl arşive İNMEZ
        r2 = db.limit_yaz(55.5, 20, "ilk", simdi_iso=self._simdi(11), db_path=self.db_yolu)
        self.assertEqual(r2["durum"], "guncellendi")
        satir = self.sorgula("SELECT * FROM hafiza WHERE anahtar = 'limit.son_olcum'")[0]
        self.assertEqual(json.loads(satir["kanit"])["zaman"], self._simdi(11))
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM hafiza_arsiv")[0]["n"], 0)
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM hafiza WHERE anahtar = 'limit.son_olcum'")[0]["n"], 1)
        # aynı konuya başka karar yazarken limit.son_olcum için hüküm İSTENMEZ
        r = self.yaz("orkestrasyon.test", "Orkestrasyon test kararı birinci", konu="orkestrasyon-model", yeni_konu=False)
        self.assertEqual(r["durum"], "eklendi", r)
        with self.assertRaises(ValueError):
            db.limit_yaz(120, db_path=self.db_yolu)
        with self.assertRaises(ValueError):
            db.limit_yaz("abc", db_path=self.db_yolu)

    def test_02_brif_satiri_kademe_bayat_ve_isci(self) -> None:
        # ölçüm yok -> uyarı
        brif = db.beyin_durum_ozeti(simdi_iso=self._simdi(12), db_path=self.db_yolu)
        self.assertIn("LİMİT: ölçüm yok/eski → get_usage ile bak, limit_yaz ile kaydet", brif)
        db.limit_yaz(72, simdi_iso=self._simdi(10, 30), db_path=self.db_yolu)
        # kademe kaydı yok -> kademe kısmı basılmaz
        brif = db.beyin_durum_ozeti(simdi_iso=self._simdi(12, 30), db_path=self.db_yolu)
        self.assertIn("LİMİT: haftalık %72 (ölçüm 10:30, 2 saat önce)", brif)
        self.assertNotIn("→", [s for s in brif.splitlines() if s.startswith("LİMİT")][0])
        # kademe kaydı (sahte eşik ve metin; gerçek eşik uydurulmadı)
        self.yaz("limit.kademeler", "50|SAHTE-ORTA kademe metni\n90|SAHTE-YUKSEK kademe metni", konu="orkestrasyon-model", yeni_konu=False, zorla=True)
        brif = db.beyin_durum_ozeti(simdi_iso=self._simdi(12, 30), db_path=self.db_yolu)
        satir = [s for s in brif.splitlines() if s.startswith("LİMİT")]
        self.assertEqual(len(satir), 1)
        self.assertEqual(satir[0], "LİMİT: haftalık %72 (ölçüm 10:30, 2 saat önce) → SAHTE-ORTA kademe metni")
        db.limit_yaz(95, simdi_iso=self._simdi(12, 30), db_path=self.db_yolu)
        brif = db.beyin_durum_ozeti(simdi_iso=self._simdi(12, 45), db_path=self.db_yolu)
        self.assertIn("→ SAHTE-YUKSEK kademe metni", brif)
        # 6 saatten eski -> uyarı
        brif = db.beyin_durum_ozeti(simdi_iso=self._simdi(19, 0), db_path=self.db_yolu)
        self.assertIn("LİMİT: ölçüm yok/eski", brif)
        # işçi brifinde limit satırı yok
        isci = db.beyin_durum_ozeti(simdi_iso=self._simdi(12, 45), rol="isci", db_path=self.db_yolu)
        self.assertNotIn("LİMİT", isci)

    def test_03_kanca_sef_ilk_turda_basar_isci_basmaz_canli_senkronda_yayinlanmaz(self) -> None:
        db.limit_yaz(40, simdi_iso=_bugun(0) + "T00:00:01+03:00", db_path=self.db_yolu)
        # kanca "şimdi"yi saat olarak verir: ölçüm bugün 00:00 -> bu testte yalnız şef/işçi ayrımı sınanır
        ham = kanca.calistir({"session_id": "L-sef", "prompt": "merhaba durum"}, simdi_iso=_bugun(0) + "T02:00:00+03:00", db_path=self.db_yolu)[0]
        self.assertIn("LİMİT: haftalık %40", ham)
        isci = kanca.calistir({"session_id": "L-isci", "prompt": "SESSİZ İŞÇİ. görev"}, simdi_iso=_bugun(0) + "T02:00:00+03:00", db_path=self.db_yolu)[0]
        self.assertNotIn("LİMİT", isci)
        # başka oturum limit yazdı: şefin sonraki turunda "Hafıza Güncellendi" satırı çıkmaz
        db.limit_yaz(41, simdi_iso=_bugun(0) + "T02:05:00+03:00", db_path=self.db_yolu)
        sonraki = kanca.calistir({"session_id": "L-sef", "prompt": "devam edelim"}, simdi_iso=_bugun(0) + "T02:10:00+03:00", db_path=self.db_yolu)[0]
        self.assertNotIn("limit.son_olcum", sonraki)

    def test_04_mcp_limit_yaz_araci(self) -> None:
        import mcp_beyin

        r = mcp_beyin.cagri("limit_yaz", {"yuzde_haftalik": 33, "yuzde_5saat": 10, "not": "mcp testi"})
        self.assertEqual(r["durum"], "eklendi")
        kanit = json.loads(self.sorgula("SELECT kanit FROM hafiza WHERE anahtar = 'limit.son_olcum'")[0]["kanit"])
        self.assertEqual((kanit["haftalik"], kanit["bes_saat"], kanit["not"]), (33.0, 10.0, "mcp testi"))
        with self.assertRaises(ValueError):
            mcp_beyin.cagri("limit_yaz", {})
        self.assertIn("limit_yaz", {t["name"] for t in mcp_beyin.TOOLS})




if __name__ == "__main__":
    unittest.main()
