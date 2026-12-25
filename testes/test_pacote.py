"""Pacote para o Emissor3D baixar: só a biblioteca padrão, roda sem o ambiente do Vigia."""
import hashlib, re, sys, tempfile, unittest, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nucleo import VERSAO
from nucleo.pacote import problemas, zipar


def montar(raiz, sem=()):
    """Pasta como a que o PyInstaller gera, com o modelo e a tela."""
    arquivos = {'Vigia.exe': b'MZ', '_internal/web/index.html': b'<html>', '_internal/modelos/obico.onnx': b'onnx',
                '_internal/LICENSE': b'AGPL', '_internal/python312.dll': b'dll'}
    for nome, dados in arquivos.items():
        if nome in sem: continue
        p = raiz / nome; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(dados)
    return raiz


class TestePacote(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.raiz = Path(self.t.name)
        self.pasta = montar(self.raiz / 'vigia'); self.saida = self.raiz / 'saida'

    def tearDown(self): self.t.cleanup()

    def test_versao_no_formato_do_emissor(self):
        self.assertRegex(VERSAO, r'^\d+\.\d+\.\d+$')

    def test_pasta_completa_nao_tem_problemas(self):
        self.assertEqual(problemas(self.pasta), [])

    def test_falta_cada_peca(self):
        for falta in ('Vigia.exe', '_internal/web/index.html', '_internal/modelos/obico.onnx', '_internal/LICENSE'):
            with self.subTest(falta=falta):
                p = montar(self.raiz / ('sem-' + re.sub(r'\W', '_', falta)), sem=(falta,))
                self.assertTrue(problemas(p), falta)

    def test_zip_com_o_vigia_na_raiz(self):
        caminho, sha, tamanho = zipar(self.pasta, self.saida)
        self.assertEqual(caminho.name, f'Vigia-{VERSAO}.zip')
        self.assertEqual(sha, hashlib.sha256(caminho.read_bytes()).hexdigest())
        self.assertEqual(tamanho, caminho.stat().st_size)
        with zipfile.ZipFile(caminho) as z:
            nomes = z.namelist()
            self.assertIn('Vigia.exe', nomes)
            self.assertIn('_internal/web/index.html', nomes)
            self.assertEqual(z.read('_internal/modelos/obico.onnx'), b'onnx')
            # o Emissor3D recusa nomes que saem da pasta
            self.assertFalse([n for n in nomes if n.startswith(('/', '\\')) or ':' in n or '..' in n.split('/')])
            self.assertTrue(all(i.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for i in z.infolist()))

    def test_pasta_incompleta_nao_vira_zip(self):
        (self.pasta / '_internal/modelos/obico.onnx').unlink()
        with self.assertRaises(ValueError): zipar(self.pasta, self.saida)
        self.assertFalse((self.saida / f'Vigia-{VERSAO}.zip').exists())

    def test_zip_antigo_e_trocado(self):
        self.saida.mkdir(); (self.saida / f'Vigia-{VERSAO}.zip').write_bytes(b'velho')
        caminho, _, _ = zipar(self.pasta, self.saida)
        self.assertTrue(zipfile.is_zipfile(caminho))


if __name__ == '__main__':
    unittest.main()
