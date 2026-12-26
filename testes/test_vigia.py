import json, socketserver, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nucleo import cofre
from nucleo.banco import Banco
from nucleo.cameras import ErroCamera, foto_http, foto_rtsp, recortar, tapada, validar
from nucleo.regra import Regra
from nucleo.ritmo import intervalo, maximo
from nucleo.modelo import ARQUIVO, ModeloObico
from nucleo.vigia import Vigia

IMG = np.random.default_rng(1).integers(0, 255, (72, 128, 3), np.uint8)
JPG = cv2.imencode('.jpg', IMG)[1].tobytes()


class CameraFalsa(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            if self.path == '/senha' and not self.headers.get('Authorization'):
                self.send_response(401); self.send_header('WWW-Authenticate', 'Basic realm="c"'); self.end_headers(); return
            self.send_response(200)
            if self.path == '/mjpeg':
                self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=b'); self.end_headers()
                for _ in range(50):
                    self.wfile.write(b'--b\r\nContent-Type: image/jpeg\r\n\r\n' + JPG + b'\r\n'); time.sleep(.05)
                return
            self.send_header('Content-Type', 'image/jpeg'); self.end_headers()
            if self.path == '/pingando':
                for k in range(60): self.wfile.write(JPG[k:k + 1]); self.wfile.flush(); time.sleep(.1)
            elif self.path == '/texto': self.wfile.write(b'ola')
            else: self.wfile.write(JPG)
        except OSError: pass
    def log_message(self, *a): pass


class RtspFalsa(socketserver.StreamRequestHandler):
    """Câmera que conversa, mas nunca manda vídeo: o caminho do endereço diz onde ela recusa."""
    def handle(self):
        try:
            while linha := self.rfile.readline().decode():
                metodo, url, _ = linha.split(); seq = ''
                while (c := self.rfile.readline().decode().strip()):
                    if c.lower().startswith('cseq'): seq = c
                codigo, extra, corpo = '200 OK', '', ''
                if metodo == 'DESCRIBE' and '/senha' in url: codigo = '401 Unauthorized'
                elif metodo == 'DESCRIBE' and '/nada' in url: codigo = '404 Not Found'
                elif metodo == 'DESCRIBE':
                    corpo = 'v=0\r\no=- 1 1 IN IP4 127.0.0.1\r\ns=x\r\nt=0 0\r\na=control:*\r\nm=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\na=control:trackID=1\r\n'
                    extra = 'Content-Type: application/sdp\r\n'
                elif metodo == 'SETUP': extra = 'Session: 1\r\nTransport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n'
                elif metodo == 'PLAY': codigo = '250 ERROR'
                self.wfile.write(f'RTSP/1.0 {codigo}\r\n{seq}\r\n{extra}Content-Length: {len(corpo)}\r\n\r\n{corpo}'.encode())
        except (OSError, ValueError): pass


class Fixas:
    def __init__(self): self.erro = False; self.img = IMG; self.pedidos = 0
    def foto(self, t, e):
        self.pedidos += 1
        if self.erro: raise ErroCamera('Sem conexão com a câmera.')
        return self.img
    def soltar_paradas(self): pass


class Notas:
    def __init__(self): self.valor = 0.1
    def nota(self, img): return self.valor


def esperar(cond, s=5):
    f = time.monotonic() + s
    while time.monotonic() < f:
        if cond(): return True
        time.sleep(.02)
    return False


class TesteRegra(unittest.TestCase):
    def test_avisa_uma_vez_com_4_de_5(self):
        r = Regra()
        self.assertEqual([r.nova_foto(x) for x in (1, 1, 0, 1, 1, 1, 1)], [False] * 4 + [True, False, False])
    def test_uma_foto_ruim_nao_avisa(self):
        r = Regra(); self.assertFalse(any(r.nova_foto(x) for x in [1, 0, 0, 1, 0, 0] * 10))
    def test_rearma_depois_de_10_boas(self):
        r = Regra(); [r.nova_foto(1) for _ in range(4)]; [r.nova_foto(0) for _ in range(9)]
        self.assertTrue(r.avisado); r.nova_foto(0); self.assertFalse(r.avisado)
        self.assertTrue([r.nova_foto(1) for _ in range(4)][-1])


class TesteCameras(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = ThreadingHTTPServer(('127.0.0.1', 0), CameraFalsa); cls.s.daemon_threads = True
        threading.Thread(target=cls.s.serve_forever, daemon=True).start(); cls.u = f'127.0.0.1:{cls.s.server_port}'
    @classmethod
    def tearDownClass(cls): cls.s.shutdown(); cls.s.server_close()
    def test_foto_mjpeg_e_senha(self):
        for e in (f'http://{self.u}/foto', f'http://{self.u}/mjpeg', f'http://ana:s%40a@{self.u}/senha'):
            self.assertEqual(foto_http(e).shape, IMG.shape)
    def test_erros_sem_vazar_senha(self):
        for e, m in ((f'http://{self.u}/senha', 'recusados'), (f'http://{self.u}/texto', 'não enviou'), ('http://x:segredo@127.0.0.1:9/', 'Sem conexão')):
            with self.assertRaises(ErroCamera) as c: foto_http(e, 3)
            self.assertIn(m, str(c.exception)); self.assertNotIn('segredo', str(c.exception))
    def test_rtsp_diz_por_que_nao_veio_imagem(self):
        with socketserver.ThreadingTCPServer(('127.0.0.1', 0), RtspFalsa) as s:
            s.daemon_threads = True; threading.Thread(target=s.serve_forever, daemon=True).start()
            u = f'127.0.0.1:{s.server_address[1]}'
            casos = ((f'rtsp://{u}/user=a_password=segredo_channel=0_stream=1&onvif=0.sdp', 'Tente stream=0 no lugar de stream=1'),
                     (f'rtsp://{u}/user=a_password=segredo_channel=0_stream=0.sdp', 'não mandou a imagem deste canal'),
                     (f'rtsp://{u}/senha', 'pede usuário e senha'),
                     (f'rtsp://ana:segredo@{u}/senha', 'Confira o usuário, a senha e o canal'),
                     (f'rtsp://{u}/nada', 'Confira o usuário, a senha e o canal'),
                     ('rtsp://ana:segredo@127.0.0.1:9/x', 'Sem conexão com a câmera.'))
            for e, m in casos:
                with self.assertRaises(ErroCamera) as c: foto_rtsp(e)
                with self.subTest(m): self.assertIn(m, str(c.exception)); self.assertNotIn('segredo', str(c.exception))
            s.shutdown()
    def test_camera_que_pinga_tem_prazo(self):
        t = time.monotonic()
        with self.assertRaises(ErroCamera): foto_http(f'http://{self.u}/pingando', 1)
        self.assertLess(time.monotonic() - t, 2.5)
    def test_validar(self):
        for t, e in (('link', 'file:///c:/x'), ('link', 'ftp://a'), ('link', 'http://'), ('webcam', '-1'), ('webcam', 'a'), ('x', '0')):
            with self.assertRaises(ErroCamera): validar(t, e)
        validar('webcam', '0'); validar('link', 'rtsp://a:b@10.0.0.2:554/x')
    def test_area_e_tapada(self):
        self.assertEqual(recortar(IMG, (.5, .5, .5, .5)).shape, (36, 64, 3))
        self.assertTrue(tapada(np.zeros((50, 50, 3), np.uint8))); self.assertFalse(tapada(IMG))


class TesteVigia(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.b = Banco(self.t.name); self.cam, self.mod = Fixas(), Notas()
        c = self.c = self.b.salvar_camera('C', 'link', 'http://u:segredo@h/')
        self.i = [self.b.rodar('INSERT INTO impressora(nome,camera_id,vigiando) VALUES(?,?,1)', n, c) for n in 'AB']
        self.v = Vigia(self.b, self.mod, self.cam, normal=.05, duvida=.03, sem_imagem=.4, amostra=999); self.v.iniciar()
    def tearDown(self): self.v.parar(); time.sleep(.15); self.b.c.close(); self.t.cleanup()
    def n(self, m): return len(self.b.ler('SELECT * FROM registro WHERE motivo=?', m))
    def desligar_todas(self):
        for i in self.i: self.v.ligar(i, False)
        time.sleep(.2)
    def test_foto_atual_reaproveita_a_da_vigia(self):
        self.assertTrue(esperar(lambda: self.cam.pedidos >= 1)); time.sleep(.1); self.desligar_todas()
        n = self.cam.pedidos
        self.assertEqual(self.v.foto_atual(self.c, idade=60)[:2], b'\xff\xd8')
        self.assertEqual(self.cam.pedidos, n)  # a foto que a vigia já tirou: nenhuma a mais
    def test_foto_atual_nao_pesa_na_camera_vigiada(self):
        self.assertTrue(esperar(lambda: self.cam.pedidos >= 1)); time.sleep(.1)
        with self.v.trava: n = self.cam.pedidos
        for _ in range(5): self.assertEqual(self.v.foto_atual(self.c, idade=0)[:2], b'\xff\xd8')
        self.assertLessEqual(self.cam.pedidos - n, 1)  # no máximo a da própria vigia, nenhuma pela tela
    def test_foto_atual_tira_nova_quando_velha(self):
        self.desligar_todas(); n = self.cam.pedidos
        self.cam.img = np.random.default_rng(2).integers(0, 255, (720, 1280, 3), np.uint8)
        img = cv2.imdecode(np.frombuffer(self.v.foto_atual(self.c, idade=0), np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(self.cam.pedidos, n + 1)
        self.assertEqual(img.shape[1], 640)  # reduzida: a janela do Emissor3D é pequena
    def test_endereco_protegido(self):
        self.assertNotIn(b'segredo', (Path(self.t.name) / 'vigia.db').read_bytes())
        self.assertEqual(cofre.abrir(cofre.proteger('ação')), 'ação')
    def test_normal_guarda_amostra_e_tempo(self):
        self.assertTrue(esperar(lambda: self.b.ler('SELECT segundos s FROM impressora')[0]['s'] > .1))
        self.assertEqual((self.n('aviso'), self.n('amostra')), (0, 2))
    def test_avisa_uma_vez_e_falha_desliga(self):
        self.mod.valor = .95
        self.assertTrue(esperar(lambda: self.n('aviso') == 2)); time.sleep(.4); self.assertEqual(self.n('aviso'), 2)
        r = self.b.ler("SELECT * FROM registro WHERE motivo='aviso' AND impressora_id=?", self.i[0])[0]
        self.assertTrue((self.b.fotos / r['arquivo']).exists())
        self.v.responder(r['id'], 'falha')
        self.assertEqual([x['vigiando'] for x in self.b.impressoras()], [0, 1]); self.assertEqual(self.b.resumo()['falhas'], 1)
    def test_camera_caida_avisa_uma_vez_e_volta(self):
        self.cam.erro = True
        self.assertTrue(esperar(lambda: self.n('camera') == 2)); time.sleep(.5); self.assertEqual(self.n('camera'), 2)
        self.cam.erro = False
        self.assertTrue(esperar(lambda: self.v.estado(self.i[0]).problema == ''))
    def test_tapada_nao_vira_falha(self):
        self.mod.valor = .99; self.cam.img = np.zeros((50, 50, 3), np.uint8)
        self.assertTrue(esperar(lambda: self.n('camera') == 2)); self.assertEqual(self.n('aviso'), 0)
    def test_desligada_para_de_fotografar(self):
        for i in self.i: self.v.ligar(i, False)
        time.sleep(.3); p = self.cam.pedidos; time.sleep(.3); self.assertEqual(self.cam.pedidos, p)
    def test_limpeza_preserva_respondidas(self):
        for i in self.i: self.v.ligar(i, False)
        time.sleep(.2); self.b.rodar('DELETE FROM registro')
        for k in range(5): self.b.registrar(self.i[0], 'amostra', jpeg=JPG, resposta='normal' if k == 0 else None)
        self.b.limpar_amostras(2); self.assertEqual(self.n('amostra'), 3)


class TesteRitmo(unittest.TestCase):
    def test_poucas_impressoras_a_cada_10_s(self): self.assertEqual(intervalo(5, .2), 10)
    def test_muitas_esperam_mais(self): self.assertAlmostEqual(intervalo(50, .2), 20)
    def test_maximo(self): self.assertEqual((maximo(.2), maximo(1.5), maximo(0)), (75, 10, None))
    def test_fila_respeita_o_computador(self):
        with tempfile.TemporaryDirectory() as t:
            b, m, cam = Banco(t), Notas(), Fixas(); m.medir = lambda: .5
            for k in range(4): b.rodar('INSERT INTO impressora(nome,camera_id,vigiando) VALUES(?,?,1)', str(k), b.salvar_camera(str(k), 'webcam', '0'))
            v = Vigia(b, m, cam, normal=.05); v.iniciar(); time.sleep(1); p = cam.pedidos; e = v.espera; v.parar(); time.sleep(.15); b.c.close()
            self.assertGreater(e, 1); self.assertLessEqual(p, 4)


@unittest.skipUnless(ARQUIVO.exists(), 'sem o arquivo do modelo')
class TesteModelo(unittest.TestCase):
    def test_nota_e_medida(self):
        m = ModeloObico(); self.assertTrue(0 <= m.nota(IMG) <= 1); self.assertLess(m.nota(np.full((480, 640, 3), 90, np.uint8)), .15); self.assertGreater(m.medir(), 0)


if __name__ == '__main__':
    unittest.main()
