"""Regra do aviso. Não conhece câmera, banco nem tela: só recebe foto suspeita ou não."""
from collections import deque

JANELA, MINIMO = 5, 4   # avisa com 4 das últimas 5 fotos suspeitas
REARMAR = 10            # fotos boas seguidas para poder avisar de novo sem resposta
LIMITES = {'baixa': 0.40, 'media': 0.25, 'alta': 0.15}  # para o Obico; provisórios, medidos em poucas impressoras


class Regra:
    def __init__(self):
        self.reiniciar()

    def reiniciar(self):
        self.fotos = deque(maxlen=JANELA)
        self.avisado = False
        self.boas = 0

    def nova_foto(self, suspeita: bool) -> bool:
        """True só na foto que faz o aviso nascer."""
        self.fotos.append(suspeita)
        self.boas = 0 if suspeita else self.boas + 1
        if self.avisado:
            if self.boas >= REARMAR:
                self.reiniciar()
            return False
        if sum(self.fotos) >= MINIMO:
            self.avisado = True
            return True
        return False

    @property
    def em_duvida(self) -> bool:
        return not self.avisado and any(self.fotos)
