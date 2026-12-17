"""Narra la "narracion" de un archivo de contenido con una voz clonada (Chatterbox) en español latino.

Uso:  voz/.venv/bin/python voz/narrar.py contenido/mi-video.json public/voz/mi-video.wav [huella]
(npm run lote pasa la huella del texto narrado para no volver a narrar si no cambió.)

En el JSON, dentro de "props":
  "narracion": [
    "Texto simple",
    {"texto": "Con estilo y momento exacto", "estilo": "emocion", "en": 7.5}
  ]
Opcional, junto a "props":  "voz": {"referencia": "voz/referencias/xiomi.wav",
                                    "pronunciacion": {"Pichari": "Pichári"}, "seseo": true}

Estilos: normal, emocion, feliz, triste, serio, suspenso, urgente, calmado, vendedor, rapido, contando,
pregunta (si no se indica: "?" al final = pregunta). Los estilos alegres usan la referencia "<voz>-alegre.wav"
y los serios "<voz>.wav", si existen (por ejemplo xiomi-alegre.wav grabada leyendo un cuento).
Cada frase se transcribe con Whisper y se vuelve a generar si no coincide con el texto.
"""
import difflib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("HF_ENDPOINT", os.environ.get("HF_ENDPOINT", "https://huggingface.co"))
import numpy as np
import soundfile as sf
import torch
import torchaudio as ta
from chatterbox.mtl_tts import ChatterboxMultilingualTTS

SR = 48000
INICIO, PAUSA, FINAL = 0.2, 0.18, 0.5
# exageracion: intensidad de la emoción · cfg: más alto = más pausado y fiel al texto · tempo: velocidad final
# tono: qué grabación de referencia usar ("alegre" o "seria")
ESTILOS = {
    "normal":   {"exageracion": 0.40, "cfg": 0.30, "tempo": 1.00, "tono": "seria"},
    "emocion":  {"exageracion": 0.65, "cfg": 0.30, "tempo": 1.00, "tono": "alegre"},
    "feliz":    {"exageracion": 0.70, "cfg": 0.30, "tempo": 1.03, "tono": "alegre"},
    "vendedor": {"exageracion": 0.60, "cfg": 0.35, "tempo": 1.05, "tono": "alegre"},
    "urgente":  {"exageracion": 0.75, "cfg": 0.25, "tempo": 1.08, "tono": "alegre"},
    "triste":   {"exageracion": 0.30, "cfg": 0.50, "tempo": 0.92, "tono": "seria"},
    "serio":    {"exageracion": 0.35, "cfg": 0.45, "tempo": 0.98, "tono": "seria"},
    "suspenso": {"exageracion": 0.45, "cfg": 0.55, "tempo": 0.90, "tono": "seria"},
    "calmado":  {"exageracion": 0.30, "cfg": 0.50, "tempo": 0.95, "tono": "seria"},
    "rapido":   {"exageracion": 0.50, "cfg": 0.40, "tempo": 1.10, "tono": "alegre"},
    "contando": {"exageracion": 0.35, "cfg": 0.30, "tempo": 0.97, "tono": "alegre"},
    "pregunta": {"exageracion": 0.50, "cfg": 0.30, "tempo": 1.00, "tono": "seria"},
}
# Nombres que el modelo acentúa mal: se le dan escritos como se pronuncian (el texto en pantalla no cambia).
PRONUNCIACION = {"kimbiri": "Kimbíri", "huamanga": "Huamánga", "vraem": "Vráem", "pnp": "pe ene pe",
                 "ugel": "úguel", "essalud": "es salúd", "sis": "ese i ese",
                 "pichari": "Pichári", "palmapampa": "Palmapámpa", "pichiwillca": "Pichiwílca",
                 "chirumpiari": "Chirumpiári", "tutumbaru": "Tutumbáru", "sirenachayocc": "Sirenachayók",
                 "quinuapata": "Kinuapáta", "sd": "ese de", "jr": "jirón", "av": "avenida", "aparinacu": "Aparinácu"}
