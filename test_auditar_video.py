"""Testes com mídia temporária gerada no próprio computador."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from auditar_video import auditar, legendas


def criar(destino, *args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *args, "-c:v", "mpeg4",
                    "-c:a", "aac", str(destino)], check=True, timeout=60)
    return auditar(destino)


class TestAuditoria(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pasta = tempfile.TemporaryDirectory()
        cls.addClassCleanup(pasta.cleanup)
        cls.raiz = Path(pasta.name)
        cls.r = criar(cls.raiz/"teste com espaços.mp4",
                      "-f", "lavfi", "-i", "color=black:s=180x320:d=2:r=25",
                      "-f", "lavfi", "-i", "color=white:s=180x320:d=2:r=25",
                      "-f", "lavfi", "-i", "sine=frequency=440:duration=2,apad=pad_dur=2",
                      "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                      "-map", "[v]", "-map", "2:a")

    def test_tela(self):
        self.assertEqual(self.r["video"]["proporcao"], 9/16)
        self.assertEqual(self.r["preto_s"], [[0, 2]])
        self.assertTrue(self.r["estatico_s"])
        self.assertEqual([p["duracao"] for p in self.r["planos_estimados_s"]], [2, 2])

    def test_som(self):
        a = self.r["audio"]
        self.assertLess(a["lufs"], -17)
        self.assertAlmostEqual(a["silencios_s"][0][0], 2, delta=.05)
        self.assertIn(2, a["conferir_cortes_s"])

    def test_sem_faixa(self):
        r = criar(self.raiz/"mudo.mp4", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1")
        self.assertIsNone(r["audio"])
        self.assertIn("Sem faixa de áudio", r["alertas"])
        self.assertTrue(any("9:16" in a for a in r["alertas"]))

    def test_silencio_total(self):
        r = criar(self.raiz/"silencio.mp4", "-f", "lavfi", "-i", "testsrc2=s=180x320:d=2",
                  "-f", "lavfi", "-i", "anullsrc=d=2")
        self.assertIsNone(r["audio"]["lufs"])
        json.dumps(r, allow_nan=False)

    def test_pico(self):
        r = criar(self.raiz/"alto.mp4", "-f", "lavfi", "-i", "testsrc2=s=180x320:d=1",
                  "-f", "lavfi", "-i", "sine=frequency=440:duration=1,volume=10")
        self.assertGreater(r["audio"]["pico_dbtp"], -1)
        self.assertTrue(any("Pico" in x for x in r["alertas"]))

    def test_sincronia(self):
        a, b = self.raiz/"tela.srt", self.raiz/"voz.srt"
        a.write_text("1\n00:00:00,500 --> 00:00:01,500\nOlá\n", encoding="utf-8")
        b.write_text("1\n00:00:00,000 --> 00:00:01,000\nOlá\n", encoding="utf-8")
        avisos = []
        self.assertEqual(legendas(a, b, 2, avisos)["desvio_maximo_s"], .5)
        self.assertTrue(avisos)
        self.assertIsNone(legendas(a, None, 2, [])["desvio_maximo_s"])

    def test_sobreposicao(self):
        a = self.raiz/"sobreposta.srt"
        a.write_text("1\n00:00:00,000 --> 00:00:01,500\nA\n\n2\n00:00:01,000 --> 00:00:03,000\nB\n", encoding="utf-8")
        avisos = []
        legendas(a, None, 2, avisos)
        self.assertTrue(avisos)

    def test_arquivo_invalido(self):
        quebrado = self.raiz/"invalido.mp4"
        quebrado.write_bytes(b"")
        with self.assertRaises(ValueError):
            auditar(quebrado)


if __name__ == "__main__":
    unittest.main()
