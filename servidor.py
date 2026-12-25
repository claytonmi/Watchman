"""Vigia de impressão 3D: abre a tela em http://127.0.0.1:8610. Só este computador acessa."""
import argparse, json, logging, os, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from nucleo import VERSAO
from nucleo.banco import Banco
from nucleo.cameras import ErroCamera, validar
from nucleo.regra import LIMITES
from nucleo.vigia import Vigia, jpeg

RAIZ = Path(__file__).resolve().parent
LISTAS = {'conferir': "r.motivo='aviso' AND r.resposta IS NULL",
          'amostras': "r.motivo='amostra' AND r.resposta IS NULL",
          'historico': "(r.motivo IN ('camera','perdida') OR (r.motivo='aviso' AND r.resposta IS NOT NULL))"}


class Erro(Exception):
    pass


def ref(r):
    """Identidade do aviso no Emissor3D: não se repete nem se o banco do Vigia recomeçar do zero."""
    return f"{r['id']}-{int(r['criado'])}"


def texto(d, campo, nome):
    v = str(d.get(campo) or '').strip()
    if not v or len(v) > 500: raise Erro(f'Preencha {nome}.')
    return v


def inteiro(d, campo):
    try: return int(d[campo])
    except (KeyError, TypeError, ValueError): raise Erro('Pedido inválido.') from None


PENDENTES = "r.motivo='aviso' AND r.resposta IS NULL AND r.criado>?"