DIGITOS = "cero uno dos tres cuatro cinco seis siete ocho nueve".split()


def telefonos(texto):
    """Un celular (943 960 656 o 943960656) se dice cifra por cifra, de tres en tres."""
    def decir(m):
        cifras = re.sub(r"\D", "", m.group(0))
        return ", ".join(" ".join(DIGITOS[int(c)] for c in cifras[i:i + 3]) for i in range(0, len(cifras), 3))
    return re.sub(r"\b\d{3}[ .-]?\d{3}[ .-]?\d{3}\b", decir, texto)


def seseo(texto):
    """Español latino: c (ante e, i) y z suenan como s (policía -> polisía)."""
    t = re.sub(r"z", "s", re.sub(r"Z", "S", texto))
    return re.sub(r"C(?=[eiéíEIÉÍ])", "S", re.sub(r"c(?=[eiéí])", "s", t))


def para_voz(texto, cfg):
    texto = telefonos(texto)
    # Abreviaturas con punto: el punto no debe sonar como pausa
    texto = re.sub(r"\bJr\.\s*", "jirón ", texto, flags=re.IGNORECASE)
    texto = re.sub(r"\bAv\.\s*", "avenida ", texto, flags=re.IGNORECASE)
    reemplazos = {**PRONUNCIACION, **{k.lower(): v for k, v in cfg.get("pronunciacion", {}).items()}}
    for palabra, como in reemplazos.items():
        texto = re.sub(rf"\b{re.escape(palabra)}\b", como, texto, flags=re.IGNORECASE)
    return seseo(texto) if cfg.get("seseo", True) else texto


UNIDADES = ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once", "doce",
            "trece", "catorce", "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve", "veinte"]
DECENAS = {30: "treinta", 40: "cuarenta", 50: "cincuenta", 60: "sesenta", 70: "setenta", 80: "ochenta", 90: "noventa"}


def en_letras(n):
    """Números hasta 100 en palabras, para comparar "5" con "cinco" al revisar la voz."""
    if n <= 20:
        return UNIDADES[n]
    if n < 30:
        return "veinti" + UNIDADES[n - 20]
    if n < 100:
        d, u = divmod(n, 10)
        return DECENAS[d * 10] + ("" if u == 0 else " y " + UNIDADES[u])
    return str(n)


def normalizar_texto(x):
    x = re.sub(r"\d+", lambda m: en_letras(int(m.group())) if int(m.group()) <= 100 else m.group(), x.lower())
    return re.sub(r"[^a-záéíóúñü0-9 ]", "", x).split()


def recortar_cola(ruta, fin, margen=0.2):
    """Corta lo que el modelo genera después de la última palabra (respiraciones y ruido) y desvanece el final."""
    audio, sr = sf.read(str(ruta), dtype="float32")
    audio = audio[: min(len(audio), int((fin + margen) * sr))].copy()
    desv = min(int(0.08 * sr), len(audio))
    audio[-desv:] *= np.linspace(1, 0, desv)
    sf.write(str(ruta), audio, sr)


def a_48k(origen, destino, tempo=1.0, semitonos=0.0):
    # Ritmo y tono con rubberband (conserva el timbre); cfg["ritmo"] acelera todo y cfg["semitonos"] aclara la voz
    partes = []
    if abs(tempo - 1) > 0.005 or semitonos:
        partes.append(f"rubberband=tempo={tempo}:pitch={2 ** (semitonos / 12):.4f}:formant=preserved:pitchq=quality")
    filtro = ["-af", ",".join(partes)] if partes else []
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(origen), *filtro, "-ac", "1", "-ar", str(SR),
                    str(destino)], check=True)
    a, _ = sf.read(str(destino), dtype="float32")
    # Umbral bajo (-45 dBFS) y 35 ms de margen: no se come las "s", "f" o finales que se apagan
    voz = np.nonzero(np.abs(a) > 0.0056)[0]
    margen = int(0.035 * SR)
    return a[max(voz[0] - margen, 0): voz[-1] + margen] if len(voz) else a


