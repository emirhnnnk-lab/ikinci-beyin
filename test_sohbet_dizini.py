"""sohbet_dizini testleri: geçici klasör + geçici veritabanı; canlı beyne dokunmaz."""

import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sohbet_dizini as sd  # noqa: E402


def _u(metin, uuid, oturum="abcdef12-0000", origin="human", **ek):
    k = {"type": "user", "uuid": uuid, "sessionId": oturum, "timestamp": "2026-12-01T10:00:00.000Z",
         "origin": {"kind": origin} if origin else None, "message": {"role": "user", "content": metin}}
    k.update(ek)
    return k


def _yaz(yol, kayitlar, son_satir_tam=True):
    with open(yol, "a", encoding="utf-8", newline="\n") as f:
        for i, k in enumerate(kayitlar):
            f.write(json.dumps(k, ensure_ascii=False) + ("\n" if (i < len(kayitlar) - 1 or son_satir_tam) else ""))


@pytest.fixture()
def ortam(tmp_path):
    kaynak = tmp_path / "projects" / "p1"
    kaynak.mkdir(parents=True)
    return str(tmp_path / "projects"), str(kaynak / "abcdef12.jsonl"), str(tmp_path / "test.db")


def test_yalniz_insan_mesaji_alinir(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [
        _u("selam kanka şirket işi", "1"),
        _u([{"type": "tool_result", "content": "x"}], "2", toolUseResult={"a": 1}),
        _u("alt ajan", "3", isSidechain=True),
        _u("meta", "4", isMeta=True),
        _u("hook eki", "5", origin=None, turnOrigin="host_synthetic"),
        _u("<task-notification> x </task-notification>", "6", origin="task-notification"),
        _u("[SYSTEM NOTIFICATION - x", "7"),
        _u("<system-reminder>gizli sistem</system-reminder>", "8"),
        _u("<system-reminder>a</system-reminder>asıl söz <pasted_content id=\"x\">yapıştırma</pasted_content id=\"x\"> bitti", "9"),
        _u("SESSİZ İŞÇİ. brif", "10"),
        _u("<command-name>/loop</command-name>", "11"),
        {"type": "assistant", "uuid": "12", "message": {"role": "assistant", "content": "ben"}},
    ])
    s = sd.tara(dbyol, klasor=klasor)
    assert s["alinan"] == 2
    c = sqlite3.connect(dbyol)
    metinler = sorted(r[0] for r in c.execute("SELECT metin FROM sohbet_mesaj"))
    assert metinler == ["asıl söz  bitti", "selam kanka şirket işi"]


def test_iki_tarama_cift_kayit_yok_ve_artimli(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("birinci", "1")])
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 1
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 0
    _yaz(dosya, [_u("ikinci", "2")])
    s = sd.tara(dbyol, klasor=klasor)
    assert s["yeni"] == 1 and s["alinan"] == 1  # yalnız yeni kısım okundu
    c = sqlite3.connect(dbyol)
    assert c.execute("SELECT COUNT(*) FROM sohbet_mesaj").fetchone()[0] == 2
    # konum silinse bile baştan okuma çift kayıt üretmez
    c.execute("DELETE FROM sohbet_konum")
    c.commit()
    c.close()
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 0


def test_yarim_satir_sonraki_taramada_alinir(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("tam", "1"), _u("yarım", "2")], son_satir_tam=False)
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 1
    with open(dosya, "a", encoding="utf-8") as f:
        f.write("\n")
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 1


def test_uzun_mesaj_kirpilir_gizli_atlanir(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("kelime " * 800, "1"), _u("api anahtarım sk-ant-api03-" + "a" * 60, "2"), _u("ip 10.20.30.40 var", "3")])
    s = sd.tara(dbyol, klasor=klasor)
    assert s["alinan"] == 1 and s["atlanan"].get("gizli") == 2
    c = sqlite3.connect(dbyol)
    m, k = c.execute("SELECT metin, kirpildi FROM sohbet_mesaj").fetchone()
    assert k == 1 and len(m) <= sd.KIRP_SINIR + len(sd.KIRPMA_ISARETI) and m.endswith("kırpıldı]")


def test_kuru_tarama_db_yazmaz(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("merhaba", "1")])
    s = sd.tara(dbyol, kuru=True, klasor=klasor, ornek_sayi=5)
    assert s["alinan"] == 1 and len(s["ornek"]) == 1
    assert not os.path.exists(dbyol)


