"""Lançamento de vendas no comportamento da aba Lançamento da Dahruj: o valor é o acumulado do mês e substitui o
anterior, e cada gravação fica na trilha (com a ordem no mês e a diferença para a gravação anterior)."""
import pytest

from conftest import MES_ATUAL, MES_SOLICITAR
from portal import servicos
from portal.erros import DadoInvalido, MesTravado, NaoEncontrado


@pytest.fixture
def centro(lojas):
    return lojas["centro"]


@pytest.fixture
def camila(funcionario):
    return funcionario("centro", "Camila Teixeira Duarte")


def test_cada_gravacao_substitui_o_acumulado_e_fica_na_trilha(db, centro, camila):
    servicos.salvar_lancamento(db, centro.id, camila.id, MES_ATUAL, 20, 5, 2, "Marina Couto")
    servicos.salvar_lancamento(db, centro.id, camila.id, MES_ATUAL, 45, 11, 4, "Marina Couto")
    servicos.salvar_lancamento(db, centro.id, camila.id, MES_ATUAL, 45, 11, 4, "Marina Couto")  # sem mudança

    lancamento = servicos.obter_lancamento(db, centro.id, camila.id, MES_ATUAL)
    assert (lancamento.passagens, lancamento.refil_dianteiro, lancamento.refil_traseiro) == (45, 11, 4)
    assert len(servicos.lancamentos_do_mes(db, centro.id, MES_ATUAL)) == 1

    eventos = servicos.trilha(db, centro.id, MES_ATUAL, camila.id)
    assert [e.n for e in eventos] == [1, 2, 3]
    assert [(e.passagens, e.refil_dianteiro, e.refil_traseiro) for e in eventos] == [(20, 5, 2), (45, 11, 4), (45, 11, 4)]
    assert [(e.passagens_periodo, e.dianteiro_periodo, e.traseiro_periodo) for e in eventos] == [
        (20, 5, 2), (25, 6, 2), (0, 0, 0)]
    assert {e.quem for e in eventos} == {"Marina Couto"}


def test_gravar_abre_a_solicitacao_do_mes_em_rascunho(db, centro, camila):
    assert servicos.obter_solicitacao(db, centro.id, MES_ATUAL) is None
    servicos.salvar_lancamento(db, centro.id, camila.id, MES_ATUAL, 10, 2, 1, "Marina Couto")
    assert servicos.obter_solicitacao(db, centro.id, MES_ATUAL).status == "rascunho"


def test_excluir_remove_o_lancamento_e_registra_na_trilha(db, centro, camila):
    servicos.salvar_lancamento(db, centro.id, camila.id, MES_ATUAL, 30, 8, 3, "Marina Couto")
    servicos.excluir_lancamento(db, centro.id, camila.id, MES_ATUAL, "Marina Couto")
    assert servicos.obter_lancamento(db, centro.id, camila.id, MES_ATUAL) is None
    ultimo = servicos.trilha(db, centro.id, MES_ATUAL, camila.id)[-1]
    assert ultimo.tipo == "exclusao"
    assert (ultimo.passagens, ultimo.refil_dianteiro, ultimo.refil_traseiro) == (0, 0, 0)
    assert (ultimo.passagens_periodo, ultimo.dianteiro_periodo, ultimo.traseiro_periodo) == (-30, -8, -3)
    with pytest.raises(NaoEncontrado):
        servicos.excluir_lancamento(db, centro.id, camila.id, MES_ATUAL, "Marina Couto")


@pytest.mark.parametrize("passagens, dianteiro, traseiro", [(-1, 0, 0), (0, -2, 0), (0, 0, 1.5), (0, "dez", 0),
                                                            (100_000, 0, 0), (True, 0, 0)])
def test_quantidade_invalida_nao_grava(db, centro, camila, passagens, dianteiro, traseiro):
    with pytest.raises(DadoInvalido):
        servicos.salvar_lancamento(db, centro.id, camila.id, MES_ATUAL, passagens, dianteiro, traseiro, "Marina")
    db.rollback()
    assert servicos.obter_lancamento(db, centro.id, camila.id, MES_ATUAL) is None
    assert servicos.trilha(db, centro.id, MES_ATUAL, camila.id) == []


def test_mes_invalido(db, centro, camila):
    with pytest.raises(DadoInvalido):
        servicos.salvar_lancamento(db, centro.id, camila.id, "2026-13", 1, 1, 1, "Marina Couto")


def test_funcionario_inativo_nao_recebe_lancamento(db, centro, camila):
    servicos.desativar_funcionario(db, centro.id, camila.id, "Marina Couto")
    with pytest.raises(DadoInvalido, match="inativo"):
        servicos.salvar_lancamento(db, centro.id, camila.id, MES_ATUAL, 10, 2, 1, "Marina Couto")


def test_mes_enviado_trava_as_vendas(db, centro, camila):
    servicos.enviar_solicitacao(db, centro.id, MES_SOLICITAR, "Marina Couto")
    with pytest.raises(MesTravado):
        servicos.salvar_lancamento(db, centro.id, camila.id, MES_SOLICITAR, 99, 9, 9, "Marina Couto")
    with pytest.raises(MesTravado):
        servicos.excluir_lancamento(db, centro.id, camila.id, MES_SOLICITAR, "Marina Couto")
    # o mês seguinte continua aberto
    servicos.salvar_lancamento(db, centro.id, camila.id, MES_ATUAL, 5, 1, 0, "Marina Couto")


def test_trilha_do_seed_tem_ordem_e_diferencas_coerentes(db, lojas):
    for loja in lojas.values():
        por_chave = {}
        for e in servicos.trilha(db, loja.id):
            por_chave.setdefault((e.funcionario_id, e.competencia), []).append(e)
        for eventos in por_chave.values():
            assert [e.n for e in eventos] == list(range(1, len(eventos) + 1))
            acumulado = (0, 0, 0)
            for e in eventos:
                acumulado = tuple(a + d for a, d in zip(acumulado, (e.passagens_periodo, e.dianteiro_periodo,
                                                                     e.traseiro_periodo)))
                assert acumulado == (e.passagens, e.refil_dianteiro, e.refil_traseiro)
            ultimo = eventos[-1]
            lancamento = servicos.obter_lancamento(db, loja.id, ultimo.funcionario_id, ultimo.competencia)
            assert (lancamento.passagens, lancamento.refil_dianteiro, lancamento.refil_traseiro) == (
                ultimo.passagens, ultimo.refil_dianteiro, ultimo.refil_traseiro)
