"""Şefin KAYIT satırlarını sohbete basmadan beyne yazması için sarmalayıcı.
Kullanım: <satırlar stdin'den> | python kayit_yaz.py <merkez-beyin yolu> <oturum kimliği>"""
import sys
import time

sys.path.insert(0, sys.argv[1])
import kayit_isle  # noqa: E402

metin = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
sonuclar = kayit_isle.isle_metin(metin, sys.argv[2], mesaj_id="arac-" + str(int(time.time())))
for s in sonuclar:
    print(s.get("durum", "?"), "|", str(s.get("mesaj", s))[:150])
print("toplam:", len(sonuclar))
