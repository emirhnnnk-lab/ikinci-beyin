"""Ilk kurulum: BEYIN_KOK klasorunu ve bos beyin.db veritabanini olusturur (varsa dokunmaz, yalniz semayi denetler).

    python kur.py
Canli kanca ve MCP sunucusu veritabani yoksa kendiliginden kurmaz (bos beyin sessizce olusmasin diye); bu yuzden
ilk calistirmadan once bir kez bu betik kosulur.
"""

from __future__ import annotations

import os
import sys

BU_KLASOR = os.path.dirname(os.path.abspath(__file__))
if BU_KLASOR not in sys.path:
    sys.path.insert(0, BU_KLASOR)

import db  # noqa: E402
import yollar  # noqa: E402


def main() -> int:
    yol = db._db_yolunu_coz(None)
    vardi = os.path.isfile(yol)
    os.makedirs(yollar.kok(), exist_ok=True)
    conn = db.baglan(kur=True)
    try:
        n = conn.execute("SELECT COUNT(*) FROM hafiza").fetchone()[0]
    finally:
        conn.close()
    print(("var olan" if vardi else "yeni") + f" veritabani: {yol} (hafiza kaydi: {n})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
