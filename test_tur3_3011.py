"""Merkez Beyin 3. düzeltme turu testleri . Yalnız geçici klasör/db; gerçek dosyalar yalnız OKUNUR."""

from __future__ import annotations

import json
import os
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
import geri_yukle  # noqa: E402
import kanca  # noqa: E402
import saglik  # noqa: E402
import senkron  # noqa: E402
import test_yollari  # noqa: E402

ENV_ANAHTARLARI = ("MERKEZ_BEYIN_DB", "MERKEZ_KANCA_LOG", "MERKEZ_YEDEK_DIS", "MERKEZ_SENKRON", "MERKEZ_CALISMA_KOK",
                   "MERKEZ_HAFIZA_KLASORU", "MERKEZ_BEYIN_KUR", "MERKEZ_MCP_TARA")

DOLGU = [
    ("kurum.arma", "kurum-kimlik", "Kurum arması mavi zemin üstüne beyaz daire, kare format kullanılır"),
    ("rehber.kural", "rehber", "Okuma salonu rehberi kısa tutulur, sessizlik kuralı en üstte yazılır"),
    ("ses.standart", "ses", "Örnek ses ayarı: seviye orta tutulur, kayıt sessiz odada alınır"),
    ("yedek.kural", "yedekleme", "Beyin veritabanı günlük yedeklenir, iki klasörde on dört gün tutulur"),
    ("pano.raf", "pano", "Eski panolar tarama sonrası rafa kaldırılır, dijital kopya ayrıca tutulur"),
    ("mail.imza", "iletisim", "Örnek e-posta imzası kısa tutulur, yalnız ad ve unvan yazılır"),
    ("takvim.blok", "calisma", "Örnek takvim: ilk blok kod işleri, ikinci blok okuma işleridir"),
    ("hesap.ayrim", "hesaplar", "Örnek kural: test hesabı ile üretim hesabı ayrı tutulur"),
    ("galeri.demo", "galeri", "Örnek galeride üç sergi bulunur, her sergi kendi salonunu alır"),
    ("sozluk.kural", "sozluk", "Sözlük maddeleri kısa yazılır, kaynaklar en altta durur"),
    ("bulten.fikir", "bulten", "Bülten fikri park edildi, tasarım şablonu hazır olunca yeniden bakılır"),
    ("egitim.plan", "egitim", "Haftalık öğrenme saati cumartesi sabahı ayrılır, not defterine işlenir"),
]


def _bugun(delta: int = 0) -> str:
    return (datetime.now(db.ISTANBUL_TZ) + timedelta(days=delta)).date().isoformat()


class _Taban(unittest.TestCase):
    def setUp(self) -> None:
        self._eski_env = {k: os.environ.get(k) for k in ENV_ANAHTARLARI}
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.dizin = self._tmp.name
        self.db_yolu = os.path.join(self.dizin, "t3.db")
        os.environ["MERKEZ_BEYIN_DB"] = self.db_yolu
        os.environ["MERKEZ_KANCA_LOG"] = os.path.join(self.dizin, "kanca.log")
        os.environ["MERKEZ_YEDEK_DIS"] = os.path.join(self.dizin, "yedek-dis")
        os.environ["MERKEZ_SENKRON"] = "0"
        for k in ("MERKEZ_CALISMA_KOK", "MERKEZ_HAFIZA_KLASORU", "MERKEZ_BEYIN_KUR", "MERKEZ_MCP_TARA"):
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

    def dolgu(self) -> None:
        for a, k, i in DOLGU:
            self.yaz(a, i, k)

    def katalog_orkestrasyon(self) -> None:
        self.dolgu()
        self.yaz(
            "katalog_rapor.model_ve_renk",
            "Katalog raporu kataloğu (kurgusal): model ÖrnekA 1, renk mavi, hazır kalıp kullanılır",
            "lacivert-plan",
        )
        self.yaz(
            "orkestrasyon.ekip",
            "Ekip (kurgusal): kod işini ModelB işçi yazar, yazı işi ModelA işçisine verilir, ModelD kullanılmaz, yönetici ModelA",
            "orkestrasyon-model",
        )




