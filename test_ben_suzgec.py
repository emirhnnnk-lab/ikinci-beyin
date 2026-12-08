# -*- coding: utf-8 -*-
"""ben.py hassas konu suzgeci testi (canli kod, bellek ici sqlite). python test_ben_suzgec.py"""
import io
import os
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ben  # noqa: E402

TZ = timezone(timedelta(hours=3))


class Suzgec(unittest.TestCase):
    def test_tetikler(self):
        for m in ("ibn haldun kitabı üzerine bir film izledim", "peygamber kıssaları üzerine bir belgesel",
                  "PEYGAMBERİN sözü", "peygamberlerin", "Kur'an'a baktım", "Hz. Ali'nin kılıcı", "ALLAH büyük", "ISLAM tarihi",
                  "dinimiz böyle", "AKP'liler", "doktora gittim ilaç aldım", "birinin ameliyatı var", "sağlığım bozuldu", "depresyondayım",
                  "ehl-i beyt anlatısı", "Erdoğan konuştu"):
            self.assertTrue(ben.hassas_konu(m), m)

    def test_tetiklemez(self):
        for m in ("ali dün geldi", "ali abi aradı", "ali usta yarın gelecek", "sistem sağlığı kontrol et", "sağlık kontrolü yeniden çalıştı",
                  "hook sağlığı iyi", "health check geçti", "eline sağlık güzel olmuş", "kanca sağlıklı çalışıyor", "kuranima baktım",
                  "oğlum bu ne ya", "hadise çıktı", "seçim a mı b mi", "bu parti iş bitti", "dur şimdi bunu yap", "bu adım neden şart olsun", "olum ne yapıyon", "kârım arttı bu ay", "kârımız yüzde 10",
                  "Sevgili müşterimiz merhaba", "satış psikolojisi üzerine reklam", "doktor kliniği için site yapıyoruz", "hastane sektörü müşterisi",
                  "hastasıyım bu işin", "ilahi ya ne bu", "kardeşim bak", "düğün salonu reklamı", "olum kardeşim", "Sevgili müşterimiz, düğün salonu",
                  "doktor ve hastane müşterilerine reklam"):
            self.assertEqual(ben.hassas_konu(m), "", m)

    def test_harf_dayanikliligi(self):
        self.assertEqual(ben.hassas_konu("İNANÇ ve PEYGAMBER"), "inanc")
        self.assertEqual(ben.hassas_konu("peygamberın"), "inanc")  # ı yerine i
        self.assertEqual(ben.hassas_konu("DOKTORA gittim, hastaneye yattım"), "saglik")  # iki zayıf kelime

    def test_haftalik_suzer(self):
        c = sqlite3.connect(":memory:")
        ben.tablolari_kur(c)
        simdi = datetime(2026, 12, 6, 12, 0, tzinfo=TZ)
        z = (simdi - timedelta(days=2)).isoformat(timespec="seconds")
        zz = (simdi - timedelta(days=3)).isoformat(timespec="seconds")
        gizli = ["ibn haldun kitabı üzerine bir film izledim https://example.org/x", "peygamber kıssaları üzerine bir belgesel vardı"]
        acik = ["izledim kanka sahneyi", "harika olmuş kanka güzel olmuş", "kontrol: sistem sağlığı iyi, merak ettim"]
        for i, m in enumerate(gizli + acik):
            ben.sinyal_yaz(c, f"oturum{i}", m, z if i % 2 else zz)
        c.commit()
        cikti = ben.haftalik(c, simdi.isoformat(timespec="seconds"))
        self.assertNotIn("ibn haldun", cikti)
        self.assertNotIn("peygamber", cikti)
        self.assertIn("süzülen: 2", cikti)
        self.assertIn("izledim kanka", cikti)
        self.assertIn("harika olmuş", cikti)
        self.assertIn("sistem sağlığı", cikti)
        self.assertIn("ŞEFE:", cikti)
        self.assertLessEqual(len(cikti.splitlines()), 30)

    def test_komsu_kurali(self):
        dk = ben.sozluk()["komsu_dk"]
        c = sqlite3.connect(":memory:")
        ben.tablolari_kur(c)
        simdi = datetime(2026, 12, 6, 12, 0, tzinfo=TZ)
        t0 = simdi - timedelta(days=1)
        f = lambda dakika: (t0 + timedelta(minutes=dakika)).isoformat(timespec="seconds")  # noqa: E731
        ben.sinyal_yaz(c, "ses1", "peygamber kıssası hakkında izledim", f(0))
        ben.sinyal_yaz(c, "ses1", "izledim ONCE komsu satiri", f(-(dk - 1)))
        ben.sinyal_yaz(c, "ses1", "izledim SONRA komsu satiri", f(dk - 1))
        ben.sinyal_yaz(c, "ses1", "izledim COK UZAK satiri", f(dk + 5))
        ben.sinyal_yaz(c, "ses1", "izledim ZINCIR satiri", f(2 * dk - 2))
        ben.sinyal_yaz(c, "ses2", "izledim BASKA OTURUM satiri", f(1))
        c.commit()
        cikti = ben.haftalik(c, simdi.isoformat(timespec="seconds"))
        for kayip in ("peygamber", "ONCE komsu", "SONRA komsu"):
            self.assertNotIn(kayip, cikti)
        for kalan in ("COK UZAK", "ZINCIR", "BASKA OTURUM"):
            self.assertIn(kalan, cikti)
        self.assertIn("süzülen: 3", cikti)

    def test_zayif_kelime_ve_yeni_kokler(self):
        self.assertEqual(ben.hassas_konu("doktora gittim"), "")  # tek zayıf kelime tetiklemez
        self.assertTrue(ben.hassas_konu("doktora gittim ilaç aldım"))  # güçlü kök yanında
        for m in ("kız arkadaşımla konuştum", "Oruç tuttum", "tarikat meselesi", "cemaat haberi", "şeriat tartışması", "Özgür Özel konuştu",
                  "Kılıçdaroğlu açıklaması", "Mansur Yavaş dedi"):
            self.assertTrue(ben.hassas_konu(m), m)

    def test_alan_sayimi_hassas_baglantiyi_saymaz(self):
        c = sqlite3.connect(":memory:")
        ben.tablolari_kur(c)
        simdi = datetime(2026, 12, 6, 12, 0, tzinfo=TZ)
        for g in (1, 2, 3):
            z = (simdi - timedelta(days=g)).isoformat(timespec="seconds")
            ben.sinyal_yaz(c, f"a{g}", "peygamber hakkında https://gizli-alan.example/x", z)
            ben.sinyal_yaz(c, f"b{g}", "izledim https://acik-alan.example/y", z)
        c.commit()
        cikti = ben.haftalik(c, simdi.isoformat(timespec="seconds"))
        self.assertIn("acik-alan.example (3 gün)", cikti)  # kontrol: süzgeç olmasa gizli alan da burada çıkardı
        self.assertNotIn("gizli-alan", cikti)

    def test_uzun_metinde_300_sonrasi(self):
        c = sqlite3.connect(":memory:")
        ben.tablolari_kur(c)
        simdi = datetime(2026, 12, 6, 12, 0, tzinfo=TZ)
        z = (simdi - timedelta(days=1)).isoformat(timespec="seconds")
        ben.sinyal_yaz(c, "u1", "izledim UZUNMESAJ " + "doldurma " * 60 + "peygamber", z)  # hassas kelime 300. karakterden sonra
        c.commit()
        self.assertNotIn("UZUNMESAJ", ben.haftalik(c, simdi.isoformat(timespec="seconds")))

    def test_haftalik_vakti_hassasi_saymaz(self):
        c = sqlite3.connect(":memory:")
        ben.tablolari_kur(c)
        simdi = datetime(2026, 12, 6, 12, 0, tzinfo=TZ)
        for i in range(ben.HAFTALIK_ASGARI):
            z = (simdi - timedelta(days=1, hours=i)).isoformat(timespec="seconds")
            ben.sinyal_yaz(c, f"v{i}", f"izledim peygamber {i}", z)
        c.commit()
        self.assertFalse(ben.haftalik_vakti(c, simdi.isoformat(timespec="seconds")))
        for i in range(ben.HAFTALIK_ASGARI):
            z = (simdi - timedelta(days=2, hours=i)).isoformat(timespec="seconds")
            ben.sinyal_yaz(c, f"w{i}", f"izledim temiz {i}", z)
        c.commit()
        self.assertTrue(ben.haftalik_vakti(c, simdi.isoformat(timespec="seconds")))

    def test_komsu_varsayilan(self):
        self.assertEqual(ben.sozluk()["komsu_dk"], 20)

    def test_is_baglami_ve_hitap(self):
        for m in ("olum kardeşim", "Sevgili müşterimiz, düğün salonu", "doktor ve hastane müşterilerine reklam", "ölüm kardeşim ne yapıyon"):
            self.assertEqual(ben.hassas_konu(m), "", m)
        for m in ("müşteri reklamı için peygamber sözü", "teklif hazırla ama biri hasta ve ameliyat var", "firma kampanyası, depresyondayım"):
            self.assertTrue(ben.hassas_konu(m), m)  # güçlü isabet iş bağlamından etkilenmez
        self.assertTrue(ben.hassas_konu("hastane ve doktor, ağrım var ama iyiyim"))  # iş bağlamı yok: iki zayıf kelime yine tetikler

    def test_siniflandirma_bozulmadi(self):
        tur = lambda t: {x for x, _ in ben.siniflandir(t)}  # noqa: E731
        self.assertIn("isyan", tur("geçen hafta konuştuk, hatırlamıyor musun, söylemiştim"))
        self.assertIn("hukum_eksi", tur("renk çok kötü, 2. sahneyi sevmedim"))
        self.assertIn("hukum_arti", tur("eline sağlık güzel olmuş"))
        self.assertEqual(ben.siniflandir("şifre: Abc12345 bunu unuttun"), [])
        self.assertEqual([ben.secim_cek(x) for x in ("ikincisi olsun", "b olsun")], ["2", "2"])


if __name__ == "__main__":
    for a in (sys.stdout, sys.stderr):
        if hasattr(a, "reconfigure"):
            a.reconfigure(encoding="utf-8")
    unittest.main(verbosity=1)
