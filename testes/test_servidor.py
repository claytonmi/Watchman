import json, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nucleo.banco import Banco
from nucleo.vigia import Vigia
from nucleo import VERSAO
from servidor import Api, conferir, criar
from testes.test_vigia import Fixas, Notas, esperar


class TesteServidor(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.b = Banco(self.t.name); self.cam, self.mod = Fixas(), Notas()
        self.v = Vigia(self.b, self.mod, self.cam, normal=.05, duvida=.03); self.v.iniciar()
        self.api = Api(self.b, self.v, 77); self.s = criar(0, self.api); threading.Thread(target=self.s.serve_forever, daemon=True).start()
    def tearDown(self): self.s.shutdown(); self.s.server_close(); self.v.parar(); time.sleep(.15); self.b.c.close(); self.t.cleanup()
    def pedir(self, c, d=None, **h):
        cab = {'X-Vigia': '1', **h} if d is not None else h
        r = urllib.request.Request(f'http://127.0.0.1:{self.s.server_port}{c}', None if d is None else json.dumps(d).encode(), cab)
        try:
            with urllib.request.urlopen(r, timeout=5) as x: return x.status, x.read()
        except urllib.error.HTTPError as e: return e.code, e.read()
    def acao(self, c, d): s, b = self.pedir('/api/' + c, d); return s, json.loads(b)

    def test_fluxo_completo(self):
        _, c = self.acao('camera', dict(nome='C', tipo='link', endereco='http://u:segredo@h/'))
        imp = dict(nome='X', camera_id=c['id'], area=[0, 0, .5, .5], sensibilidade='media')
        _, i = self.acao('impressora', imp)
        self.assertEqual(self.pedir(f"/api/camera/{c['id']}")[0], 200)
        self.mod.valor = .9; self.acao('ligar', dict(id=i['id'], ligada=True))
        self.assertTrue(esperar(lambda: self.b.resumo()['conferir'] == 1))
        corpo = self.pedir('/api/estado')[1]; self.assertNotIn(b'segredo', corpo)
        a = json.loads(corpo)['impressoras'][0]['aviso']
        self.assertEqual(self.pedir(f'/api/registro/{a}')[1][:2], b'\xff\xd8')
        self.assertEqual(self.acao('responder', dict(id=a, resposta='falso'))[0], 200); self.assertEqual(self.b.resumo()['falsos'], 1)
        self.assertEqual(self.acao('camera/remover', dict(id=c['id']))[0], 400)
        self.assertEqual(self.acao('perdida', dict(id=i['id']))[0], 200); self.assertEqual(self.b.resumo()['perdidas'], 1)
        for l in ('conferir', 'amostras', 'historico'): self.assertEqual(self.pedir('/api/registros?lista=' + l)[0], 200)
    def test_emissor_recebe_a_falha(self):
        imp = self.b.rodar("INSERT INTO impressora(nome,camera_id) VALUES('Ender',?)", self.b.salvar_camera('C', 'webcam', '0'))
        a = self.b.registrar(imp, 'aviso', 'x', .9)
        pedir = lambda **d: self.acao('emissor', dict(vistos=[], impressoras=[dict(id=4, nome='Ender 3')], **d))[1]
        r = pedir(); self.assertEqual((r['falhas'], r['impressoras'], r['pai']), ([], 1, 77))  # silencioso: não sai nada
        self.assertEqual(r['versao'], VERSAO)
        self.assertFalse(self.api.deve_tocar())
        self.acao('modo', dict(silencioso=False)); f = pedir()['falhas']
        self.assertEqual([x['impressora'] for x in f], ['Ender']); self.assertRegex(f[0]['ref'], rf'^{a}-\d+$')
        self.assertTrue(self.api.deve_tocar())
        self.acao('emissor', dict(vistos=[f[0]['ref']], impressoras=[])); self.assertFalse(self.api.deve_tocar())  # lido no Emissor3D: para o som
        self.assertEqual(json.loads(self.pedir('/api/estado')[1])['emissor'], [])
        pedir(); self.assertEqual(json.loads(self.pedir('/api/estado')[1])['emissor'], [dict(id=4, nome='Ender 3')])
        self.acao('responder', dict(id=a, resposta='falso')); self.assertEqual(pedir()['falhas'], [])
        for d in (dict(vistos='x', impressoras=[]), dict(vistos=[1], impressoras=[]), dict(vistos=[]), dict(vistos=[], impressoras=['Ender']), dict(vistos=[], impressoras=[dict(id='4', nome='x')])): self.assertEqual(self.acao('emissor', d)[0], 400)
        self.assertEqual(self.pedir('/api/emissor', {'vistos': [], 'impressoras': []}, **{'X-Vigia': '0'})[0], 403)
    def test_vinculo_com_o_cadastro_do_emissor(self):
        c = self.b.salvar_camera('C', 'webcam', '0')
        emissor = lambda *l: self.acao('emissor', dict(vistos=[], impressoras=[dict(id=k, nome=n) for k, n in l]))[1]
        self.assertEqual(emissor((4, 'Ender 3'), (5, 'A1'))['vinculadas'], [])
        nova = lambda **d: self.acao('impressora', dict(camera_id=c, area=[0, 0, 1, 1], sensibilidade='media', **d))
        s, i = nova(emissor_id=4); self.assertEqual(s, 200); self.assertEqual(self.b.impressoras()[0]['nome'], 'Ender 3')
        self.assertEqual(nova(emissor_id=4)[0], 400)    # um cadastro, uma vigia
        self.assertEqual(nova(emissor_id=99)[0], 400)
        self.assertEqual(nova(emissor_id=4, id=i['id'])[0], 200)  # editar a mesma pode
        self.assertEqual(emissor((4, 'Ender 3'))['vinculadas'], [dict(id=4, situacao='desligada')])
        self.acao('ligar', dict(id=i['id'], ligada=True))
        self.assertEqual(emissor((4, 'Ender da frente'))['vinculadas'], [dict(id=4, situacao='vigiando')])
        self.assertEqual(self.b.impressoras()[0]['nome'], 'Ender da frente')
        a = self.b.registrar(i['id'], 'aviso', 'x', .9)  # aviso sem resposta: o painel do Emissor3D mostra a falha
        self.assertEqual(emissor((4, 'Ender da frente'))['vinculadas'], [dict(id=4, situacao='falha')])
        self.acao('responder', dict(id=a, resposta='falso'))
        self.assertEqual(emissor((4, 'Ender da frente'))['vinculadas'], [dict(id=4, situacao='vigiando')])
        self.cam.erro = True; self.assertTrue(esperar(lambda: self.api.situacao(self.b.impressoras()[0]) == 'sem_imagem'))
        self.assertEqual(emissor()['vinculadas'], []); x = self.b.impressoras()[0]  # excluída no Emissor3D
        self.assertEqual((x['emissor_id'], x['vigiando']), (None, 1))
    def test_banco_antigo_ganha_o_vinculo(self):
        with tempfile.TemporaryDirectory() as t:
            b = Banco(t); b.rodar('ALTER TABLE impressora DROP COLUMN emissor_id'); b.c.close()
            b = Banco(t); self.assertTrue(b.ler("SELECT 1 FROM pragma_table_info('impressora') WHERE name='emissor_id'")); b.c.close()
    def test_camera_que_nao_funciona_nao_salva(self):
        self.cam.erro = True
        self.assertEqual(self.acao('camera', dict(nome='C', tipo='link', endereco='http://h/'))[0], 400); self.assertEqual(self.b.cameras(), [])
    def test_outro_site_nao_manda(self):
        self.assertEqual(self.pedir('/api/modo', {'silencioso': False}, **{'X-Vigia': '0'})[0], 403)
        self.assertEqual(self.pedir('/api/estado', Host='mau.exemplo')[0], 403); self.assertEqual(self.b.ajuste('silencioso', '1'), '1')
    def test_pedidos_invalidos(self):
        c = self.b.salvar_camera('C', 'webcam', '0')
        for a, d in (('impressora', dict(nome='X', camera_id=c, area=[0, 0, 2, 1], sensibilidade='media')), ('impressora', dict(nome='', camera_id=c)),
                     ('ligar', {}), ('ligar', dict(id=99)), ('responder', dict(id=1, resposta='x')), ('modo', [1])):
            self.assertEqual(self.acao(a, d)[0], 400, (a, d))
        for p in ('/api/registro/../../servidor.py', '/web/index.html', '/api/registros?lista=x'): self.assertEqual(self.pedir(p)[0], 404)

    def test_foto_atual_da_camera(self):
        _, c = self.acao('camera', dict(nome='C', tipo='link', endereco='http://h/'))
        s, corpo = self.pedir(f"/api/camera/{c['id']}/atual"); self.assertEqual((s, corpo[:2]), (200, b'\xff\xd8'))
        self.assertEqual(self.pedir('/api/camera/999/atual')[0], 404)
        self.cam.erro = True
        s, corpo = self.pedir(f"/api/camera/{c['id']}/atual?t=1"); self.assertEqual(s, 200)  # ainda guardada (menos de 10 s)
        self.v.ultimas.clear()
        s, corpo = self.pedir(f"/api/camera/{c['id']}/atual"); self.assertEqual(s, 400); self.assertIn('Sem conexão', json.loads(corpo)['erro'])
    def test_versao_na_tela(self):
        self.assertEqual(json.loads(self.pedir('/api/estado')[1])['versao'], VERSAO)
    def test_registros_trazem_a_impressora(self):
        c = self.b.salvar_camera('C', 'webcam', '0')
        i = self.b.rodar("INSERT INTO impressora(nome,camera_id,emissor_id) VALUES('Ender',?,4)", c)
        a = self.b.registrar(i, 'aviso', 'x', .9)
        l = json.loads(self.pedir('/api/registros?lista=conferir')[1])
        self.assertEqual([(r['id'], r['impressora_id'], r['emissor_id']) for r in l], [(a, i, 4)])
    def test_registros_de_uma_impressora_so(self):
        c = self.b.salvar_camera('C', 'webcam', '0')
        i = self.b.rodar("INSERT INTO impressora(nome,camera_id,emissor_id) VALUES('Ender',?,4)", c)
        j = self.b.rodar("INSERT INTO impressora(nome,camera_id,emissor_id) VALUES('A1',?,5)", c)
        a = self.b.registrar(i, 'aviso', 'x', .9)
        for _ in range(70): self.b.registrar(j, 'aviso', 'y', .9)  # a outra enche o limite de 60
        lista = lambda q: json.loads(self.pedir('/api/registros?lista=conferir' + q)[1])
        self.assertEqual([r['id'] for r in lista('&emissor=4')], [a])
        self.assertEqual(len(lista('&emissor=5')), 60)
        self.assertEqual(lista('&emissor=9'), [])
        self.assertNotIn(a, [r['id'] for r in lista('')])  # sem o filtro, como antes
        for q in ('&emissor=x', '&emissor=0', '&emissor=-4', '&emissor=4%20OR%201=1'):
            self.assertEqual(self.pedir('/api/registros?lista=conferir' + q)[0], 400, q)


class TesteConferir(unittest.TestCase):
    """Vigia.exe --conferir: prova que o pacote abre antes de publicar."""
    def test_tudo_certo(self):
        self.assertEqual(conferir(Notas), [])
    def test_modelo_que_nao_carrega(self):
        def quebrado(): raise RuntimeError('arquivo estragado')
        e = conferir(quebrado); self.assertEqual(len(e), 1); self.assertIn('modelo', e[0])
    def test_nota_fora_da_faixa(self):
        class Doido:
            def nota(self, img): return 7.0
        self.assertTrue(conferir(Doido))
    def test_sem_a_tela(self):
        with tempfile.TemporaryDirectory() as t: self.assertTrue(any('tela' in x for x in conferir(Notas, Path(t))))


if __name__ == '__main__': unittest.main()
