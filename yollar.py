"""Ikinci Beyin yol cozucusu: tum varsayilan yollar tek kokten (BEYIN_KOK) turetilir.

Ortam degiskenleri (hepsi istege bagli):
  BEYIN_KOK      veritabani, log, yedek, kasa aynasi burada durur. Varsayilan: ~/.ikinci-beyin
  BEYIN_CALISMA  calisma klasorun (KARARLAR.md, CLAUDE.md, AGENTS.md burada aranir). Varsayilan: BEYIN_KOK
  BEYIN_HAFIZA   Claude Code hafiza klasoru (MEMORY.md). Varsayilan: ~/.claude/projects/<BEYIN_CALISMA kisa adi>/memory
  BEYIN_KASA     Obsidian kasasi (not klasoru). Varsayilan: BEYIN_KOK/kasa
Eski MERKEZ_* degiskenleri (MERKEZ_BEYIN_DB, MERKEZ_KANCA_LOG, MERKEZ_CALISMA_KOK, MERKEZ_HAFIZA_KLASORU,
MERKEZ_KASA_KLASORU, MERKEZ_YEDEK_DIS ...) verilirse bunlarin onune gecer.
"""

from __future__ import annotations

import os
import re


def kok() -> str:
    return os.path.abspath(os.path.expanduser(os.environ.get("BEYIN_KOK") or os.path.join("~", ".ikinci-beyin")))


def calisma_kok() -> str:
    return os.path.abspath(os.path.expanduser(os.environ.get("BEYIN_CALISMA") or kok()))


def claude_proje_klasoru() -> str:
    """Claude Code'un calisma klasoru icin tuttugu dokum klasoru (~/.claude/projects/<yol, harf/rakam disi '-'>)."""
    kisa = re.sub(r"[^A-Za-z0-9]", "-", calisma_kok())
    return os.path.join(os.path.expanduser("~"), ".claude", "projects", kisa)


def hafiza_klasoru() -> str:
    return os.environ.get("BEYIN_HAFIZA") or os.path.join(claude_proje_klasoru(), "memory")


def kasa_klasoru() -> str:
    return os.environ.get("BEYIN_KASA") or os.path.join(kok(), "kasa")
