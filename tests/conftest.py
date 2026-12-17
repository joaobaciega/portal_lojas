"""Fixtures dos testes do portal.

O seed é caro (bcrypt das senhas), então um banco modelo é criado uma vez por sessão e cada teste recebe uma
cópia nova. Nada aqui toca o banco do portal (portal_lojas/dados) nem o MySQL do app interno.
"""
import shutil
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select

from portal.dados_ficticios import LOJAS, recriar_banco
from portal.db import criar_engine, nova_sessao
from portal.modelos import Funcionario, Loja
from portal.texto import cnpj_com_dv

# O seed monta a história em volta de "hoje". Os testes de regra usam uma data fixa: dezembro/2026 é o mês
# corrente (sem vendas) e novembro/2026 é o mês a solicitar (rascunho no Centro e na Serra, enviada no Norte).
HOJE = date(2026, 12, 15)
MES_ATUAL = "2026-12"
MES_SOLICITAR = "2026-11"


def _copiar(modelo: Path, destino: Path, monkeypatch) -> Path:
    shutil.copyfile(modelo, destino)
    monkeypatch.setenv("PORTAL_DB", str(destino))
    return destino


@pytest.fixture(scope="session")
def banco_modelo(tmp_path_factory) -> Path:
    caminho = tmp_path_factory.mktemp("modelo") / "portal.db"
    recriar_banco(caminho, hoje=HOJE)
    return caminho


@pytest.fixture(scope="session")
def banco_modelo_de_hoje(tmp_path_factory) -> Path:
    """Para as telas, que usam a data de hoje para escolher os meses: o seed também usa hoje."""
    caminho = tmp_path_factory.mktemp("modelo_hoje") / "portal.db"
    recriar_banco(caminho)
    return caminho


@pytest.fixture
def caminho_db(banco_modelo, tmp_path, monkeypatch) -> Path:
    return _copiar(banco_modelo, tmp_path / "portal.db", monkeypatch)


@pytest.fixture
def caminho_db_de_hoje(banco_modelo_de_hoje, tmp_path, monkeypatch) -> Path:
    return _copiar(banco_modelo_de_hoje, tmp_path / "portal.db", monkeypatch)


@pytest.fixture
def db(caminho_db):
    engine = criar_engine(caminho_db)
    sessao = nova_sessao(engine)
    yield sessao
    sessao.close()
    engine.dispose()


@pytest.fixture
def lojas(db) -> dict[str, Loja]:
    """centro e norte: grupo Horizonte; serra: grupo Serra Azul."""
    por_cnpj = {l.cnpj: l for l in db.scalars(select(Loja))}
    return {chave: por_cnpj[cnpj_com_dv(raiz, filial)] for chave, _n, _r, _c, _d, _g, raiz, filial, _o in LOJAS}


@pytest.fixture
def funcionario(db, lojas):
    """funcionario("centro", "Ana Paula Ribeiro") → o registro dessa pessoa nessa loja."""
    def buscar(loja: str, nome: str) -> Funcionario:
        return db.scalar(select(Funcionario).where(Funcionario.loja_id == lojas[loja].id, Funcionario.nome == nome))
    return buscar
