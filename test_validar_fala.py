import unittest
from validar_fala import leitura, validar


class TestFala(unittest.TestCase):
    def test_leitura(self):
        self.assertEqual(leitura("IA PDF 80% US$ 0"), "i á pê dê éfe oitenta por cento zero dólar")
        self.assertEqual(leitura("R$ 14,99"), "catorze reais e noventa e nove centavos")
        self.assertEqual(leitura("31/12/2026"), "trinta e um de dezembro de dois mil e vinte e seis")
        self.assertEqual(leitura("CERTIFICADO"), "CERTIFICADO")

    def test_ambiguos(self):
        for s in ["31/02", "1Z0-1122-26", "2,3", "1.000", "19:20", "04"]:
            with self.assertRaises(ValueError, msg=s):
                leitura(s)

    def test_limite(self):
        c = dict(inicio=0, fim=5, fala="Na Oracle, a prova é grátis. Passou, ganhou a certificação.")
        r = validar(dict(cenas=[c]))
        self.assertFalse(r["excede"])
        self.assertEqual(r["previsto_s"], "4.75")
        c["fala"] += " Hoje."
        self.assertTrue(validar(dict(cenas=[c]))["excede"])

    def test_leitura_manual(self):
        c = dict(inicio=0, fim=3, fala="19:20", leitura="dezenove e vinte")
        self.assertEqual(validar(dict(cenas=[c]))["palavras"], 3)

    def test_tempo(self):
        for inicio, fim, pausa in [(1, 3, 0), (0, 0, 0), (0, 2, 3)]:
            with self.assertRaises(ValueError):
                validar(dict(cenas=[dict(inicio=inicio, fim=fim, pausa=pausa, fala="Oi")]))

    def test_total(self):
        tempos = [0, 7, 17, 26, 35, 40, 45]
        cenas = [dict(inicio=a, fim=b, fala="voz " * n) for a, b, n in
                 zip(tempos, tempos[1:], [13, 22, 19, 19, 10, 10])]
        r = validar(dict(cenas=cenas))
        self.assertEqual(r["previsto_s"], "42.83")
        self.assertEqual(r["palavras"], 93)
        self.assertFalse(r["excede"])
        self.assertEqual(sum(c["situacao"] == "NO LIMITE" for c in r["cenas"]), 5)


if __name__ == "__main__":
    unittest.main()
