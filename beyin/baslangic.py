# Oturum başı yardımcıları: oturum işareti, paralel oturum uyarısı, notsuz kapanış bayrağı, sıkıştırma bayrağı.
# oturum_basi.py çağırır. Model yok, ağ yok. Sildiği tek şey kendi bayrak dosyaları.
import glob
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ortak  # noqa: E402

PARALEL_SAAT = 3


def isaretle(veri):
    """Bu oturumun işaretini oluşturur/günceller. Başka (3 saatten yeni, kapanmamış) oturum varsa uyarı satırı döndürür."""
    sid = veri.get("session_id")
    if not sid:
        return []
    simdi = ortak.simdi()
    d = ortak.durum_oku(sid)
    if not d:
        d = {"sid": sid, "basla": simdi, "degisiklik": False, "uyari_verildi": False}
    d["son"] = simdi
    d["kapandi"] = False
    ortak.durum_yaz(sid, d)
    benim = ortak.kisa(sid)
    digerleri = [
        x for x in ortak.tum_durumlar()
        if ortak.kisa(x.get("sid", "")) != benim
        and not x.get("kapandi")
        and simdi - x.get("son", 0) < PARALEL_SAAT * 3600
    ]
    if digerleri:
        en_yeni = max(digerleri, key=lambda x: x.get("son", 0))
        return [f"Uyarı: başka bir oturum da açık olabilir (son hareket {ortak.saat(en_yeni['son'])}); DEVAM/Rota/Yarım İşler'e yazarken çakışmayı gözle."]
    return []


def notsuz_kapanis(veri):
    """Önceki oturum(lar) not düşmeden kapandıysa tek satır döndürür ve bayrakları temizler."""
    benim = ortak.kisa(veri.get("session_id", ""))
    satirlar = []
    for yol in glob.glob(os.path.join(ortak.DURUM, "notsuz-*.flag")):
        if os.path.basename(yol) == f"notsuz-{benim}.flag":
            continue
        try:
            with io.open(yol, encoding="utf-8") as f:
                b = json.load(f)
            satirlar.append(b.get("zaman", "?"))
            os.remove(yol)
        except Exception:
            pass
    if satirlar:
        return [f"Uyarı: geçen oturum not düşmeden kapandı ({', '.join(satirlar)}). DEVAM/Rota/Yarım İşler'i önce güncelle, sonra yeni işe geç."]
    return []


def sikistirma(veri):
    yol = os.path.join(ortak.DURUM, "sikistirma.flag")
    if os.path.exists(yol):
        try:
            os.remove(yol)
        except OSError:
            pass
        return ["Sohbet az önce sıkıştırıldı: kaybolmuş olabilecek kararları DEVAM.md / Günlük Rota'ya şimdi bir iki satırla işle."]
    return []
