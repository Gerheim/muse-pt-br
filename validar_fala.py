"""Estimativa de narração PT-BR. Uso: python3 validar_fala.py < cenas.json"""
import json
import re
import sys
from datetime import date
from decimal import Decimal as D

SIGLAS = {"PDF": "pê dê éfe", "IA": "i á", "API": "a pê i",
          "GPT": "gê pê tê", "CPF": "cê pê éfe", "DM": "dê eme"}
MESES = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()
BASE = "zero um dois três quatro cinco seis sete oito nove dez onze doze treze catorze quinze dezesseis dezessete dezoito dezenove".split()
DEZ = "- - vinte trinta quarenta cinquenta sessenta setenta oitenta noventa".split()
CEM = "- cento duzentos trezentos quatrocentos quinhentos seiscentos setecentos oitocentos novecentos".split()


def numero(n):
    if not 0 <= n <= 999999:
        raise ValueError("número fora do intervalo, informe a leitura")
    if n < 20:
        return BASE[n]
    if n == 100:
        return "cem"
    if n < 1000:
        divisor, nomes = (10, DEZ) if n < 100 else (100, CEM)
        q, r = divmod(n, divisor)
        return nomes[q] + (" e " + numero(r) if r else "")
    q, r = divmod(n, 1000)
    prefixo = "mil" if q == 1 else numero(q) + " mil"
    if not r:
        return prefixo
    return prefixo + (" e " if r < 100 or r % 100 == 0 else " ") + numero(r)


TOKEN = re.compile(
    r"(?<!\w)(?:\d{1,2}/\d{1,2}(?:/\d{4})?|(?:US\$|R\$)\s*\d+(?:,\d{2})?|\d+%?)(?!\w)"
    r"|\b(?:" + "|".join(SIGLAS) + r")\b"
)


def expandir(m):
    s = m[0]
    if s in SIGLAS:
        return SIGLAS[s]
    if "/" in s:
        d, mes, *ano = map(int, s.split("/"))
        date(ano[0] if ano else 2000, mes, d)
        return (("primeiro" if d == 1 else numero(d)) + " de " + MESES[mes-1]
                + (" de " + numero(ano[0]) if ano else ""))
    if "$" in s:
        moeda, valor = s.split("$")
        inteiro, _, fracao = valor.partition(",")
        n, cent = int(inteiro), int(fracao or 0)
        unidade = ("real", "reais") if moeda == "R" else ("dólar", "dólares")
        reais = numero(n) + " " + unidade[n > 1]
        if not cent:
            return reais
        return (reais + " e " if n else "") + numero(cent) + (" centavo" if cent == 1 else " centavos")
    return numero(int(s.rstrip("%"))) + (" por cento" if s.endswith("%") else "")


def leitura(texto):
    resto = re.sub(r"\b\d{1,2}/\d{1,2}(?:/\d{4})?\b|(?:US\$|R\$)\s*\d+(?:,\d{2})?\b", " ", texto)
    if re.search(r"\d[.,:\-–]\d|[-−+]\s*\d|\b0\d+|\d\s*[-–]\s*\w", resto):
        raise ValueError("formato ambíguo, informe a leitura por extenso")
    fala = TOKEN.sub(expandir, texto)
    if re.search(r"[\d$/%&@+=#]", fala):
        raise ValueError("símbolo ou número pendente, informe a leitura")
    return fala


def validar(dados):
    taxa = D(str(dados.get("taxa", "2.3")))
    if not taxa.is_finite() or taxa <= 0 or not dados["cenas"]:
        raise ValueError("informe taxa positiva e cenas")
    ultimo = total = sobra = D(0)
    revisar = []
    linhas = []
    for i, c in enumerate(dados["cenas"], 1):
        a, b = D(str(c["inicio"])), D(str(c["fim"]))
        original = c["fala"]
        fala = c["leitura"] if "leitura" in c else leitura(original)
        if re.search(r"[\d$/%&@+=#]", fala):
            raise ValueError("escreva a leitura por extenso")
        n = sum(any(ch.isalpha() for ch in p) for p in fala.split())
        if bool(original.strip()) != bool(n):
            raise ValueError("confira a fala da cena " + str(i))
        pausa = D(str(c.get("pausa", "0.4" if n else 0)))
        if not all(x.is_finite() for x in (a, b, pausa)) or a != ultimo or b <= a or not 0 <= pausa <= b-a:
            raise ValueError("intervalo ou pausa inválida na cena " + str(i))
        limite = int((b-a-pausa)*taxa)
        tempo = D(n)/taxa + pausa
        janela = b-a
        visual = D(str(c.get("visual_s", 0)))
        acao = c.get("acao_visual", "")
        if (not visual.is_finite() or not 0 <= visual <= janela-pausa
                or not isinstance(acao, str) or (visual and not acao.strip())):
            raise ValueError("confira visual_s e acao_visual na cena " + str(i))
        # Somente tempo visual exclusivo. Não descontar imagens simultâneas à fala.
        livre = max(D(0), janela-pausa-visual)
        limite_com_visual = int(livre*taxa)
        conflito = n > limite_com_visual and n <= limite
        restante = max(D(0), livre*taxa-n) / taxa
        sobra += restante
        alerta = restante >= D("1.5") and restante >= janela*D("0.30")
        if alerta:
            revisar.append(i)
        total += tempo
        ultimo = b
        linhas.append(dict(cena=i, leitura=fala, palavras=n, limite=limite,
                           previsto_s=format(tempo, ".2f"), margem_s=format(b-a-tempo, ".2f"),
                           visual_s=str(visual), acao_visual=acao.strip(),
                           limite_com_visual=limite_com_visual,
                           sem_destino_s=format(restante, ".2f"),
                           sem_destino_pct=format(restante*100/janela, ".1f"),
                           revisar_ritmo=alerta, conflito_visual=conflito,
                           situacao="EXCEDE" if n > limite_com_visual else
                           "NO LIMITE" if n == limite_com_visual and n else "OK"))
    geral = sobra >= 3 and sobra >= ultimo*D("0.20")
    return dict(metodo="ESTIMATIVA", taxa=str(taxa), cenas=linhas,
                sem_destino_s=format(sobra, ".2f"), sem_destino_pct=format(sobra*100/ultimo, ".1f"),
                cenas_revisar=revisar, alerta_global=geral, revisar_ritmo=geral or bool(revisar),
                palavras=sum(x["palavras"] for x in linhas), previsto_s=format(total, ".2f"),
                duracao_s=str(ultimo), excede=any(x["situacao"] == "EXCEDE" for x in linhas))


if __name__ == "__main__":
    try:
        resultado = validar(json.load(sys.stdin, parse_float=D))
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
        sys.exit(int(resultado["excede"]))
    except (ValueError, KeyError, TypeError, ArithmeticError, AttributeError) as erro:
        sys.exit("Entrada inválida: " + str(erro))
