"""kasa_kopru testleri: ayna (beyin->kasa), Gelen Kutusu (kasa->beyin), bayat arşiv, kanca satırı."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db  # noqa: E402
import kasa_kopru as kk  # noqa: E402

GELEN = """# Gelen Kutusu
> Telefondan ham düşünce at.

## Yeni
- (03.12) Birinci not: örnek metin A
- (03.12) İkinci not: örnek metin B

## İşlendi
- (10.11) Eski işlenmiş satır burada
"""


def _ekle(conn, anahtar, kategori, icerik, konu="", bitis=""):
    conn.execute(
        "INSERT INTO hafiza (anahtar, kategori, icerik, kaynak_model, guncelleme_zamani, konu, gecerlilik_bitis, katman) "
        "VALUES (?, ?, ?, 'test', '2026-12-03T10:00:00', ?, ?, 'kayit')",
        (anahtar, kategori, icerik, konu, bitis),
    )
    conn.commit()


class KasaKopruTest(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.kasa = os.path.join(self.t.name, "kasa")
        os.makedirs(self.kasa)
        self.conn = db.baglan(os.path.join(self.t.name, "t.db"))

    def tearDown(self):
        self.conn.close()
        self.t.cleanup()

    def _gelen(self, metin=GELEN):
        with open(os.path.join(self.kasa, "Gelen Kutusu.md"), "w", encoding="utf-8", newline="") as f:
            f.write(metin)

    def test_ayna_yazar_baslik_ve_icerik(self):
        _ekle(self.conn, "profil.x", "profil", "kullanıcı profil metni", "profil")
        _ekle(self.conn, "kural.park", "kural", "SIRKET park edildi", "park-listesi")
        _ekle(self.conn, "musteri.g", "karar", "MusteriA rapor işi", "musteri-a")
        r = kk.ayna_yaz(self.conn, self.kasa)
        self.assertEqual(len(r["yazilan"]), 7)
        k = os.path.join(self.kasa, kk.AYNA_KLASORU)
        with open(os.path.join(k, "Profil ve para.md"), encoding="utf-8") as f:
            m = f.read()
        self.assertIn("OTOMATİK, elle düzenleme", m)
        self.assertIn("Kaynak: Merkez Beyin", m)
        self.assertIn("Tarih:", m)
        self.assertIn("kullanıcı profil metni", m)
        self.assertIn("SIRKET park", open(os.path.join(k, "Park edilenler.md"), encoding="utf-8").read())
        self.assertIn("MusteriA", open(os.path.join(k, "Müşteriler.md"), encoding="utf-8").read())
        self.assertNotIn("MusteriA", open(os.path.join(k, "Kararlar.md"), encoding="utf-8").read())

    def test_ayna_degismediyse_dokunmaz(self):
        _ekle(self.conn, "profil.x", "profil", "metin bir", "profil")
        kk.ayna_yaz(self.conn, self.kasa)
        yol = os.path.join(self.kasa, kk.AYNA_KLASORU, "Profil ve para.md")
        m1 = os.stat(yol).st_mtime_ns
        r = kk.ayna_yaz(self.conn, self.kasa, simdi="05.12.2026 09:00")
        self.assertEqual(r["yazilan"], [])
        self.assertEqual(os.stat(yol).st_mtime_ns, m1)
        _ekle(self.conn, "profil.y", "profil", "metin iki", "profil")
        r = kk.ayna_yaz(self.conn, self.kasa)
        self.assertEqual(r["yazilan"], ["Profil ve para.md", "Son 7 gün.md"])

    def test_gizli_veri_aynalanmaz(self):
        _ekle(self.conn, "varlik.sunucu", "hesap_varlik", "Sunucu IP 192.168.10.44 şu", "sunucu")
        _ekle(self.conn, "varlik.temiz", "hesap_varlik", "Temiz varlık notu", "sunucu")
        kk.ayna_yaz(self.conn, self.kasa)
        m = open(os.path.join(self.kasa, kk.AYNA_KLASORU, "Kararlar.md"), encoding="utf-8").read()
        self.assertNotIn("192.168", m)
        self.assertIn("Temiz varlık", m)

    def test_suresi_dolan_ve_acik_isler(self):
        _ekle(self.conn, "karar.eski", "karar", "Süresi dolmuş karar", "k", bitis="2020-01-01")
        self.conn.execute(
            "INSERT INTO is_kuyrugu (kulvar, baslik, atanan_rol, denetci_rol, oncelik, durum, olusturma_zamani, guncelleme_zamani) "
            "VALUES ('para','MusteriA rapor','opus','denetci',1,'sirada','2026-12-03T10:00:00','2026-12-03T10:00:00')"
        )
        self.conn.execute(
            "INSERT INTO is_kuyrugu (kulvar, baslik, atanan_rol, denetci_rol, oncelik, durum, olusturma_zamani, guncelleme_zamani) "
            "VALUES ('sistem','Biten is','opus','denetci',1,'bitti','2026-12-03T10:00:00','2026-12-03T10:00:00')"
        )
        self.conn.commit()
        kk.ayna_yaz(self.conn, self.kasa)
        k = os.path.join(self.kasa, kk.AYNA_KLASORU)
        self.assertNotIn("Süresi dolmuş", open(os.path.join(k, "Kararlar.md"), encoding="utf-8").read())
        isler = open(os.path.join(k, "Açık işler.md"), encoding="utf-8").read()
        self.assertIn("MusteriA rapor", isler)
        self.assertNotIn("Biten is", isler)

    def test_gelen_kutusu_alir_isaretler_cift_almaz(self):
        self._gelen()
        r = kk.gelen_kutusu_al(self.conn, self.kasa)
        self.assertEqual(r["alinan"], 2)
        n = self.conn.execute("SELECT COUNT(*) FROM islenmemis WHERE dosya='Gelen Kutusu.md' AND durum='bekliyor'").fetchone()[0]
        self.assertEqual(n, 2)
        m = open(os.path.join(self.kasa, "Gelen Kutusu.md"), encoding="utf-8").read()
        self.assertEqual(m.count("✓beyne#"), 2)
        self.assertIn("Eski işlenmiş satır burada\n", m)  # İşlendi bölümüne dokunulmadı
        self.assertEqual(kk.gelen_kutusu_al(self.conn, self.kasa)["alinan"], 0)
        # işaret elle silinse bile çift alma yok, işaret aynı id ile geri gelir
        self._gelen(m.replace(" ✓beyne#1", ""))
        r = kk.gelen_kutusu_al(self.conn, self.kasa)
        self.assertEqual(r["alinan"], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM islenmemis").fetchone()[0], 2)
        self.assertIn("✓beyne#1", open(os.path.join(self.kasa, "Gelen Kutusu.md"), encoding="utf-8").read())

    def test_gelen_kutusu_yeni_satir_sonradan(self):
        self._gelen()
        kk.gelen_kutusu_al(self.conn, self.kasa)
        m = open(os.path.join(self.kasa, "Gelen Kutusu.md"), encoding="utf-8").read()
        self._gelen(m.replace("\n## İşlendi", "- (04.12) Üçüncü yeni not buraya\n\n## İşlendi"))
        self.assertEqual(kk.gelen_kutusu_al(self.conn, self.kasa)["alinan"], 1)

    def test_gelen_kutusu_crlf_korunur(self):
        self._gelen(GELEN.replace("\n", "\r\n"))
        kk.gelen_kutusu_al(self.conn, self.kasa)
        ham = open(os.path.join(self.kasa, "Gelen Kutusu.md"), "rb").read()
        self.assertNotIn(b"\n\n", ham.replace(b"\r\n", b""))
        self.assertEqual(ham.count(b"\r\n"), GELEN.count("\n"))

    def test_kanca_satiri_telefon_notu(self):
        self._gelen()
        kk.gelen_kutusu_al(self.conn, self.kasa)
        n, _ = db.islenmemis_bekleyenler(self.conn, 5, dosya="Gelen Kutusu.md")
        self.assertEqual(n, 2)
        self.assertEqual(db.islenmemis_bekleyenler(self.conn, 5, dosya_haric="Gelen Kutusu.md")[0], 0)
        ozet = db.beyin_durum_ozeti(conn=self.conn)
        self.assertIn("işlenmemiş 2 telefon notu", ozet)

    def test_bayat_arsivle_tasir_siler_idempotent(self):
        os.makedirs(os.path.join(self.kasa, "Ben"))
        for rel in kk.BAYAT_NOTLAR:
            with open(os.path.join(self.kasa, rel), "w", encoding="utf-8") as f:
                f.write("bayat " + rel)
        self.assertEqual(len(kk.bayat_arsivle(self.kasa)), 5)
        for rel in kk.BAYAT_NOTLAR:
            self.assertFalse(os.path.exists(os.path.join(self.kasa, rel)))
            self.assertTrue(os.path.exists(os.path.join(self.kasa, kk.ARSIV_KLASORU, os.path.basename(rel))))
        self.assertEqual(kk.bayat_arsivle(self.kasa), [])

    def test_ozel_db_gercek_kasaya_yazmaz(self):
        os.environ.pop("MERKEZ_KASA_KLASORU", None)
        self.assertFalse(kk.ayna_acik_mi(os.path.join(self.t.name, "t.db")))
        eski = os.environ.get("MERKEZ_BEYIN_DB")
        os.environ["MERKEZ_BEYIN_DB"] = os.path.join(self.t.name, "t.db")
        try:
            self.assertFalse(kk.ayna_acik_mi(None))
        finally:
            if eski is None:
                os.environ.pop("MERKEZ_BEYIN_DB", None)
            else:
                os.environ["MERKEZ_BEYIN_DB"] = eski

    def test_yenile_hata_sizdirmaz(self):
        r = kk.yenile(conn=self.conn, kasa=os.path.join(self.t.name, "yok"))
        self.assertIsInstance(r, dict)

    # --- şalter döngü ortasında kapanırsa ayna_yaz sonraki notu yazmaz ---
    def _salter_ortami(self):
        """kasa_klasoru + KAPALI_BAYRAK geçici yola, env temiz, ayna_notlari 3 sahte not; gerçek kasaya dokunmaz."""
        from unittest import mock

        bayrak = os.path.join(self.t.name, "kasa_baglanti_kapali")
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("MERKEZ_KASA_KLASORU", None)
        for p in (
            mock.patch.object(kk, "kasa_klasoru", lambda: self.kasa),
            mock.patch.object(kk, "KAPALI_BAYRAK", bayrak),
            mock.patch.object(kk, "ayna_notlari", lambda conn: {"A.md": "# A\nbir", "B.md": "# B\niki", "C.md": "# C\nuc"}),
        ):
            p.start()
            self.addCleanup(p.stop)
        return bayrak

    def test_ayna_yaz_salter_dongu_ortasinda_kapanir(self):
        from unittest import mock

        bayrak = self._salter_ortami()
        gercek = kk._atomik_yaz
        cagrilar = []

        def sarmal(yol, metin, newline="\n"):
            gercek(yol, metin, newline)
            cagrilar.append(os.path.basename(yol))
            if len(cagrilar) == 1:
                open(bayrak, "w").close()  # ilk yazımdan sonra şalter kapanır

        with mock.patch.object(kk, "_atomik_yaz", sarmal):
            r = kk.ayna_yaz(self.conn)  # kasa=None: şalter kasa_klasoru() için geçerli
        klasor = os.path.join(self.kasa, kk.AYNA_KLASORU)
        self.assertTrue(r.get("kapali"))
        self.assertEqual(r["yazilan"], ["A.md"])
        self.assertEqual(cagrilar, ["A.md"])
        self.assertTrue(os.path.exists(os.path.join(klasor, "A.md")))
        self.assertFalse(os.path.exists(os.path.join(klasor, "B.md")))
        self.assertFalse(os.path.exists(os.path.join(klasor, "C.md")))

    def test_ayna_yaz_salter_kontrol_bayrak_yoksa_hepsi_yazilir(self):
        self._salter_ortami()
        r = kk.ayna_yaz(self.conn)
        self.assertFalse(r.get("kapali"))
        self.assertEqual(r["yazilan"], ["A.md", "B.md", "C.md"])

    # --- aynı metinli iki satır tasarım gereği tek kayıt (db.py: aynı (dosya, karma) ikinci kez eklenmez) ---
    def test_gelen_kutusu_ayni_metinli_iki_satir_tek_kayit(self):
        self._gelen("# Gelen Kutusu\n\n## Yeni\n- Aynı metin burada\n- Aynı metin burada\n\n## İşlendi\n")
        r = kk.gelen_kutusu_al(self.conn, self.kasa)
        self.assertEqual(r["alinan"], 1)
        self.assertEqual(r["isaretlenen"], 2)
        n = self.conn.execute("SELECT COUNT(*) FROM islenmemis WHERE dosya='Gelen Kutusu.md'").fetchone()[0]
        self.assertEqual(n, 1)
        kid = self.conn.execute("SELECT id FROM islenmemis WHERE dosya='Gelen Kutusu.md'").fetchone()["id"]
        yol = os.path.join(self.kasa, "Gelen Kutusu.md")
        with open(yol, encoding="utf-8") as f:
            satirlar = [s for s in f.read().splitlines() if s.startswith("- Aynı")]
        self.assertEqual(satirlar, [f"- Aynı metin burada ✓beyne#{kid}"] * 2)  # içerik kaybı yok: ikisi de işaretli
        self.assertEqual(kk.gelen_kutusu_al(self.conn, self.kasa)["alinan"], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM islenmemis").fetchone()[0], 1)


class AynaDonguSalteriTest(unittest.TestCase):
    """ayna_yaz: şalter ilk yazımdan SONRA kapanırsa döngü her yazımdan önce bakıp durur (gerçek ayna_notlari ile)."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.kasa = os.path.join(self.t.name, "kasa")
        os.makedirs(self.kasa)
        self.bayrak = os.path.join(self.t.name, "kasa_baglanti_kapali")
        self.conn = db.baglan(os.path.join(self.t.name, "t.db"))
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        os.environ.pop("MERKEZ_KASA_KLASORU", None)
        self.p1 = mock.patch.object(kk, "KAPALI_BAYRAK", self.bayrak)
        self.p2 = mock.patch.object(kk, "kasa_klasoru", lambda: self.kasa)
        self.p1.start()
        self.p2.start()
        self.ilk_yazim = []
        gercek = kk._atomik_yaz

        def sarili(yol, metin, newline="\n"):
            gercek(yol, metin, newline)
            if not self.ilk_yazim:  # ilk yazımdan hemen sonra şalteri kapat
                self.ilk_yazim.append(os.path.basename(yol))
                open(self.bayrak, "w").close()

        self.p3 = mock.patch.object(kk, "_atomik_yaz", sarili)
        self.p3.start()

    def tearDown(self):
        self.p3.stop()
        self.p2.stop()
        self.p1.stop()
        self.env.stop()
        self.conn.close()
        self.t.cleanup()

    def _ayna_dosyalari(self):
        klasor = os.path.join(self.kasa, kk.AYNA_KLASORU)
        return sorted(os.listdir(klasor)) if os.path.isdir(klasor) else []

    def test_salter_ilk_yazimdan_sonra_kapanirsa_durur(self):
        toplam = len(kk.ayna_notlari(self.conn))
        self.assertGreater(toplam, 1)
        r = kk.ayna_yaz(self.conn)  # kasa=None: varsayılan kasa (testte geçici klasöre yönlendirilmiş)
        self.assertTrue(r.get("kapali"))
        self.assertEqual(len(self.ilk_yazim), 1)
        self.assertEqual(r["yazilan"], self.ilk_yazim)
        self.assertEqual(self._ayna_dosyalari(), self.ilk_yazim)  # kalan notlar diske yazılmadı, .tmp artığı yok
        self.assertFalse([a for a in self._ayna_dosyalari() if a.endswith(".tmp")])

    def test_salter_gercek_kasa_yolu_verilince_de_durur(self):
        r = kk.ayna_yaz(self.conn, self.kasa)
        self.assertTrue(r.get("kapali"))
        self.assertEqual(self._ayna_dosyalari(), self.ilk_yazim)

    def test_ozel_kasada_ayni_durum_yazmayi_durdurmaz(self):
        ozel = os.path.join(self.t.name, "ozel")
        os.makedirs(ozel)
        r = kk.ayna_yaz(self.conn, ozel)
        self.assertFalse(r.get("kapali"))
        self.assertEqual(len(r["yazilan"]), len(kk.ayna_notlari(self.conn)))
        self.assertEqual(len(os.listdir(os.path.join(ozel, kk.AYNA_KLASORU))), len(r["yazilan"]))
        self.assertEqual(self.ilk_yazim and os.path.exists(self.bayrak), True)


if __name__ == "__main__":
    unittest.main()