def test_ara_turkce_katlama_gun_limit(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    monkeypatch.setattr(sd, "KAYNAK_KLASOR", klasor)
    _yaz(dosya, [_u("Şirket mailini düzeltelim", "1"), _u("bambaşka konu", "2"),
                 _u("eski şirket işi", "3", timestamp="2020-01-01T10:00:00.000Z")])
    r = sd.ara("sirket", dbyol)
    assert len(r) == 2 and all("abcdef12" in x.split("|")[1] for x in r)
    assert len(sd.ara("ŞİRKET", dbyol, gun=30)) == 1
    assert len(sd.ara("sirket", dbyol, limit=1)) == 1
    assert sd.ara("yokkelime", dbyol) == []


def test_cevre_300_karakter(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    monkeypatch.setattr(sd, "KAYNAK_KLASOR", klasor)
    _yaz(dosya, [_u("x " * 500 + "hedefkelime " + "y " * 500, "1")])
    satir = sd.ara("hedefkelime", dbyol)[0]
    assert len(satir.split(" | ", 2)[2]) <= sd.BAGLAM + 1 and "hedefkelime" in satir


def test_like_yedegi_fts_yokken(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    monkeypatch.setattr(sd, "KAYNAK_KLASOR", klasor)
    _yaz(dosya, [_u("elma armut", "1")])
    sd.tara(dbyol, klasor=klasor)
    c = sqlite3.connect(dbyol)
    c.executescript("DROP TRIGGER sohbet_ai; DROP TRIGGER sohbet_ad; DROP TABLE sohbet_fts;")
    c.close()
    monkeypatch.setattr(sd, "hazirla", lambda conn, yol=None: {"fts": False, "yedek": ""})
    assert len(sd.ara("armut", dbyol)) == 1


def test_ilk_kurulumda_yedek_alinir(ortam):
    klasor, dosya, dbyol = ortam
    import db
    db.baglan(dbyol).close()
    _yaz(dosya, [_u("a", "1")])
    sd.tara(dbyol, klasor=klasor)
    yedekler = os.listdir(os.path.join(os.path.dirname(dbyol), "yedekler"))
    assert any(y.startswith("sohbet-dizini-oncesi-") for y in yedekler)


def test_markdown_basligi_olan_uzun_brif_atlanir(ortam):
    klasor, dosya, dbyol = ortam
    brif = "ornek_proje projesinde çalışacağız\n\n## GÖREV\n" + "bir örnek simülatör araştır ve raporla. " * 12
    _yaz(dosya, [_u(brif, "1"), _u("## kısa başlık", "2")])
    s = sd.tara(dbyol, klasor=klasor)
    assert s["atlanan"].get("brif-yapistirma") == 1 and s["alinan"] == 1


def test_iki_oturumda_ayni_mesaj_tek_kayit(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("aynı söz", "1", oturum="aaaaaaaa-1")])
    _yaz(os.path.join(os.path.dirname(dosya), "b.jsonl"), [_u("aynı söz", "9", oturum="bbbbbbbb-2")])
    s = sd.tara(dbyol, klasor=klasor)
    assert s["yeni"] == 1 and s["cift"] == 1
    c = sqlite3.connect(dbyol)
    assert c.execute("SELECT COUNT(*) FROM sohbet_mesaj").fetchone()[0] == 1
    assert sd.tara(dbyol, kuru=True, klasor=klasor)["cift"] == 1


def test_saat_istanbul(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("saat", "1", timestamp="2026-12-01T21:30:00.000Z")])
    sd.tara(dbyol, klasor=klasor)
    c = sqlite3.connect(dbyol)
    assert c.execute("SELECT zaman FROM sohbet_mesaj").fetchone()[0] == "2026-12-02 00:30:00"


def test_eposta_maskelenir(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("mail ali.veli+x@ornek.com.tr gitsin", "1")])
    sd.tara(dbyol, klasor=klasor)
    c = sqlite3.connect(dbyol)
    assert c.execute("SELECT metin FROM sohbet_mesaj").fetchone()[0] == "mail [e-posta] gitsin"


def test_ozel_karakterli_arama_hata_vermez(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    monkeypatch.setattr(sd, "KAYNAK_KLASOR", klasor)
    _yaz(dosya, [_u("tire-li kelime", "1")])
    for q in ['"', "'", "-", "*", 'tire-li', '"kelime"*', "a AND OR", "()"]:
        sd.ara(q, dbyol)


def test_bozuk_json_satiri_durdurmaz(ortam):
    klasor, dosya, dbyol = ortam
    with open(dosya, "w", encoding="utf-8") as f:
        f.write(json.dumps(_u("önce", "1")) + "\n{bozuk json\n" + json.dumps(_u("sonra", "2")) + "\n")
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 2


def test_kuculen_ve_bastan_yazilan_dosya(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("bir " * 30, "1", timestamp="2026-12-01T10:00:00.000Z"), _u("iki " * 30, "2", timestamp="2026-12-01T10:01:00.000Z")])
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 2
    os.remove(dosya)  # küçük, farklı içerikle baştan yazıldı
    _yaz(dosya, [_u("üç", "3", timestamp="2026-12-01T11:00:00.000Z")])
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 1
    # aynı boyda ama farklı başlangıçla yeniden yazım: bas karması baştan okutur
    boyut = os.path.getsize(dosya)
    os.remove(dosya)
    _yaz(dosya, [_u("dör", "4", timestamp="2026-12-01T12:00:00.000Z")] )
    with open(dosya, "a", encoding="utf-8") as f:
        f.write(" " * max(0, boyut + 50 - os.path.getsize(dosya)) + "\n")
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 1
    c = sqlite3.connect(dbyol)
    assert c.execute("SELECT COUNT(*) FROM sohbet_mesaj").fetchone()[0] == 4


def test_kimlik_bilgisi_atlanir(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("a@b.com yonetim123 c@d.com muhasebe123 sb_secret_abc", "1"), _u("şifre: abc", "2"), _u("normal söz a@b.com gitsin", "3")])
    s = sd.tara(dbyol, klasor=klasor)
    assert s["alinan"] == 1 and s["atlanan"]["gizli"] == 2


def _kuyruk(prompt, ts, oturum="abcdef12-0000", mod="prompt", origin=None, **ek):
    k = {"type": "attachment", "sessionId": oturum, "isSidechain": False, "timestamp": ts,
         "attachment": {"type": "queued_command", "prompt": prompt, "commandMode": mod,
                        "origin": origin if origin is not None else {"kind": "human"}, "timestamp": ts}}
    k.update(ek)
    return k


def test_queued_command_alinir_queue_operation_alinmaz(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [
        {"type": "queue-operation", "operation": "enqueue", "timestamp": "2026-12-06T15:25:34.838Z", "sessionId": "abcdef12-0000", "content": "iş bitsin sonra bakarız"},
        _kuyruk("iş bitsin sonra bakarız", "2026-12-06T15:25:34.837Z"),
        {"type": "queue-operation", "operation": "remove", "reason": "absorbed_mid_turn", "content": "iş bitsin sonra bakarız", "sessionId": "abcdef12-0000", "timestamp": "2026-12-06T15:26:46.166Z"},
        _kuyruk("<task-notification> x", "2026-12-06T15:30:00.000Z", origin={"kind": "task-notification"}),
        _kuyruk("peer sözü", "2026-12-06T15:31:00.000Z", origin={"kind": "peer", "from": "x"}),
        _kuyruk("komut", "2026-12-06T15:32:00.000Z", mod="bash"),
        _kuyruk("<system-reminder>x</system-reminder>mail a@b.com gelsin", "2026-12-06T15:33:00.000Z"),
    ])
    s = sd.tara(dbyol, klasor=klasor)
    c = sqlite3.connect(dbyol)
    assert sorted(r[0] for r in c.execute("SELECT metin FROM sohbet_mesaj")) == ["iş bitsin sonra bakarız", "mail [e-posta] gelsin"]
    assert s["alinan"] == 2