class TestBenzerKayitHukmu(_Taban):
    def test_a_benzer_konu(self) -> None:
        self.katalog_orkestrasyon()
        r = self.yaz("katalog.yeni_model", "katalog raporunda model ÖrnekB", "turuncu-plan")
        self.assertEqual(r["durum"], "benzer_kayit_hukmu")
        self.assertEqual(r["benzer_kayitlar"][0]["anahtar"], "katalog_rapor.model_ve_renk")
        self.assertEqual(r["benzer_kayitlar"][0]["konu"], "lacivert-plan")
        self.assertIn("doğru konu lacivert-plan mu", r["benzer_kayitlar"][0]["not"])
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM hafiza WHERE anahtar = 'katalog.yeni_model'")[0]["n"], 0)
        # eziyor ile geçilir, eski kayıt arşive iner
        r2 = self.yaz("katalog.yeni_model", "katalog raporunda model ÖrnekB", "turuncu-plan", eziyor=["katalog_rapor.model_ve_renk"])
        self.assertEqual(r2["durum"], "eklendi")
        self.assertEqual(r2["ezilenler"], ["katalog_rapor.model_ve_renk"])

    def test_a2_kalsin_ile_gecer_ve_gunluge_yazilir(self) -> None:
        self.katalog_orkestrasyon()
        r = self.yaz("katalog.yeni_model", "katalog raporunda model ÖrnekB", "turuncu-plan", kalsin=["katalog_rapor.model_ve_renk"])
        self.assertEqual(r["durum"], "eklendi")
        g = self.sorgula("SELECT * FROM hukum_gunlugu")
        self.assertEqual(len(g), 1)
        self.assertEqual((g[0]["yeni_anahtar"], g[0]["eski_anahtar"], g[0]["hukum"]), ("katalog.yeni_model", "katalog_rapor.model_ve_renk", "kalsin"))
        self.assertEqual(g[0]["konu"], "turuncu-plan")
        rapor = saglik.topla(self.db_yolu)
        self.assertEqual(len(rapor["kalsin_ciftleri_14gun"]), 1)

    def test_b_yazi_isi_modeld_kanal1_icerik(self) -> None:
        self.katalog_orkestrasyon()
        self.yaz("kanal1.yayin_duzeni", "Kanal1 yayın düzeni: haftada iki gün, salı ve cuma", "kanal1-icerik")
        r = self.yaz("kanal1.yazi_isi", "Yazı işi önce ModelD'ye", "kanal1-icerik", kalsin=["kanal1.yayin_duzeni"])
        self.assertEqual(r["durum"], "benzer_kayit_hukmu")
        self.assertEqual([k["anahtar"] for k in r["benzer_kayitlar"]], ["orkestrasyon.ekip"])
        # hükümsüz ilk denemede (aynı konu kaydı da eksik) her ikisi tek yanıtta görünür
        r0 = self.yaz("kanal1.yazi_isi", "Yazı işi önce ModelD'ye", "kanal1-icerik")
        self.assertEqual(r0["durum"], "hukum_gerekli")
        self.assertEqual(r0["benzer_kayitlar"][0]["anahtar"], "orkestrasyon.ekip")

    def test_c_alakasiz_yeni_kayit_red_yok(self) -> None:
        self.katalog_orkestrasyon()
        r = self.yaz("gezgin.saha", "Gezgin ilk görüşmede saha fotoğraflarını gönderecek", "gezgin-saha")
        self.assertEqual(r["durum"], "eklendi")

    def test_ayni_konudaki_yakin_kayit_benzer_sayilmaz(self) -> None:
        self.katalog_orkestrasyon()
        r = self.yaz("katalog_rapor.renk2", "Katalog raporu kataloğu model ÖrnekA renk mavi", "lacivert-plan", eziyor=["katalog_rapor.model_ve_renk"])
        self.assertEqual(r["durum"], "eklendi")


