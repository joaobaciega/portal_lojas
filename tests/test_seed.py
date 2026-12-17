"""O seed recria o banco do zero com os dados fictícios pedidos: 3 lojas de 2 grupos, 8 a 12 funcionários por loja
com cargos variados e 3 meses de histórico em status diferentes, além do mês a solicitar."""
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

from sqlalchemy import func, select

from conftest import HOJE, MES_SOLICITAR
from portal.dados_ficticios import MOTIVO_DEVOLUCAO, recriar_banco
from portal.db import criar_engine, nova_sessao
from portal.modelos import Devolucao, Funcionario, Grupo, Loja, Solicitacao
from portal.texto import normalizar_cnpj, normalizar_cpf

PASTA_PORTAL = Path(__file__).resolve().parent.parent


def test_recria_do_zero(tmp_path):
    caminho = tmp_path / "portal.db"
    primeiro = recriar_banco(caminho, hoje=HOJE)
    engine = criar_engine(caminho)
    with nova_sessao(engine) as db:  # uma sujeira qualquer, que o seed tem de apagar
        db.add(Grupo(nome="Grupo que não devia existir"))
        db.commit()
    engine.dispose()
    segundo = recriar_banco(caminho, hoje=HOJE)
    assert primeiro == segundo
    engine = criar_engine(caminho)
    with nova_sessao(engine) as db:
        assert db.scalar(select(func.count()).select_from(Grupo)) == 2
    engine.dispose()


def test_script_seed_roda_e_informa_os_logins(tmp_path):
    caminho = tmp_path / "pelo_script.db"
    resultado = subprocess.run([sys.executable, str(PASTA_PORTAL / "seed.py")], capture_output=True, text=True,
                               env={**os.environ, "PORTAL_DB": str(caminho)}, timeout=180)
    assert resultado.returncode == 0, resultado.stderr
    assert "Banco recriado do zero" in resultado.stdout and "41.872.305/0001-70" in resultado.stdout
    assert caminho.exists()


def test_lojas_grupos_e_funcionarios(db):
    lojas = list(db.scalars(select(Loja)))
    assert len(lojas) == 3 and len({l.grupo_id for l in lojas}) == 2
    assert all(normalizar_cnpj(l.cnpj) == l.cnpj for l in lojas)
    for loja in lojas:
        equipe = list(db.scalars(select(Funcionario).where(Funcionario.loja_id == loja.id)))
        assert 8 <= len(equipe) <= 12
        assert len({f.cargo for f in equipe}) >= 3
        assert len({f.cpf for f in equipe}) == len(equipe)


def test_dados_pessoais_inventados_e_validos(db):
    for f in db.scalars(select(Funcionario)):
        assert normalizar_cpf(f.cpf) == f.cpf
        assert f.email is None or f.email.endswith("@example.com")
        assert (f.tipo_chave_pix and f.chave_pix) or (f.codigo_banco and f.agencia and f.conta)
        if f.tipo_chave_pix == "cpf":
            assert f.chave_pix == f.cpf
        if f.tipo_chave_pix == "email":
            assert f.chave_pix.endswith("@example.com")
        if f.tipo_chave_pix == "telefone":
            assert f.chave_pix.isdigit() and len(f.chave_pix) == 11


def test_historia_com_status_diferentes(db):
    for loja in db.scalars(select(Loja)):
        solicitacoes = {s.competencia: s.status for s in
                        db.scalars(select(Solicitacao).where(Solicitacao.loja_id == loja.id))}
        assert len(solicitacoes) == 4 and MES_SOLICITAR in solicitacoes
        anteriores = [s for m, s in solicitacoes.items() if m < MES_SOLICITAR]
        assert len(anteriores) == 3 and "rascunho" not in anteriores
    contagem = Counter(db.scalars(select(Solicitacao.status)))
    assert set(contagem) == {"rascunho", "enviada", "aprovada", "paga"}


def test_centro_outubro_foi_devolvido_uma_vez_e_reenviado(db):
    centro = db.scalar(select(Loja).where(Loja.nome == "Horizonte Veículos Centro"))
    outubro = db.scalar(select(Solicitacao).where(Solicitacao.loja_id == centro.id,
                                                  Solicitacao.competencia == "2026-10"))
    assert outubro.status == "enviada"
    [devolucao] = outubro.devolucoes
    assert devolucao.enviada_em < devolucao.quando < outubro.enviada_em
    assert (devolucao.motivo, devolucao.valor_estimado) == (MOTIVO_DEVOLUCAO, outubro.valor_estimado)
    assert db.scalar(select(func.count()).select_from(Devolucao)) == 1