def test_ayni_mesajin_iki_bicimi_tek_kayit(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_kuyruk("tekrar söz", "2026-12-06T15:00:00.000Z"),
                 _u("tekrar söz", "9", timestamp="2026-12-06T15:02:00.000Z")])
    assert sd.tara(dbyol, klasor=klasor)["alinan"] == 1
    c = sqlite3.connect(dbyol)
    assert c.execute("SELECT COUNT(*) FROM sohbet_mesaj").fetchone()[0] == 1


def test_bastan_cift_uretmez_satir_silmez_ve_surum_degisince_bir_kez(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("bir", "1"), _kuyruk("iki", "2026-12-06T15:00:00.000Z")])
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 2
    assert sd.tara(dbyol, klasor=klasor)["alinan"] == 0
    s = sd.tara(dbyol, klasor=klasor, bastan=True)
    assert s["alinan"] == 2 and s["yeni"] == 0 and s["cift"] == 2
    monkeypatch.setattr(sd, "TARAYICI_SURUMU", sd.TARAYICI_SURUMU + 1)
    assert sd.tara(dbyol, klasor=klasor)["alinan"] == 2  # sürüm değişti: bir kez baştan
    assert sd.tara(dbyol, klasor=klasor)["alinan"] == 0
    c = sqlite3.connect(dbyol)
    assert c.execute("SELECT COUNT(*) FROM sohbet_mesaj").fetchone()[0] == 2


def test_eski_kurulum_meta_yoksa_bir_kez_baştan(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("bir", "1")])
    sd.tara(dbyol, klasor=klasor)
    c = sqlite3.connect(dbyol)
    c.execute("DROP TABLE sohbet_meta")
    c.commit()
    c.close()
    assert sd.tara(dbyol, klasor=klasor)["alinan"] == 1


# ----------------------------------------------------------------------------------------------
# Usta başı düzeltmeleri (yol kanonikleştirme, çok adaylı ad taşıma, kilit, FTS hatası, mesaj tekilleştirme)
# ----------------------------------------------------------------------------------------------

import hashlib  # noqa: E402
import shutil  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402

import db  # noqa: E402


def _okuma_sayaci(monkeypatch):
    cagrilar = []
    gercek = sd.dosya_oku

    def sar(yol, baslangic=0):
        cagrilar.append((yol, baslangic))
        return gercek(yol, baslangic)

    monkeypatch.setattr(sd, "dosya_oku", sar)
    return cagrilar


def _sq(dbyol, sql, *p):
    c = sqlite3.connect(dbyol)
    try:
        r = c.execute(sql, p).fetchall()
        c.commit()
        return r
    finally:
        c.close()


def _bas_karmasi(yol, bayt):
    with open(yol, "rb") as f:
        return hashlib.sha1(f.read(min(256, bayt))).hexdigest()


def _ikizler(klasor, dosya_bilgisi=None):
    """İki farklı klasörde aynı adlı iki dosya: (ad, y1, y2). y1: 2 mesaj, y2: 1 mesaj."""
    ad = "agent-x.jsonl"
    y1 = os.path.join(klasor, "s1", "subagents", ad)
    y2 = os.path.join(klasor, "s2", "subagents", ad)
    for y, ks in ((y1, [_u("bir birinci", "c1"), _u("bir ikinci", "c2", timestamp="2026-12-01T10:01:00.000Z")]),
                  (y2, [_u("iki birinci", "d1", timestamp="2026-12-01T10:02:00.000Z")])):
        os.makedirs(os.path.dirname(y))
        _yaz(y, ks)
    return ad, y1, y2


def _eski_surum_yap(dbyol, ad, y1, y2):
    """Eski sürüm gibi: iki dosyanın satırları yalnız adla yazılmış."""
    _sq(dbyol, "UPDATE sohbet_mesaj SET dosya=? WHERE dosya IN (?,?)", ad, y1, y2)


