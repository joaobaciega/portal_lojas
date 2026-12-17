"""(a) A loja A não vê funcionários, vendas, solicitações nem histórico da loja B — testado em cada consulta.

Cada função pública de portal.servicos que recebe `loja_id` tem aqui uma verificação, rodada para pares de lojas
do mesmo grupo e de grupos diferentes. As consultas só podem devolver dados de A; as ações que recebem um id da
loja B respondem "não encontrado" e não mudam nada em B. test_toda_funcao_com_loja_id_tem_verificacao falha se
alguém criar uma função nova com `loja_id` sem a verificação correspondente.
"""
import inspect

import pytest
from sqlalchemy import func, select

from conftest import HOJE, MES_ATUAL, MES_SOLICITAR
from portal import servicos
from portal.erros import NaoEncontrado
from portal.modelos import Aviso, Funcionario, Lancamento, LancamentoHistorico, Regra, Solicitacao
from portal.servicos import DadosFuncionario

PARES = [("centro", "norte"), ("norte", "centro"), ("centro", "serra"), ("serra", "norte")]
CONSULTORES = {"centro": "Ana Paula Ribeiro", "norte": "Aline Cardoso Freitas", "serra": "Beatriz Fonseca Rangel"}
MESES_COM_HISTORIA = ["2026-08", "2026-09", "2026-10", MES_SOLICITAR]
VERIFICACOES = {}


def verifica(nome_funcao: str):
    def registrar(fn):
        VERIFICACOES[nome_funcao] = fn
        return fn
    return registrar


def contar(db, modelo, *filtros) -> int:
    return db.scalar(select(func.count()).select_from(modelo).where(*filtros))


def ids_da_loja(db, modelo, loja) -> set[int]:
    return set(db.scalars(select(modelo.id).where(modelo.loja_id == loja.id)))


def retrato(db, registro) -> dict:
    """Os valores gravados no banco agora (relidos, sem cache da sessão)."""
    db.expire_all()
    atual = db.get(type(registro), registro.id)
    return {coluna.name: getattr(atual, coluna.name) for coluna in atual.__table__.columns}


# ------------------------------------------------------------------ consultas
@verifica("obter_loja")
def _obter_loja(db, a, b, f_a, f_b):
    loja = servicos.obter_loja(db, a.id)
    assert (loja.id, loja.cnpj) == (a.id, a.cnpj)


@verifica("regras_vigentes")
def _regras_vigentes(db, a, b, f_a, f_b):
    regras = servicos.regras_vigentes(db, a.id, HOJE)
    assert regras and {r.loja_id for r in regras} == {a.id}
    assert not {r.id for r in regras} & ids_da_loja(db, Regra, b)


@verifica("cargos_da_loja")
def _cargos_da_loja(db, a, b, f_a, f_b):
    def cargos_nas_regras(loja):
        regras = db.scalars(select(Regra).where(Regra.loja_id == loja.id))
        return {c for r in regras for c in (r.cargo, *r.lista_cargos_base)}
    assert set(servicos.cargos_da_loja(db, a.id, HOJE)) == cargos_nas_regras(a)
    assert not set(servicos.cargos_da_loja(db, a.id, HOJE)) & (cargos_nas_regras(b) - cargos_nas_regras(a))


@verifica("listar_funcionarios")
def _listar_funcionarios(db, a, b, f_a, f_b):
    assert ids_da_loja(db, Funcionario, b)
    for incluir_inativos in (False, True):
        lista = servicos.listar_funcionarios(db, a.id, incluir_inativos=incluir_inativos)
        assert lista and {f.loja_id for f in lista} == {a.id}
        assert not {f.id for f in lista} & ids_da_loja(db, Funcionario, b)
    assert len(servicos.listar_funcionarios(db, a.id, incluir_inativos=True)) == contar(
        db, Funcionario, Funcionario.loja_id == a.id)


@verifica("obter_funcionario")
def _obter_funcionario(db, a, b, f_a, f_b):
    assert servicos.obter_funcionario(db, a.id, f_a.id).id == f_a.id
    with pytest.raises(NaoEncontrado):
        servicos.obter_funcionario(db, a.id, f_b.id)


@verifica("avisos_da_loja")
def _avisos_da_loja(db, a, b, f_a, f_b):
    servicos.alterar_funcionario(db, b.id, f_b.id, DadosFuncionario(
        nome=f_b.nome, cpf=f_b.cpf, cargo=f_b.cargo, email="outro.email@example.com", forma_pagamento="pix",
        tipo_chave_pix=f_b.tipo_chave_pix, chave_pix=f_b.chave_pix), "Operador B")
    assert ids_da_loja(db, Aviso, b)
    avisos = servicos.avisos_da_loja(db, a.id, limite=1000)
    assert {av.loja_id for av in avisos} <= {a.id}
    assert not {av.id for av in avisos} & ids_da_loja(db, Aviso, b)


