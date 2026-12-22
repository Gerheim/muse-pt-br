"""Auditoria local de vídeos curtos. Somente leitura, sem dependências Python externas."""
import argparse
import array
import json
import math
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path


def rodar(args):
    p = subprocess.run(args, capture_output=True, timeout=600)
    log = p.stderr.decode("utf-8", "replace")
    if p.returncode:
        raise ValueError(log[-900:] or "Falha na leitura da mídia")
    return p.stdout, log


def srt(caminho):
    texto = Path(caminho).read_text(encoding="utf-8-sig").strip()
    padrao = r"(\d{2}):([0-5]\d):([0-5]\d)[,.](\d{3})"

    def segundos(grupos):
        h, m, s, ms = map(int, grupos)
        return h*3600 + m*60 + s + ms/1000

    tempos = []
    for bloco in re.split(r"\n\s*\n", texto):
        linhas = bloco.splitlines()
        if linhas and linhas[0].isdigit():
            linhas.pop(0)
        if len(linhas) < 2:
            raise ValueError("SRT sem texto ou incompleto")
        m = re.fullmatch(padrao + r"\s*-->\s*" + padrao, linhas[0].strip())
        if not m:
            raise ValueError("Tempo SRT inválido")
        tempos.append((segundos(m.groups()[:4]), segundos(m.groups()[4:])))
    return tempos


def legendas(arquivo, referencia, duracao, alertas):
    if not arquivo:
        if referencia:
            raise ValueError("Informe --srt junto com --fala")
        return {"estado": "SEM SRT. Conferir legendas na imagem."}
    blocos = srt(arquivo)
    ref = srt(referencia) if referencia else []
    if referencia and len(blocos) != len(ref):
        raise ValueError("A referência e a legenda precisam ter blocos correspondentes")
    anterior = 0
    desvios = []
    for i, (a, b) in enumerate(blocos, 1):
        if a < anterior or a >= b or b > duracao + .05:
            alertas.append(f"Legenda {i} sobreposta, invertida ou fora do vídeo em {a:.3f}s")
        anterior = b
        if ref:
            x, y = ref[i-1]
            if x >= y or y > duracao + .05 or (i > 1 and x < ref[i-2][1]):
                raise ValueError("Tempos inválidos na referência de fala")
            delta = round(max(abs(a-x), abs(b-y)), 3)
            desvios.append(delta)
            if delta > .25:
                alertas.append(f"Legenda {i} em {a:.3f}s difere da fala em até {delta}s")
    return {"blocos": len(blocos), "desvio_maximo_s": max(desvios, default=None),
            "estado": "Comparação com referência fornecida" if ref else "Só intervalos. Sincronia com voz pendente."}


def bordas(pcm):
    # Janelas de 20 ms. Queda rápida até quase silêncio ou som forte na ponta.
    amostras = array.array("h", pcm)
    if sys.byteorder != "little":
        amostras.byteswap()
    eventos = []
    if len(amostras) < 320:
        return eventos
    niveis = []
    for i in range(0, len(amostras)-319, 320):
        rms = math.sqrt(sum(x*x for x in amostras[i:i+320])/320)
        niveis.append(20*math.log10(max(1, rms)/32768))
    if niveis[0] > -24:
        eventos.append(0)
    for i in range(3, len(niveis)-4):
        if min(niveis[i-3:i]) > -28 and max(niveis[i:i+5]) < -55:
            eventos.append(round(i*.02, 3))
    if niveis[-1] > -24:
        eventos.append(round(len(amostras)/16000, 3))
    return eventos