# -- madde 1: eksik adaylı çok adaylı ad bir kez taşınır, sonra yeniden işlenmez
def test_eksik_adayli_ad_her_taramada_yeniden_islenmez(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    ad, y1, y2 = _ikizler(klasor)
    sd.tara(dbyol, klasor=klasor)
    _eski_surum_yap(dbyol, ad, y1, y2)
    shutil.rmtree(os.path.dirname(os.path.dirname(os.path.dirname(y2))) + os.sep + "s2")  # y2 diskten gitti, konumu duruyor
    metinler = sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj"))
    sd.tara(dbyol, klasor=klasor)
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj")) == metinler  # mesaj kaybı yok
    assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_mesaj WHERE dosya=?", ad)[0][0] == 0
    assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_mesaj WHERE dosya=?", y1)[0][0] == 2
    assert _sq(dbyol, "SELECT metin FROM sohbet_mesaj WHERE dosya=?", y2) == [("iki birinci",)]  # tek eksik aday: ona bağlandı
    rowidler = _sq(dbyol, "SELECT id, mesaj_id, dosya FROM sohbet_mesaj ORDER BY id")
    cagrilar = _okuma_sayaci(monkeypatch)
    s = sd.tara(dbyol, klasor=klasor)
    assert cagrilar == [] and s["alinan"] == 0
    assert _sq(dbyol, "SELECT id, mesaj_id, dosya FROM sohbet_mesaj ORDER BY id") == rowidler


# -- madde 2: kilit dışında okunan dosya, okuma ile kilit arasında başka tarama tarafından ilerletilmişse konum geri gitmez
def test_cok_adayli_ad_konumu_geri_gitmez_baska_tarama_satiri_kaybolmaz(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    ad, y1, y2 = _ikizler(klasor)
    sd.tara(dbyol, klasor=klasor)
    _eski_surum_yap(dbyol, ad, y1, y2)
    gercek = sd.dosya_oku
    yapildi = []

    def sar(yol, baslangic=0):
        sonuc = gercek(yol, baslangic)
        if yol == y1 and not yapildi:
            yapildi.append(1)
            ts = "2026-12-01T10:05:00.000Z"
            _yaz(y1, [_u("öbür tarama yazdı", "c3", timestamp=ts)])
            boyut = os.path.getsize(y1)
            c = sqlite3.connect(dbyol)
            c.execute("INSERT INTO sohbet_mesaj(mesaj_id, oturum, zaman, metin, norm, kirpildi, dosya) VALUES (?,?,?,?,?,0,?)",
                      (sd.mesaj_kimligi(ts, "öbür tarama yazdı"), "abcdef12-0000", sd._yerel_zaman(ts), "öbür tarama yazdı",
                       "obur tarama yazdi", y1))
            c.execute("UPDATE sohbet_konum SET bayt=?, boyut=?, bas=? WHERE dosya=?", (boyut, boyut, _bas_karmasi(y1, boyut), y1))
            c.commit()
            c.close()
        return sonuc

    monkeypatch.setattr(sd, "dosya_oku", sar)
    # ana döngü araya girip eksiği kapatmasın diye _eski_adlari_tasi doğrudan çağrılır (tara'daki kuyruk okuması düzeltirdi)
    conn = db.baglan(dbyol)
    try:
        konumlu = {r[0] for r in conn.execute("SELECT dosya FROM sohbet_konum")}
        yazilan = sd._eski_adlari_tasi(conn, konumlu, [y1, y2], {"yeni": 0, "cift": 0, "atlanan": {}})
    finally:
        conn.close()
    assert yapildi
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj WHERE dosya=?", y1)) == \
        ["bir birinci", "bir ikinci", "öbür tarama yazdı"]
    bayt = _sq(dbyol, "SELECT bayt FROM sohbet_konum WHERE dosya=?", y1)[0][0]
    assert bayt >= os.path.getsize(y1) and yazilan[y1][0] == bayt  # konum geri gitmedi
    monkeypatch.setattr(sd, "dosya_oku", gercek)
    assert sd.tara(dbyol, klasor=klasor)["alinan"] == 0


# -- madde 3: yeniden taramada çok yollu dosyalar 0'dan en çok bir kez okunur
@pytest.mark.parametrize("mod", ["bastan", "surum"])
def test_yeniden_taramada_cok_yollu_dosya_bir_kez_okunur(ortam, monkeypatch, mod):
    klasor, dosya, dbyol = ortam
    ad, y1, y2 = _ikizler(klasor)
    sd.tara(dbyol, klasor=klasor)
    _eski_surum_yap(dbyol, ad, y1, y2)
    if mod == "surum":
        _sq(dbyol, "UPDATE sohbet_meta SET deger='1' WHERE anahtar='tarayici_surumu'")
    metinler = sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj"))
    cagrilar = _okuma_sayaci(monkeypatch)
    sd.tara(dbyol, klasor=klasor, bastan=(mod == "bastan"))
    for y in (y1, y2):
        assert sum(1 for (p, b) in cagrilar if p == y and b == 0) == 1, cagrilar
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj")) == metinler
    assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_konum WHERE dosya IN (?,?)", y1, y2)[0][0] == 2
    assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_mesaj WHERE dosya=?", ad)[0][0] == 0
    assert sd.tara(dbyol, klasor=klasor)["alinan"] == 0


# -- madde 4: yol yazımı fark etmez
def _yazimlar(klasor, tmp_path, monkeypatch):
    v = [klasor + os.sep, klasor + "/"]
    if os.name == "nt":
        v += [klasor.replace("\\", "/"), klasor.upper(), klasor[0].lower() + klasor[1:], klasor.lower()]
    monkeypatch.chdir(tmp_path)
    v += ["projects", "./projects", os.path.join("projects", "..", "projects")]
    return v


def test_farkli_yol_yazimi_ayni_dosya_sayilir(ortam, tmp_path, monkeypatch):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("bir", "1"), _u("iki", "2", timestamp="2026-12-01T10:01:00.000Z")])
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 2
    for v in _yazimlar(klasor, tmp_path, monkeypatch):
        cagrilar = _okuma_sayaci(monkeypatch)
        s = sd.tara(dbyol, klasor=v)
        assert (s["alinan"], s["yeni"]) == (0, 0), v
        assert cagrilar == [], v
        assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_konum")[0][0] == 1, v
        assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_mesaj")[0][0] == 2, v
        assert len({sd._anahtar(r[0]) for r in _sq(dbyol, "SELECT DISTINCT dosya FROM sohbet_mesaj")}) == 1
        monkeypatch.undo()
        monkeypatch.chdir(tmp_path)


def test_eski_yazimli_db_mesaj_kaybi_ve_cift_yok_baştan_okunmaz(ortam, tmp_path, monkeypatch):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("bir", "1"), _u("iki", "2", timestamp="2026-12-01T10:01:00.000Z")])
    sd.tara(dbyol, klasor=klasor)
    eski = klasor.replace("\\", "/") + "/p1/abcdef12.jsonl" if os.name == "nt" else dosya
    if os.name == "nt":
        eski = eski[0].lower() + eski[1:]
    bayt, boyut, bas = _sq(dbyol, "SELECT bayt, boyut, bas FROM sohbet_konum")[0]
    # eski yazımla kurulmuş db: konum + mesajlar eski yazımda; ayrıca yeni yazımla bayt=0 konum satırı (çakışma)
    _sq(dbyol, "UPDATE sohbet_konum SET dosya=?", eski)
    _sq(dbyol, "UPDATE sohbet_mesaj SET dosya=?", eski)
    _sq(dbyol, "INSERT INTO sohbet_konum(dosya, bayt, boyut, bas) VALUES (?,0,0,'')", dosya)
    cagrilar = _okuma_sayaci(monkeypatch)
    s = sd.tara(dbyol, klasor=klasor)
    assert (s["alinan"], s["yeni"]) == (0, 0) and cagrilar == []
    assert _sq(dbyol, "SELECT dosya, bayt FROM sohbet_konum") == [(dosya, bayt)]
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj")) == ["bir", "iki"]
    assert {r[0] for r in _sq(dbyol, "SELECT dosya FROM sohbet_mesaj")} == {dosya}
    assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_fts WHERE sohbet_fts MATCH 'bir'")[0][0] == 1
    # ikinci tarama: değişmez
    assert sd.tara(dbyol, klasor=klasor)["alinan"] == 0 and cagrilar == []


