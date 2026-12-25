# Vigia de impressão 3D

Olha as impressoras por webcam ou câmera IP e avisa quando a impressão parece ter falhado. Não controla a
impressora. Tudo roda neste PC e só ele acessa a tela.

**Em teste:** em fotos públicas de duas impressoras, o reconhecimento acertou 58% e 72% das falhas, foto por
foto. Ele ajuda a perceber falhas, mas não garante. Não deixe uma impressão sem ninguém por perto.

## O computador precisa de

| | Mínimo (até 10 impressoras) | Recomendado (até 50) |
|---|---|---|
| Sistema | Windows 10 ou 11, 64 bits | Windows 10 ou 11, 64 bits |
| Processador | 2 núcleos e 4 threads, como um Intel Core i5 de 2015 | 4 núcleos, dos últimos 8 anos |
| Memória | 8 GB | 8 GB ou mais |
| Espaço livre | 1 GB, mais as fotos guardadas | 2 GB |

Não precisa de placa de vídeo nem de internet depois de instalado. **O que vale é a medida do próprio
programa:** ao abrir, ele testa o computador e mostra quantas impressoras cabem. Com muitas, tira fotos com menos
frequência (até uma a cada 30 s) para não pesar.

Medido em um notebook de 2015 (i7-5500U, 2 núcleos), com câmeras simuladas:

| Câmeras | Processador (só o Vigia) | Memória | Uma foto de cada câmera a cada |
|---|---|---|---|
| 10 | 13% | 312 MB | 10 s |
| 25 | 26% | 320 MB | 13 s |
| 50 | 27% | 325 MB | 27 s |

As configurações da primeira tabela são estimativas a partir desse notebook; outros computadores ainda não foram medidos.

## Usar

Para levar a outro computador, use a pasta empacotada (`empacotar.ps1`): ela já tem tudo, sem instalar Python. Os
passos abaixo são para rodar pelo código, depois de preparar o ambiente (veja **Para desenvolver**).

1. Abra `Abrir-Vigia.cmd`. A tela abre no navegador (http://127.0.0.1:8610). A janela preta precisa ficar aberta.
2. Em **Câmeras**, cadastre a webcam ou o link da câmera IP.
3. Em **Impressoras**, cadastre a impressora e arraste na imagem para marcar só a mesa dela. Uma câmera pode
   servir a várias impressoras.
4. Clique em **Ligar vigia** quando a impressão começar e desligue quando terminar.
5. Responda os avisos com **Foi falha** ou **Alarme falso** e marque as fotos em **Fotos para marcar**.
   Se uma impressão falhar sem aviso, clique em **Falhou e não avisou** antes de limpar a mesa.

No modo silencioso (padrão) ele só anota. Fora dele, toca um som a cada 30 s até alguém responder.

## Com o Emissor3D

O Emissor3D baixa o Vigia na hora, grátis: em cada impressora há o botão **Câmera do Vigia**. Na primeira vez ele
baixa o `Vigia-<versão>.zip` da Release deste repositório, confere a assinatura e o SHA-256 e instala na pasta de
dados dele. Versão nova é baixada em segundo plano e trocada na próxima abertura. Para testar sem baixar, a pasta
empacotada (`%USERPROFILE%\Vigia-pronto\vigia`) pode ficar ao lado do `.exe` do Emissor3D.

O Emissor3D abre o Vigia sem janela na porta 8611, com dados próprios, e mostra as falhas no sininho. Os dois fecham juntos. São
programas separados: conversam só por HTTP neste computador (`POST /api/emissor`).

Cada impressora do Vigia pode ser **vinculada a um cadastro do Emissor3D**: o nome acompanha o de lá, e a lista de
impressoras do Emissor3D mostra se ela está sendo vigiada. `http://127.0.0.1:8611/?impressora=ID` abre a tela já nessa
impressora. Se o cadastro for excluído, o vínculo se desfaz e a vigia continua.

## Publicar uma versão

1. Suba `VERSAO` em `nucleo/__init__.py` (o zip e a Release usam o mesmo número).
2. `empacotar.ps1`: gera o Vigia, confere se ele abre (`Vigia.exe --conferir`, que carrega o modelo e faz uma
   análise) e cria `%USERPROFILE%\Vigia-pronto\Vigia-<versão>.zip`, mostrando o tamanho e o SHA-256.
3. No Emissor3D: `instalador\publicar-vigia.ps1 -Zip <o zip> -Versao <versão>` cria a Release `v<versão>` aqui e o
   `vigia.json` assinado; depois publique o site.

Sem janela, os erros da abertura vão para `vigia.log`, na pasta de dados.

## Testar sem impressora

Em `teste-sem-impressora`, coloque duas fotos, `normal.png` e `falha.png`, e abra `Abrir-camera-de-teste.cmd`. No Vigia,
cadastre a câmera por link com `http://localhost:8620/foto`. O botão da página troca a foto normal pela de falha.

## Como decide

Uma foto a cada 10 s, ou mais espaçada se houver muitas impressoras (3 s quando há suspeita). Avisa com 4 das últimas 5 fotos suspeitas. A impressora fica
"sem imagem" se a câmera cair ou for tapada, e isso não conta como falha.

## Dados

Ficam em `%USERPROFILE%\Vigia-dados`, fora do OneDrive. O endereço da câmera é protegido pelo Windows. As
fotos sem resposta são limitadas a 3.000; as marcadas nunca são apagadas.

## Para desenvolver

| Arquivo | O que faz |
|---|---|
| `nucleo/regra.py` | Quando avisar |
| `nucleo/cameras.py` | Tirar a foto |
| `nucleo/modelo.py` | Reconhecer (trocar de modelo é trocar esta classe) |
| `nucleo/ritmo.py` | De quanto em quanto tempo olhar, conforme o computador |
| `nucleo/vigia.py` | Fila de câmeras |
| `servidor.py`, `web/index.html` | API local e tela |

Ambiente: Python 3.12 em `%USERPROFILE%\.venvs\vigia`, com `requirements.txt`.
O modelo (193 MB) não fica no repositório: `python -m nucleo.modelo` baixa da página oficial e confere a assinatura. Para empacotar, também `pyinstaller`. Testes: `python -m unittest discover testes` (o `testes/test_pacote.py` roda até sem o ambiente).

## Licença e créditos

Código aberto sob a [AGPL-3.0](LICENSE). Failure detection by
[Obico](https://github.com/TheSpaghettiDetective/obico-server/tree/release/ml_api): o modelo de reconhecimento é
do Obico, usado sem alterações, também sob a AGPL-3.0.
