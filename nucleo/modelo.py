"""Reconhecimento, com o modelo do Obico (AGPL-3.0). nota(img) devolve de 0 a 1.

Trocar de modelo é trocar esta classe e os LIMITES de nucleo/regra.py."""
import hashlib, os, sys, time, urllib.request
from pathlib import Path
import cv2, numpy as np, psutil

URL = 'https://github.com/TheSpaghettiDetective/obico-server/releases/download/ml-models-2026-11-23/model-weights-5a6b1be1fa.onnx'
SHA256 = '0a6ebd8e30dbf6a450c50f9c0a5406f04ba7eb1c99fd5996e888c78bb383b9aa'
ARQUIVO = Path(os.environ.get('VIGIA_MODELO') or Path(__file__).resolve().parent.parent / 'modelos' / 'obico.onnx')


def baixar(destino=ARQUIVO):
    """Baixa o modelo da página oficial (193 MB) e só guarda se a assinatura conferir."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp, h = destino.with_suffix('.baixando'), hashlib.sha256()
    try:
        with urllib.request.urlopen(URL, timeout=60) as r, open(tmp, 'wb') as f:
            while b := r.read(1 << 20):
                h.update(b); f.write(b)
        if h.hexdigest() != SHA256: raise ValueError('O arquivo do modelo chegou diferente do esperado.')
        tmp.replace(destino)
    finally:
        tmp.unlink(missing_ok=True)


class ModeloObico:
    simultaneas = 1  # uma análise de cada vez: cada uma já usa os núcleos do processador

    def __init__(self, arquivo=ARQUIVO):
        if hasattr(os, 'add_dll_directory'): os.add_dll_directory(sys.prefix)  # Visual C++ que acompanha o ambiente
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads = psutil.cpu_count(logical=False) or 1
        o.add_session_config_entry('session.intra_op.allow_spinning', '0')  # não gasta processador esperando
        self.s = ort.InferenceSession(str(arquivo), o, providers=['CPUExecutionProvider'])
        self.entrada = self.s.get_inputs()[0].name

    def nota(self, img) -> float:
        x = cv2.cvtColor(cv2.resize(img, (416, 416)), cv2.COLOR_BGR2RGB)
        x = x.transpose(2, 0, 1)[None].astype(np.float32) / 255
        return float(self.s.run(None, {self.entrada: x})[1].max())

    def medir(self) -> float:
        """Segundos por foto neste computador."""
        img, t = np.zeros((416, 416, 3), np.uint8), []
        for _ in range(6):
            i = time.perf_counter(); self.nota(img); t.append(time.perf_counter() - i)
        return sorted(t[1:])[2]


if __name__ == '__main__':
    print('Baixando o modelo do Obico (193 MB)...'); baixar(); print('Pronto:', ARQUIVO)