@verifica("obter_solicitacao")
def _obter_solicitacao(db, a, b, f_a, f_b):
    for mes in MESES_COM_HISTORIA:
        assert servicos.obter_solicitacao(db, b.id, mes) is not None
        assert servicos.obter_solicitacao(db, a.id, mes).loja_id == a.id


@verifica("solicitacoes_dos_meses")
def _solicitacoes_dos_meses(db, a, b, f_a, f_b):
    meses = [*MESES_COM_HISTORIA, MES_ATUAL]
    de_a = servicos.solicitacoes_dos_meses(db, a.id, meses)
    assert list(de_a) == meses
    for mes, s in de_a.items():
        assert (s.id if s else None) == db.scalar(select(Solicitacao.id).where(
            Solicitacao.loja_id == a.id, Solicitacao.competencia == mes))
    assert not {s.id for s in de_a.values() if s} & ids_da_loja(db, Solicitacao, b)


@verifica("obter_lancamento")
def _obter_lancamento(db, a, b, f_a, f_b):
    assert servicos.obter_lancamento(db, a.id, f_a.id, MES_SOLICITAR).loja_id == a.id
    with pytest.raises(NaoEncontrado):
        servicos.obter_lancamento(db, a.id, f_b.id, MES_SOLICITAR)


@verifica("lancamentos_do_mes")
def _lancamentos_do_mes(db, a, b, f_a, f_b):
    for mes in MESES_COM_HISTORIA:
        de_b = set(db.scalars(select(Lancamento.id).where(Lancamento.loja_id == b.id, Lancamento.competencia == mes)))
        lancamentos = servicos.lancamentos_do_mes(db, a.id, mes)
        assert de_b and lancamentos and {l.loja_id for l in lancamentos} == {a.id}
        assert not {l.id for l in lancamentos} & de_b


@verifica("trilha")
def _trilha(db, a, b, f_a, f_b):
    funcionarios_a = ids_da_loja(db, Funcionario, a)
    for mes in (None, *MESES_COM_HISTORIA):
        eventos = servicos.trilha(db, a.id, mes)
        assert eventos and {e.funcionario_id for e in eventos} <= funcionarios_a
    assert contar(db, LancamentoHistorico, LancamentoHistorico.funcionario_id == f_b.id) > 0
    assert servicos.trilha(db, a.id, funcionario_id=f_b.id) == []


@verifica("estimar_funcionario")
def _estimar_funcionario(db, a, b, f_a, f_b):
    servicos.estimar_funcionario(db, a.id, MES_ATUAL, f_a.id, 3, 1)
    with pytest.raises(NaoEncontrado):
        servicos.estimar_funcionario(db, a.id, MES_ATUAL, f_b.id, 3, 1)


@verifica("resumo_do_mes")
def _resumo_do_mes(db, a, b, f_a, f_b):
    funcionarios_a = ids_da_loja(db, Funcionario, a)
    for mes in (*MESES_COM_HISTORIA, MES_ATUAL):
        resumo = servicos.resumo_do_mes(db, a.id, mes)
        assert resumo.linhas and {l.funcionario_id for l in resumo.linhas} <= funcionarios_a
        assert resumo.solicitacao is None or resumo.solicitacao.loja_id == a.id
        assert {r.loja_id for r in resumo.regras} == {a.id}


@verifica("historico_da_loja")
def _historico_da_loja(db, a, b, f_a, f_b):
    historico = servicos.historico_da_loja(db, a.id)
    assert historico and {m.solicitacao_id for m in historico} == ids_da_loja(db, Solicitacao, a)
    assert not {m.solicitacao_id for m in historico} & ids_da_loja(db, Solicitacao, b)


# ------------------------------------------------------------------ ações (gravam)
@verifica("cadastrar_funcionario")
def _cadastrar_funcionario(db, a, b, f_a, f_b):
    antes_b = retrato(db, f_b)
    avisos_b = contar(db, Aviso, Aviso.loja_id == b.id)
    # a mesma pessoa pode trabalhar nas duas lojas: o cadastro em A cria um registro de A e não mexe no de B
    novo = servicos.cadastrar_funcionario(db, a.id, DadosFuncionario(
        nome=f_b.nome, cpf=f_b.cpf, cargo="Consultor", forma_pagamento="pix", tipo_chave_pix="cpf"), "Operador A")
    assert novo.loja_id == a.id and novo.id != f_b.id
    assert retrato(db, f_b) == antes_b
    assert contar(db, Aviso, Aviso.loja_id == b.id) == avisos_b