def test_yalniz_ad_satirlari_farkli_yazimli_konumla_sahte_cok_aday_olmaz(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("bir", "1"), _u("iki", "2", timestamp="2026-12-01T10:01:00.000Z")])
    sd.tara(dbyol, klasor=klasor)
    eski = dosya.replace("\\", "/") if os.name == "nt" else dosya
    _sq(dbyol, "UPDATE sohbet_mesaj SET dosya=?", os.path.basename(dosya))
    _sq(dbyol, "UPDATE sohbet_konum SET dosya=?", eski)
    ids = _sq(dbyol, "SELECT id, mesaj_id FROM sohbet_mesaj ORDER BY id")
    cagrilar = _okuma_sayaci(monkeypatch)
    sd.tara(dbyol, klasor=klasor)
    assert cagrilar == []  # sahte çok aday yok: tek yola UPDATE
    assert _sq(dbyol, "SELECT id, mesaj_id FROM sohbet_mesaj ORDER BY id") == ids
    assert {r[0] for r in _sq(dbyol, "SELECT dosya FROM sohbet_mesaj")} == {dosya}
    assert [r[0] for r in _sq(dbyol, "SELECT dosya FROM sohbet_konum")] == [dosya]


# -- madde 5: aynı mesajın iki biçimi ayrı taramalara düşse de tek kayıt
@pytest.mark.parametrize("kuyruk_once", [True, False])
def test_ayni_mesajin_iki_bicimi_ayri_taramada_tek_kayit(ortam, kuyruk_once):
    klasor, dosya, dbyol = ortam
    k = _kuyruk("tekrar söz", "2026-12-06T15:00:00.000Z")
    u = _u("tekrar söz", "9", timestamp="2026-12-06T15:02:00.000Z")
    ilk, ikinci = (k, u) if kuyruk_once else (u, k)
    if not kuyruk_once:  # kuyruk kaydı zaman olarak daha geç görünsün ama ayrı taramada gelsin
        ilk = _u("tekrar söz", "9", timestamp="2026-12-06T15:00:00.000Z")
        ikinci = _kuyruk("tekrar söz", "2026-12-06T15:02:00.000Z")
    _yaz(dosya, [ilk])
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 1
    _yaz(dosya, [ikinci])
    s = sd.tara(dbyol, klasor=klasor)
    assert s["yeni"] == 0 and s["atlanan"].get("ayni-mesaj") == 1
    assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_mesaj")[0][0] == 1
    s = sd.tara(dbyol, klasor=klasor, bastan=True)
    assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_mesaj")[0][0] == 1
    assert s["atlanan"].get("ayni-mesaj") == 1


def test_ayni_mesaj_uzak_zaman_ya_da_farkli_oturum_iki_kayit(ortam):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("tekrar söz", "1", timestamp="2026-12-06T15:00:00.000Z")])
    sd.tara(dbyol, klasor=klasor)
    _yaz(dosya, [_u("tekrar söz", "2", timestamp="2026-12-06T15:11:00.000Z")])  # 11 dk
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 1
    _yaz(dosya, [_u("tekrar söz", "3", oturum="ffffffff-9", timestamp="2026-12-06T15:11:30.000Z")])  # başka oturum
    assert sd.tara(dbyol, klasor=klasor)["yeni"] == 1
    assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_mesaj")[0][0] == 3
    sd.tara(dbyol, klasor=klasor, bastan=True)
    assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_mesaj")[0][0] == 3