def palabras_con_tiempo(revisor, audio, tiempos):
    """Momento en que se dice cada palabra del texto (para subtítulos palabra por palabra).
    Whisper da los tiempos; el texto que se muestra es siempre el original, no lo que entendió Whisper."""
    a16 = Path(tempfile.mkdtemp()) / "final.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(audio), "-ac", "1", "-ar", "16000", str(a16)],
                   check=True)
    oidas = [w for s in revisor.transcribe(sf.read(str(a16), dtype="float32")[0], language="es",
                                           word_timestamps=True)[0] for w in (s.words or [])]
    resultado = []
    if len(oidas) == sum(len(f["texto"].split()) for f in tiempos):
        # Whisper oyó tantas palabras como tiene el texto: se asignan en orden y se corrigen los tiempos de cada frase
        k = 0
        for f in tiempos:
            texto = f["texto"].split()
            ws = oidas[k:k + len(texto)]
            k += len(texto)
            f["inicio"], f["fin"] = round(ws[0].start, 3), round(ws[-1].end, 3)
            resultado += [{"p": p, "i": round(w.start, 3), "f": round(w.end, 3)} for p, w in zip(texto, ws)]
        return resultado
    for f in tiempos:
        texto = f["texto"].split()
        dentro = [w for w in oidas if f["inicio"] - 0.15 <= (w.start + w.end) / 2 <= f["fin"] + 0.15]
        if len(dentro) == len(texto):
            marcas = [(max(w.start, f["inicio"]), min(w.end, f["fin"])) for w in dentro]
        else:
            # Si Whisper juntó o separó palabras, se reparte la frase según el largo de cada palabra
            letras, t, marcas = sum(len(p) for p in texto), f["inicio"], []
            for p in texto:
                d = (f["fin"] - f["inicio"]) * len(p) / letras
                marcas.append((t, t + d))
                t += d
        resultado += [{"p": p, "i": round(i, 3), "f": round(fin, 3)} for p, (i, fin) in zip(texto, marcas)]
    return resultado


def volumen_por_cuadro(audio, fps=30):
    """Volumen de la voz en cada cuadro (0 a 1), para mover la boca de la presentadora."""
    paso = SR // fps
    rms = [float(np.sqrt(np.mean(audio[i:i + paso] ** 2))) for i in range(0, len(audio), paso)]
    tope = np.percentile(rms, 95) or 1
    return [round(min(v / tope, 1), 2) for v in rms]