class Api:
    def __init__(self, banco, vigia, pai=None):
        self.b, self.v, self.pai = banco, vigia, pai
        self.vistos, self.cadastro = set(), {}  # avisos lidos no Emissor3D; impressoras de lá (id: nome)

    def impressora(self, d):
        r = self.b.ler('SELECT * FROM impressora WHERE id=? AND ativa=1', inteiro(d, 'id'))
        if not r: raise Erro('Impressora não encontrada.')
        return r[0]

    def silencioso(self): return self.b.ajuste('silencioso', '1') == '1'

    def estado(self):
        lista, avisos = [], {}
        for r in self.b.ler("SELECT id, impressora_id FROM registro WHERE motivo='aviso' AND resposta IS NULL"):
            avisos[r['impressora_id']] = r['id']
        for i in self.b.impressoras():
            e = self.v.estado(i['id'])
            i.update(nota=e.nota, problema=e.problema, duvida=e.regra.em_duvida, aviso=avisos.get(i['id']),
                     ha=None if e.ultima is None else round(time.monotonic() - e.ultima))
            lista.append(i)
        return dict(versao=VERSAO, impressoras=lista, emissor=[dict(id=k, nome=n) for k, n in self.cadastro.items()], resumo=self.b.resumo(), capacidade=self.v.capacidade(), silencioso=self.silencioso(),
                    cameras=self.b.ler('SELECT id, nome, tipo FROM camera ORDER BY nome COLLATE NOCASE'))

    def registros(self, qual, emissor=None):
        """Os 60 mais novos da lista; com emissor, só os da impressora com esse id no Emissor3D."""
        filtro, args = ('', ()) if emissor is None else (' AND i.emissor_id=?', (emissor,))
        return self.b.ler('SELECT r.id, r.criado, r.motivo, r.texto, r.nota, r.arquivo IS NOT NULL foto, r.resposta, i.nome, r.impressora_id, i.emissor_id '
                          f'FROM registro r JOIN impressora i ON i.id=r.impressora_id WHERE {LISTAS[qual]}{filtro} ORDER BY r.id DESC LIMIT 60', *args)

    def foto_da_camera(self, id):
        c = self.b.cameras(id)
        if not c: raise Erro('Câmera não encontrada.')
        return jpeg(self.v.cameras.foto(c[0]['tipo'], c[0]['endereco']))

    # ---- ações (POST) ----
    def camera(self, d):
        nome, tipo, end = texto(d, 'nome', 'o nome da câmera'), d.get('tipo'), texto(d, 'endereco', 'o endereço')
        validar(tipo, end)
        self.v.cameras.foto(tipo, end)  # só salva câmera que funciona
        return dict(id=self.b.salvar_camera(nome, tipo, end))

    def remover_camera(self, d):
        id = inteiro(d, 'id')
        if self.b.ler('SELECT 1 FROM impressora WHERE camera_id=? AND ativa=1', id):
            raise Erro('Esta câmera está em uso. Troque a câmera da impressora antes.')
        if self.b.ler('SELECT 1 FROM impressora WHERE camera_id=?', id):
            raise Erro('Esta câmera tem fotos no histórico e não pode ser removida.')
        self.b.rodar('DELETE FROM camera WHERE id=?', id)

    def salvar_impressora(self, d):
        cam, sens = inteiro(d, 'camera_id'), d.get('sensibilidade')
        vinculo = inteiro(d, 'emissor_id') if d.get('emissor_id') else None
        if vinculo is None: nome = texto(d, 'nome', 'o nome da impressora')
        elif vinculo not in self.cadastro: raise Erro('Esta impressora não está mais no Emissor3D.')
        elif self.b.ler('SELECT 1 FROM impressora WHERE emissor_id=? AND ativa=1 AND id<>?', vinculo, d.get('id') or 0):
            raise Erro('Esta impressora do Emissor3D já está no Vigia.')
        else: nome = self.cadastro[vinculo]
        if sens not in LIMITES: raise Erro('Escolha a sensibilidade.')
        if not self.b.cameras(cam): raise Erro('Escolha a câmera.')
        try: x, y, w, h = (float(v) for v in d['area'])
        except (KeyError, TypeError, ValueError): raise Erro('Marque a área da mesa.') from None
        if not (0 <= x < 1 and 0 <= y < 1 and .05 <= w <= 1 and .05 <= h <= 1 and x + w <= 1.001 and y + h <= 1.001):
            raise Erro('A área marcada é pequena demais ou saiu da imagem.')
        if d.get('id'):
            i = self.impressora(d)
            self.b.rodar('UPDATE impressora SET nome=?,camera_id=?,x=?,y=?,w=?,h=?,sensibilidade=?,emissor_id=? WHERE id=?', nome, cam, x, y, w, h, sens, vinculo, i['id'])
            self.v.ligar(i['id'], i['vigiando'])  # recomeça a conta com a área nova
            return dict(id=i['id'])
        return dict(id=self.b.rodar('INSERT INTO impressora(nome,camera_id,x,y,w,h,sensibilidade,emissor_id) VALUES(?,?,?,?,?,?,?,?)', nome, cam, x, y, w, h, sens, vinculo))

    def remover_impressora(self, d):
        i = self.impressora(d); self.v.ligar(i['id'], False)
        self.b.rodar('UPDATE impressora SET ativa=0 WHERE id=?', i['id'])

    def ligar(self, d): self.v.ligar(self.impressora(d)['id'], bool(d.get('ligada')))

    def perdida(self, d): self.v.falha_perdida(self.impressora(d))

    def responder(self, d):
        if d.get('resposta') not in ('falha', 'falso', 'normal'): raise Erro('Resposta inválida.')
        if not self.v.responder(inteiro(d, 'id'), d['resposta']): raise Erro('Registro não encontrado.')

    def emissor(self, d):
        """O Emissor3D pergunta de tempos em tempos. Em modo silencioso nenhuma falha sai daqui."""
        vistos, lista = d.get('vistos'), d.get('impressoras')
        if not (isinstance(vistos, list) and all(isinstance(x, str) for x in vistos) and isinstance(lista, list) and
                all(isinstance(x, dict) and type(x.get('id')) is int and isinstance(x.get('nome'), str) for x in lista)):
            raise Erro('Pedido inválido.')
        self.vistos, self.cadastro = set(vistos), {x['id']: x['nome'][:100] for x in lista}
        self.acompanhar_cadastro()
        imps = self.b.impressoras()
        return dict(pai=self.pai, versao=VERSAO, impressoras=len(imps),
                    vinculadas=[dict(id=i['emissor_id'], situacao=self.situacao(i)) for i in imps if i['emissor_id']],
                    falhas=[] if self.silencioso() else [dict(ref=ref(r), impressora=r['nome']) for r in self.pendentes(7 * 86400)])

    def acompanhar_cadastro(self):
        """Nome mudado no Emissor3D muda aqui; impressora que saiu de lá perde o vínculo, mas continua vigiada."""
        for i in self.b.impressoras():
            if not i['emissor_id']: continue
            nome = self.cadastro.get(i['emissor_id'])
            if nome is None: self.b.rodar('UPDATE impressora SET emissor_id=NULL WHERE id=?', i['id'])
            elif nome != i['nome']: self.b.rodar('UPDATE impressora SET nome=? WHERE id=?', nome, i['id'])

    def situacao(self, i):
        """Mesmo no modo silencioso: o painel do Emissor3D mostra a impressora com aviso sem resposta."""
        if self.b.ler("SELECT 1 FROM registro WHERE impressora_id=? AND motivo='aviso' AND resposta IS NULL", i['id']): return 'falha'
        if not i['vigiando']: return 'desligada'
        return 'sem_imagem' if self.v.estado(i['id']).problema else 'vigiando'

    def pendentes(self, segundos):
        return self.b.ler('SELECT r.id, r.criado, i.nome FROM registro r JOIN impressora i ON i.id=r.impressora_id '
                          f'WHERE i.ativa=1 AND {PENDENTES} ORDER BY r.id', time.time() - segundos)

    def deve_tocar(self):
        return not self.silencioso() and any(ref(r) not in self.vistos for r in self.pendentes(1800))

    def modo(self, d): self.b.gravar_ajuste('silencioso', '1' if d.get('silencioso') else '0')


