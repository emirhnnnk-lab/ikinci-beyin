"""Denetçi düzeltmeleri: şalter her kasa yolunu durdurur (a), atlanan dosya yeniden taranır (g),
yeniden taramada eski satırlar aynı işlemde silinir (h). Geçici klasör + geçici db; canlı kasaya/beyne dokunmaz."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db  # noqa: E402
import kasa_kopru as kk  # noqa: E402
import sohbet_dizini as sd  # noqa: E402

GELEN = "# Gelen Kutusu\n\n## Yeni\n- (06.12) Şalter testi satırı burada\n"


class SalterTest(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.kasa = os.path.join(self.t.name, "kasa")
        os.makedirs(self.kasa)
        self.bayrak = os.path.join(self.t.name, "kasa_baglanti_kapali")
        open(self.bayrak, "w").close()
        self.conn = db.baglan(os.path.join(self.t.name, "t.db"))
        with open(os.path.join(self.kasa, kk.GELEN_KUTUSU), "w", encoding="utf-8", newline="") as f:
            f.write(GELEN)
        with open(os.path.join(self.kasa, "Günlük Düzen.md"), "w", encoding="utf-8") as f:
            f.write("bayat")
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        os.environ.pop("MERKEZ_KASA_KLASORU", None)
        # geçici kasa "gerçek kasa" gibi davranır, bayrak geçici
        self.p1 = mock.patch.object(kk, "KAPALI_BAYRAK", self.bayrak)
        self.p2 = mock.patch.object(kk, "kasa_klasoru", lambda: self.kasa)
        self.p1.start()
        self.p2.start()

    def tearDown(self):
        self.p2.stop()
        self.p1.stop()
        self.env.stop()
        self.conn.close()
        self.t.cleanup()

    def _durum(self):
        out = []
        for kok, _d, dosyalar in os.walk(self.kasa):
            for d in dosyalar:
                yol = os.path.join(kok, d)
                with open(yol, "rb") as f:
                    out.append((os.path.relpath(yol, self.kasa), f.read()))
        return sorted(out)

    def test_salter_kapaliyken_hicbir_yol_yazmaz(self):
        once = self._durum()
        for kasa in (None, self.kasa):  # varsayılan ve açıkça verilen gerçek kasa yolu
            self.assertTrue(kk.ayna_yaz(self.conn, kasa).get("kapali"))
            self.assertEqual(kk.gelen_kutusu_al(self.conn, kasa)["alinan"], 0)
            self.assertEqual(kk.bayat_arsivle(kasa), [])
            self.assertEqual(kk.yenile(conn=self.conn, kasa=kasa), {"kapali": True})
        self.assertEqual(self._durum(), once)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM islenmemis").fetchone()[0], 0)

    def test_salter_acilinca_yazar(self):
        os.remove(self.bayrak)
        self.assertEqual(kk.gelen_kutusu_al(self.conn)["isaretlenen"], 1)
        self.assertEqual(kk.bayat_arsivle(), ["Günlük Düzen.md"])
        self.assertTrue(kk.ayna_yaz(self.conn)["yazilan"])
        artik = [d for _k, _d, ds in os.walk(self.kasa) for d in ds if d.endswith(".tmp")]
        self.assertEqual(artik, [])

    def test_atomik_yaz_hata_temizler_ve_atar(self):
        yol = os.path.join(self.kasa, "x.md")
        with mock.patch.object(kk.os, "replace", side_effect=OSError("kilitli")):
            with self.assertRaises(OSError):
                kk._atomik_yaz(yol, "a")
        self.assertEqual([d for d in os.listdir(self.kasa) if d.endswith(".tmp")], [])

    def test_gizli_suzgec_hatasinda_gizli_sayar(self):
        with mock.patch.object(kk.db, "_gizli_veri_turu", side_effect=RuntimeError("x")):
            self.assertTrue(kk._gizli_mi("sıradan metin"))

    def test_hata_logla_kanca_sayacina_girmez(self):
        log = os.path.join(self.t.name, "k.log")
        with mock.patch.dict(os.environ, {"MERKEZ_KANCA_LOG": log}):
            kk.hata_logla({"ayna_hata": "OSError: x"}, "test")
            kk.hata_logla({"ayna": {"yazilan": []}}, "test")
        with open(log, encoding="utf-8") as f:
            satirlar = f.read().splitlines()
        self.assertEqual(len(satirlar), 1)
        self.assertIn("kasa_hata=ayna_hata=OSError: x", satirlar[0])
        self.assertNotIn(" hata=", satirlar[0])


def _u(metin, uuid):
    return {"type": "user", "uuid": uuid, "sessionId": "abcdef12-0000", "timestamp": "2026-12-01T10:00:00.000Z",
            "origin": {"kind": "human"}, "message": {"role": "user", "content": metin}}


class SohbetYenidenTaramaTest(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.klasor = os.path.join(self.t.name, "projects")
        os.makedirs(os.path.join(self.klasor, "p1"))
        self.a = os.path.join(self.klasor, "p1", "aaaa1111.jsonl")
        self.b = os.path.join(self.klasor, "p1", "bbbb2222.jsonl")
        self.dbyol = os.path.join(self.t.name, "t.db")
        for yol, kayit in ((self.a, [_u("birinci mesaj a", "a1"), _u("ikinci mesaj a", "a2")]),
                           (self.b, [_u("birinci mesaj b", "b1")])):
            with open(yol, "w", encoding="utf-8", newline="\n") as f:
                f.write("".join(json.dumps(k, ensure_ascii=False) + "\n" for k in kayit))

    def tearDown(self):
        self.t.cleanup()

    def _q(self, sql, *p):
        c = sqlite3.connect(self.dbyol)
        try:
            return c.execute(sql, p).fetchall()
        finally:
            c.close()

    def test_h_eski_satirlar_ayni_islemde_silinir(self):
        sd.tara(self.dbyol, klasor=self.klasor)
        # eski tarayıcının aldığı, yeni sürümün almayacağı satır (dosyada artık yok)
        c = sqlite3.connect(self.dbyol)
        c.execute("INSERT INTO sohbet_mesaj(mesaj_id, oturum, zaman, metin, norm, kirpildi, dosya) "
                  "VALUES ('eski1', 'abcdef12-0000', '', 'eski satır', 'eski satir', 0, 'aaaa1111.jsonl')")
        c.commit()
        c.close()
        s = sd.tara(self.dbyol, klasor=self.klasor, bastan=True)
        self.assertEqual(s["yeni"], 0)
        ids = sorted(r[0] for r in self._q("SELECT metin FROM sohbet_mesaj"))
        self.assertEqual(ids, ["birinci mesaj a", "birinci mesaj b", "ikinci mesaj a"])
        # FTS tutarlı
        if self._q("SELECT 1 FROM sqlite_master WHERE name='sohbet_fts'"):
            self.assertEqual(self._q("SELECT COUNT(*) FROM sohbet_fts WHERE sohbet_fts MATCH 'eski'")[0][0], 0)
            self.assertEqual(self._q("SELECT COUNT(*) FROM sohbet_fts WHERE sohbet_fts MATCH 'birinci'")[0][0], 2)

    def test_h_dizin_hicbir_an_bos_kalmaz(self):
        sd.tara(self.dbyol, klasor=self.klasor)
        gorulen = []
        gercek = sd.dosya_oku

        def izle(yol, bayt):
            gorulen.append(self._q("SELECT COUNT(*) FROM sohbet_mesaj")[0][0])  # başka bağlantıdan bakılır
            return gercek(yol, bayt)

        with mock.patch.object(sd, "dosya_oku", izle):
            sd.tara(self.dbyol, klasor=self.klasor, bastan=True)
        self.assertEqual(gorulen, [3, 3])

    def test_g_atlanan_dosya_surum_sonrasi_yeniden_taranir(self):
        sd.tara(self.dbyol, klasor=self.klasor)
        c = sqlite3.connect(self.dbyol)
        c.execute("UPDATE sohbet_meta SET deger='1' WHERE anahtar='tarayici_surumu'")  # eski sürüm
        c.execute("INSERT INTO sohbet_mesaj(mesaj_id, oturum, zaman, metin, norm, kirpildi, dosya) "
                  "VALUES ('eskib', 'abcdef12-0000', '', 'eski b', 'eski b', 0, 'bbbb2222.jsonl')")
        c.commit()
        c.close()
        gercek = sd.dosya_oku

        def b_kilitli(yol, bayt):
            if yol == self.b:
                raise OSError("kilitli")
            return gercek(yol, bayt)

        with mock.patch.object(sd, "dosya_oku", b_kilitli):
            sd.tara(self.dbyol, klasor=self.klasor)
        # sürüm yazıldı ama b'nin konumu silindi: sonraki taramada 0'dan okunur
        self.assertEqual(self._q("SELECT deger FROM sohbet_meta WHERE anahtar='tarayici_surumu'")[0][0], str(sd.TARAYICI_SURUMU))
        self.assertEqual(self._q("SELECT COUNT(*) FROM sohbet_konum WHERE dosya=?", self.b)[0][0], 0)
        okunan = []

        def izle(yol, bayt):
            okunan.append((os.path.basename(yol), bayt))
            return gercek(yol, bayt)

        with mock.patch.object(sd, "dosya_oku", izle):
            sd.tara(self.dbyol, klasor=self.klasor)
        self.assertIn(("bbbb2222.jsonl", 0), okunan)
        self.assertNotIn("aaaa1111.jsonl", [o[0] for o in okunan])  # a artımlı, dokunulmadı
        ids = sorted(r[0] for r in self._q("SELECT metin FROM sohbet_mesaj"))
        self.assertEqual(ids, ["birinci mesaj a", "birinci mesaj b", "ikinci mesaj a"])  # b'nin eski sürüm satırı silindi

    def test_1_getsize_hatasinda_konum_silinir_sonra_bastan_okunur(self):
        sd.tara(self.dbyol, klasor=self.klasor)
        c = sqlite3.connect(self.dbyol)
        c.execute("UPDATE sohbet_meta SET deger='1' WHERE anahtar='tarayici_surumu'")  # eski sürüm -> yeniden tarama
        c.commit()
        c.close()
        gercek = os.path.getsize

        def b_yok(yol):
            if yol == self.b:
                raise OSError("erisilemiyor")
            return gercek(yol)

        with mock.patch.object(sd.os.path, "getsize", b_yok):
            sd.tara(self.dbyol, klasor=self.klasor)
        self.assertEqual(self._q("SELECT deger FROM sohbet_meta WHERE anahtar='tarayici_surumu'")[0][0], str(sd.TARAYICI_SURUMU))
        self.assertEqual(self._q("SELECT COUNT(*) FROM sohbet_konum WHERE dosya=?", self.b)[0][0], 0)
        okunan = []
        gercek_oku = sd.dosya_oku

        def izle(yol, bayt):
            okunan.append((os.path.basename(yol), bayt))
            return gercek_oku(yol, bayt)

        with mock.patch.object(sd, "dosya_oku", izle):
            sd.tara(self.dbyol, klasor=self.klasor)
        self.assertIn(("bbbb2222.jsonl", 0), okunan)
        self.assertEqual(self._q("SELECT COUNT(*) FROM sohbet_konum WHERE dosya=?", self.b)[0][0], 1)

    def test_2_ayni_adli_dosyalar_birbirini_silmez(self):
        sd.tara(self.dbyol, klasor=self.klasor)
        # eski sürümden kalma: dosya sütununda yalnız ad -> tam yola taşınmalı (silinmeden, çiftsiz)
        c = sqlite3.connect(self.dbyol)
        c.execute("UPDATE sohbet_mesaj SET dosya='aaaa1111.jsonl' WHERE dosya=?", (self.a,))
        c.commit()
        c.close()
        os.makedirs(os.path.join(self.klasor, "p2"))
        ikiz = os.path.join(self.klasor, "p2", "aaaa1111.jsonl")  # aynı ad, başka klasör, yeni dosya (bayt 0)
        with open(ikiz, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(_u("ikiz klasör mesajı", "z1"), ensure_ascii=False) + "\n")
        s = sd.tara(self.dbyol, klasor=self.klasor)
        self.assertEqual(s["yeni"], 1)
        metinler = sorted(r[0] for r in self._q("SELECT metin FROM sohbet_mesaj"))
        self.assertEqual(metinler, ["birinci mesaj a", "birinci mesaj b", "ikinci mesaj a", "ikiz klasör mesajı"])
        self.assertEqual(self._q("SELECT COUNT(*) FROM sohbet_mesaj WHERE dosya=?", self.a)[0][0], 2)
        self.assertEqual(self._q("SELECT COUNT(*) FROM sohbet_mesaj WHERE dosya=?", ikiz)[0][0], 1)
        # baştan taramada da biri ötekinin satırını silmez, çift çıkmaz
        sd.tara(self.dbyol, klasor=self.klasor, bastan=True)
        self.assertEqual(sorted(r[0] for r in self._q("SELECT metin FROM sohbet_mesaj")), metinler)

    def test_3_ayni_ad_iki_klasorde_yalniz_ad_satirlari_yenilenir(self):
        # iki "subagents" klasöründe aynı adlı iki dosya; eski sürüm ikisinin satırını da yalnız adla yazmış
        ad = "agent-x.jsonl"
        y1 = os.path.join(self.klasor, "s1", "subagents", ad)
        y2 = os.path.join(self.klasor, "s2", "subagents", ad)
        for y, ks in ((y1, [_u("bir birinci", "c1"), _u("bir silinecek", "c2")]), (y2, [_u("iki birinci", "d1")])):
            os.makedirs(os.path.dirname(y))
            with open(y, "w", encoding="utf-8", newline="\n") as f:
                f.write("".join(json.dumps(k, ensure_ascii=False) + "\n" for k in ks))
        sd.tara(self.dbyol, klasor=self.klasor)
        c = sqlite3.connect(self.dbyol)
        c.execute("UPDATE sohbet_mesaj SET dosya=? WHERE dosya IN (?,?)", (ad, y1, y2))
        c.execute("DELETE FROM sohbet_konum WHERE dosya=?", (y2,))  # biri konumlu, öteki konumsuz
        c.commit()
        c.close()
        # y1'den bir mesaj silinir, biri eklenir (dosya yeniden yazıldı)
        with open(y1, "w", encoding="utf-8", newline="\n") as f:
            f.write("".join(json.dumps(k, ensure_ascii=False) + "\n" for k in (_u("bir birinci", "c1"), _u("bir yeni", "c3"))))
        s = sd.tara(self.dbyol, klasor=self.klasor)
        self.assertEqual(s["yeni"], 1)
        # (a) yalnız ad satırı kalmadı
        self.assertEqual(self._q("SELECT COUNT(*) FROM sohbet_mesaj WHERE dosya=?", ad)[0][0], 0)
        # (b) her dosya kendi tam yoluyla, güncel sürümle
        self.assertEqual(sorted(r[0] for r in self._q("SELECT metin FROM sohbet_mesaj WHERE dosya=?", y1)), ["bir birinci", "bir yeni"])
        self.assertEqual([r[0] for r in self._q("SELECT metin FROM sohbet_mesaj WHERE dosya=?", y2)], ["iki birinci"])
        # (c) hiçbir mesaj kaybolmadı, çift yok
        metinler = sorted(r[0] for r in self._q("SELECT metin FROM sohbet_mesaj"))
        self.assertEqual(metinler, ["bir birinci", "bir yeni", "birinci mesaj a", "birinci mesaj b", "iki birinci", "ikinci mesaj a"])
        self.assertEqual(self._q("SELECT COUNT(*) FROM sohbet_konum WHERE dosya IN (?,?)", y1, y2)[0][0], 2)
        # sonraki taramalar artımlı ve aynı sonucu verir
        s2 = sd.tara(self.dbyol, klasor=self.klasor)
        self.assertEqual((s2["yeni"], s2["alinan"]), (0, 0))
        sd.tara(self.dbyol, klasor=self.klasor, bastan=True)
        self.assertEqual(sorted(r[0] for r in self._q("SELECT metin FROM sohbet_mesaj")), metinler)
        if self._q("SELECT 1 FROM sqlite_master WHERE name='sohbet_fts'"):
            self.assertEqual(self._q("SELECT COUNT(*) FROM sohbet_fts WHERE sohbet_fts MATCH 'silinecek'")[0][0], 0)

    def test_i_alter_yarisi_cokmez(self):
        # eski şema: sohbet_konum'da 'bas' sütunu yok; iki bağlantı aynı anda hazirla() çağırır
        c = sqlite3.connect(self.dbyol)
        c.executescript(sd._SEMA.replace(",\n    bas TEXT NOT NULL DEFAULT ''", ""))
        c.close()
        self.assertNotIn("bas", [r[1] for r in self._q("PRAGMA table_info(sohbet_konum)")])
        import threading
        engel = threading.Barrier(2)
        hatalar = []
        gercek_pragma_ilk = sd.hazirla

        def kos():
            conn = db.baglan(self.dbyol)
            try:
                engel.wait()
                gercek_pragma_ilk(conn, self.dbyol)
            except Exception as exc:  # noqa: BLE001
                hatalar.append(repr(exc))
            finally:
                conn.close()

        th = [threading.Thread(target=kos) for _ in range(2)]
        for x in th:
            x.start()
        for x in th:
            x.join()
        self.assertEqual(hatalar, [])
        self.assertIn("bas", [r[1] for r in self._q("PRAGMA table_info(sohbet_konum)")])

if __name__ == "__main__":
    unittest.main()