# -- madde 6: kilit hatası tara/ara'yı düşürmez
def test_kilitliyken_tara_ve_ara_dusmez_kilit_birakilinca_alir(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    monkeypatch.setattr(sd, "KAYNAK_KLASOR", klasor)
    monkeypatch.setitem(db._AYAR, "busy_ms", 50)
    _yaz(dosya, [_u("ilk kelime", "1")])
    sd.tara(dbyol, klasor=klasor)
    _yaz(dosya, [_u("ikinci kelime", "2", timestamp="2026-12-01T10:05:00.000Z")])
    tutan = sqlite3.connect(dbyol, isolation_level=None)
    tutan.execute("BEGIN IMMEDIATE")
    try:
        s = sd.tara(dbyol, klasor=klasor)
        assert s["kilitli"] >= 1 and s["yeni"] == 0
        assert len(sd.ara("kelime", dbyol)) == 1  # mevcut dizinle arar, hata atmaz
    finally:
        tutan.execute("ROLLBACK")
        tutan.close()
    s = sd.tara(dbyol, klasor=klasor)
    assert s["yeni"] == 1 and s["kilitli"] == 0
    assert len(sd.ara("kelime", dbyol)) == 2


def test_kilitliyken_yeniden_tarama_surum_yazmaz_ve_eski_ad_tasima_dusmez(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    monkeypatch.setitem(db._AYAR, "busy_ms", 50)
    ad, y1, y2 = _ikizler(klasor)
    sd.tara(dbyol, klasor=klasor)
    _eski_surum_yap(dbyol, ad, y1, y2)
    _sq(dbyol, "UPDATE sohbet_meta SET deger='1' WHERE anahtar='tarayici_surumu'")
    metinler = sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj"))
    tutan = sqlite3.connect(dbyol, isolation_level=None)
    tutan.execute("BEGIN IMMEDIATE")
    try:
        s = sd.tara(dbyol, klasor=klasor)
        assert s["kilitli"] >= 1
    finally:
        tutan.execute("ROLLBACK")
        tutan.close()
    assert _sq(dbyol, "SELECT deger FROM sohbet_meta WHERE anahtar='tarayici_surumu'")[0][0] == "1"  # yazılmadı
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj")) == metinler
    s = sd.tara(dbyol, klasor=klasor)
    assert s["kilitli"] == 0
    assert _sq(dbyol, "SELECT deger FROM sohbet_meta WHERE anahtar='tarayici_surumu'")[0][0] == str(sd.TARAYICI_SURUMU)
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj")) == metinler
    assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_mesaj WHERE dosya=?", ad)[0][0] == 0


def test_kilit_disi_hata_yukari_cikar(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("a", "1")])

    def bozuk(*a, **k):
        raise sqlite3.OperationalError("no such table: x")

    monkeypatch.setattr(sd, "_eski_adlari_tasi", bozuk)
    with pytest.raises(sqlite3.OperationalError):
        sd.tara(dbyol, klasor=klasor)


# -- madde 7: FTS kurulum hatası görünür kalır (LIKE yedeği aynen)
class _Fts5Hatali:
    def __init__(self, conn):
        self._c = conn

    def execute(self, sql, *a, **k):
        if "fts5" in sql:
            raise sqlite3.OperationalError("no such module: fts5")
        return self._c.execute(sql, *a, **k)

    def __getattr__(self, ad):
        return getattr(self._c, ad)


def test_fts_kurulum_hatasi_donuse_ve_loga_yazilir(ortam, tmp_path, monkeypatch):
    klasor, dosya, dbyol = ortam
    log = tmp_path / "kanca.log"
    monkeypatch.setenv("MERKEZ_KANCA_LOG", str(log))
    monkeypatch.setattr(sd, "_FTS_LOG_YAZILDI", False)
    conn = db.baglan(dbyol)
    try:
        r = sd.hazirla(_Fts5Hatali(conn), dbyol)
        assert r["fts"] is False and "no such module: fts5" in r["fts_hata"]
        r2 = sd.hazirla(_Fts5Hatali(conn), dbyol)  # süreç başına bir kez log
    finally:
        conn.close()
    satirlar = log.read_text(encoding="utf-8").splitlines()
    assert len(satirlar) == 1 and "fts" in satirlar[0] and "no such module: fts5" in satirlar[0]
    assert r2["fts"] is False
    # LIKE yedeği çalışır
    monkeypatch.setattr(sd, "KAYNAK_KLASOR", klasor)
    _yaz(dosya, [_u("elma armut", "1")])
    assert len(sd.ara("armut", dbyol)) == 1


def test_fts_sorunsuzken_fts_hata_bos(ortam):
    klasor, dosya, dbyol = ortam
    conn = db.baglan(dbyol)
    try:
        r = sd.hazirla(conn, dbyol)
    finally:
        conn.close()
    assert r["fts"] is True and r["fts_hata"] == ""


# -- tur 2 / A: birleştirme adımında kilit: sürüm yazılmaz, bekleyen yeniden tarama kaybolmaz
@pytest.mark.parametrize("meta_tablosu_yok", [False, True])
def test_birlestirmede_kilit_surum_yazmaz_sonraki_tarama_yeniden_calisir(ortam, monkeypatch, meta_tablosu_yok):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("bir", "1"), _u("iki", "2", timestamp="2026-12-01T10:01:00.000Z")])
    sd.tara(dbyol, klasor=klasor)
    if meta_tablosu_yok:
        _sq(dbyol, "DROP TABLE sohbet_meta")
    else:
        _sq(dbyol, "UPDATE sohbet_meta SET deger='1' WHERE anahtar='tarayici_surumu'")  # eski sürüm: yeniden tarama bekliyor
    gercek = sd._yollari_birlestir

    def kilitli(conn, disk):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(sd, "_yollari_birlestir", kilitli)
    s = sd.tara(dbyol, klasor=klasor)  # düşmez
    assert s["kilitli"] >= 1
    if not meta_tablosu_yok:
        assert _sq(dbyol, "SELECT deger FROM sohbet_meta WHERE anahtar='tarayici_surumu'")[0][0] == "1"
    monkeypatch.setattr(sd, "_yollari_birlestir", gercek)
    s = sd.tara(dbyol, klasor=klasor)
    assert s["kilitli"] == 0 and s["alinan"] == 2  # yeniden modunda çalıştı
    assert _sq(dbyol, "SELECT deger FROM sohbet_meta WHERE anahtar='tarayici_surumu'")[0][0] == str(sd.TARAYICI_SURUMU)
    assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_mesaj")[0][0] == 2


