"""Çekme katmanı testleri (tüm örnek veriler kurgusaldır): sorgu/aktif konu, içerik değişince bastırma, YENİ etiketi, çelişki, kısaltma, Yakala->beyin."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest

MERKEZ_DIR = os.path.dirname(os.path.abspath(__file__))
if MERKEZ_DIR not in sys.path:
    sys.path.insert(0, MERKEZ_DIR)

import cekme  # noqa: E402
import db  # noqa: E402
import kanca  # noqa: E402
import yakala  # noqa: E402


def _yaz(dbp, anahtar, kategori, icerik, konu, oturum="", model="sistem"):
    db.hafiza_yaz(
        anahtar=anahtar, kategori=kategori, icerik=icerik, konu=konu, yeni_konu=True, zorla=True,
        kaynak_model=model, kaynak_oturum_id=oturum, db_path=dbp,
    )


class _Taban(unittest.TestCase):
    def setUp(self):
        self._env = {k: os.environ.get(k) for k in ("MERKEZ_BEYIN_DB", "MERKEZ_KANCA_LOG", "MERKEZ_BEYIN_KUR")}
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.dbp = os.path.join(self._tmp.name, "b.db")
        os.environ["MERKEZ_BEYIN_DB"] = self.dbp
        os.environ["MERKEZ_BEYIN_KUR"] = "1"
        os.environ["MERKEZ_KANCA_LOG"] = os.path.join(self._tmp.name, "k.log")
        db.baglan(self.dbp, kur=True).close()
        _yaz(self.dbp, "kataloga.rapor_limiti", "karar",
             "KatalogA kurgusal rapor limiti aylik 100 adet, okuyucunun hesabindan. Salon raporu hafta sonu icin.", "katalog-a")
        _yaz(self.dbp, "kataloga.takvim", "karar",
             "KatalogA salon takvimi: her gun hafta sonu, rapor baslangici ayin ilk gunu.", "katalog-a")
        _yaz(self.dbp, "kataloga.hesaplar", "hesap_varlik",
             "KatalogA liste hesabi kitap ve raf; guncellemeler telefondan yapilir.", "katalog-a")
        _yaz(self.dbp, "kanal1.ritim", "icerik", "Kanal1 bolumleri kisa ritimli, sert kesme.", "kanal1-icerik")

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def tur(self, sid, mesaj, dk):
        t, _ = kanca.calistir({"session_id": sid, "prompt": mesaj}, simdi_iso=f"2026-12-03T22:{dk:02d}:00", db_path=self.dbp)
        return t


class TestKisaltma(unittest.TestCase):
    def test_sondan_keser_basi_ve_tarih_kalir(self):
        uzun = "BASLIK kararı " + "kelime " * 80 + "SON"
        satir = cekme.kayit_satiri("KONU x", {"anahtar": "a.b", "icerik": uzun, "guncelleme_zamani": "2026-12-03T21:29:45+03:00"})
        self.assertIn("(03.12)", satir)
        self.assertIn("BASLIK kararı", satir)
        self.assertNotIn("SON", satir)
        self.assertTrue(satir.endswith("…"))
        self.assertLessEqual(len(satir), 260)


class TestAktifKonuVeBastirma(_Taban):
    def test_konu_bulunur_ve_en_cok_5_satir(self):
        self.tur("s1", "merhaba bugun ne var", 10)
        t = self.tur("s1", "kataloga salon raporu nasil gidiyor", 11)
        self.assertIn("KONU katalog-a", t)
        self.assertIn("kataloga.rapor_limiti", t)  # karar
        self.assertLessEqual(len([l for l in t.splitlines() if l.strip()]), 5)
        self.assertIn("(", t)

    def test_ayni_icerik_tekrar_basilmaz_degisince_basilir(self):
        self.tur("s2", "merhaba", 10)
        t1 = self.tur("s2", "kataloga salon raporu", 11)
        self.assertIn("kataloga.rapor_limiti", t1)
        t2 = self.tur("s2", "kataloga rapor limiti hakkinda devam", 12)
        self.assertNotIn("KONU katalog-a", t2)
        # icerik degisti (baska oturum)
        _yaz(self.dbp, "kataloga.rapor_limiti", "karar",
             "KatalogA kurgusal rapor limiti aylik 150 adet, okuyucunun hesabindan. Salon raporu hafta sonu icin.",
             "katalog-a", oturum="baska", model="gravity")
        t3 = self.tur("s2", "kataloga rapor limiti hakkinda devam", 13)
        self.assertIn("150 adet", t3)

    def test_baska_oturum_yazisi_YENI_etiketiyle_gorunur_kendi_yazisi_degil(self):
        self.tur("s3", "merhaba", 10)
        _yaz(self.dbp, "genel.not1", "karar", "Baska ortamdan yeni karar metni burada.", "kanal1-icerik", oturum="agy-1", model="gravity")
        _yaz(self.dbp, "genel.not2", "karar", "Bu oturumun kendi yazdigi karar.", "kanal1-icerik", oturum="s3", model="claude")
        t = self.tur("s3", "tamam", 11)
        self.assertIn("YENİ", t)
        self.assertIn("genel.not1", t)
        self.assertNotIn("genel.not2", t)

    def test_alt_ajan_donusu_sorgu_olmaz(self):
        self.tur("s4", "merhaba", 10)
        t = self.tur("s4", "Another Claude session sent a message:\n<agent-message from=\"x\">kataloga rapor limiti</agent-message>", 11)
        self.assertEqual(t, "")

    def test_esit_eslesmede_yeni_tarih_once(self):
        db.baglan(self.dbp).close()
        c = db.baglan(self.dbp)
        _yaz(self.dbp, "ayni.a", "karar", "Zeplin projesi plani kararlastirildi detay.", "zeplin-isi")
        _yaz(self.dbp, "ayni.b", "karar", "Zeplin projesi plani kararlastirildi detay.", "zeplin-isi")
        c.execute("UPDATE hafiza SET guncelleme_zamani='2026-12-01T10:00:00+03:00' WHERE anahtar='ayni.a'")
        c.execute("UPDATE hafiza SET guncelleme_zamani='2026-12-03T10:00:00+03:00' WHERE anahtar='ayni.b'")
        c.close()
        r = db.ilgili_hafiza("zeplin projesi plani", 4, 0.5, 0, None, self.dbp)
        self.assertEqual([x["anahtar"] for x in r][:2], ["ayni.b", "ayni.a"])


class TestCelişki(_Taban):
    def test_ayni_konuda_sayi_celiskisi_ayni_mesajda_basilir_bir_kez(self):
        self.tur("c1", "merhaba", 10)
        _yaz(self.dbp, "kataloga.rapor_limiti_v2", "karar",
             "KatalogA kurgusal rapor limiti aylik 150 adet, salon raporu hafta sonu icin okuyucunun hesabindan.",
             "katalog-a", oturum="baska", model="gravity")
        t = self.tur("c1", "kataloga salon raporu", 11)
        self.assertIn("ÇELİŞKİ:", t)
        self.assertIn("kullanıcıya HEMEN sor", t)
        t2 = self.tur("c1", "kataloga salon raporu devam", 12)
        self.assertNotIn("ÇELİŞKİ:", t2)

    def test_evet_hayir_celiskisi(self):
        a = {"anahtar": "x.a", "konu": "k", "icerik": "Hava raporu sebep dogrulandi, olcum sifir kaldi, istasyon kilitlendi.", "guncelleme_zamani": "2026-12-03T10:00:00+03:00"}
        b = {"anahtar": "x.b", "konu": "k", "icerik": "Hava raporu sebep dogrulanmadi, olcum sifir kaldi, istasyon kilitlendi.", "guncelleme_zamani": "2026-12-01T10:00:00+03:00"}
        self.assertIn("dogrulandi", cekme.kayit_celiskisi(a, b))

    def test_yanlis_alarm_az_farkli_baglamdaki_sayilar(self):
        a = {"anahtar": "x.a", "konu": "k", "icerik": "Aylik rapor limiti kurgusal 100 adet okuyucunun hesabindan; salon raporu.", "guncelleme_zamani": "2026-12-03T10:00:00+03:00"}
        b = {"anahtar": "x.b", "konu": "k", "icerik": "Ornek liste raporunda minimum limit 500 adet; salon raporu kurali.", "guncelleme_zamani": "2026-12-01T10:00:00+03:00"}
        self.assertEqual(cekme.kayit_celiskisi(a, b), "")

    def test_kilitli_karar_ile_kullanici_mesaji_celiskisi(self):
        self.tur("c2", "merhaba", 10)
        t = self.tur("c2", "kataloga kurgusal rapor limiti aylik 200 adet olsun", 11)
        self.assertIn("ÇELİŞKİ:", t)
        self.assertIn("kullanıcının son mesajı", t)
        self.assertIn("kataloga.rapor_limiti", t)


class TestYakalaBeyne(_Taban):
    def test_kart_beyne_duser_tekrar_eklenmez_ve_kanca_gosterir(self):
        yak_kok = os.path.join(self._tmp.name, "yak")
        self.tur("y1", "merhaba", 10)
        r = yakala.yakala_kaydet("hype takim istatistik rapor fikri", hedef_kok=yak_kok, beyne=True, db_yolu=self.dbp)
        self.assertEqual(r["durum"], "kaydedildi")
        self.assertTrue(r["beyin_islenmemis_id"])
        self.assertTrue(os.path.isfile(r["dosya"]))
        t = self.tur("y1", "tamam", 11)
        self.assertIn("Yakala", t)
        self.assertIn("hype takim", t)
        # toplu telafi: ayni kart ikinci kez alinmaz
        a1 = db.yakalananlari_beyne_al(yak_kok, db_path=self.dbp)
        self.assertEqual(a1["alinan"], [])
        self.assertEqual(a1["atlanan"], 1) if a1["atlanan"] else None

    def test_toplu_telafi_eksik_karti_alir(self):
        yak_kok = os.path.join(self._tmp.name, "yak2")
        r = yakala.yakala_kaydet("telafi karti fikri", hedef_kok=yak_kok, beyne=False)
        self.assertIsNone(r["beyin_islenmemis_id"])
        a = db.yakalananlari_beyne_al(yak_kok, db_path=self.dbp)
        self.assertEqual(len(a["alinan"]), 1)
        self.assertEqual(db.yakalananlari_beyne_al(yak_kok, db_path=self.dbp)["alinan"], [])

    def test_gercek_kokte_degilse_beyne_yazmaz(self):
        yak_kok = os.path.join(self._tmp.name, "yak3")
        r = yakala.yakala_kaydet("sadece md", hedef_kok=yak_kok, db_yolu=self.dbp)  # beyne=None + hedef_kok verilmiş
        self.assertIsNone(r["beyin_islenmemis_id"])


if __name__ == "__main__":
    unittest.main()
