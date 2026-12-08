"""Yılsız vade en yakın yıl, şema göçü geri alma (yarıda kesilen göç hiçbir şey bırakmaz), kanca konuşulacak izolasyonu."""
import datetime
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db  # noqa: E402
import sira  # noqa: E402


class VadeYilDonumuTest(unittest.TestCase):
    def d(self, baslik, bugun):
        return sira.vade_gunu(baslik, bugun)

    def test_aralikta_ocak_gelecek_yil(self):
        r = self.d("[vade: 05.01] x", datetime.date(2026, 12, 20))
        self.assertEqual(r, datetime.date(2027, 1, 5))
        self.assertGreater(r, datetime.date(2026, 12, 20))  # gelecek: vadesi gelmedi

    def test_ocakta_aralik_gecen_yil(self):
        self.assertEqual(self.d("[vade: 28.12] x", datetime.date(2027, 1, 3)), datetime.date(2026, 12, 28))

    def test_ayni_yil_yakin_gecmis_ve_gelecek(self):
        self.assertEqual(self.d("[vade: 05.12] x", datetime.date(2026, 12, 6)), datetime.date(2026, 12, 5))
        self.assertEqual(self.d("[vade: 20.12] x", datetime.date(2026, 12, 6)), datetime.date(2026, 12, 20))

    def test_gecersiz_ve_vadesiz(self):
        self.assertIsNone(self.d("[vade: 31.02] x", datetime.date(2026, 12, 6)))
        self.assertIsNone(self.d("vadesiz", datetime.date(2026, 12, 6)))

    def test_artik_gun(self):
        self.assertEqual(self.d("[vade: 29.02] x", datetime.date(2027, 12, 20)), datetime.date(2028, 2, 29))

    def test_yazim_tarihine_gore_coz(self):
        D = datetime.date
        # eski iki ornek hala dogru
        self.assertEqual(sira.vade_gunu("[vade: 05.01] x", D(2026, 12, 20), D(2026, 12, 20)), D(2027, 1, 5))
        self.assertEqual(sira.vade_gunu("[vade: 28.12] x", D(2027, 1, 3), D(2027, 1, 3)), D(2026, 12, 28))
        # 7 ay gecikmis vade gelecek yila kaymaz, gecikmis kalir
        self.assertEqual(sira.vade_gunu("[vade: 05.05] x", D(2026, 12, 6), D(2026, 5, 1)), D(2026, 5, 5))
        # yazim yoksa bugune gore (eski davranis)
        self.assertEqual(sira.vade_gunu("[vade: 05.05] x", D(2026, 12, 6)), D(2027, 5, 5))

    def _satir(self, baslik, olusturma, simdi="2026-12-06T12:00:00+03:00"):
        t = tempfile.TemporaryDirectory()
        try:
            yol = os.path.join(t.name, "t.db")
            r = db.is_ekle_veya_guncelle(kulvar="para", baslik=baslik, durum="konusulacak", atanan_rol="sef", db_path=yol)
            c = db.baglan(yol)
            try:
                if olusturma is not None:
                    c.execute("UPDATE is_kuyrugu SET olusturma_zamani = ? WHERE id = ?", (olusturma, r["id"]))
                    c.commit()
                return sira.konusulacak_satiri(c, simdi)
            finally:
                c.close()
        finally:
            t.cleanup()

    def test_yazimdan_sonraki_ilk_tarih_ve_30_gun_istisnasi(self):
        D = datetime.date
        self.assertEqual(sira.vade_gunu("[vade: 10.07] x", D(2026, 12, 6), D(2026, 12, 6)), D(2027, 7, 10))
        self.assertEqual(sira.vade_gunu("[vade: 05.01] x", D(2026, 12, 20), D(2026, 12, 20)), D(2027, 1, 5))
        self.assertEqual(sira.vade_gunu("[vade: 28.12] x", D(2027, 1, 3), D(2027, 1, 3)), D(2026, 12, 28))
        self.assertEqual(sira.vade_gunu("[vade: 06.12] x", D(2026, 12, 6), D(2026, 12, 6)), D(2026, 12, 6))

    def test_kart_temmuz_vadesi_aralikta_yazilinca_basilmaz(self):
        self.assertNotIn("vadesi gelen", self._satir("[vade: 10.07] Temmuz", "2026-12-06T09:00:00+03:00"))

    def test_kart_ocakta_yazilan_aralik_hemen_gecikmis(self):
        s = self._satir("[vade: 28.12] Aralik", "2027-01-03T09:00:00+03:00", "2027-01-03T12:00:00+03:00")
        self.assertIn("vadesi gelen", s)
        self.assertIn("Aralik", s)

    def test_kart_vadesi_bugun_basilir(self):
        self.assertIn("vadesi gelen", self._satir("[vade: 06.12] Bugun isi", "2026-12-06T09:00:00+03:00"))

    def test_kart_yedi_ay_gecikmis_vade_gecikmis_kalir(self):
        s = self._satir("[vade: 05.05] Eski is", "2026-05-01T09:00:00+03:00")
        self.assertIn("vadesi gelen", s)
        self.assertIn("Eski is", s)

    def test_kart_aralikta_yazilan_ocak_gelmedi(self):
        self.assertNotIn("vadesi gelen", self._satir("[vade: 05.01] Ocak", "2026-12-20T09:00:00+03:00", "2026-12-21T12:00:00+03:00"))

    def test_kart_yazim_zamani_bozuksa_bugune_gore(self):
        self.assertIn("vadesi gelen", self._satir("[vade: 05.12] Dun", "bozuk"))

    def test_kart_satiri_aralikta_ocak_vadesi_gelmedi(self):
        t = tempfile.TemporaryDirectory()
        try:
            yol = os.path.join(t.name, "t.db")
            db.is_ekle_veya_guncelle(kulvar="para", baslik="[vade: 05.01] Ocak isi", durum="konusulacak", atanan_rol="sef", db_path=yol)
            c = db.baglan(yol)
            try:
                s = sira.konusulacak_satiri(c, "2026-12-20T12:00:00+03:00")
            finally:
                c.close()
            self.assertTrue(s.startswith("KONUŞULACAK: 1 madde"), s)
            self.assertNotIn("vadesi gelen", s)
        finally:
            t.cleanup()