# -- tur 2 / B: ana döngü okuma ile kilit arasında başka tarama aynı dosyayı ilerletirse konum geri gitmez
@pytest.mark.parametrize("bastan", [False, True])
def test_ana_dongu_eszamanli_tarama_satiri_ve_konumu_ezmez(ortam, monkeypatch, bastan):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("bir", "1"), _u("iki", "2", timestamp="2026-12-01T10:01:00.000Z")])
    sd.tara(dbyol, klasor=klasor)
    ts3, ts4 = "2026-12-01T10:02:00.000Z", "2026-12-01T10:03:00.000Z"
    _yaz(dosya, [_u("üç", "3", timestamp=ts3)])
    gercek = sd.dosya_oku
    yapildi = []

    def sar(yol, baslangic=0):
        sonuc = gercek(yol, baslangic)
        if yol == dosya and not yapildi:
            yapildi.append(1)
            _yaz(dosya, [_u("dört", "4", timestamp=ts4)])
            boyut = os.path.getsize(dosya)
            c = sqlite3.connect(dbyol)
            for metin, ts in (("üç", ts3), ("dört", ts4)):  # öbür tarama: üçü (yoksa) ve dördü yazdı
                c.execute("INSERT OR IGNORE INTO sohbet_mesaj(mesaj_id, oturum, zaman, metin, norm, kirpildi, dosya) VALUES (?,?,?,?,?,0,?)",
                          (sd.mesaj_kimligi(ts, metin), "abcdef12-0000", sd._yerel_zaman(ts), metin, sd.katla(metin), dosya))
            c.execute("UPDATE sohbet_konum SET bayt=?, boyut=?, bas=? WHERE dosya=?", (boyut, boyut, _bas_karmasi(dosya, boyut), dosya))
            c.commit()
            c.close()
        return sonuc

    monkeypatch.setattr(sd, "dosya_oku", sar)
    s = sd.tara(dbyol, klasor=klasor, bastan=bastan)
    assert yapildi and s["atlanan"].get("eszamanli") == 1
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj")) == ["bir", "dört", "iki", "üç"]
    boyut = os.path.getsize(dosya)
    assert _sq(dbyol, "SELECT bayt, boyut FROM sohbet_konum WHERE dosya=?", dosya) == [(boyut, boyut)]  # konum geri gitmedi
    monkeypatch.setattr(sd, "dosya_oku", gercek)
    s = sd.tara(dbyol, klasor=klasor)
    assert s["alinan"] == 0 and _sq(dbyol, "SELECT COUNT(*) FROM sohbet_mesaj")[0][0] == 4


# ----------------------------------------------------------------------------------------------
# Birden çok eksik aday: satırlar yalnız-ad KALIR (keyfi ilk adaya bağlanmaz), imza ile yeniden okunmaz
# ----------------------------------------------------------------------------------------------

def _uclu(klasor):
    """Üç klasörde aynı adlı üç dosya (her birinde ayrı metinli 1 mesaj): (ad, y1, y2, y3)."""
    ad = "agent-y.jsonl"
    yollar = []
    for i in (1, 2, 3):
        y = os.path.join(klasor, f"s{i}", "subagents", ad)
        os.makedirs(os.path.dirname(y))
        _yaz(y, [_u(f"mesaj {i}", f"e{i}", timestamp=f"2026-12-01T10:0{i}:00.000Z")])
        yollar.append(y)
    return (ad, *yollar)


class _BeginSayan:
    """db.baglan sarmalı: BEGIN IMMEDIATE (yazma kilidi) sayısını tutar."""

    def __init__(self, conn, sayac):
        self._c = conn
        self._sayac = sayac

    def execute(self, sql, *a, **k):
        if "BEGIN IMMEDIATE" in sql:
            self._sayac.append(sql)
        return self._c.execute(sql, *a, **k)

    def __getattr__(self, ad):
        return getattr(self._c, ad)


def _kilit_sayaci(monkeypatch):
    sayac = []
    gercek = db.baglan
    monkeypatch.setattr(db, "baglan", lambda *a, **k: _BeginSayan(gercek(*a, **k), sayac))
    return sayac


def _iki_eksikli_durum(klasor, dbyol):
    """Eski sürüm gibi yalnız-ad satırları; y2 ve y3 diskten gitmiş (konumları duruyor), yalnız y1 diskte; bir tarama yapılmış."""
    ad, y1, y2, y3 = _uclu(klasor)
    sd.tara(dbyol, klasor=klasor)
    _sq(dbyol, "UPDATE sohbet_mesaj SET dosya=? WHERE dosya IN (?,?,?)", ad, y1, y2, y3)
    tum = sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj"))
    for i in (2, 3):
        shutil.rmtree(os.path.join(klasor, f"s{i}"))
    sd.tara(dbyol, klasor=klasor)
    return ad, y1, y2, y3, tum


def _imza_degeri(dbyol, ad):
    r = _sq(dbyol, "SELECT deger FROM sohbet_meta WHERE anahtar=?", sd._META_ESKIAD + ad)
    return r[0][0] if r else None


