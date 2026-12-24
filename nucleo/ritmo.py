"""De quanto em quanto tempo olhar cada impressora sem pesar no computador."""
USO = 0.5        # a análise trabalha no máximo metade do tempo
ESPERA_MAX = 30  # passando disto, o aviso demora: o computador não dá conta de tantas impressoras


def intervalo(impressoras, custo, normal=10.0):
    return max(normal, impressoras * custo / USO)


def maximo(custo):
    """Impressoras que cabem neste computador; None quando o custo é desconhecido."""
    return int(ESPERA_MAX * USO / custo) if custo else None
