"""Tira UMA foto de uma câmera: webcam, foto/MJPEG por link (http) ou RTSP.
Os erros nunca trazem o endereço, que pode ter senha."""
import re, socket, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor, TimeoutError as Demorou
from urllib.parse import unquote, urlsplit, urlunsplit
import cv2, numpy as np

PRAZO = 6.0
PRAZO_MOTIVO = 3.0
MAXIMO = 15 * 2**20


class ErroCamera(Exception):
    pass


def validar(tipo, endereco):
    if tipo == 'webcam':
        if not str(endereco).isdigit() or int(endereco) > 20:
            raise ErroCamera('Escolha o número da webcam (0 é a primeira).')
    elif tipo == 'link':
        try:
            u = urlsplit(endereco); u.port
        except ValueError:
            raise ErroCamera('Endereço da câmera inválido.')
        if u.scheme not in ('http', 'https', 'rtsp') or not u.hostname:
            raise ErroCamera('O endereço deve começar com http://, https:// ou rtsp://')
    else:
        raise ErroCamera('Tipo de câmera desconhecido.')


def abrir_jpeg(dados):
    img = cv2.imdecode(np.frombuffer(dados, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ErroCamera('A câmera respondeu, mas não enviou uma foto.')
    return img


def foto_http(endereco, prazo=PRAZO):
    u = urlsplit(endereco)
    limpo = urlunsplit((u.scheme, u.netloc.rsplit('@', 1)[-1], u.path or '/', u.query, ''))
    ajudantes = [urllib.request.ProxyHandler({})]
    if u.username:
        senhas = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        senhas.add_password(None, limpo, unquote(u.username), unquote(u.password or ''))
        ajudantes += [urllib.request.HTTPBasicAuthHandler(senhas), urllib.request.HTTPDigestAuthHandler(senhas)]
    fim = time.monotonic() + prazo
    try:
        with urllib.request.build_opener(*ajudantes).open(limpo, timeout=prazo) as r:
            video = 'multipart' in r.headers.get('Content-Type', '').lower()
            dados = bytearray()
            while True:
                b = r.read1(65536)
                dados += b
                if video:  # MJPEG: basta a primeira foto inteira
                    i = dados.find(b'\xff\xd8')
                    f = dados.find(b'\xff\xd9', i + 2) if i >= 0 else -1
                    if f > 0:
                        return abrir_jpeg(bytes(dados[i:f + 2]))
                if not b:
                    return abrir_jpeg(bytes(dados))
                if len(dados) > MAXIMO:
                    raise ErroCamera('A câmera enviou uma imagem grande demais.')
                if time.monotonic() > fim:
                    raise ErroCamera('A câmera demorou demais para responder.')
    except urllib.error.HTTPError as e:
        raise ErroCamera('Usuário ou senha da câmera recusados.' if e.code in (401, 403)
                         else f'A câmera respondeu com erro {e.code}.') from None
    except (OSError, ValueError, urllib.request.http.client.HTTPException):
        raise ErroCamera('Sem conexão com a câmera.') from None


def motivo_rtsp(endereco):
    """Por que o vídeo não veio: pergunta direto à câmera, que o OpenCV só diz que não abriu."""
    try:
        u = urlsplit(endereco)
        limpo = urlunsplit((u.scheme, u.netloc.rsplit('@', 1)[-1], u.path or '/', u.query, ''))
        with socket.create_connection((u.hostname, u.port or 554), PRAZO_MOTIVO) as s:
            s.settimeout(PRAZO_MOTIVO)
            s.sendall(f'DESCRIBE {limpo} RTSP/1.0\r\nCSeq: 1\r\nAccept: application/sdp\r\n\r\n'.encode())
            r = re.match(rb'RTSP/\d\.\d (\d{3})', s.recv(4096))
    except (OSError, ValueError):
        return 'Sem conexão com a câmera.'
    if not r:
        return 'Sem conexão com a câmera.'
    if r[1] == b'401' and not u.username:
        return 'A câmera pede usuário e senha. Coloque os dois no endereço.'
    if r[1] != b'200':
        return 'A câmera respondeu, mas não mandou a imagem. Confira o usuário, a senha e o canal no endereço.'
    dica = (' Tente stream=0 no lugar de stream=1.' if re.search(r'stream=1(?!\d)', endereco)
            else ' Tente outro canal no endereço.')
    return 'A câmera respondeu, mas não mandou a imagem deste canal.' + dica


def foto_rtsp(endereco):
    c = cv2.VideoCapture()
    try:
        ms = int(PRAZO * 1000)
        c.open(endereco, cv2.CAP_FFMPEG, [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, ms, cv2.CAP_PROP_READ_TIMEOUT_MSEC, ms])
        ok, img = c.read() if c.isOpened() else (False, None)
    except cv2.error:
        ok = False
    finally:
        c.release()
    if not ok:
        raise ErroCamera(motivo_rtsp(endereco))
    return img


class Webcam:
    """Uma thread só para cada webcam: o Windows não gosta de trocar de thread no meio."""
    def __init__(self, numero):
        self.numero, self.cap, self.usada = numero, None, time.monotonic()
        self.fio = ThreadPoolExecutor(1)

    def _tirar(self):
        if self.cap is None:
            self.cap = cv2.VideoCapture(self.numero, cv2.CAP_DSHOW)
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            for _ in range(15):  # a luz se ajusta nas primeiras fotos
                self.cap.read()
        for _ in range(3):  # descarta o que ficou guardado desde a última foto
            self.cap.grab()
        ok, img = self.cap.read()
        if not ok:
            self._soltar()
            raise ErroCamera('Webcam não encontrada ou em uso por outro programa.')
        return img

    def _soltar(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def foto(self):
        self.usada = time.monotonic()
        f = self.fio.submit(self._tirar)
        try:
            return f.result(timeout=20)
        except Demorou:
            f.cancel()
            raise ErroCamera('A webcam não respondeu.') from None

    def soltar(self):
        self.fio.submit(self._soltar)


class Cameras:
    def __init__(self):
        self.webcams, self.trava = {}, threading.Lock()

    def foto(self, tipo, endereco):
        validar(tipo, endereco)
        if tipo == 'webcam':
            with self.trava:
                w = self.webcams.setdefault(int(endereco), Webcam(int(endereco)))
            return w.foto()
        if endereco.lower().startswith('rtsp'):
            return foto_rtsp(endereco)
        return foto_http(endereco)

    def soltar_paradas(self, segundos=25):
        """Webcam que ninguém usa é desligada (a luzinha apaga)."""
        with self.trava:
            for w in self.webcams.values():
                if w.cap is not None and time.monotonic() - w.usada > segundos:
                    w.soltar()


def recortar(img, area):
    a, l = img.shape[:2]
    x, y, w, h = area
    x0, y0 = int(x * l), int(y * a)
    return img[y0:max(y0 + 1, int((y + h) * a)), x0:max(x0 + 1, int((x + w) * l))]


def tapada(img) -> bool:
    """Imagem toda preta ou lisa: câmera tapada ou luz apagada."""
    p = cv2.cvtColor(cv2.resize(img, (64, 64), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    return float(p.mean()) < 12 or float(p.std()) < 3
