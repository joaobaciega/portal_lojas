"""Engine e sessão do SQLAlchemy sobre o SQLite do portal, e a cópia de um banco para outro."""
import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL, Engine
from sqlalchemy.orm import Session


def criar_engine(caminho: Path | str) -> Engine:
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    # timeout: a pasta fica no OneDrive, que às vezes segura o arquivo por um instante enquanto sincroniza.
    engine = create_engine(URL.create("sqlite", database=str(caminho)),
                           connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(engine, "connect")
    def _ligar_chaves_estrangeiras(conexao, _registro):
        cursor = conexao.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def nova_sessao(engine: Engine) -> Session:
    return Session(engine, expire_on_commit=False)


def copiar_banco(origem: Path | str, destino: Path | str) -> None:
    """Copia o conteúdo inteiro de um banco SQLite para outro pela cópia do próprio SQLite (backup), que funciona com
    o portal aberto: o Windows não deixa apagar nem trocar o arquivo que o portal está usando, mas deixa o SQLite
    regravar o conteúdo, com as travas dele. Quem estiver com o portal aberto vê os dados novos na próxima tela."""
    Path(destino).parent.mkdir(parents=True, exist_ok=True)
    fonte = sqlite3.connect(str(origem), timeout=30)
    alvo = sqlite3.connect(str(destino), timeout=30)
    try:
        fonte.backup(alvo)
    finally:
        alvo.close()
        fonte.close()


def copia_de_seguranca(caminho: Path | str, motivo: str) -> Path | None:
    """Guarda uma cópia do banco em dados/copias/ antes de ele ser substituído. None se ainda não existe banco."""
    caminho = Path(caminho)
    if not caminho.exists():
        return None
    destino = caminho.parent / "copias" / f"{caminho.stem}_{datetime.now():%Y%m%d_%H%M%S}_{motivo}{caminho.suffix}"
    copiar_banco(caminho, destino)
    return destino