ACOES = {'camera': Api.camera, 'camera/remover': Api.remover_camera, 'impressora': Api.salvar_impressora,
         'impressora/remover': Api.remover_impressora, 'ligar': Api.ligar, 'perdida': Api.perdida,
         'responder': Api.responder, 'modo': Api.modo, 'emissor': Api.emissor}


def criar(porta, api):
    class H(BaseHTTPRequestHandler):
        def enviar(self, codigo, corpo, tipo='application/json; charset=utf-8'):
            if not isinstance(corpo, bytes): corpo = json.dumps(corpo, ensure_ascii=False).encode()
            self.send_response(codigo)
            for k, v in (('Content-Type', tipo), ('Content-Length', str(len(corpo))), ('Cache-Control', 'no-store'),
                         ('X-Content-Type-Options', 'nosniff'), ('X-Frame-Options', 'DENY'), ('Cross-Origin-Resource-Policy', 'same-origin')):
                self.send_header(k, v)
            self.end_headers(); self.wfile.write(corpo)

        def tratar(self, f):
            p = self.server.server_port
            if self.headers.get('Host') not in (f'127.0.0.1:{p}', f'localhost:{p}'):  # outro site fingindo ser este
                return self.enviar(403, dict(erro='Acesso recusado.'))
            try: f()
            except (Erro, ErroCamera) as e: self.enviar(400, dict(erro=str(e)))
            except (ConnectionError, TimeoutError): pass
            except Exception:
                logging.exception('erro no pedido'); self.enviar(500, dict(erro='Erro inesperado no Vigia.'))

        def do_GET(self): self.tratar(self.pegar)
        def do_POST(self): self.tratar(self.agir)

        def pegar(self):
            u = urlsplit(self.path); p = u.path
            if p == '/': return self.enviar(200, (RAIZ / 'web/index.html').read_bytes(), 'text/html; charset=utf-8')
            if p == '/api/estado': return self.enviar(200, api.estado())
            if p == '/api/registros':
                qs = parse_qs(u.query); q = qs.get('lista', [''])[0]
                if q not in LISTAS: return self.enviar(404, {})
                e = qs.get('emissor', [None])[0]
                if e is not None and not (e.isdigit() and e.isascii() and int(e) > 0): raise Erro('Pedido inválido.')
                return self.enviar(200, api.registros(q, None if e is None else int(e)))
            partes = p.strip('/').split('/')
            if len(partes) == 4 and partes[1] == 'camera' and partes[2].isdigit() and partes[3] == 'atual':
                if not api.b.cameras(int(partes[2])): return self.enviar(404, dict(erro='Câmera não encontrada.'))
                return self.enviar(200, api.v.foto_atual(int(partes[2])), 'image/jpeg')
            if len(partes) == 3 and partes[2].isdigit():
                if partes[1] == 'camera': return self.enviar(200, api.foto_da_camera(int(partes[2])), 'image/jpeg')
                if partes[1] == 'registro':
                    r = api.b.ler('SELECT arquivo FROM registro WHERE id=? AND arquivo IS NOT NULL', int(partes[2]))
                    if r and (api.b.fotos / r[0]['arquivo']).exists():
                        return self.enviar(200, (api.b.fotos / r[0]['arquivo']).read_bytes(), 'image/jpeg')
            self.enviar(404, dict(erro='Não encontrado.'))

        def agir(self):
            # o cabeçalho próprio impede que outra página aberta no navegador mande comandos
            if self.headers.get('X-Vigia') != '1': return self.enviar(403, dict(erro='Acesso recusado.'))
            acao = ACOES.get(self.path.removeprefix('/api/'))
            n = int(self.headers.get('Content-Length') or 0)
            if not acao or not 0 < n < 200000: return self.enviar(404, dict(erro='Não encontrado.'))
            try: d = json.loads(self.rfile.read(n))
            except ValueError: d = None
            if not isinstance(d, dict): raise Erro('Pedido inválido.')
            self.enviar(200, acao(api, d) or {})

        def log_message(self, *a): pass

    class S(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = False  # duas cópias do Vigia não dividem a mesma porta
    return S(('127.0.0.1', porta), H)


def tocar(api):
    """Som a cada 30 s enquanto houver aviso sem resposta (fora do modo silencioso)."""
    import winsound
    while True:
        time.sleep(1)
        if api.deve_tocar():
            for f in (880, 660, 880): winsound.Beep(f, 250)
            time.sleep(29)


def conferir(criar_modelo, raiz=RAIZ):
    """Vigia.exe --conferir: o pacote abre? Confere a tela e faz uma análise com o modelo. Lista os problemas."""
    erros = []
    if not (raiz / 'web' / 'index.html').is_file(): erros.append('Falta a tela (web/index.html).')
    try:
        import numpy as np
        nota = criar_modelo().nota(np.zeros((416, 416, 3), np.uint8))
        if not 0 <= nota <= 1: erros.append(f'O modelo respondeu uma nota impossível ({nota}).')
    except Exception as e:
        erros.append(f'O modelo de reconhecimento não carregou: {e}')
    return erros


def fechar_com(pid):
    """Aberto pelo Emissor3D: quando ele fecha (ou trava), o Vigia fecha junto."""
    import ctypes
    k = ctypes.WinDLL('kernel32')
    k.OpenProcess.restype, k.WaitForSingleObject.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_uint32]
    h = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if h: k.WaitForSingleObject(h, 0xFFFFFFFF)
    os._exit(0)


