# -*- coding: utf-8 -*-
"""raf kolonu göçü: raf OLMAYAN eski/yedekten dönen DB açılınca kolon eklenir, iş ekleme/listeleme çalışır (geçici klasör)."""
import os
import sqlite3
import tempfile
import unittest

import db


class TestRafGocu(unittest.TestCase):
    def _eski_db(self, dizin: str, surum: int) -> str:
        yol = os.path.join(dizin, "eski.db")
        db.baglan(yol, kur=True).close()
        db._HAZIR_DBLER.discard(os.path.abspath(yol))
        c = sqlite3.connect(yol)
        c.execute("ALTER TABLE is_kuyrugu DROP COLUMN raf")
        c.execute("INSERT INTO is_kuyrugu(kulvar,baslik,atanan_rol,denetci_rol,olusturma_zamani,guncelleme_zamani) "
                  "VALUES('para','eski is','sef','opus_denetci','2026-11-01T00:00:00+03:00','2026-11-01T00:00:00+03:00')")
        c.execute(f"PRAGMA user_version = {surum}")
        c.commit()
        self.assertNotIn("raf", {r[1] for r in c.execute("PRAGMA table_info(is_kuyrugu)")})
        c.close()
        return yol

    def _dene(self, surum: int) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            yol = self._eski_db(d, surum)
            r = db.is_ekle_veya_guncelle(kulvar="para", baslik="yeni", raf="müşteri ve satış", db_path=yol)
            self.assertEqual(r["is"]["raf"], "müşteri ve satış")
            r2 = db.is_ekle_veya_guncelle(is_id=1, raf="sistem ve hesaplar", db_path=yol)
            self.assertEqual(r2["is"]["raf"], "sistem ve hesaplar")
            self.assertEqual(len(db.is_listele(raf="müşteri ve satış", db_path=yol)["isler"]), 1)
            with self.assertRaises(ValueError):
                db.is_ekle_veya_guncelle(is_id=1, raf="uydurma raf", db_path=yol)

    def test_surum_3012_raf_yok(self) -> None:
        self._dene(3012)

    def test_surum_eski(self) -> None:
        self._dene(3011)

    def test_raf_zaten_var_surum_3012(self) -> None:
        """Canlı DB'nin durumu: raf kolonu var ama user_version 3012; göç patlamadan geçer, sürüm 3014 olur, değerler korunur."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            yol = os.path.join(d, "canli.db")
            db.baglan(yol, kur=True).close()
            db._HAZIR_DBLER.discard(os.path.abspath(yol))
            c = sqlite3.connect(yol)
            c.execute("INSERT INTO is_kuyrugu(kulvar,baslik,atanan_rol,denetci_rol,olusturma_zamani,guncelleme_zamani,raf) "
                      "VALUES('para','var olan','sef','opus_denetci','2026-11-01T00:00:00+03:00','2026-11-01T00:00:00+03:00','içerik ve video')")
            c.execute("PRAGMA user_version = 3012")
            c.commit()
            self.assertIn("raf", {r[1] for r in c.execute("PRAGMA table_info(is_kuyrugu)")})
            c.close()
            db.baglan(yol).close()
            c = sqlite3.connect(yol)
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], db.SEMA_SURUMU)
            self.assertEqual(db.SEMA_SURUMU, 3014)
            self.assertEqual(c.execute("SELECT raf FROM is_kuyrugu WHERE baslik='var olan'").fetchone()[0], "içerik ve video")
            c.close()
            r = db.is_ekle_veya_guncelle(kulvar="para", baslik="yeni", raf="sistem ve hesaplar", db_path=yol)
            self.assertEqual(r["is"]["raf"], "sistem ve hesaplar")

    def test_surum_yeni_olsa_da_raf_yok_degil(self) -> None:
        self.assertGreaterEqual(db.SEMA_SURUMU, 3013)


if __name__ == "__main__":
    unittest.main()