def test_iki_eksik_aday_satirlar_ada_bagli_kalir_ikinci_taramada_okuma_ve_kilit_yok(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    ad, y1, y2, y3, tum = _iki_eksikli_durum(klasor, dbyol)
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj")) == tum  # mesaj kaybı yok
    assert _sq(dbyol, "SELECT metin FROM sohbet_mesaj WHERE dosya=?", y1) == [("mesaj 1",)]
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj WHERE dosya=?", ad)) == ["mesaj 2", "mesaj 3"]
    assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_mesaj WHERE dosya IN (?,?)", y2, y3)[0][0] == 0  # keyfi adaya bağlanmadı
    assert _imza_degeri(dbyol, ad).endswith("|2")
    rowidler = _sq(dbyol, "SELECT id, mesaj_id, dosya FROM sohbet_mesaj ORDER BY id")
    cagrilar = _okuma_sayaci(monkeypatch)
    begin = _kilit_sayaci(monkeypatch)
    s = sd.tara(dbyol, klasor=klasor)
    assert cagrilar == [] and s["alinan"] == 0
    assert begin == []  # yapılacak iş yok: yazma kilidi de alınmaz
    assert _sq(dbyol, "SELECT id, mesaj_id, dosya FROM sohbet_mesaj ORDER BY id") == rowidler
    # zorla=True imzaya bakmaz: yeniden okur, satırlar yine ada bağlı kalır
    conn = db.baglan(dbyol)
    try:
        konumlu = {r[0] for r in conn.execute("SELECT dosya FROM sohbet_konum")}
        yazilan = sd._eski_adlari_tasi(conn, konumlu, [y1], {"yeni": 0, "cift": 0, "atlanan": {}}, zorla=True)
    finally:
        conn.close()
    assert (y1, 0) in cagrilar and y1 in yazilan
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj WHERE dosya=?", ad)) == ["mesaj 2", "mesaj 3"]


def test_eksik_aday_diske_gelince_yeniden_islenir_ve_tek_eksige_baglanir(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    ad, y1, y2, y3, tum = _iki_eksikli_durum(klasor, dbyol)
    eski_imza = _imza_degeri(dbyol, ad)
    os.makedirs(os.path.dirname(y2))  # y2 diske geri geldi
    _yaz(y2, [_u("mesaj 2", "e2", timestamp="2026-12-01T10:02:00.000Z")])
    cagrilar = _okuma_sayaci(monkeypatch)
    sd.tara(dbyol, klasor=klasor)
    assert (y2, 0) in cagrilar  # imza değişti: ad yeniden işlendi
    assert _sq(dbyol, "SELECT metin FROM sohbet_mesaj WHERE dosya=?", y2) == [("mesaj 2",)]
    assert _sq(dbyol, "SELECT metin FROM sohbet_mesaj WHERE dosya=?", y3) == [("mesaj 3",)]  # tek eksik kaldı: ona bağlandı
    assert _sq(dbyol, "SELECT COUNT(*) FROM sohbet_mesaj WHERE dosya=?", ad)[0][0] == 0
    assert _imza_degeri(dbyol, ad) is None and eski_imza is not None
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj")) == tum
    cagrilar.clear()
    assert sd.tara(dbyol, klasor=klasor)["alinan"] == 0 and cagrilar == []


def test_aday_kumesi_degisince_imza_degisir_ve_yeniden_denenir(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    ad, y1, y2, y3, tum = _iki_eksikli_durum(klasor, dbyol)
    eski_imza = _imza_degeri(dbyol, ad)
    y4 = os.path.join(klasor, "s4", "subagents", ad)  # aynı adlı yeni bir dosya diske geldi
    os.makedirs(os.path.dirname(y4))
    _yaz(y4, [_u("mesaj 4", "e4", timestamp="2026-12-01T10:04:00.000Z")])
    cagrilar = _okuma_sayaci(monkeypatch)
    sd.tara(dbyol, klasor=klasor)
    assert (y1, 0) in cagrilar and (y4, 0) in cagrilar  # yeniden okundu
    assert _imza_degeri(dbyol, ad) not in (None, eski_imza)  # imza değişti
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj WHERE dosya=?", ad)) == ["mesaj 2", "mesaj 3"]  # hâlâ iki eksik
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj")) == sorted(tum + ["mesaj 4"])
    cagrilar.clear()
    assert sd.tara(dbyol, klasor=klasor)["alinan"] == 0 and cagrilar == []  # yeni imzayla yeniden okunmaz


def test_imza_kilit_altinda_da_denetlenir_araya_giren_tarama_ayni_durumu_isledi(ortam, monkeypatch):
    klasor, dosya, dbyol = ortam
    ad, y1, y2, y3, tum = _iki_eksikli_durum(klasor, dbyol)
    _sq(dbyol, "DELETE FROM sohbet_meta WHERE anahtar LIKE 'eskiad:%'")  # imza henüz yok: ad işlenecek
    konum = _sq(dbyol, "SELECT dosya FROM sohbet_konum")
    konumlu = {r[0] for r in konum}
    gercek = sd.dosya_oku
    ic = []

    def sar(yol, baslangic=0):
        sonuc = gercek(yol, baslangic)
        if not ic:
            ic.append(1)  # okuma ile kilit arasında başka bir tarama aynı adı işler ve imzayı yazar
            c2 = db.baglan(dbyol)
            try:
                sd._eski_adlari_tasi(c2, konumlu, [y1], {"yeni": 0, "cift": 0, "atlanan": {}})
            finally:
                c2.close()
        return sonuc

    monkeypatch.setattr(sd, "dosya_oku", sar)
    conn = db.baglan(dbyol)
    try:
        yazilan = sd._eski_adlari_tasi(conn, konumlu, [y1], {"yeni": 0, "cift": 0, "atlanan": {}})
    finally:
        conn.close()
    assert ic and yazilan == {}  # dıştaki çağrı imzayı kilit altında görüp atladı
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj")) == tum
    assert sorted(r[0] for r in _sq(dbyol, "SELECT metin FROM sohbet_mesaj WHERE dosya=?", ad)) == ["mesaj 2", "mesaj 3"]


# ----------------------------------------------------------------------------------------------
# FTS kurulum hatası tara() sonucuna ve CLI stderr'ine çıkar (günlük dosyası ayrıca yazılır)
# ----------------------------------------------------------------------------------------------

def test_tara_fts_hatasini_sonuca_ve_cli_stderre_yazar(ortam, tmp_path, monkeypatch, capsys):
    klasor, dosya, dbyol = ortam
    monkeypatch.setenv("MERKEZ_KANCA_LOG", str(tmp_path / "kanca.log"))
    monkeypatch.setattr(sd, "_FTS_LOG_YAZILDI", False)
    gercek = db.baglan
    monkeypatch.setattr(db, "baglan", lambda *a, **k: _Fts5Hatali(gercek(*a, **k)))
    _yaz(dosya, [_u("elma armut", "1")])
    s = sd.tara(dbyol, klasor=klasor)
    assert "no such module: fts5" in s["fts_hata"] and s["yeni"] == 1
    assert "no such module: fts5" in (tmp_path / "kanca.log").read_text(encoding="utf-8")  # günlüğe yazma kalıyor
    monkeypatch.setattr(sys, "argv", ["sohbet_dizini.py", "tara", "--db", dbyol, "--klasor", klasor])
    sd.main()
    err = capsys.readouterr().err
    assert "UYARI: FTS kurulamadi" in err and "no such module: fts5" in err


def test_tara_sorunsuzken_fts_hata_bos_ve_stderr_sessiz(ortam, monkeypatch, capsys):
    klasor, dosya, dbyol = ortam
    _yaz(dosya, [_u("elma", "1")])
    assert sd.tara(dbyol, klasor=klasor)["fts_hata"] == ""
    assert sd.tara(dbyol, kuru=True, klasor=klasor)["fts_hata"] == ""
    monkeypatch.setattr(sys, "argv", ["sohbet_dizini.py", "tara", "--db", dbyol, "--klasor", klasor])
    sd.main()
    assert capsys.readouterr().err == ""
