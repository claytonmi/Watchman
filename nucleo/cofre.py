"""Protege o endereço da câmera (pode ter senha) com o cofre do Windows (DPAPI)."""
import base64, ctypes
from ctypes import wintypes


class _Blob(ctypes.Structure):
    _fields_ = [('n', wintypes.DWORD), ('p', ctypes.POINTER(ctypes.c_char))]


def _rodar(funcao, dados):
    buf = ctypes.create_string_buffer(dados, len(dados))
    e, s = _Blob(len(dados), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    if not funcao(ctypes.byref(e), None, None, None, None, 1, ctypes.byref(s)):
        raise OSError('O Windows não conseguiu proteger ou abrir o endereço da câmera.')
    try:
        return ctypes.string_at(s.p, s.n)
    finally:
        k = ctypes.windll.kernel32
        k.LocalFree.argtypes = [ctypes.c_void_p]
        k.LocalFree(ctypes.cast(s.p, ctypes.c_void_p))


def proteger(t):
    return 'dpapi:' + base64.b64encode(_rodar(ctypes.windll.crypt32.CryptProtectData, t.encode())).decode()


def abrir(t):
    return _rodar(ctypes.windll.crypt32.CryptUnprotectData, base64.b64decode(t[6:])).decode()