class SemaGocGeriAlmaTest(unittest.TestCase):
    def test_yarida_kesilen_goc_geri_alinir(self):
        t = tempfile.TemporaryDirectory()
        try:
            yol = os.path.join(t.name, "eski.db")
            c = sqlite3.connect(yol)
            c.executescript("CREATE TABLE hafiza (id INTEGER PRIMARY KEY, anahtar TEXT, kategori TEXT);"
                            "CREATE TABLE is_kuyrugu (id INTEGER PRIMARY KEY, baslik TEXT);")
            c.close()
            c = sqlite3.connect(yol, isolation_level=None)
            try:
                def patla(conn):
                    conn.execute("ALTER TABLE hafiza ADD COLUMN gecici_sutun TEXT")
                    raise RuntimeError("göç yarıda kesildi")

                with mock.patch.object(db, "_sema_goc_uygula", patla):
                    with self.assertRaises(RuntimeError):
                        db._sema_goc_tx(c)
                self.assertFalse(c.in_transaction)
                self.assertNotIn("gecici_sutun", [r[1] for r in c.execute("PRAGMA table_info(hafiza)")])  # ALTER geri alındı
                self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 0)  # sürüm yükselmedi
                c.execute("BEGIN IMMEDIATE")  # kilit kalmadı, yeni işlem açılabilir
                c.execute("ROLLBACK")
            finally:
                c.close()
        finally:
            t.cleanup()

    def test_goc_tekrar_denenince_tamamlanir(self):
        t = tempfile.TemporaryDirectory()
        try:
            yol = os.path.join(t.name, "t.db")
            c = db.baglan(yol, kur=True)
            c.close()
            c = sqlite3.connect(yol, isolation_level=None)
            try:
                c.execute("PRAGMA user_version = 0")
                db._sema_goc_tx(c)
                self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], db.SEMA_SURUMU)
            finally:
                c.close()
        finally:
            t.cleanup()

    def test_acik_isler_goc_geri_dokunulmamisi_siler(self):
        t = tempfile.TemporaryDirectory()
        try:
            yol = os.path.join(t.name, "t.db")
            md = os.path.join(t.name, "ACIK-ISLER.md")
            with open(md, "w", encoding="utf-8") as f:
                f.write("| I-1 | Birinci is | ben | ACIK | sonra | 01.12 |\n| I-2 | Ikinci is | ben | ACIK | sonra | 02.12 |\n")
            r = sira.goc(md, db_path=yol, uygula=True)
            self.assertEqual(r["eklenen"], 2)
            c = db.baglan(yol)
            try:
                c.execute("UPDATE is_kuyrugu SET guncelleme_zamani = '2026-12-06T10:00:00' WHERE baslik LIKE '[I-2]%'")
                c.commit()
            finally:
                c.close()
            g = sira.goc_geri(db_path=yol)
            self.assertEqual(g["silinen"], 1)
            self.assertEqual(len(g["dokunulmus_kalan"]), 1)
        finally:
            t.cleanup()


class KancaKonusulacakIzolasyonTest(unittest.TestCase):
    def _calistir(self, bozulan):
        import kanca  # noqa: PLC0415

        t = tempfile.TemporaryDirectory()
        try:
            yol = os.path.join(t.name, "t.db")
            db.is_ekle_veya_guncelle(kulvar="sistem", baslik="canli is", durum="sirada", atanan_rol="sef", db_path=yol)
            db.is_ekle_veya_guncelle(kulvar="sistem", baslik="konus is", durum="konusulacak", atanan_rol="sef", db_path=yol)
            conn = db.baglan(yol)
            try:
                with mock.patch.object(sira, bozulan, side_effect=RuntimeError("patla")):
                    return kanca._ben_satirlari(conn, "o1", False, "", "2026-12-06T12:00:00+03:00", True)
            finally:
                conn.close()
        finally:
            t.cleanup()

    def test_satir_patlarsa_konusulacak_basilir(self):
        c = self._calistir("satir")
        self.assertTrue(any(x.startswith("KONUŞULACAK") for x in c), c)

    def test_konusulacak_patlarsa_sira_basilir(self):
        c = self._calistir("konusulacak_satiri")
        self.assertTrue(any(x.startswith("SIRA") for x in c), c)


if __name__ == "__main__":
    unittest.main()
