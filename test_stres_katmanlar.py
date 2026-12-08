"""Merkez Beyin Faz 1 stres ve uç durum (edge-case) test paketi."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest

MERKEZ_BEYIN_DIR = os.path.dirname(os.path.abspath(__file__))
if MERKEZ_BEYIN_DIR not in sys.path:
    sys.path.insert(0, MERKEZ_BEYIN_DIR)

import db  # noqa: E402


class TestMerkezBeyinStresKatmanlar(unittest.TestCase):
    """Tüm Merkez Beyin katmanlarını uç değerlerle ve eşzamanlılıkla zorlar."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = os.path.join(self._tmpdir.name, "stres_beyin.db")

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_01_turkce_harf_ve_ozel_karakter_fts_like(self) -> None:
        """Türkçe karakterler, tırnaklar, SQL jokerleri ve enjeksiyon metinleri FTS5/LIKE'ı çökertmemeli."""
        db.hafiza_yaz(
            zorla=True,
            anahtar="tr.karakter",
            kategori="profil",
            icerik="Iğdır Şırnak Öğle Çiçek Üzüm İstanbul ağaç ıİğĞşŞöÖçÇüÜ",
            kaynak_model="carbon",
            db_path=self.db_path,
        )
        db.hafiza_yaz(
            zorla=True,
            anahtar="ozel.sql",
            kategori="kural",
            icerik="Enjeksiyon testi: '; DROP TABLE hafiza; -- tamamlandı",
            kaynak_model="opus",
            db_path=self.db_path,
        )
        db.hafiza_yaz(
            zorla=True,
            anahtar="ozel.joker",
            kategori="fiyat",
            icerik="İndirim %50_altcizgi ve \"çift\" 'tek' (parantez) *yıldız*",
            kaynak_model="fable",
            db_path=self.db_path,
        )

        # Türkçe harf aramaları (FTS5 unicode61)
        for kelime in ("Şırnak", "İstanbul", "Iğdır", "Öğle", "Çiçek", "Üzüm"):
            sonuc = db.hafiza_ara(sorgu=kelime, db_path=self.db_path)["sonuclar"]
            self.assertEqual(len(sonuc), 1, f"Türkçe kelime bulunamadı: {kelime}")
            self.assertEqual(sonuc[0]["anahtar"], "tr.karakter")

        # SQL injection benzeri sorgu FTS5/LIKE ile eşleşmeli ve tabloyu silmemeli
        inj_sonuc = db.hafiza_ara(sorgu="'; DROP TABLE hafiza; --", db_path=self.db_path)["sonuclar"]
        self.assertEqual(len(inj_sonuc), 1)
        self.assertEqual(inj_sonuc[0]["anahtar"], "ozel.sql")

        # Tırnak, parantez, yıldız ve joker kaçış kontrolleri
        for sorgu, beklenen_anahtar in (
            ("%50_altcizgi", "ozel.joker"),
            ('"çift"', "ozel.joker"),
            ("'tek'", "ozel.joker"),
            ("(parantez)", "ozel.joker"),
            ("*yıldız*", "ozel.joker"),
        ):
            res = db.hafiza_ara(sorgu=sorgu, db_path=self.db_path)["sonuclar"]
            self.assertEqual(len(res), 1, f"Özel karakterli sorgu eşleşmedi: {sorgu}")
            self.assertEqual(res[0]["anahtar"], beklenen_anahtar)

        # Sadece joker/noktalama içeren sorgular LIKE kaçışına düşmeli ve tüm tabloyu getirmemeli
        for sadece_joker, beklenen_anahtar in (
            ("%", "ozel.joker"),
            ("_", "ozel.joker"),
            ("*", "ozel.joker"),
            (";", "ozel.sql"),
            ("DROP TABLE", "ozel.sql"),
        ):
            res = db.hafiza_ara(sorgu=sadece_joker, db_path=self.db_path)["sonuclar"]
            self.assertEqual(len(res), 1, f"LIKE kaçışı sızdırdı veya bulamadı: {sadece_joker}")
            self.assertEqual(res[0]["anahtar"], beklenen_anahtar)

        # Yalnızca anlamsız noktalama çökmemeli
        self.assertEqual(db.hafiza_ara(sorgu="((()))", db_path=self.db_path)["sonuclar"], [])

        # Tablonun tüm kayıtları hala sağlam olmalı
        tum = db.hafiza_ara(sorgu="", limit=10, db_path=self.db_path)["sonuclar"]
        self.assertEqual(len(tum), 3)

    def test_02_ardisik_50_karar_ezme_ve_arsiv_zinciri(self) -> None:
        """Aynı anahtar 50 kez güncellendiğinde canlıda sadece 50., arşivde 1..49 tam durmalı."""
        modeller = ["fable", "carbon", "neon", "opus"]
        for i in range(1, 51):
            model = modeller[(i - 1) % len(modeller)]
            sonuc = db.hafiza_yaz(
                zorla=True,
                anahtar="karar.paket_standart",
                kategori="karar",
                icerik=f"Karar v{i}",
                kaynak_model=model,
                kanit=f"tur#{i}",
                neden=f"Revize adımı {i}",
                db_path=self.db_path,
            )
            if i == 1:
                self.assertEqual(sonuc["durum"], "eklendi")
            else:
                self.assertEqual(sonuc["durum"], "guncellendi_eski_arsivlendi")
                self.assertEqual(sonuc["eski_icerik"], f"Karar v{i - 1}")

        # Aynı içerik tekrar yazılırsa arşiv şişmemeli
        tekrar = db.hafiza_yaz(
            zorla=True,
            anahtar="karar.paket_standart",
            kategori="karar",
            icerik="Karar v50",
            kaynak_model="opus",
            db_path=self.db_path,
        )
        self.assertEqual(tekrar["durum"], "degisiklik_yok")

        canli_arama = db.hafiza_ara(
            sorgu="karar.paket_standart",
            arsiv_dahil=False,
            limit=100,
            db_path=self.db_path,
        )
        self.assertEqual(len(canli_arama["sonuclar"]), 1)
        self.assertEqual(canli_arama["sonuclar"][0]["icerik"], "Karar v50")
        self.assertEqual(canli_arama["sonuclar"][0]["kaynak_model"], modeller[49 % 4])
        self.assertEqual(canli_arama["arsiv"], [])

        conn = db.baglan(self.db_path)
        try:
            canli_sayi = conn.execute(
                "SELECT COUNT(*) FROM hafiza WHERE anahtar = 'karar.paket_standart'"
            ).fetchone()[0]
            arsiv_satirlar = conn.execute(
                "SELECT eski_icerik, eski_kaynak_model, degistiren_model "
                "FROM hafiza_arsiv WHERE anahtar = 'karar.paket_standart' ORDER BY id ASC"
            ).fetchall()
        finally:
            conn.close()

        self.assertEqual(canli_sayi, 1)
        self.assertEqual(len(arsiv_satirlar), 49)
        self.assertEqual([r["eski_icerik"] for r in arsiv_satirlar], [f"Karar v{i}" for i in range(1, 50)])
        self.assertEqual(arsiv_satirlar[0]["eski_kaynak_model"], "fable")
        self.assertEqual(arsiv_satirlar[0]["degistiren_model"], "carbon")

    def test_03_eszamanli_coklu_ajan_wal_stres(self) -> None:
        """6 ajan thread'i aynı anda 20'şer kayıt yazmalı; lock hatası 0, toplam 120 işlem tam olmalı."""
        ajanlar = ["fable", "carbon", "neon", "opus", "haiku", "arkaplan"]
        bariyer = threading.Barrier(len(ajanlar))
        hatalar: list[tuple[str, BaseException]] = []
        basarili_islem_sayisi = 0
        kilit = threading.Lock()

        def isci(ajan: str) -> None:
            nonlocal basarili_islem_sayisi
            try:
                bariyer.wait(timeout=10)
                yerel_basari = 0
                for idx in range(5):
                    db.hafiza_yaz(
                        zorla=True,
                        anahtar=f"conc.{ajan}.{idx}",
                        kategori="karar",
                        icerik=f"{ajan} eşzamanlı karar {idx}",
                        kaynak_model=ajan,
                        db_path=self.db_path,
                    )
                    yerel_basari += 1

                    db.is_ekle_veya_guncelle(
                        kulvar="para" if idx % 2 == 0 else "sistem",
                        baslik=f"{ajan} iş #{idx}",
                        atanan_rol=f"{ajan}_isci",
                        denetci_rol="denetci_rol_x",
                        db_path=self.db_path,
                    )
                    yerel_basari += 1

                    db.gozlem_veya_oneri_ekle(
                        tur="oneri",
                        kategori="sistem_iyilestirme",
                        baslik=f"Eşzamanlı öneri {ajan} numara {idx}",
                        detay="WAL eşzamanlılık testi",
                        ureten_model=ajan,
                        db_path=self.db_path,
                    )
                    yerel_basari += 1

                    db.oturum_nabiz(
                        oturum_id=f"oturum_{ajan}",
                        ortam="claude_code" if ajan in ("fable", "opus", "haiku") else "antigravity",
                        model=ajan,
                        tur_artis=1,
                        tahmini_token=1000 * (idx + 1),
                        db_path=self.db_path,
                    )
                    yerel_basari += 1

                with kilit:
                    basarili_islem_sayisi += yerel_basari
            except BaseException as exc:  # pragma: no cover - hata yakalama doğrulaması
                with kilit:
                    hatalar.append((ajan, exc))

        threadler = [threading.Thread(target=isci, args=(a,)) for a in ajanlar]
        for t in threadler:
            t.start()
        for t in threadler:
            t.join(timeout=30)

        self.assertEqual(hatalar, [], f"Eşzamanlı yazma hatası oluştu: {hatalar}")
        self.assertEqual(basarili_islem_sayisi, 120)

        conn = db.baglan(self.db_path)
        try:
            hafiza_say = conn.execute("SELECT COUNT(*) FROM hafiza").fetchone()[0]
            is_say = conn.execute("SELECT COUNT(*) FROM is_kuyrugu").fetchone()[0]
            oneri_say = conn.execute("SELECT COUNT(*) FROM gozlem_ve_oneriler").fetchone()[0]
            oturum_say = conn.execute("SELECT COUNT(*) FROM oturumlar").fetchone()[0]
            toplam_tur = conn.execute("SELECT SUM(tur_sayisi) FROM oturumlar").fetchone()[0]
        finally:
            conn.close()

        self.assertEqual(hafiza_say, 30)
        self.assertEqual(is_say, 30)
        self.assertEqual(oneri_say, 30)
        self.assertEqual(oturum_say, 6)
        self.assertEqual(toplam_tur, 30)

    def test_04_oneri_kismi_benzerlik_ve_tam_ret_engeli(self) -> None:
        """Reddedilen önerinin kısmi benzeri uyarı vermeli, Türkçe büyük/küçük aynı başlık engellenmeli."""
        ilk = db.gozlem_veya_oneri_ekle(
            tur="oneri",
            kategori="icerik_fikri",
            baslik="Kırlangıç oyun kanalı açalım",
            detay="Her gün kısa tur oynayalım.",
            ureten_model="neon",
            db_path=self.db_path,
        )
        self.assertEqual(ilk["durum"], "izin_bekliyor_eklendi")

        ret = db.oneri_izin_isle(
            oneri_id=ilk["id"],
            karar="reddet",
            kullanici_notu="Bu kulvar şu an öncelik değil",
            db_path=self.db_path,
        )
        self.assertEqual(ret["yeni_durum"], "reddedildi")

        # Kısmi kelime benzerliği: "Kırlangıç" ve "oyun" ortak
        benzer = db.gozlem_veya_oneri_ekle(
            tur="oneri",
            kategori="icerik_fikri",
            baslik="Kırlangıç oyun serisi yapalım",
            detay="Kısa seri deneyelim.",
            ureten_model="fable",
            db_path=self.db_path,
        )
        self.assertEqual(benzer["durum"], "izin_bekliyor_eklendi")
        self.assertTrue(benzer["benzer_ret_uyarisi"])
        self.assertEqual(benzer["benzer_ret_uyarisi"][0]["id"], ilk["id"])
        self.assertEqual(benzer["benzer_ret_uyarisi"][0]["kullanici_notu"], "Bu kulvar şu an öncelik değil")
        self.assertIn("kırlangıç", benzer["benzer_ret_uyarisi"][0]["ortak_kelimeler"])
        self.assertIn("oyun", benzer["benzer_ret_uyarisi"][0]["ortak_kelimeler"])

        # Birebir aynı başlık (Türkçe İ/ı farkıyla) tamamen engellenmeli
        tekrar = db.gozlem_veya_oneri_ekle(
            tur="oneri",
            kategori="icerik_fikri",
            baslik="KIRLANGIÇ OYUN KANALI AÇALIM",
            detay="Tekrar deneme",
            ureten_model="carbon",
            db_path=self.db_path,
        )
        self.assertEqual(tekrar["durum"], "reddedilmis_tekrar_engellendi")
        self.assertEqual(tekrar["reddedilen_id"], ilk["id"])
        self.assertEqual(tekrar["kullanici_notu"], "Bu kulvar şu an öncelik değil")

    def test_05_oneri_terfi_zinciri_para_icerik_gozlem(self) -> None:
        """Onaylanan para_firsati iş kuyruğuna kulvar='para' olarak, icerik_fikri boruya, gozlem hafızaya düşmeli."""
        para_oneri = db.gozlem_veya_oneri_ekle(
            tur="oneri",
            kategori="para_firsati",
            baslik="Kütüphane kataloğuna arama botu ekle",
            detay="İlk 3 şube için hızlı pilot kurulum hazırla.",
            ureten_model="opus",
            db_path=self.db_path,
        )
        # hedef_kulvar='sistem' verilse dahi para_firsati kulvar='para' olmalı
        para_karar = db.oneri_izin_isle(
            oneri_id=para_oneri["id"],
            karar="onayla",
            kullanici_notu="Bas, hemen başla",
            hedef_kulvar="sistem",
            db_path=self.db_path,
        )
        self.assertTrue(para_karar["terfi_hedefi"].startswith("is_kuyrugu:"))
        is_id = int(para_karar["terfi_hedefi"].split(":")[1])
        para_isler = db.is_listele(kulvar="para", db_path=self.db_path)["isler"]
        self.assertEqual(len(para_isler), 1)
        self.assertEqual(para_isler[0]["id"], is_id)
        self.assertEqual(para_isler[0]["kulvar"], "para")

        # İkinci kez onaylama idempotent olmalı, kopya iş açmamalı
        tekrar_onay = db.oneri_izin_isle(oneri_id=para_oneri["id"], karar="onayla", db_path=self.db_path)
        self.assertEqual(tekrar_onay["terfi_hedefi"], para_karar["terfi_hedefi"])
        self.assertEqual(len(db.is_listele(kulvar="para", db_path=self.db_path)["isler"]), 1)

        # icerik_fikri -> icerik_hatti
        icerik_oneri = db.gozlem_veya_oneri_ekle(
            tur="oneri",
            kategori="icerik_fikri",
            baslik="Gece vardiyası otomasyon günlüğü",
            detay="30 sn kısa hikaye",
            ureten_model="fable",
            db_path=self.db_path,
        )
        icerik_karar = db.oneri_izin_isle(
            oneri_id=icerik_oneri["id"],
            karar="onayla",
            kanal_kodu="kanal2_ig",
            db_path=self.db_path,
        )
        self.assertTrue(icerik_karar["terfi_hedefi"].startswith("icerik_hatti:"))
        borudakiler = db.icerik_listele(kanal_kodu="kanal2_ig", db_path=self.db_path)["icerikler"]
        self.assertEqual(len(borudakiler), 1)
        self.assertEqual(borudakiler[0]["asama"], "tohum")

        # gozlem -> hafiza
        gozlem = db.gozlem_veya_oneri_ekle(
            tur="gozlem",
            kategori="profil_ogrenimi",
            baslik="Sabah 10-11 para odağı",
            detay="Ornek gozlem: gun basinda once acil islere bakilir.",
            ureten_model="sonnet",
            db_path=self.db_path,
        )
        gozlem_karar = db.oneri_izin_isle(
            oneri_id=gozlem["id"],
            karar="onayla",
            hedef_anahtar="calisma.sabah_para_odagi",
            db_path=self.db_path,
        )
        self.assertEqual(gozlem_karar["terfi_hedefi"], "hafiza:calisma.sabah_para_odagi")
        hafiza_sonuc = db.hafiza_ara(sorgu="calisma.sabah_para_odagi", db_path=self.db_path)["sonuclar"]
        self.assertEqual(len(hafiza_sonuc), 1)

    def test_06_orkestrasyon_tum_rol_kombinasyonlari(self) -> None:
        """Tüm rollerde boş denetçi karşı mahalleye atanmalı, aynı rol her zaman ValueError vermeli."""
        # Kural: üreten kim olursa olsun otomatik denetçi opus_denetci
        beklenen_denetciler = {
            "carbon": "opus_denetci",
            "neon": "opus_denetci",
            "fable": "opus_denetci",
            "opus": "opus_denetci",
            "sonnet": "opus_denetci",
            "arkaplan": "opus_denetci",
        }
        olusturulan_idler: dict[str, int] = {}

        for rol, beklenen_denetci in beklenen_denetciler.items():
            eklenen = db.is_ekle_veya_guncelle(
                kulvar="sistem",
                baslik=f"{rol} görevi",
                atanan_rol=rol,
                denetci_rol="",
                db_path=self.db_path,
            )
            atanan_denetci = eklenen["is"]["denetci_rol"]
            self.assertEqual(atanan_denetci, beklenen_denetci, f"Yanlış otomatik denetçi: {rol}")
            self.assertNotEqual(atanan_denetci, rol)
            olusturulan_idler[rol] = eklenen["id"]

            # Aynı rol verildiğinde yeni işte ValueError
            with self.assertRaises(ValueError):
                db.is_ekle_veya_guncelle(
                    kulvar="sistem",
                    baslik=f"{rol} kendi denetimi",
                    atanan_rol=rol,
                    denetci_rol=rol,
                    db_path=self.db_path,
                )

            # Mevcut işte denetci_rol == atanan_rol güncellemesi ValueError
            with self.assertRaises(ValueError):
                db.is_ekle_veya_guncelle(
                    is_id=olusturulan_idler[rol],
                    denetci_rol=rol,
                    db_path=self.db_path,
                )

    def test_07_bekliyor_kullanici_tavan_uyarisi_ve_kismi_guncelleme(self) -> None:
        """bekliyor_kullanici > 3 iken tavan uyarısı dönmeli; kısmi güncelleme mevcut alanları korumalı."""
        for i in range(1, 4):
            res = db.is_ekle_veya_guncelle(
                kulvar="para",
                baslik=f"Bekleyen iş #{i}",
                brif=f"Brif #{i}",
                atanan_rol="neon",
                durum="bekliyor_kullanici",
                db_path=self.db_path,
            )
            self.assertEqual(res["bekliyor_kullanici_sayisi"], i)
            self.assertEqual(res["tavan_uyarisi"], "")

        self.assertFalse(db.is_listele(db_path=self.db_path)["tavan_asildi"])
        ozet_3 = db.beyin_durum_ozeti(db_path=self.db_path)
        self.assertIn("KULLANICIYI BEKLEYEN (tüm kulvarlar): 3/3", ozet_3)
        self.assertNotIn("[TAVAN AŞILDI >3!]", ozet_3)

        # 4. iş tavanı aşmalı
        res4 = db.is_ekle_veya_guncelle(
            kulvar="para",
            baslik="Bekleyen iş #4",
            brif="Brif #4",
            kabul_olcutleri="Kabul #4",
            atanan_rol="fable",
            oncelik=1,
            durum="bekliyor_kullanici",
            db_path=self.db_path,
        )
        self.assertEqual(res4["bekliyor_kullanici_sayisi"], 4)
        self.assertTrue(bool(res4["tavan_uyarisi"]))
        self.assertTrue(db.is_listele(db_path=self.db_path)["tavan_asildi"])

        ozet_4 = db.beyin_durum_ozeti(db_path=self.db_path)
        self.assertIn("KULLANICIYI BEKLEYEN (tüm kulvarlar): 4/3 [TAVAN AŞILDI >3!]", ozet_4)

        # Kısmi güncelleme: sadece durum="denetimde" gönderilince diğer alanlar silinmemeli
        guncel = db.is_ekle_veya_guncelle(
            is_id=res4["id"],
            durum="denetimde",
            db_path=self.db_path,
        )
        kayit = guncel["is"]
        self.assertEqual(kayit["durum"], "denetimde")
        self.assertEqual(kayit["baslik"], "Bekleyen iş #4")
        self.assertEqual(kayit["brif"], "Brif #4")
        self.assertEqual(kayit["kabul_olcutleri"], "Kabul #4")
        self.assertEqual(kayit["kulvar"], "para")
        self.assertEqual(kayit["atanan_rol"], "fable")
        self.assertEqual(kayit["oncelik"], 1)
        self.assertEqual(guncel["bekliyor_kullanici_sayisi"], 3)

    def test_08_icerik_borusu_tam_yasam_dongusu(self) -> None:
        """İçerik tüm 9 aşamadan hatasız geçmeli; yayina_hazir iken [HAZIR], yayinlandi olunca listeden düşmeli."""
        db.kanal_ekle_veya_guncelle(
            kod="kanal1_ig",
            ad="Kanal1 Ana",
            platform="web",
            format="short",
            durum="aktif",
            takvim_kurali="Haftada 3 reel",
            db_path=self.db_path,
        )

        ilk = db.icerik_ekle_veya_guncelle(
            kanal_kodu="kanal1_ig",
            baslik="Yapay zeka değil çırak hikayesi",
            kaynak_tohum="Okuyucu salon ziyareti",
            asama="tohum",
            db_path=self.db_path,
        )
        icerik_id = ilk["id"]
        self.assertEqual(ilk["icerik"]["asama"], "tohum")

        sonraki_asamalar = [
            ("kanca_secimi", {"kancalar_json": '["Kanca 1", "Kanca 2"]'}),
            ("senaryo", {"senaryo_yolu": "icerik/senaryo_01.md"}),
            ("senaryo_denetim", {"denetci_hukmu": "Opus: ritim iyi, geç"}),
            ("ses_whisper", {"ses_yolu": "icerik/ses_01.wav"}),
            ("gorsel_kurgu", {"video_yolu": "icerik/taslak_01.mp4"}),
            ("gorsel_denetim", {"denetci_hukmu": "kullanıcı: doğru yol"}),
            ("yayina_hazir", {"planlanan_yayin_zamani": "2026-11-30T19:00:00+03:00"}),
        ]

        for asama, ek_alanlar in sonraki_asamalar:
            guncel = db.icerik_ekle_veya_guncelle(
                icerik_id=icerik_id,
                asama=asama,
                db_path=self.db_path,
                **ek_alanlar,
            )
            self.assertEqual(guncel["icerik"]["asama"], asama)
            self.assertEqual(guncel["icerik"]["baslik"], "Yapay zeka değil çırak hikayesi")
            self.assertEqual(guncel["icerik"]["kanal_kodu"], "kanal1_ig")

        # yayina_hazir aşamasında beyin_durum_ozeti içinde [HAZIR] görünmeli
        ozet_hazir = db.beyin_durum_ozeti(db_path=self.db_path)
        self.assertIn("Yayına hazır: 1", ozet_hazir)
        self.assertIn(f"[HAZIR] #{icerik_id} (kanal1_ig) Yapay zeka değil çırak hikayesi", ozet_hazir)

        # yayinlandi aşamasına geçince özetten düşmeli
        son = db.icerik_ekle_veya_guncelle(
            icerik_id=icerik_id,
            asama="yayinlandi",
            db_path=self.db_path,
        )
        self.assertEqual(son["icerik"]["asama"], "yayinlandi")
        self.assertEqual(son["icerik"]["video_yolu"], "icerik/taslak_01.mp4")

        ozet_yayinlandi = db.beyin_durum_ozeti(db_path=self.db_path)
        self.assertIn("Yayına hazır: 0", ozet_yayinlandi)
        self.assertNotIn("[HAZIR]", ozet_yayinlandi)
        self.assertNotIn("Yapay zeka değil çırak hikayesi", ozet_yayinlandi)

    def test_09_oturum_devir_tur_ve_token_sinir_degerleri(self) -> None:
        """49/50 tur, 74/75 tur, 299.999/300.000 token ve 399.999/400.000 token sınırları tam tutmalı."""
        t0 = "2026-11-29T12:00:00+03:00"
        t1 = "2026-11-29T12:05:00+03:00"

        # 49 tur vs 50 tur
        r49 = db.oturum_nabiz("o_tur", tur_artis=49, tahmini_token=1000, simdi_iso=t0, db_path=self.db_path)
        self.assertEqual(r49["tur_sayisi"], 49)
        self.assertEqual(r49["devir_durumu"], "normal")

        r50 = db.oturum_nabiz("o_tur", tur_artis=1, tahmini_token=1000, simdi_iso=t1, db_path=self.db_path)
        self.assertEqual(r50["tur_sayisi"], 50)
        self.assertEqual(r50["devir_durumu"], "yumusak_devir")

        # 74 tur vs 75 tur
        r74 = db.oturum_nabiz("o_tur", tur_artis=24, tahmini_token=1000, simdi_iso=t1, db_path=self.db_path)
        self.assertEqual(r74["tur_sayisi"], 74)
        self.assertEqual(r74["devir_durumu"], "yumusak_devir")

        r75 = db.oturum_nabiz("o_tur", tur_artis=1, tahmini_token=1000, simdi_iso=t1, db_path=self.db_path)
        self.assertEqual(r75["tur_sayisi"], 75)
        self.assertEqual(r75["devir_durumu"], "sert_devir")

        # 199.999 vs 200.000 token, 399.999 vs 400.000 token
        tok_149 = db.oturum_nabiz("o_tok", tur_artis=1, tahmini_token=199999, simdi_iso=t0, db_path=self.db_path)
        self.assertEqual(tok_149["devir_durumu"], "normal")

        tok_150 = db.oturum_nabiz("o_tok", tur_artis=1, tahmini_token=200000, simdi_iso=t1, db_path=self.db_path)
        self.assertEqual(tok_150["devir_durumu"], "yumusak_devir")

        tok_219 = db.oturum_nabiz("o_tok", tur_artis=1, tahmini_token=399999, simdi_iso=t1, db_path=self.db_path)
        self.assertEqual(tok_219["devir_durumu"], "yumusak_devir")

        tok_220 = db.oturum_nabiz("o_tok", tur_artis=1, tahmini_token=400000, simdi_iso=t1, db_path=self.db_path)
        self.assertEqual(tok_220["devir_durumu"], "sert_devir")

    def test_10_oturum_devir_mola_sinir_degerleri(self) -> None:
        """59.9 dk vs 60.0 dk mola sınırı tur<10 ve tur>=10 durumlarında doğru ayrılmalı."""
        t0 = "2026-11-29T10:00:00+03:00"
        t_59_9 = "2026-11-29T10:59:54+03:00"
        t_60_0 = "2026-11-29T11:00:00+03:00"

        # Durum A: tur < 10 ve mola == 60.0 -> normal (bedava devir tetiklenmez)
        db.oturum_nabiz("mola_az_tur", tur_artis=8, tahmini_token=5000, simdi_iso=t0, db_path=self.db_path)
        az_tur_60 = db.oturum_nabiz("mola_az_tur", tur_artis=1, tahmini_token=6000, simdi_iso=t_60_0, db_path=self.db_path)
        self.assertEqual(az_tur_60["tur_sayisi"], 9)
        self.assertEqual(az_tur_60["mola_dakika"], 60.0)
        self.assertEqual(az_tur_60["devir_durumu"], "normal")

        # Durum B: tur >= 10 ama mola == 59.9 -> normal
        db.oturum_nabiz("mola_59_9", tur_artis=9, tahmini_token=5000, simdi_iso=t0, db_path=self.db_path)
        yuksek_tur_59_9 = db.oturum_nabiz("mola_59_9", tur_artis=1, tahmini_token=6000, simdi_iso=t_59_9, db_path=self.db_path)
        self.assertEqual(yuksek_tur_59_9["tur_sayisi"], 10)
        self.assertEqual(yuksek_tur_59_9["mola_dakika"], 59.9)
        self.assertEqual(yuksek_tur_59_9["devir_durumu"], "normal")

        # Durum C: tur >= 10 ve mola == 60.0 -> mola_bedava_devir
        db.oturum_nabiz("mola_60_0", tur_artis=9, tahmini_token=5000, simdi_iso=t0, db_path=self.db_path)
        yuksek_tur_60_0 = db.oturum_nabiz("mola_60_0", tur_artis=1, tahmini_token=6000, simdi_iso=t_60_0, db_path=self.db_path)
        self.assertEqual(yuksek_tur_60_0["tur_sayisi"], 10)
        self.assertEqual(yuksek_tur_60_0["mola_dakika"], 60.0)
        self.assertEqual(yuksek_tur_60_0["devir_durumu"], "mola_bedava_devir")

    def test_11_saat_bloklari_gece_yarisi_ve_sinir_gecisleri(self) -> None:
        """01:59, 02:00, 09:59, 10:00, 18:44, 18:45, 23:29, 23:30 sınırlarının tamamı doğru blok dönmeli."""
        sinirlar = [
            ("2026-11-29T01:59:00+03:00", "GECE ÜRETİM / SOHBET BLOĞU"),
            ("2026-11-29T02:00:00+03:00", "GECE GEÇ SAAT UYARISI"),
            ("2026-11-29T09:59:00+03:00", "GECE GEÇ SAAT UYARISI"),
            ("2026-11-29T10:00:00+03:00", "GÜNDÜZ ÇALIŞMA BLOĞU"),
            ("2026-11-29T18:44:00+03:00", "GÜNDÜZ ÇALIŞMA BLOĞU"),
            ("2026-11-29T18:45:00+03:00", "AKŞAM KARAR BLOĞU"),
            ("2026-11-29T23:29:00+03:00", "AKŞAM KARAR BLOĞU"),
            ("2026-11-29T23:30:00+03:00", "GECE ÜRETİM / SOHBET BLOĞU"),
            # UTC -> TR (+03:00) dönüşümü de doğrulanmalı (07:00 UTC = 10:00 TR)
            ("2026-11-29T07:00:00+00:00", "GÜNDÜZ ÇALIŞMA BLOĞU"),
        ]
        for iso_zaman, beklenen_blok in sinirlar:
            ozet = db.beyin_durum_ozeti(simdi_iso=iso_zaman, db_path=self.db_path)
            self.assertIn(f"BLOK: {beklenen_blok}", ozet, f"Saat sınırında yanlış blok: {iso_zaman}")

    def test_12_mcp_sunucusu_bozuk_girdi_fuzzing(self) -> None:
        """mcp_beyin.py alt süreci bozuk JSON, boş satır, bilinmeyen metot ve eksik parametrede çökmemeli."""
        mcp_yolu = os.path.join(MERKEZ_BEYIN_DIR, "mcp_beyin.py")
        env = os.environ.copy()
        env["MERKEZ_BEYIN_DB"] = self.db_path

        girdiler = [
            "",
            "   \t   ",
            "{bozuk json burada!!!",
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "foo/bar"}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "hafiza_yaz", "arguments": {"anahtar": "eksik_param"}},
                }
            ),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "oneri_izin_isle", "arguments": {"karar": "onayla", "oneri_id": 999999}},
                }
            ),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "oneri_izin_isle", "arguments": {"karar": "onayla", "oneri_id": "abc"}},
                }
            ),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "olmayan_arac", "arguments": {}},
                }
            ),
            json.dumps({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {}}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05"},
                }
            ),
            json.dumps({"jsonrpc": "2.0", "id": 11, "method": "tools/list"}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 12,
                    "method": "tools/call",
                    "params": {"name": "beyin_durum_ozeti", "arguments": {"konu_ipucu": "fuzz"}},
                }
            ),
        ]

        proc = subprocess.Popen(
            [sys.executable, mcp_yolu],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            text=True,
            encoding="utf-8",
        )
        stdout, stderr = proc.communicate("\n".join(girdiler) + "\n", timeout=15)

        self.assertEqual(proc.returncode, 0, f"MCP sunucusu çöktü, stderr: {stderr}")
        self.assertEqual(stderr.strip(), "")

        yanitlar = {
            obj["id"]: obj
            for obj in (json.loads(s) for s in stdout.splitlines() if s.strip())
        }

        self.assertEqual(yanitlar[1]["error"]["code"], -32601)
        for hata_id in (2, 3, 4, 5, 6):
            self.assertTrue(yanitlar[hata_id]["result"].get("isError"), f"id={hata_id} isError dönmeliydi")

        self.assertEqual(yanitlar[10]["result"]["serverInfo"]["name"], "merkez-beyin")
        self.assertEqual(len(yanitlar[11]["result"]["tools"]), 13)
        self.assertFalse(yanitlar[12]["result"].get("isError", False))
        self.assertIn("MERKEZ BEYİN", yanitlar[12]["result"]["content"][0]["text"])

    def test_13_is_listele_para_oncelik_ve_filtreler(self) -> None:
        """is_listele sıralamasında para kulvarı düşük öncelikli olsa bile diğer kulvarların önünde gelmeli."""
        db.is_ekle_veya_guncelle(kulvar="sistem", baslik="Acil sistem işi", oncelik=1, atanan_rol="carbon", db_path=self.db_path)
        db.is_ekle_veya_guncelle(kulvar="icerik", baslik="Acil içerik işi", oncelik=1, atanan_rol="fable", db_path=self.db_path)
        db.is_ekle_veya_guncelle(kulvar="para", baslik="Okuyucu anketi", oncelik=3, atanan_rol="neon", db_path=self.db_path)
        db.is_ekle_veya_guncelle(kulvar="kisisel", baslik="Kişisel not", oncelik=1, atanan_rol="opus", db_path=self.db_path)

        sirali = db.is_listele(db_path=self.db_path)["isler"]
        self.assertEqual(sirali[0]["kulvar"], "para")
        self.assertEqual(sirali[0]["baslik"], "Okuyucu anketi")

        neon_isler = db.is_listele(atanan_rol="neon", db_path=self.db_path)["isler"]
        self.assertEqual(len(neon_isler), 1)
        self.assertEqual(neon_isler[0]["baslik"], "Okuyucu anketi")

    def test_14_bos_ve_gecersiz_girdi_dogrulamasi(self) -> None:
        """Boş anahtar/başlık/ID ve geçersiz enum değerleri sessizce geçmek yerine ValueError fırlatmalı."""
        with self.assertRaises(ValueError):
            db.hafiza_yaz(zorla=True, anahtar="   ", kategori="karar", icerik="x", db_path=self.db_path)
        with self.assertRaises(ValueError):
            db.hafiza_yaz(zorla=True, anahtar="k", kategori="  ", icerik="x", db_path=self.db_path)
        with self.assertRaises(ValueError):
            db.gozlem_veya_oneri_ekle("yanlis_tur", "uyari", "başlık", "detay", "opus", db_path=self.db_path)
        with self.assertRaises(ValueError):
            db.gozlem_veya_oneri_ekle("oneri", "uyari", "   ", "detay", "opus", db_path=self.db_path)
        with self.assertRaises(ValueError):
            db.oneri_izin_isle(1, "belki", db_path=self.db_path)
        with self.assertRaises(ValueError):
            db.oneri_izin_isle(999, "onayla", db_path=self.db_path)
        with self.assertRaises(ValueError):
            db.is_ekle_veya_guncelle(baslik="   ", db_path=self.db_path)
        with self.assertRaises(ValueError):
            db.is_ekle_veya_guncelle(is_id=999, durum="bitti", db_path=self.db_path)
        with self.assertRaises(ValueError):
            db.kanal_ekle_veya_guncelle(kod="  ", ad="A", platform="ig", db_path=self.db_path)
        with self.assertRaises(ValueError):
            db.icerik_ekle_veya_guncelle(kanal_kodu="", baslik="B", db_path=self.db_path)
        with self.assertRaises(ValueError):
            db.icerik_ekle_veya_guncelle(icerik_id=999, asama="senaryo", db_path=self.db_path)
        with self.assertRaises(ValueError):
            db.oturum_nabiz(oturum_id="  ", db_path=self.db_path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
