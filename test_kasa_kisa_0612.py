"""Kasa notları kısa görünüm testleri: satır sınırı, kesme, '+N' satırı, beyin verisi değişmez."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db  # noqa: E402
import kasa_kopru as kk  # noqa: E402

BUGUN = "2026-12-06"


def _ekle(conn, anahtar, kategori, icerik, zaman, konu="", bitis=""):
    conn.execute(
        "INSERT INTO hafiza (anahtar, kategori, icerik, kaynak_model, guncelleme_zamani, konu, gecerlilik_bitis, katman) "
        "VALUES (?, ?, ?, 'test', ?, ?, ?, 'kayit')",
        (anahtar, kategori, icerik, zaman, konu, bitis),
    )
    conn.commit()


def _satir_say(metin: str) -> int:
    return len(metin.rstrip("\n").split("\n"))


class KasaKisaTest(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.conn = db.baglan(os.path.join(self.t.name, "t.db"))

    def tearDown(self):
        self.conn.close()
        self.t.cleanup()

    def _tam(self, ad):
        return kk._tam_metin(kk.ayna_notlari(self.conn, BUGUN)[ad], "06.12.2026 10:00")

    def test_sinirlar_sabit(self):
        self.assertEqual(kk.NOT_SATIR_SINIRI, 40)
        self.assertEqual(kk.SON_GUN, 14)
        self.assertEqual(kk.KISA_METIN, 160)

    def test_satir_siniri_ve_arti_n(self):
        for i in range(70):
            _ekle(self.conn, f"karar.{i:02d}", "karar", f"karar metni {i}", f"2026-12-0{1 + i % 5}T10:00:00")
        m = self._tam("Kararlar.md")
        self.assertLessEqual(_satir_say(m), kk.NOT_SATIR_SINIRI)
        self.assertIn("+", m.split("\n")[-2])
        self.assertTrue(m.rstrip("\n").endswith("kayıt beyinde"))
        sayi = int(m.rstrip("\n").split("\n")[-1].split()[0].lstrip("+"))
        gorunen = m.count("- **karar.")
        self.assertEqual(gorunen + sayi, 70)

    def test_eski_kayit_girmez_ama_arti_n_sayar_gecerli_girer(self):
        _ekle(self.conn, "karar.eski", "karar", "çok eski", "2026-10-01T10:00:00")
        _ekle(self.conn, "karar.suresi", "karar", "süreli geçerli", "2026-10-01T10:00:00", bitis="2027-01-01")
        _ekle(self.conn, "karar.yeni", "karar", "yeni kayıt", "2026-12-05T10:00:00")
        m = self._tam("Kararlar.md")
        self.assertNotIn("karar.eski", m)
        self.assertIn("karar.suresi", m)
        self.assertIn("karar.yeni", m)
        self.assertTrue(m.rstrip("\n").endswith("+1 kayıt beyinde"))

    def test_uzun_metin_160da_kesilir_tek_satir(self):
        _ekle(self.conn, "karar.uzun", "karar", ("kelime " * 200) + "\n\nikinci paragraf", "2026-12-05T10:00:00")
        m = self._tam("Kararlar.md")
        satir = [s for s in m.split("\n") if s.startswith("- **karar.uzun**")]
        self.assertEqual(len(satir), 1)
        self.assertTrue(satir[0].endswith("..."))
        self.assertNotIn("ikinci paragraf", m)
        self.assertLessEqual(len(satir[0].split("): ", 1)[1]), kk.KISA_METIN + 3)

    def test_sigan_notta_arti_n_yok(self):
        _ekle(self.conn, "karar.a", "karar", "kısa", "2026-12-05T10:00:00")
        self.assertNotIn("beyinde", self._tam("Kararlar.md"))

    def test_is_notu_sinir_ve_arti_n(self):
        for i in range(60):
            self.conn.execute(
                "INSERT INTO is_kuyrugu (kulvar, baslik, brif, atanan_rol, denetci_rol, oncelik, durum, olusturma_zamani, guncelleme_zamani) "
                "VALUES ('sistem', ?, ?, 'isci', 'denetci', 2, 'sirada', '2026-12-05T10:00:00', '2026-12-05T10:00:00')",
                (f"iş {i}", "brif " * 80),
            )
        self.conn.commit()
        m = self._tam("Açık işler.md")
        self.assertLessEqual(_satir_say(m), kk.NOT_SATIR_SINIRI)
        son = m.rstrip("\n").split("\n")[-1]
        self.assertTrue(son.endswith("iş beyinde"))
        self.assertEqual(m.count("- [sistem]") + int(son.split()[0].lstrip("+")), 60)

    def test_veri_degismez(self):
        for i in range(60):
            _ekle(self.conn, f"karar.{i:02d}", "karar", "x" * 500, "2026-12-05T10:00:00")
        once = self.conn.execute("SELECT anahtar, icerik, guncelleme_zamani FROM hafiza ORDER BY anahtar").fetchall()
        once = [tuple(r) for r in once]
        kasa = os.path.join(self.t.name, "kasa")
        os.makedirs(kasa)
        kk.ayna_yaz(self.conn, kasa)
        sonra = [tuple(r) for r in self.conn.execute(
            "SELECT anahtar, icerik, guncelleme_zamani FROM hafiza ORDER BY anahtar").fetchall()]
        self.assertEqual(once, sonra)
        self.assertEqual(len(sonra), 60)
        self.assertEqual(len(sonra[0][1]), 500)




class KasaSon7GizliTest(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.conn = db.baglan(os.path.join(self.t.name, "t.db"))

    def tearDown(self):
        self.conn.close()
        self.t.cleanup()

    def _is(self, baslik, zaman, brif="b"):
        self.conn.execute(
            "INSERT INTO is_kuyrugu (kulvar, baslik, brif, atanan_rol, denetci_rol, oncelik, durum, olusturma_zamani, "
            "guncelleme_zamani) VALUES ('sistem', ?, ?, 'isci', 'denetci', 2, 'sirada', ?, ?)",
            (baslik, brif, zaman, zaman),
        )
        self.conn.commit()

    def test_yedi_not_ve_son7_icerik(self):
        notlar = kk.ayna_notlari(self.conn, BUGUN)
        self.assertEqual(len(notlar), 7)
        _ekle(self.conn, "karar.yeni", "karar", "yeni", "2026-12-05T14:30:00", "konu1")
        _ekle(self.conn, "karar.eski", "karar", "eski", "2026-11-20T14:30:00")
        self._is("is yeni", "2026-12-06T09:05:00")
        m = kk.ayna_notlari(self.conn, BUGUN)["Son 7 gün.md"]
        self.assertIn("05.12 14:30 [karar/konu1] karar.yeni", m)
        self.assertIn("06.12 09:05 [is/sistem] #1 is yeni", m)
        self.assertNotIn("karar.eski", m)
        self.assertLess(m.index("06.12 09:05"), m.index("05.12 14:30"))  # yeniden eskiye

    def test_son7_60_satir_arti_n_ve_kesme(self):
        for i in range(75):
            _ekle(self.conn, f"k.{i:02d}", "karar", "u" * 400, f"2026-12-05T10:{i % 60:02d}:00")
        m = kk.ayna_notlari(self.conn, BUGUN)["Son 7 gün.md"]
        govde = [s for s in m.split("\n")[2:] if s]
        self.assertLessEqual(len(govde), kk.SON7_SATIR)
        self.assertEqual(govde[-1], "+16 kayıt beyinde")
        self.assertTrue(all(s.endswith("...") for s in govde[:-1]))

    def test_gizlenen_sayilir_icerik_gorunmez(self):
        _ekle(self.conn, "profil.ok", "profil", "normal", "2026-12-05T10:00:00")
        _ekle(self.conn, "profil.gizli", "profil", "sunucu 192.168.1.10 ssh", "2026-12-05T11:00:00")
        _ekle(self.conn, "karar.gizli", "karar", "ip 10.0.0.1", "2026-12-05T11:00:00")
        notlar = kk.ayna_notlari(self.conn, BUGUN)
        self.assertTrue(notlar["Profil ve para.md"].rstrip().endswith("+1 gizlendi"))
        self.assertTrue(notlar["Kararlar.md"].rstrip().endswith("+1 gizlendi"))
        self.assertTrue(notlar["Son 7 gün.md"].rstrip().endswith("+2 gizlendi"))
        for m in notlar.values():
            self.assertNotIn("192.168", m)
            self.assertNotIn("10.0.0.1", m)
        self.assertNotIn("gizlendi", notlar["Kurallar.md"])

    def test_gizli_is_briifi_sayilir(self):
        self._is("is a", "2026-12-06T09:00:00", "ssh 1.2.3.4")
        m = kk.ayna_notlari(self.conn, BUGUN)["Açık işler.md"]
        self.assertTrue(m.rstrip().endswith("+1 gizlendi"))
        self.assertNotIn("1.2.3.4", m)

    def test_son7_tam_yedi_gun(self):
        self._is("sinirda", "2026-11-30T09:00:00")  # bugun dahil 7. gun
        self._is("disarda", "2026-11-29T23:59:00")  # 8. gun
        m = kk.ayna_notlari(self.conn, BUGUN)["Son 7 gün.md"]
        self.assertIn("sinirda", m)
        self.assertNotIn("disarda", m)

    def test_acik_isler_konusulacak_gorunur(self):
        self.conn.execute(
            "INSERT INTO is_kuyrugu (kulvar, baslik, brif, atanan_rol, denetci_rol, oncelik, durum, olusturma_zamani, guncelleme_zamani) "
            "VALUES ('para', 'konusulacak is', 'b', 'sef', 'denetci', 2, 'konusulacak', '2026-12-05T10:00:00', '2026-12-05T10:00:00')")
        self.conn.commit()
        m = kk.ayna_notlari(self.conn, BUGUN)["Açık işler.md"]
        self.assertIn("## Konuşulacak (1)", m)
        self.assertIn("konusulacak is", m)
        self.assertNotIn("beyinde", m)  # sessizce dusmez, +N de degil

    def test_acik_isler_gizli_baslik_gosterilmez(self):
        self._is("ssh sunucu 10.1.2.3 kur", "2026-12-06T09:00:00")
        self._is("normal is", "2026-12-06T09:00:00")
        m = kk.ayna_notlari(self.conn, BUGUN)["Açık işler.md"]
        self.assertNotIn("10.1.2.3", m)
        self.assertIn("normal is", m)
        self.assertTrue(m.rstrip().endswith("+1 gizlendi"))

    def test_acik_isler_yalniz_gizli_baslik(self):
        self._is("ip 10.9.9.9", "2026-12-06T09:00:00")
        m = kk.ayna_notlari(self.conn, BUGUN)["Açık işler.md"]
        self.assertNotIn("10.9.9.9", m)
        self.assertIn("+1 gizlendi", m)


if __name__ == "__main__":
    unittest.main()
