import sqlite3, threading, time
from pathlib import Path
from . import cofre

MAX_AMOSTRAS = 3000  # fotos de amostra sem resposta; as respondidas nunca são apagadas


class Banco:
    def __init__(self, pasta):
        self.pasta = Path(pasta)
        self.fotos = self.pasta / 'fotos'
        self.fotos.mkdir(parents=True, exist_ok=True)
        self.trava = threading.RLock()
        self.c = sqlite3.connect(self.pasta / 'vigia.db', check_same_thread=False, isolation_level=None)
        self.c.row_factory = sqlite3.Row
        self.c.executescript('''
          PRAGMA foreign_keys = ON;
          CREATE TABLE IF NOT EXISTS camera(id INTEGER PRIMARY KEY, nome TEXT NOT NULL, tipo TEXT NOT NULL, endereco TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS impressora(id INTEGER PRIMARY KEY, nome TEXT NOT NULL,
            camera_id INTEGER NOT NULL REFERENCES camera(id), x REAL DEFAULT 0, y REAL DEFAULT 0, w REAL DEFAULT 1, h REAL DEFAULT 1,
            sensibilidade TEXT DEFAULT 'media', vigiando INTEGER DEFAULT 0, segundos REAL DEFAULT 0, ativa INTEGER DEFAULT 1);
          CREATE TABLE IF NOT EXISTS registro(id INTEGER PRIMARY KEY, impressora_id INTEGER NOT NULL REFERENCES impressora(id),
            criado REAL NOT NULL, motivo TEXT NOT NULL, texto TEXT, nota REAL, arquivo TEXT, resposta TEXT);
          CREATE INDEX IF NOT EXISTS ix_registro ON registro(motivo, resposta);
          CREATE TABLE IF NOT EXISTS ajuste(chave TEXT PRIMARY KEY, valor TEXT);''')
        if not self.ler("SELECT 1 FROM pragma_table_info('impressora') WHERE name='emissor_id'"):
            self.rodar('ALTER TABLE impressora ADD COLUMN emissor_id INTEGER')  # cadastro correspondente no Emissor3D

    def ler(self, sql, *p):
        with self.trava:
            return [dict(r) for r in self.c.execute(sql, p)]

    def rodar(self, sql, *p):
        with self.trava:
            return self.c.execute(sql, p).lastrowid

    def ajuste(self, chave, padrao):
        r = self.ler('SELECT valor FROM ajuste WHERE chave=?', chave)
        return r[0]['valor'] if r else padrao

    def gravar_ajuste(self, chave, valor):
        self.rodar('INSERT INTO ajuste VALUES(?,?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor', chave, valor)

    def salvar_camera(self, nome, tipo, endereco):
        return self.rodar('INSERT INTO camera(nome,tipo,endereco) VALUES(?,?,?)', nome, tipo, cofre.proteger(endereco))

    def cameras(self, id=None):
        l = self.ler('SELECT * FROM camera' + (' WHERE id=?' if id is not None else ' ORDER BY nome'), *([id] if id is not None else []))
        for c in l:
            c['endereco'] = cofre.abrir(c['endereco'])
        return l

    def impressoras(self):
        return self.ler('SELECT * FROM impressora WHERE ativa=1 ORDER BY nome COLLATE NOCASE')

    def registrar(self, impressora_id, motivo, texto='', nota=None, jpeg=None, resposta=None):
        with self.trava:
            i = self.rodar('INSERT INTO registro(impressora_id,criado,motivo,texto,nota,resposta) VALUES(?,?,?,?,?,?)',
                           impressora_id, time.time(), motivo, texto, nota, resposta)
            if jpeg:
                nome = f'{i:08d}-{motivo}.jpg'
                (self.fotos / nome).write_bytes(jpeg)
                self.rodar('UPDATE registro SET arquivo=? WHERE id=?', nome, i)
            return i

    def limpar_amostras(self, maximo=MAX_AMOSTRAS):
        with self.trava:
            for r in self.ler("SELECT id, arquivo FROM registro WHERE motivo='amostra' AND resposta IS NULL ORDER BY id DESC LIMIT -1 OFFSET ?", maximo):
                (self.fotos / r['arquivo']).unlink(missing_ok=True)
                self.rodar('DELETE FROM registro WHERE id=?', r['id'])

    def resumo(self):
        n = lambda onde: self.ler(f'SELECT COUNT(*) n FROM registro WHERE {onde}')[0]['n']
        return dict(horas=round(self.ler('SELECT COALESCE(SUM(segundos),0) s FROM impressora')[0]['s'] / 3600, 1),
                    avisos=n("motivo='aviso'"), falhas=n("motivo='aviso' AND resposta='falha'"),
                    falsos=n("motivo='aviso' AND resposta='falso'"), perdidas=n("motivo='perdida'"),
                    conferir=n("motivo='aviso' AND resposta IS NULL"),
                    fotos_falha=n("resposta='falha'"), fotos_normais=n("resposta IN ('normal','falso')"))