@verifica("alterar_funcionario")
def _alterar_funcionario(db, a, b, f_a, f_b):
    antes_b = retrato(db, f_b)
    avisos = contar(db, Aviso)
    with pytest.raises(NaoEncontrado):
        servicos.alterar_funcionario(db, a.id, f_b.id, DadosFuncionario(
            nome="Nome Trocado Por A", cpf=f_b.cpf, cargo="Consultor", forma_pagamento="pix",
            tipo_chave_pix="email", chave_pix="desvio@example.com"), "Operador A")
    assert retrato(db, f_b) == antes_b
    assert contar(db, Aviso) == avisos


@verifica("desativar_funcionario")
def _desativar_funcionario(db, a, b, f_a, f_b):
    with pytest.raises(NaoEncontrado):
        servicos.desativar_funcionario(db, a.id, f_b.id, "Operador A")
    assert retrato(db, f_b)["ativo"] is True


@verifica("reativar_funcionario")
def _reativar_funcionario(db, a, b, f_a, f_b):
    servicos.desativar_funcionario(db, b.id, f_b.id, "Operador B")
    with pytest.raises(NaoEncontrado):
        servicos.reativar_funcionario(db, a.id, f_b.id, "Operador A")
    assert retrato(db, f_b)["ativo"] is False


@verifica("salvar_lancamento")
def _salvar_lancamento(db, a, b, f_a, f_b):
    lancamento_b = servicos.obter_lancamento(db, b.id, f_b.id, MES_SOLICITAR)
    antes, eventos = retrato(db, lancamento_b), contar(db, LancamentoHistorico)
    for mes in (MES_SOLICITAR, MES_ATUAL):
        with pytest.raises(NaoEncontrado):
            servicos.salvar_lancamento(db, a.id, f_b.id, mes, 1, 1, 1, "Operador A")
    assert retrato(db, lancamento_b) == antes
    assert contar(db, LancamentoHistorico) == eventos
    assert contar(db, Lancamento, Lancamento.funcionario_id == f_b.id, Lancamento.competencia == MES_ATUAL) == 0


@verifica("excluir_lancamento")
def _excluir_lancamento(db, a, b, f_a, f_b):
    eventos = contar(db, LancamentoHistorico)
    with pytest.raises(NaoEncontrado):
        servicos.excluir_lancamento(db, a.id, f_b.id, MES_SOLICITAR, "Operador A")
    db.expire_all()
    assert servicos.obter_lancamento(db, b.id, f_b.id, MES_SOLICITAR) is not None
    assert contar(db, LancamentoHistorico) == eventos


@verifica("enviar_solicitacao")
def _enviar_solicitacao(db, a, b, f_a, f_b):
    servicos.salvar_lancamento(db, a.id, f_a.id, MES_ATUAL, 30, 6, 2, "Operador A")
    servicos.salvar_lancamento(db, b.id, f_b.id, MES_ATUAL, 25, 5, 1, "Operador B")
    enviada = servicos.enviar_solicitacao(db, a.id, MES_ATUAL, "Operador A")
    assert enviada.loja_id == a.id and enviada.status == "enviada"
    assert {i.funcionario_id for i in enviada.itens} <= ids_da_loja(db, Funcionario, a)
    db.expire_all()
    de_b = servicos.obter_solicitacao(db, b.id, MES_ATUAL)
    assert de_b.status == "rascunho" and de_b.itens == []


# ------------------------------------------------------------------ os testes
@pytest.mark.parametrize("par", PARES, ids=lambda p: f"{p[0]}-nao-ve-{p[1]}")
@pytest.mark.parametrize("nome_funcao", sorted(VERIFICACOES))
def test_loja_so_ve_e_so_mexe_nos_proprios_dados(nome_funcao, par, db, lojas, funcionario):
    a, b = lojas[par[0]], lojas[par[1]]
    f_a, f_b = funcionario(par[0], CONSULTORES[par[0]]), funcionario(par[1], CONSULTORES[par[1]])
    VERIFICACOES[nome_funcao](db, a, b, f_a, f_b)


def test_toda_funcao_com_loja_id_tem_verificacao():
    publicas = {nome for nome, fn in inspect.getmembers(servicos, inspect.isfunction)
                if fn.__module__ == servicos.__name__ and not nome.startswith("_")
                and "loja_id" in inspect.signature(fn).parameters}
    assert publicas == set(VERIFICACOES), "função nova com loja_id sem verificação de isolamento"