class TestSureKaliplari(unittest.TestCase):
    def sure(self, t: str) -> bool:
        return bool(db._SURE_KALIPLARI.search(db._tr_katla(t)))

    def test_gelecek_olay_kaliplari(self) -> None:
        for t in ("görüşme bu gece yapılacak", "bu akşam toplanacağız", "yarın sabah bakılacak", "akşama kadar bitmeli",
                  "görüşme sonucu öğrenilecek", "hafta sonuna kadar", "ay sonuna kadar geçerli", "deneme olarak bir hafta",
                  "bu gece görüşme var, sonuç yok"):
            self.assertTrue(self.sure(t), t)

    def test_yanlis_alarm_azaldi(self) -> None:
        for t in ("Pilot deneme haftası kapandı", "görüşme yapıldı, karar verildi",
                  "Plan 14 için deneme 1 kesinlikle"):
            self.assertFalse(self.sure(t), t)

    def test_red_yaziliyor(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            yol = os.path.join(d, "s.db")
            r = db.hafiza_yaz("a.g", "karar", "Mimar görüşme bu gece yapılacak", konu="mimar", yeni_konu=True, db_path=yol, kaynak_model="x")
            self.assertEqual(r["durum"], "sure_gerekli")


class TestGizliVeri(_Taban):
    def test_kart_anahtar_sifre_red(self) -> None:
        self.assertEqual(self.yaz("g.kart", "Kart 4111 1111 1111 1111 son kullanma 12/30")["durum"], "gizli_veri")
        self.assertEqual(self.yaz("g.anahtar", "api anahtarı sk-" + "a1B2c3D4e5" * 4)["durum"], "gizli_veri")
        self.assertEqual(self.yaz("g.sifre", "Hesap şifre: Ornek2030x ve giriş yapıldı")["durum"], "gizli_veri")

    def test_kural_metni_gizli_sayilmaz(self) -> None:
        r = self.yaz("g.kural", "Örnek kural metni: şifre, kart, kimlik, doğrulama kodu: insan girer, model girmez. Tarih 2000-01-01 09:00")
        self.assertEqual(r["durum"], "eklendi")


class TestIslenmemisOtoEslesme(_Taban):
    KAYIT = (
        "Katalog raporu yayın salonu Kütüphane uzun liste, okuyucu sesi oda kaydı, "
        "final baskı Excel ile alınacak, koridor bölümü mavi ÖrnekA"
    )
    SATIR = (
        "- Katalog raporu uzun liste Kütüphane salonunda yayınlanacak, okuyucu sesi oda kaydı, "
        "final baskı Excel ile alınır"
    )

    def _kok(self) -> tuple[str, str, str]:
        kok = os.path.join(self.dizin, "kok")
        hk = os.path.join(self.dizin, "hafiza")
        os.makedirs(kok)
        os.makedirs(hk)
        k = os.path.join(kok, "KARARLAR.md")
        with open(k, "w", encoding="utf-8") as f:
            f.write("# KARARLAR\n\n- Eski karar satırı birinci metin burada duruyor\n")
        senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        return kok, hk, k

    def _ekle(self, k: str, satir: str) -> None:
        with open(k, "a", encoding="utf-8") as f:
            f.write("\n" + satir + "\n")
        st = os.stat(k)
        os.utime(k, (st.st_atime + 3, st.st_mtime + 3))

    def test_senkron_yonu_kayit_zaten_yazilmis(self) -> None:
        kok, hk, k = self._kok()
        self.yaz("katalog.liste", self.KAYIT, "katalog")
        self._ekle(k, self.SATIR)
        self._ekle(k, "- Yeni gezgin saha fotoğrafı gönderecek perşembe günü tekrar aranacak")
        s = senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        self.assertEqual(s["islenmemis_eklenen"], 2)
        self.assertEqual(s["oto_eslesen"], 1)
        satirlar = {r["durum"]: r for r in self.sorgula("SELECT * FROM islenmemis")}
        self.assertEqual(satirlar["islendi"]["islenen_anahtar"], "katalog.liste")
        self.assertEqual(satirlar["islendi"]["islem"], "oto_eslesme")
        self.assertIn("gezgin", satirlar["bekliyor"]["metin"])  # eşleşmeyen kuyrukta kalır

    def test_hafiza_yaz_yonu_kuyruk_onceden_dusmus(self) -> None:
        kok, hk, k = self._kok()
        self._ekle(k, self.SATIR)
        senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM islenmemis WHERE durum='bekliyor'")[0]["n"], 1)
        r = self.yaz("katalog.liste", self.KAYIT, "katalog")
        self.assertEqual(len(r.get("oto_islenen_satirlar", [])), 1)
        self.assertEqual(self.sorgula("SELECT islem FROM islenmemis")[0]["islem"], "oto_eslesme")

    def test_eski_kayit_eslesmez(self) -> None:
        kok, hk, k = self._kok()
        self.yaz("katalog.liste", self.KAYIT, "katalog")
        eski = (datetime.now(db.ISTANBUL_TZ) - timedelta(hours=2)).isoformat(timespec="seconds")
        c = db.baglan(self.db_yolu)
        c.execute("UPDATE hafiza SET guncelleme_zamani = ?", (eski,))
        c.close()
        self._ekle(k, self.SATIR)
        s = senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        self.assertEqual(s["oto_eslesen"], 0)
        self.assertEqual(self.sorgula("SELECT durum FROM islenmemis")[0]["durum"], "bekliyor")

    def test_beyin_isareti(self) -> None:
        kok, hk, k = self._kok()
        self.yaz("karar.x", "Harita bütçesi sabit kalır", "butce")
        self._ekle(k, "- 01.01 10:00 kullanıcı: harita bütçesi sabit kalsın -> beyin: karar.x")
        senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        r = self.sorgula("SELECT * FROM islenmemis")[0]
        self.assertEqual((r["durum"], r["islem"], r["islenen_anahtar"]), ("islendi", "beyin_isareti", "karar.x"))


class TestKancaDelta(_Taban):
    def test_yeni_kuyruk_satiri_bir_kez(self) -> None:
        g = {"session_id": "sef-1", "prompt": "merhaba beyin nasıl"}
        kanca.calistir(g, db_path=self.db_yolu)
        c = db.baglan(self.db_yolu)
        c.execute(
            "INSERT INTO islenmemis (dosya, satir_no, metin, karma, eklenme) VALUES ('KARARLAR.md', 9, 'Yeni düşen karar satırı denemesi', 'k1', ?)",
            (db._simdi_iso(),),
        )
        c.close()
        t2, _ = kanca.calistir({"session_id": "sef-1", "prompt": "tamam"}, db_path=self.db_yolu)
        self.assertIn("beyne işlenmemiş 1 satır", t2)
        self.assertIn("Yeni düşen karar satırı denemesi", t2)
        t3, _ = kanca.calistir({"session_id": "sef-1", "prompt": "tamam"}, db_path=self.db_yolu)
        self.assertNotIn("Yeni düşen karar", t3)

    def test_yeni_tasnifsiz_bir_kez_ve_isci_gormez(self) -> None:
        kanca.calistir({"session_id": "sef-2", "prompt": "merhaba beyin nasıl"}, db_path=self.db_yolu)
        c = db.baglan(self.db_yolu)
        c.execute(
            "INSERT INTO hafiza (anahtar,kategori,icerik,kaynak_model,kanit,kaynak_oturum_id,kaynak_ortam,guncelleme_zamani) "
            "VALUES ('eski.ham','karar','Eski kodla yazılan konusuz kayıt','sistem','','baska','',?)",
            (db._simdi_iso(),),
        )
        c.close()
        t2, _ = kanca.calistir({"session_id": "sef-2", "prompt": "tamam"}, db_path=self.db_yolu)
        self.assertIn("konusuz (tasnifsiz) 1 kayıt: eski.ham", t2)
        t3, _ = kanca.calistir({"session_id": "sef-2", "prompt": "tamam"}, db_path=self.db_yolu)
        self.assertNotIn("eski.ham", t3)

    def test_yeni_suresi_dolan_bir_kez(self) -> None:
        kanca.calistir({"session_id": "sef-3", "prompt": "merhaba beyin nasıl"}, db_path=self.db_yolu)
        self.yaz("gecici.karar", "Geçici deneme kararı yazıldı", "genel", gecerlilik_bitis=_bugun())
        yarin = (datetime.now(db.ISTANBUL_TZ) + timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0).isoformat()
        t2, _ = kanca.calistir({"session_id": "sef-3", "prompt": "tamam"}, simdi_iso=yarin, db_path=self.db_yolu)
        self.assertIn("gecici.karar (süresi doldu)", t2)
        t3, _ = kanca.calistir({"session_id": "sef-3", "prompt": "tamam"}, simdi_iso=yarin, db_path=self.db_yolu)
        self.assertNotIn("gecici.karar", t3)

    def test_kanca_hata_sayisi_brifte(self) -> None:
        with open(os.environ["MERKEZ_KANCA_LOG"], "w", encoding="utf-8") as f:
            f.write(
                f"[{datetime.now(db.ISTANBUL_TZ).isoformat(timespec='seconds')}] ms=3.00 ortam=claude_code oturum=x ilk_tur=0 "
                "rol=sef ata=0 karakter=0 hata=OperationalError: database is locked\n"
            )
        t1, _ = kanca.calistir({"session_id": "sef-4", "prompt": "merhaba beyin nasıl"}, db_path=self.db_yolu)
        self.assertIn("KANCA: son 24 saatte 1 hatalı çağrı", t1)
        self.assertEqual(saglik.topla(self.db_yolu)["kanca_hatalari_24s"]["sayi"], 1)


class TestBastirmaIcerikKarmasi(_Taban):
    def _kur(self):
        kok = os.path.join(self.dizin, "kok")
        hk = os.path.join(self.dizin, "hafiza")
        os.makedirs(kok)
        os.makedirs(hk)
        dosya = os.path.join(hk, "mesaj-yok.md")
        with open(dosya, "w", encoding="utf-8") as f:
            f.write("---\ndescription: Toplu mesaj yok\n---\nToplu mesaj gönderimi iptal, bir daha sorma.\n")
        return kok, hk, dosya

    def _dokun_yaz(self, dosya: str, metin: str) -> None:
        with open(dosya, "w", encoding="utf-8") as f:
            f.write(metin)
        st = os.stat(dosya)
        os.utime(dosya, (st.st_atime + 5, st.st_mtime + 5))

    def test_icerik_ayniysa_bastirilmis_degisirse_yeniden_girer(self) -> None:
        kok, hk, dosya = self._kur()
        senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        db.hafiza_ez(["not.mesaj-yok"], "deneme", db_path=self.db_yolu)
        b = self.sorgula("SELECT * FROM bastirilan WHERE anahtar = 'not.mesaj-yok'")[0]
        self.assertEqual(len(b["icerik_karma"]), 16)
        # aynı içerik, dosya yeniden yazıldı (mtime değişti): bastırılmış kalır
        self._dokun_yaz(dosya, open(dosya, encoding="utf-8").read())
        senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM hafiza WHERE anahtar = 'not.mesaj-yok'")[0]["n"], 0)
        # içerik değişti: ayna yeniden canlıya girer, bastırma düşer
        self._dokun_yaz(dosya, "---\ndescription: Toplu mesaj yok\n---\nToplu mesaj gönderimi iptal. DÜZELTME: yalnız kişi izin verirse.\n")
        s = senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM hafiza WHERE anahtar = 'not.mesaj-yok'")[0]["n"], 1)
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM bastirilan WHERE anahtar = 'not.mesaj-yok'")[0]["n"], 0)

    def test_eski_bastirilan_karmasiz_arsivden_karmalanir(self) -> None:
        kok, hk, dosya = self._kur()
        senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        db.hafiza_ez(["not.mesaj-yok"], "deneme", db_path=self.db_yolu)
        c = db.baglan(self.db_yolu)
        c.execute("UPDATE bastirilan SET icerik_karma = ''")
        c.close()
        self._dokun_yaz(dosya, open(dosya, encoding="utf-8").read())
        senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM hafiza WHERE anahtar = 'not.mesaj-yok'")[0]["n"], 0)
        self._dokun_yaz(dosya, "---\ndescription: x\n---\nTamamen yeni metin burada duruyor artık.\n")
        senkron.senkronla(kaynak_kok=kok, hafiza_klasoru=hk, db_path=self.db_yolu)
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM hafiza WHERE anahtar = 'not.mesaj-yok'")[0]["n"], 1)


class TestDirilenKayit(_Taban):
    def test_ezilmis_kayit_konusuz_yeniden_yazilinca_uyari(self) -> None:
        self.yaz("eski.karar", "Eski karar metni burada", "genel")
        self.yaz("yeni.karar", "Yeni karar metni burada tamamen farklı", "genel", eziyor=["eski.karar"])
        self.assertEqual(db.dirilen_kayitlar(db.baglan(self.db_yolu)), [])
        # eski kodlu süreç: konu sütunsuz ham INSERT
        c = db.baglan(self.db_yolu)
        c.execute(
            "INSERT INTO hafiza (anahtar,kategori,icerik,kaynak_model,kanit,kaynak_oturum_id,kaynak_ortam,guncelleme_zamani) "
            "VALUES ('eski.karar','karar','Eski karar metni burada','sistem','','','',?)",
            ((datetime.now(db.ISTANBUL_TZ) + timedelta(seconds=5)).isoformat(timespec="seconds"),),
        )
        d = db.dirilen_kayitlar(c)
        c.close()
        self.assertEqual([x["anahtar"] for x in d], ["eski.karar"])
        brif = db.beyin_durum_ozeti(db_path=self.db_yolu)
        self.assertIn("DİRİLEN KAYIT: eski.karar", brif)
        self.assertIn("yeni.karar ile ezilmişti", brif)
        # otomatik silinmedi
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM hafiza WHERE anahtar = 'eski.karar'")[0]["n"], 1)
        db.hafiza_ez(["eski.karar"], "dirilen indirildi", db_path=self.db_yolu)
        self.assertNotIn("DİRİLEN", db.beyin_durum_ozeti(db_path=self.db_yolu))


class TestGeriYukle(_Taban):
    def test_liste_plan_onay(self) -> None:
        self.yaz("a.bir", "birinci kayıt metni", "genel")
        klasor = os.path.join(self.dizin, "yedekler", "gunluk")
        os.makedirs(klasor)
        yedek = os.path.join(klasor, "beyin-20261101.db")
        src = sqlite3.connect(self.db_yolu)
        dst = sqlite3.connect(yedek)
        src.backup(dst)
        dst.close()
        src.close()
        self.yaz("a.iki", "ikinci kayıt metni sonradan geldi", "genel2")
        liste = geri_yukle.yedekleri_listele(self.db_yolu)
        self.assertEqual([(y["tarih"], y["sayilar"]["hafiza"]) for y in liste], [("2026-11-01", 1)])

        komut = [sys.executable, "-X", "utf8", os.path.join(BU, "geri_yukle.py")]
        r = subprocess.run(komut + ["--yedek", yedek], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 2)  # --db zorunlu
        r = subprocess.run(komut + ["--yedek", yedek, "--db", self.db_yolu], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("hiçbir şey değişmedi", r.stdout)
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM hafiza")[0]["n"], 2)
        r = subprocess.run(komut + ["--yedek", "beyin-20261101.db", "--db", self.db_yolu, "--onay"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("integrity_check: ok", r.stdout)
        self.assertEqual([x["anahtar"] for x in self.sorgula("SELECT anahtar FROM hafiza")], ["a.bir"])
        onces = [a for a in os.listdir(os.path.join(self.dizin, "yedekler", "geri-yukleme-oncesi")) if a.endswith(".db")]
        self.assertEqual(len(onces), 1)
        eski = sqlite3.connect(os.path.join(self.dizin, "yedekler", "geri-yukleme-oncesi", onces[0]))
        self.assertEqual(eski.execute("SELECT COUNT(*) FROM hafiza").fetchone()[0], 2)
        eski.close()

    def test_bozuk_yedek_yuklenmez(self) -> None:
        self.yaz("a.bir", "birinci kayıt metni", "genel")
        bozuk = os.path.join(self.dizin, "beyin-20261102.db")
        with open(bozuk, "wb") as f:
            f.write(b"SQLite format 3\x00" + b"\xff" * 5000)
        komut = [sys.executable, "-X", "utf8", os.path.join(BU, "geri_yukle.py"), "--yedek", bozuk, "--db", self.db_yolu, "--onay"]
        try:
            r = subprocess.run(komut, capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(r.returncode, 0)
        finally:
            pass
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM hafiza")[0]["n"], 1)


class TestK14ve16(_Taban):
    def test_onaylanan_oneri_reddedilince_is_park(self) -> None:
        o = db.gozlem_veya_oneri_ekle("oneri", "sistem_fikri", "Yeni sistem fikri", "ayrıntı metni", "opus", db_path=self.db_yolu)
        r = db.oneri_izin_isle(o["id"], "onayla", db_path=self.db_yolu)
        is_id = int(r["terfi_hedefi"].split(":")[1])
        self.assertEqual(self.sorgula("SELECT durum FROM is_kuyrugu WHERE id = ?", (is_id,))[0]["durum"], "sirada")
        r2 = db.oneri_izin_isle(o["id"], "reddet", db_path=self.db_yolu)
        self.assertEqual(r2["park_edilen_is"], is_id)
        satir = self.sorgula("SELECT durum, denetim_notu FROM is_kuyrugu WHERE id = ?", (is_id,))[0]
        self.assertEqual(satir["durum"], "park")
        self.assertIn("reddedildi", satir["denetim_notu"])

    def test_oturum_durumu_kullaniliyor(self) -> None:
        db.oturum_nabiz("oturum-x", ortam="claude_code", db_path=self.db_yolu)
        c = db.baglan(self.db_yolu)
        yarin = (datetime.now(db.ISTANBUL_TZ) + timedelta(days=2)).isoformat(timespec="seconds")
        self.assertEqual(db.oturumlari_kapat(c, yarin), 1)
        self.assertEqual(c.execute("SELECT durum FROM oturumlar").fetchone()[0], "kapandi")
        c.close()
        db.oturum_nabiz("oturum-x", ortam="claude_code", db_path=self.db_yolu)
        self.assertEqual(self.sorgula("SELECT durum FROM oturumlar")[0]["durum"], "aktif")

    def test_geri_al_ezen_uyarisi_ve_ezeni_ez(self) -> None:
        self.yaz("eski.k", "Eski karar metni burada", "genel")
        self.yaz("yeni.k", "Yeni karar metni burada tamamen farklı", "genel", eziyor=["eski.k"])
        aid = self.sorgula("SELECT id FROM hafiza_arsiv WHERE anahtar = 'eski.k'")[0]["id"]
        r = db.hafiza_geri_al(aid, db_path=self.db_yolu)
        self.assertTrue(any("ezen kayıt hâlâ canlı: yeni.k" in u for u in r["uyarilar"]))
        self.yaz("eski.m", "Mikrofon sehpası kısa tutulur", "genel3")
        self.yaz("yeni.m", "Sehpa yerine kolluk kullanılır artık", "genel3", eziyor=["eski.m"])
        aid2 = self.sorgula("SELECT id FROM hafiza_arsiv WHERE anahtar = 'eski.m'")[0]["id"]
        r2 = db.hafiza_geri_al(aid2, db_path=self.db_yolu, ezeni_ez=True)
        self.assertEqual(r2.get("ezilen_ezen"), "yeni.m")
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM hafiza WHERE anahtar = 'yeni.m'")[0]["n"], 0)

    def test_beklenen_zaman_ve_baska_oturum_uyarisi(self) -> None:
        r = self.yaz("kk.a", "ÖrnekB seçildi, renk kırmızı", "genel", kaynak_oturum_id="oturum-B")
        z = self.sorgula("SELECT guncelleme_zamani FROM hafiza WHERE anahtar = 'kk.a'")[0][0]
        # A oturumu eski zamanı bekliyor ama kayıt değişti
        red = self.yaz("kk.a", "ÖrnekA kırmızı", "genel", kaynak_oturum_id="oturum-A", beklenen_zaman="2020-01-01T00:00:00+03:00")
        self.assertEqual(red["durum"], "baska_oturum_degistirdi")
        ok = self.yaz("kk.a", "ÖrnekA kırmızı", "genel", kaynak_oturum_id="oturum-A", beklenen_zaman=z)
        self.assertEqual(ok["durum"], "guncellendi_eski_arsivlendi")
        self.assertIn("BAŞKA bir oturum (oturum-B)", ok["uyari_baska_oturum"])

    def test_cakisma_wal_kopyasi_sayilir_kendi_wal_sayilmaz(self) -> None:
        yol = os.path.join(self.dizin, "beyin.db")
        for ad in ("beyin.db", "beyin.db-wal", "beyin.db-shm", "beyin-PC.db-wal", "beyin (1).db"):
            open(os.path.join(self.dizin, ad), "w").close()
        self.assertEqual(db.cakisma_kopyalari(yol), ["beyin (1).db", "beyin-PC.db-wal"])

    def test_cekirdek_orkestrasyon_ekip_girer_ve_ilk_kart_600(self) -> None:
        for i in range(5):
            self.yaz(f"profil.k{i}", f"Profil kaydı {i} metni burada", "profil")
        self.yaz("orkestrasyon.ekip", "Ekip metni " + "uzun " * 130, "orkestrasyon-model")
        brif = db.beyin_durum_ozeti(db_path=self.db_yolu)
        self.assertIn("orkestrasyon.ekip", brif)
        uzun = self.yaz("kural.uzun", "Uzun kart " + "kelime " * 100, "kural-konu")
        brif = db.beyin_durum_ozeti(db_path=self.db_yolu, konu_ipucu="uzun kart kelime")
        satir = next(s for s in brif.splitlines() if s.strip().startswith("- kural.uzun"))
        self.assertGreater(len(satir), 560)

    def test_saglik_mcp_kaydet_yalniz_mcp_eski_alanina_yazar(self) -> None:
        self.yaz("m.a", "Bir kayıt metni burada", "genel")
        r = subprocess.run([sys.executable, "-X", "utf8", os.path.join(BU, "saglik.py"), "--mcp-kaydet", "--db", self.db_yolu],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        satir = self.sorgula("SELECT * FROM bakim_durumu WHERE id = 1")[0]
        self.assertIsInstance(satir["mcp_eski"], str)
        self.assertEqual(self.sorgula("SELECT COUNT(*) AS n FROM hafiza")[0]["n"], 1)

    def test_mcp_taramasi_test_dbde_kapali(self) -> None:
        self.assertFalse(db._mcp_taramasi_izinli(self.db_yolu))
        self.assertIsInstance(db.eski_mcp_surecleri_ozeti(0.5), str)


class TestSaglikOzeti(_Taban):
    def test_3ten_cok_kayitli_konular(self) -> None:
        for i in range(5):
            self.yaz(f"k.{i}", f"Kayıt {i} tamamen farklı konu metni {i * 7}", "kalabalik", kalsin=[f"k.{j}" for j in range(i)])
        r = saglik.topla(self.db_yolu)
        self.assertEqual(r["konular_3ten_cok"], {"kalabalik": 5})
        self.assertEqual(len(r["kalsin_ciftleri_14gun"]), 10)
        self.assertIn("anlamsal çelişkiyi kod çözemez", saglik._metin(r))




if __name__ == "__main__":
    unittest.main()