if __name__ == '__main__':
    if sys.stdout is None: sys.stdout = sys.stderr = open(os.devnull, 'w')  # programa sem janela
    p = argparse.ArgumentParser()
    p.add_argument('--porta', type=int, default=8610)
    p.add_argument('--dados', default=str(Path.home() / 'Vigia-dados'))
    p.add_argument('--sem-navegador', action='store_true')
    p.add_argument('--pai', type=int, help='número do processo que abriu o Vigia')
    p.add_argument('--conferir', action='store_true', help='só confere se o pacote abre (tela e modelo) e sai')
    a = p.parse_args()
    # sem janela, o log é o único lugar onde um erro da abertura aparece
    Path(a.dados).mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=Path(a.dados) / 'vigia.log', level=logging.WARNING, format='%(asctime)s %(message)s')
    try:
        from nucleo.modelo import ARQUIVO, ModeloObico  # puxa o OpenCV e o onnxruntime: falta de DLL aparece aqui
    except Exception:
        logging.exception('O Vigia %s não abriu: faltam partes do programa', VERSAO); raise SystemExit(1)
    if a.conferir:
        erros = conferir(ModeloObico)
        for e in erros: logging.error('--conferir: %s', e)
        print('\n'.join(erros) or f'Vigia {VERSAO}: tudo certo.')
        raise SystemExit(1 if erros else 0)
    if a.pai: threading.Thread(target=fechar_com, args=(a.pai,), daemon=True).start()
    url = f'http://127.0.0.1:{a.porta}/'
    import psutil
    if not ARQUIVO.exists():
        logging.error('Falta o modelo de reconhecimento em %s.', ARQUIVO)
        print('Falta o modelo de reconhecimento. Rode: python -m nucleo.modelo'); raise SystemExit(1)
    try:
        api = Api(None, None, a.pai); srv = criar(a.porta, api)
    except OSError:
        logging.warning('A porta %s já está em uso (outro Vigia aberto?).', a.porta)
        print('O Vigia já está aberto.')
        if not a.sem_navegador: webbrowser.open(url)
        raise SystemExit(1 if a.sem_navegador else 0)
    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    try:
        api.b = Banco(a.dados); api.v = Vigia(api.b, ModeloObico()); api.v.iniciar()
    except Exception:
        logging.exception('O Vigia %s não abriu', VERSAO); raise SystemExit(1)
    threading.Thread(target=tocar, args=(api,), daemon=True).start()
    print(f'Vigia aberto em {url}\nFeche esta janela para parar.', flush=True)
    if not a.sem_navegador: webbrowser.open(url)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
