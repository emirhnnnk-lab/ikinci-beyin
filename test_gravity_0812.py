"""Gravity (Antigravity) kancası: modelName + gerçek token ölçümü + 'tur yedeği' etiketi. Yalnız geçici db/klasör."""
from __future__ import annotations

import json
import os
import sys
import unittest

MERKEZ_DIR = os.path.dirname(os.path.abspath(__file__))
if MERKEZ_DIR not in sys.path:
    sys.path.insert(0, MERKEZ_DIR)

import db  # noqa: E402
import kanca  # noqa: E402
from test_nihai_3011 import _Taban  # noqa: E402

CALISMA = __import__("yollar").calisma_kok()


class TestGravity0812(_Taban):
    def setUp(self) -> None:
        super().setUp()
        self._eski_brain = os.environ.get("MERKEZ_GRAVITY_BRAIN")
        os.environ["MERKEZ_GRAVITY_BRAIN"] = os.path.join(self.dizin, "brain")

    def tearDown(self) -> None:
        if self._eski_brain is None:
            os.environ.pop("MERKEZ_GRAVITY_BRAIN", None)
        else:
            os.environ["MERKEZ_GRAVITY_BRAIN"] = self._eski_brain
        super().tearDown()

    def _transcript(self, kimlik: str, satirlar: list[dict]) -> str:
        klasor = os.path.join(self.dizin, "brain", kimlik, ".system_generated", "logs")
        os.makedirs(klasor, exist_ok=True)
        yol = os.path.join(klasor, "transcript.jsonl")
        with open(yol, "w", encoding="utf-8") as f:
            for s in satirlar:
                f.write(json.dumps(s, ensure_ascii=False) + "\n")
        return yol

    def _girdi(self, kimlik: str, **ek) -> dict:
        g = {"invocationNum": 0, "conversationId": kimlik, "lastUserInput": "merhaba", "workspacePaths": [CALISMA]}
        g.update(ek)
        return g

    def test_gercek_token_ve_model(self) -> None:
        kimlik = "abcdef12-0000-4000-8000-000000000001"
        self._transcript(kimlik, [
            {"source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "x"},
            {"source": "MODEL", "type": "PLANNER_RESPONSE", "model": "gemini-eski", "input_tokens": 100, "cache_read_tokens": 1000},
            {"source": "MODEL", "type": "GENERIC"},
            {"source": "MODEL", "type": "PLANNER_RESPONSE", "model": "gemini-4-test", "input_tokens": 2655, "cache_read_tokens": 462278},
            {"source": "MODEL", "type": "GENERIC"},
        ])
        self.assertEqual(kanca._gravity_transcript_bilgi(self._girdi(kimlik)), (464933, "gemini-4-test"))
        metin, gravity = kanca.calistir(self._girdi(kimlik, modelName="auto"), simdi_iso="2026-12-08T10:00:00", db_path=self.db_yolu)
        self.assertTrue(gravity)
        satir = self.sorgula("SELECT model, tahmini_token FROM oturumlar WHERE oturum_id = ?", (kimlik,))[0]
        self.assertEqual(satir["model"], "gemini-4-test")
        self.assertEqual(satir["tahmini_token"], 464933)
        self.assertIn("token=464933", metin)
        self.assertNotIn("tur yedeği", metin)
        self.assertIn(f"OTURUM [{kimlik}]", metin)  # Gravity kendi oturum kimliğini kartta görür (KAYIT komutu için)

    def test_modelname_transcriptsiz(self) -> None:
        kimlik = "abcdef12-0000-4000-8000-000000000002"
        metin, _ = kanca.calistir(self._girdi(kimlik, modelName="gemini-adi"), simdi_iso="2026-12-08T10:00:00", db_path=self.db_yolu)
        satir = self.sorgula("SELECT model, tahmini_token FROM oturumlar WHERE oturum_id = ?", (kimlik,))[0]
        self.assertEqual(satir["model"], "gemini-adi")
        self.assertEqual(satir["tahmini_token"], 0)
        self.assertIn("token ölçülemedi, tur yedeği", metin)
        self.assertNotIn("token=ölçülmüyor", metin)

    def test_gecersiz_kimlik_yol_kacisi_yok(self) -> None:
        self.assertEqual(kanca._gravity_transcript_bilgi({"conversationId": "..\\..\\x"}), (0, ""))

    def test_sonraki_tur_gercek_token_devir_uyarisi(self) -> None:
        kimlik = "abcdef12-0000-4000-8000-000000000003"
        self._transcript(kimlik, [{"source": "MODEL", "type": "PLANNER_RESPONSE", "model": "m", "input_tokens": 1000, "cache_read_tokens": 450000}])
        kanca.calistir(self._girdi(kimlik), simdi_iso="2026-12-08T10:00:00", db_path=self.db_yolu)
        metin, _ = kanca.calistir(self._girdi(kimlik, lastUserInput="devam"), simdi_iso="2026-12-08T10:01:00", db_path=self.db_yolu)
        self.assertIn("SERT_DEVIR", metin)
        self.assertIn("token=451000", metin)

    def test_sonraki_tur_tur_yedegi_etiketi(self) -> None:
        kimlik = "abcdef12-0000-4000-8000-000000000004"
        kanca.calistir(self._girdi(kimlik), simdi_iso="2026-12-08T10:00:00", db_path=self.db_yolu)
        db.oturum_nabiz(kimlik, ortam="antigravity", tur_artis=db.DEVIR_SERT_TUR, simdi_iso="2026-12-08T10:00:30", db_path=self.db_yolu)
        metin, _ = kanca.calistir(self._girdi(kimlik, lastUserInput="devam"), simdi_iso="2026-12-08T10:01:00", db_path=self.db_yolu)
        self.assertIn("SERT_DEVIR", metin)
        self.assertIn("ölçülemedi, tur yedeği", metin)

    def test_claude_dali_degismedi(self) -> None:
        metin, gravity = kanca.calistir({"session_id": "c-1", "prompt": "merhaba"}, simdi_iso="2026-12-08T10:00:00", db_path=self.db_yolu)
        self.assertFalse(gravity)
        self.assertNotIn("tur yedeği", metin)


if __name__ == "__main__":
    unittest.main()
