# PreCompact hook: yalnız metin hatırlatması. Model yok, ağ yok.
# systemMessage kullanıcıya görünür; ayrıca bayrak bırakır, sıkıştırma sonrası SessionStart (source=compact)
# aynı hatırlatmayı modelin bağlamına koyar.
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ortak  # noqa: E402

try:
    veri = ortak.stdin_json()
    os.makedirs(ortak.DURUM, exist_ok=True)
    with io.open(os.path.join(ortak.DURUM, "sikistirma.flag"), "w", encoding="utf-8") as f:
        json.dump({"sid": ortak.kisa(veri.get("session_id", "")), "zaman": ortak.saat(ortak.simdi())}, f)
    print(json.dumps({"systemMessage": "Sohbet özetlenecek: önemli kararları ve açık işleri şimdi DEVAM.md / Günlük Rota'ya not düş (yalnız ekle)."}, ensure_ascii=True))
except Exception:
    pass
sys.exit(0)