def auditar(arquivo, legenda=None, fala=None):
    caminho = str(Path(arquivo).resolve(strict=True))
    dados = json.loads(rodar(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
                              "-show_streams", "-show_format", "-of", "json", caminho])[0])
    videos = [s for s in dados["streams"] if s["codec_type"] == "video" and not s["disposition"].get("attached_pic")]
    audios = [s for s in dados["streams"] if s["codec_type"] == "audio"]
    if not videos:
        raise ValueError("Sem faixa de vídeo")
    v = videos[0]
    dur = float(v.get("duration") or dados["format"]["duration"])
    if not 0 < dur <= 600:
        raise ValueError("Use um vídeo curto de até 10 minutos")
    w, h = v["width"], v["height"]
    sar = v.get("sample_aspect_ratio", "1:1")
    proporcao = w/h * float(Fraction(sar.replace(":", "/")) if sar not in ("N/A", "0:1") else 1)
    rot = next((s["rotation"] for s in v.get("side_data_list", []) if "rotation" in s), 0)
    if rot % 180 == 90:
        w, h = h, w
        proporcao = 1/proporcao
    alertas = []
    if abs(proporcao/(9/16)-1) > .01:
        alertas.append("Proporção de exibição diferente de 9:16")
    if w < 1080 or h < 1920:
        alertas.append("Resolução abaixo de 1080 × 1920. Conferir legibilidade na fonte.")
    base = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-xerror",
            "-protocol_whitelist", "file", "-i", caminho, "-t", "600"]
    filtros = "setpts=PTS-STARTPTS,scale=360:640:flags=area,blackdetect=d=0.15:pic_th=0.98,freezedetect=n=-55dB:d=1.5,scdet=t=10"
    _, log = rodar(base + ["-map", "0:"+str(v["index"]), "-vf", filtros, "-an", "-f", "null", "-"])
    preto = [[float(a), float(b)] for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log)]
    paradas = []
    for tipo, tempo in re.findall(r"freeze_(start|end):\s*([\d.]+)", log):
        if tipo == "start":
            paradas.append([float(tempo), dur])
        elif paradas:
            paradas[-1][1] = float(tempo)
    cortes = [0.] + [float(t) for t in re.findall(r"lavfi\.scd\.time:\s*([\d.]+)", log) if 0 < float(t) < dur] + [dur]
    segmentos = [dict(inicio=a, fim=b, duracao=round(b-a, 4)) for a, b in zip(cortes, cortes[1:])]
    if preto or paradas:
        alertas.append("Conferir intervalos pretos ou estáticos. Cartelas podem ser intencionais.")
    audio = None
    if not audios:
        alertas.append("Sem faixa de áudio")
    else:
        a = audios[0]
        atraso = float(a.get("start_time", 0))-float(v.get("start_time", 0))
        if abs(atraso) > .1 or abs(float(a.get("duration", dur))-dur) > .25:
            alertas.append("Conferir início e duração das faixas de áudio e vídeo")
        af = ["-map", "0:"+str(a["index"]), "-vn", "-af"]
        _, med = rodar(base + af + ["asetpts=PTS-STARTPTS,silencedetect=n=-40dB:d=0.8,loudnorm=I=-15:TP=-1:LRA=11:print_format=json", "-f", "null", "-"])
        m = re.search(r'\{\s*"input_i".*?\}', med, re.S)
        if not m:
            raise ValueError("Não foi possível medir loudness")
        medidas = json.loads(m[0])
        lufs, pico = (float(medidas[k]) for k in ("input_i", "input_tp"))
        silencios = []
        for tipo, tempo in re.findall(r"silence_(start|end):\s*([\d.]+)", med):
            if tipo == "start":
                silencios.append([float(tempo), float(a.get("duration", dur))])
            elif silencios:
                silencios[-1][1] = float(tempo)
        pcm, _ = rodar(base + af + ["aresample=16000", "-ac", "1", "-f", "s16le", "pipe:1"])
        pontos = bordas(pcm)
        if not -17 <= lufs <= -13:
            alertas.append("Volume integrado fora da referência editorial ou sem sinal mensurável")
        if pico > -1:
            alertas.append("Pico verdadeiro acima de -1 dBTP")
        if silencios or pontos:
            alertas.append("Ouvir pausas e possíveis cortes no áudio")
        audio = dict(codec=a["codec_name"], inicio_relativo_s=round(atraso, 4),
                     lufs=lufs if math.isfinite(lufs) else None, pico_dbtp=pico if math.isfinite(pico) else None,
                     silencios_s=silencios, conferir_cortes_s=pontos)
    subs = legendas(legenda, fala, dur, alertas)
    return dict(status="REVISAR" if alertas else "SEM ALERTAS AUTOMÁTICOS", duracao_s=dur,
                video=dict(codec=v["codec_name"], largura=w, altura=h, rotacao=rot,
                           fps_medio=v["avg_frame_rate"], proporcao=round(proporcao, 5)),
                preto_s=preto, estatico_s=paradas, planos_estimados_s=segmentos, audio=audio,
                legendas=subs, alertas=alertas, revisao_humana="Conferir fala, sincronia, legibilidade e intenção dos cortes.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("video")
    p.add_argument("--srt", help="legendas UTF-8")
    p.add_argument("--fala", help="SRT independente com tempos da voz, bloco por bloco")
    args = p.parse_args()
    try:
        print(json.dumps(auditar(args.video, args.srt, args.fala), ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, ArithmeticError, subprocess.TimeoutExpired) as e:
        sys.exit("Auditoria incompleta. " + str(e))
