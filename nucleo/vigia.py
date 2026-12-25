"""A fila: uma foto por câmera de cada vez, analisada para cada impressora que ela mostra."""
import logging, threading, time
from concurrent.futures import ThreadPoolExecutor
import cv2
from .cameras import Cameras, ErroCamera, recortar, tapada
from .regra import LIMITES, Regra
from .ritmo import intervalo, maximo

NORMAL, DUVIDA = 10.0, 3.0      # segundos entre fotos
SEM_IMAGEM = 60.0               # avisa depois disso sem foto que sirva
AMOSTRA = 300.0                 # guarda uma foto de vez em quando, para medir os acertos
LARGURA_ATUAL = 640             # foto atual para a janela do Emissor3D: pequena
log = logging.getLogger('vigia')


def jpeg(img, qualidade=85):
    return cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, qualidade])[1].tobytes()


class Estado:
    def __init__(self):
        self.regra = Regra()
        self.nota = self.ultima = self.amostra = None
        self.problema, self.desde, self.avisou_camera = '', time.monotonic(), False


class Vigia:
    def __init__(self, banco, modelo, cameras=None, normal=NORMAL, duvida=DUVIDA, sem_imagem=SEM_IMAGEM, amostra=AMOSTRA):
        self.b, self.modelo, self.cameras = banco, modelo, cameras or Cameras()
        self.normal, self.duvida, self.sem_imagem, self.t_amostra = normal, duvida, sem_imagem, amostra
        self.estados, self.proxima, self.ocupadas, self.falhas = {}, {}, set(), {}
        self.ultimas = {}  # câmera: (quando, jpeg) da última foto, para o Emissor3D mostrar
        self.trava, self.fim = threading.RLock(), threading.Event()
        self.baixar, self.analistas = ThreadPoolExecutor(8), threading.Semaphore(getattr(modelo, 'simultaneas', 2))
        self.custo = modelo.medir() if hasattr(modelo, 'medir') else 0.0  # segundos por foto
        self.espera = normal                                              # intervalo que cabe no computador

    def estado(self, id):
        with self.trava:
            return self.estados.setdefault(id, Estado())

    def ligar(self, id, ligada):
        with self.trava:
            self.estados.pop(id, None)
            self.b.rodar('UPDATE impressora SET vigiando=? WHERE id=?', int(ligada), id)

    def iniciar(self):
        threading.Thread(target=self._laco, daemon=True).start()

    def parar(self):
        self.fim.set()
        self.baixar.shutdown(wait=True, cancel_futures=True)

    def _laco(self):
        faxina = 0
        while not self.fim.wait(0.1):
            try:
                self._agendar()
                if time.monotonic() > faxina:
                    faxina = time.monotonic() + 20
                    self.cameras.soltar_paradas()
                    self.b.limpar_amostras()
            except Exception:
                log.exception('erro na agenda')

    def _agendar(self):
        agora, grupos = time.monotonic(), {}
        for i in self.b.ler('SELECT * FROM impressora WHERE vigiando=1 AND ativa=1'):
            grupos.setdefault(i['camera_id'], []).append(i)
        self.espera = intervalo(sum(map(len, grupos.values())), self.custo, self.normal)
        with self.trava:
            for c in [c for c in self.proxima if c not in grupos]:
                self.proxima.pop(c); self.falhas.pop(c, None)
            novas = [c for c in grupos if c not in self.proxima]
            for n, c in enumerate(novas):  # espalha as câmeras no intervalo
                self.proxima[c] = agora + self.espera * n / len(novas)
            for c, lista in grupos.items():
                if self.proxima[c] <= agora and c not in self.ocupadas:
                    self.ocupadas.add(c)
                    self.baixar.submit(self._ver, c, lista, agora)

    def _ver(self, camera_id, lista, inicio):
        espera = self.espera
        try:
            cam = self.b.cameras(camera_id)[0]
            try:
                img = self.cameras.foto(cam['tipo'], cam['endereco'])
                self.falhas[camera_id] = 0
                self._guardar(camera_id, img)
            except ErroCamera as e:
                self.falhas[camera_id] = n = self.falhas.get(camera_id, 0) + 1
                espera = max(self.espera, min(self.normal * 2 ** n, self.normal * 6))  # câmera com defeito é tentada menos vezes
                for i in lista:
                    self._sem_imagem(i, str(e))
                return
            with self.analistas:
                for i in lista:
                    self._analisar(i, img)
            if any(self.estado(i['id']).regra.em_duvida for i in lista):
                espera = self.duvida
        except Exception:
            log.exception('erro ao vigiar a câmera %s', camera_id)
        finally:
            with self.trava:
                self.ocupadas.discard(camera_id)
                if camera_id in self.proxima:
                    self.proxima[camera_id] = max(inicio + espera, time.monotonic())

    def _guardar(self, camera_id, img):
        a, l = img.shape[:2]
        if l > LARGURA_ATUAL: img = cv2.resize(img, (LARGURA_ATUAL, max(1, round(a * LARGURA_ATUAL / l))), interpolation=cv2.INTER_AREA)
        dados = jpeg(img, 80)
        with self.trava: self.ultimas[camera_id] = (time.monotonic(), dados)
        return dados

    def foto_atual(self, camera_id, idade=10.0):
        """A última foto da câmera; mais velha que idade (vigia desligada), tira outra. Levanta ErroCamera."""
        with self.trava: guardada, vigiada = self.ultimas.get(camera_id), camera_id in self.proxima
        if vigiada:  # a vigia já fotografa no ritmo dela (e espaça a câmera com defeito): a tela não tira outra
            if guardada: return guardada[1]
            raise ErroCamera('Aguardando a primeira foto.')
        if guardada and time.monotonic() - guardada[0] < idade: return guardada[1]
        cam = self.b.cameras(camera_id)
        if not cam: raise ErroCamera('Câmera não encontrada.')
        return self._guardar(camera_id, self.cameras.foto(cam[0]['tipo'], cam[0]['endereco']))

    def capacidade(self):
        return dict(intervalo=round(self.espera), maximo=maximo(self.custo), ms=round(self.custo * 1000))

    def _continua(self, i):
        r = self.b.ler('SELECT 1 FROM impressora WHERE id=? AND vigiando=1 AND ativa=1', i['id'])
        return bool(r)

    def _sem_imagem(self, i, motivo):
        with self.trava:
            if not self._continua(i): return
            e = self.estado(i['id'])
            e.problema = motivo
            if time.monotonic() - e.desde >= self.sem_imagem and not e.avisou_camera:
                e.avisou_camera = True
                self.b.registrar(i['id'], 'camera', motivo)

    def _analisar(self, i, img):
        parte = recortar(img, (i['x'], i['y'], i['w'], i['h']))
        if tapada(parte):
            return self._sem_imagem(i, 'Imagem escura ou câmera tapada.')
        t = time.perf_counter()
        nota = self.modelo.nota(parte)
        if self.custo: self.custo += 0.05 * (time.perf_counter() - t - self.custo)  # acompanha o computador ocupado
        with self.trava:
            if not self._continua(i): return   # desligaram enquanto a foto vinha
            e, agora = self.estado(i['id']), time.monotonic()
            if e.ultima is not None and not e.problema:  # tempo sem imagem não conta como vigiado
                self.b.rodar('UPDATE impressora SET segundos=segundos+? WHERE id=?', min(agora - e.ultima, self.espera * 2), i['id'])
            e.ultima = e.desde = agora
            e.nota, e.problema, e.avisou_camera = nota, '', False
            suspeita = nota >= LIMITES[i['sensibilidade']]
            if e.regra.nova_foto(suspeita):
                self.b.registrar(i['id'], 'aviso', 'Possível falha na impressão', nota, jpeg(parte))
                e.amostra = agora
            elif e.amostra is None or agora - e.amostra >= self.t_amostra:
                self.b.registrar(i['id'], 'amostra', '', nota, jpeg(parte))
                e.amostra = agora

    def responder(self, id, resposta):
        r = self.b.ler('SELECT * FROM registro WHERE id=?', id)
        if not r: return False
        self.b.rodar('UPDATE registro SET resposta=? WHERE id=?', resposta, id)
        if r[0]['motivo'] == 'aviso':
            if resposta == 'falha': self.ligar(r[0]['impressora_id'], False)  # a impressão acabou
            else: self.estado(r[0]['impressora_id']).regra.reiniciar()
        return True

    def falha_perdida(self, i):
        """A pessoa viu uma falha que o Vigia não avisou."""
        cam = self.b.cameras(i['camera_id'])[0]
        parte = recortar(self.cameras.foto(cam['tipo'], cam['endereco']), (i['x'], i['y'], i['w'], i['h']))
        self.b.registrar(i['id'], 'perdida', 'Falha que o Vigia não avisou', self.modelo.nota(parte), jpeg(parte), 'falha')
        self.ligar(i['id'], False)
