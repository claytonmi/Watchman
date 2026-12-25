"""Zip do Vigia para o Emissor3D baixar: confere a pasta empacotada e gera Vigia-<versão>.zip.

Uso: python -m nucleo.pacote <pasta vigia> <pasta de saída>"""
import hashlib, sys, zipfile
from pathlib import Path
from . import VERSAO

# O Emissor3D recusa o zip sem o Vigia.exe na raiz; sem a tela ou o modelo o Vigia não abre
PECAS = {'Vigia.exe': 'o programa (Vigia.exe)', '_internal/web/index.html': 'a tela (web/index.html)',
         '_internal/modelos/obico.onnx': 'o modelo do Obico (modelos/obico.onnx)', '_internal/LICENSE': 'a licença (LICENSE)'}


def problemas(pasta):
    pasta = Path(pasta)
    return [f'Falta {o_que}.' for nome, o_que in PECAS.items() if not (pasta / nome).is_file()]


def zipar(pasta, saida):
    """Devolve (caminho do zip, sha256, tamanho). Pasta incompleta não vira zip."""
    pasta, saida = Path(pasta), Path(saida)
    if p := problemas(pasta): raise ValueError(' '.join(p))
    saida.mkdir(parents=True, exist_ok=True)
    final, tmp = saida / f'Vigia-{VERSAO}.zip', saida / f'Vigia-{VERSAO}.zip.criando'
    try:
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for arq in sorted(x for x in pasta.rglob('*') if x.is_file()):
                z.write(arq, arq.relative_to(pasta).as_posix())
        tmp.replace(final)
    finally:
        tmp.unlink(missing_ok=True)
    h = hashlib.sha256()
    with open(final, 'rb') as f:
        while b := f.read(1 << 20): h.update(b)
    return final, h.hexdigest(), final.stat().st_size


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    try:
        caminho, sha, tamanho = zipar(sys.argv[1], sys.argv[2])
    except ValueError as e:
        raise SystemExit(str(e))
    print(f'Pronto: {caminho}\nVersão {VERSAO}, {tamanho / 2**20:.0f} MB\nSHA-256 {sha}')