def main():
    entrada, salida = Path(sys.argv[1]), Path(sys.argv[2])
    datos = json.loads(entrada.read_text(encoding="utf-8"))
    cfg = datos.get("voz", {})
    frases = [{"texto": f} if isinstance(f, str) else f for f in datos["props"]["narracion"]]
    referencia = Path(cfg.get("referencia", "voz/referencias/xiomi.wav"))
    if not referencia.exists():
        sys.exit(f"Falta la voz de referencia {referencia}. Lee voz/referencias/LEEME.md")

    torch.set_num_threads(os.cpu_count())
    modelo = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
    from faster_whisper import WhisperModel
    revisor = WhisperModel("deepdml/faster-whisper-large-v3-turbo-ct2", device="cpu", compute_type="int8")

    tmp = Path(tempfile.mkdtemp())
    fluido = cfg.get("fluido", True)
    # Modo fluido: varias frases seguidas en una sola toma (entonación natural, sin cortes) y sin estirar
    # el audio con rubberband, que es lo que la hacía sonar a robot. Se elige la toma mejor pronunciada.
    grupos = []
    for f in frases:
        if fluido and grupos and "en" not in f and "en" not in grupos[-1][0] and \
                sum(len(x["texto"]) for x in grupos[-1]) + len(f["texto"]) <= cfg.get("largo", 220):
            grupos[-1].append(f)
        else:
            grupos.append([f])
    partes, tiempos, t = [np.zeros(int(INICIO * SR), np.float32)], [], INICIO
    for n, grupo in enumerate(grupos, start=1):
        f = grupo[0]
        texto = " ".join(x["texto"] for x in grupo)
        estilo = f.get("estilo") or ("pregunta" if f["texto"].strip().endswith("?") else "normal")
        e = ESTILOS[estilo]
        alegre = referencia.with_name(f"{referencia.stem}-alegre{referencia.suffix}")
        ref = alegre if e["tono"] == "alegre" and alegre.exists() else referencia
        mejor, mejor_nota = None, -1
        for intento in range(1, cfg.get("intentos", 5) + 1):
            torch.manual_seed(intento * 100 + n)
            wav = modelo.generate(para_voz(texto, cfg), language_id="es", audio_prompt_path=str(ref),
                                  exaggeration=e["exageracion"] if not fluido else max(e["exageracion"], 0.5),
                                  cfg_weight=e["cfg"] if not fluido else 0.35)
            crudo = tmp / f"{n}-{intento}.wav"
            ta.save(str(crudo), wav, modelo.sr)
            a16 = tmp / "rev.wav"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(crudo), "-ac", "1", "-ar", "16000", str(a16)],
                           check=True)
            segmentos = list(revisor.transcribe(sf.read(str(a16), dtype="float32")[0], language="es",
                                                word_timestamps=True)[0])
            oido = " ".join(s.text for s in segmentos)
            nota = difflib.SequenceMatcher(None, normalizar_texto(texto), normalizar_texto(oido)).ratio()
            palabras = [w for s in segmentos for w in (s.words or [])]
            if palabras:
                recortar_cola(crudo, palabras[-1].end)
            if nota > mejor_nota:
                mejor, mejor_nota = crudo, nota
            if nota >= cfg.get("exigencia", 0.95):
                break
        print(f"[{n}/{len(grupos)}] {estilo:8s} coincide {mejor_nota * 100:3.0f}%  {texto[:60]}", flush=True)
        ritmo = cfg.get("ritmo", 1.0 if fluido else 1.10)
        audio = a_48k(mejor, tmp / f"{n}.wav", (1.0 if fluido else e["tempo"]) * ritmo,
                      cfg.get("semitonos", 0.0 if fluido else 1.0))
        if "en" in f and f["en"] > t:
            partes.append(np.zeros(int((f["en"] - t) * SR), np.float32))
            t = f["en"]
        # Dentro del grupo, el inicio de cada frase se reparte por largo; luego Whisper lo ajusta
        dur, letras, t0 = len(audio) / SR, sum(len(x["texto"]) for x in grupo), t
        for x in grupo:
            d = dur * len(x["texto"]) / letras
            tiempos.append({"texto": x["texto"], "inicio": round(t0, 3), "fin": round(t0 + d, 3)})
            t0 += d
        partes += [audio, np.zeros(int(grupo[-1].get("pausa", PAUSA) * SR), np.float32)]
        t += dur + grupo[-1].get("pausa", PAUSA)

    total = np.concatenate(partes + [np.zeros(int(FINAL * SR), np.float32)])
    total = total / (np.abs(total).max() or 1) * 0.89
    salida.parent.mkdir(parents=True, exist_ok=True)
    crudo = salida.with_name(salida.stem + "-crudo.wav")
    sf.write(str(crudo), total, SR)
    # Acabado de locución: el ecualizador automático corrige el balance y deja el volumen a -14 LUFS
    subprocess.run([sys.executable, str(Path(__file__).with_name("ecualizar.py")), str(crudo), str(salida)], check=True)
    crudo.unlink()
    huella = sys.argv[3] if len(sys.argv) > 3 else None
    final, _ = sf.read(str(salida), dtype="float32")
    salida.with_suffix(".json").write_text(json.dumps({"duracion": round(len(total) / SR, 3), "huella": huella,
                                                       "frases": tiempos,
                                                       "palabras": palabras_con_tiempo(revisor, salida, tiempos),
                                                       "volumen": volumen_por_cuadro(final)},
                                                      ensure_ascii=False, indent=1),
                                           encoding="utf-8")
    print(f"Voz lista: {salida} ({len(total) / SR:.1f} s)")


if __name__ == "__main__":
    main()
