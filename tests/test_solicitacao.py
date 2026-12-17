"""O ciclo da solicitação: rascunho → enviada → aprovada → paga, a devolução para correção, o aviso à diretoria
quando o aprovado muda, e o que chegaria ao app interno."""
from decimal import Decimal

import pytest

from conftest import MES_ATUAL, MES_SOLICITAR
from portal import interno, servicos
from portal.erros import DadoInvalido, MesTravado, NaoEncontrado, TransicaoInvalida


def test_ciclo_completo_ate_paga(db, lojas):
    centro = lojas["centro"]
    rascunho = servicos.resumo_do_mes(db, centro.id, MES_SOLICITAR)
    assert rascunho.status == "rascunho"

    enviada = servicos.enviar_solicitacao(db, centro.id, MES_SOLICITAR, "Marina Couto")
    assert (enviada.status, enviada.enviada_por) == ("enviada", "Marina Couto")
    assert enviada.valor_estimado == rascunho.total_estimado
    assert {i.funcionario_id for i in enviada.itens} == {l.funcionario_id for l in rascunho.linhas}

    aprovada = interno.aprovar_solicitacao(db, enviada.id, "Equipe de verbas")
    assert aprovada.status == "aprovada" and aprovada.valor_aprovado == enviada.valor_estimado
    assert all(i.valor_aprovado == i.valor_estimado for i in aprovada.itens)

    paga = interno.marcar_paga(db, enviada.id, "Equipe de verbas")
    assert paga.status == "paga" and paga.valor_pago == aprovada.valor_aprovado and paga.paga_em is not None

    historico = {m.competencia: m for m in servicos.historico_da_loja(db, centro.id)}
    mes = historico[MES_SOLICITAR]
    assert (mes.status, mes.valor_estimado, mes.valor_aprovado, mes.valor_pago) == (
        "paga", rascunho.total_estimado, rascunho.total_estimado, rascunho.total_estimado)


def test_ajuste_na_aprovacao_exige_motivo_e_a_loja_ve(db, lojas):
    norte = lojas["norte"]
    enviada = servicos.obter_solicitacao(db, norte.id, MES_SOLICITAR)
    assert enviada.status == "enviada"
    item = next(i for i in enviada.itens if i.valor_estimado > 0)
    with pytest.raises(DadoInvalido, match="motivo"):
        interno.aprovar_solicitacao(db, enviada.id, "Equipe", {item.id: item.valor_estimado - Decimal("10")})
    db.expire_all()
    assert servicos.obter_solicitacao(db, norte.id, MES_SOLICITAR).status == "enviada"

    aprovada = interno.aprovar_solicitacao(db, enviada.id, "Equipe", {item.id: item.valor_estimado - Decimal("10")},
                                           "Dois refis devolvidos pelo cliente.")
    assert aprovada.valor_aprovado == enviada.valor_estimado - Decimal("10.00")
    historico = {m.competencia: m for m in servicos.historico_da_loja(db, norte.id)}
    assert historico[MES_SOLICITAR].obs_interna == "Dois refis devolvidos pelo cliente."
    linhas = {l.funcionario_id: l for l in servicos.resumo_do_mes(db, norte.id, MES_SOLICITAR).linhas}
    assert linhas[item.funcionario_id].valor_aprovado == item.valor_estimado - Decimal("10.00")


def test_transicoes_fora_de_ordem_sao_recusadas(db, lojas):
    centro = lojas["centro"]
    enviada = servicos.enviar_solicitacao(db, centro.id, MES_SOLICITAR, "Marina Couto")
    with pytest.raises(TransicaoInvalida):
        servicos.enviar_solicitacao(db, centro.id, MES_SOLICITAR, "Marina Couto")
    with pytest.raises(TransicaoInvalida):
        interno.marcar_paga(db, enviada.id, "Equipe")
    interno.aprovar_solicitacao(db, enviada.id, "Equipe")
    with pytest.raises(TransicaoInvalida):
        interno.aprovar_solicitacao(db, enviada.id, "Equipe")
    interno.marcar_paga(db, enviada.id, "Equipe")
    with pytest.raises(TransicaoInvalida):
        interno.marcar_paga(db, enviada.id, "Equipe")


def test_rascunho_nao_chega_ao_time_interno(db, lojas):
    rascunho = servicos.obter_solicitacao(db, lojas["serra"].id, MES_SOLICITAR)
    assert rascunho.status == "rascunho"
    assert rascunho.id not in {s.id for s in interno.solicitacoes(db)}
    with pytest.raises(NaoEncontrado):
        interno.obter_solicitacao(db, rascunho.id)


def test_nao_envia_mes_sem_venda(db, lojas):
    with pytest.raises(DadoInvalido, match="Não há vendas lançadas"):
        servicos.enviar_solicitacao(db, lojas["centro"].id, MES_ATUAL, "Marina Couto")


def test_nao_envia_quem_tem_cashback_sem_dados_de_pagamento(db, lojas, funcionario):
    ana = funcionario("centro", "Ana Paula Ribeiro")
    ana.tipo_chave_pix = ana.chave_pix = None  # cadastro antigo, sem PIX nem conta
    db.commit()
    with pytest.raises(DadoInvalido, match="Ana Paula Ribeiro"):
        servicos.enviar_solicitacao(db, lojas["centro"].id, MES_SOLICITAR, "Marina Couto")
    db.expire_all()
    assert servicos.obter_solicitacao(db, lojas["centro"].id, MES_SOLICITAR).status == "rascunho"


def test_envio_sem_trava_de_data(db, lojas, funcionario):
    """A loja envia quando quiser: até o mês corrente, ainda em andamento."""
    centro = lojas["centro"]
    servicos.salvar_lancamento(db, centro.id, funcionario("centro", "Ana Paula Ribeiro").id, MES_ATUAL, 9, 3, 1, "M")
    assert servicos.enviar_solicitacao(db, centro.id, MES_ATUAL, "Marina Couto").status == "enviada"


# ------------------------------------------------------------------ devolução para correção (decisão de 15/12/2026)
def test_time_interno_devolve_e_a_loja_corrige_e_reenvia(db, lojas, funcionario):
    norte = lojas["norte"]
    enviada = servicos.obter_solicitacao(db, norte.id, MES_SOLICITAR)
    assert enviada.status == "enviada" and enviada.devolucoes == []
    estimado, enviada_em, enviada_por = enviada.valor_estimado, enviada.enviada_em, enviada.enviada_por

    devolvida = interno.devolver_solicitacao(db, enviada.id, "Equipe", "  Faltou somar os refis da Aline.  ")
    assert (devolvida.status, devolvida.itens, devolvida.enviada_em, devolvida.valor_estimado) == ("rascunho", [], None,
                                                                                                    None)
    d = devolvida.ultima_devolucao
    assert (d.quem, d.motivo) == ("Equipe", "Faltou somar os refis da Aline.")
    assert (d.enviada_em, d.enviada_por, d.valor_estimado) == (enviada_em, enviada_por, estimado)  # o envio desfeito
    # sai da fila do time interno, aparece como "em correção" e não pode ser aprovada nem paga
    assert enviada.id not in {s.id for s in interno.solicitacoes(db)}
    assert [s.id for s in interno.em_correcao(db)] == [enviada.id]
    with pytest.raises(TransicaoInvalida, match="devolvida"):
        interno.aprovar_solicitacao(db, enviada.id, "Equipe")
    with pytest.raises(TransicaoInvalida):
        interno.marcar_paga(db, enviada.id, "Equipe")

    # as vendas destravam: a loja corrige (Aline +2 dianteiros) e envia de novo
    aline = funcionario("norte", "Aline Cardoso Freitas")
    antes = servicos.obter_lancamento(db, norte.id, aline.id, MES_SOLICITAR)
    servicos.salvar_lancamento(db, norte.id, aline.id, MES_SOLICITAR, antes.passagens + 5, antes.refil_dianteiro + 2,
                               antes.refil_traseiro, "Renato Prado")
    reenviada = servicos.enviar_solicitacao(db, norte.id, MES_SOLICITAR, "Renato Prado")
    # + 2 × R$ 10,00 da Aline (consultora) + 2 × R$ 2,50 do gerente, que ganha sobre a soma dos consultores
    assert reenviada.status == "enviada" and reenviada.valor_estimado == estimado + Decimal("25.00")
    assert len(reenviada.devolucoes) == 1 and interno.em_correcao(db) == []
    assert {m.competencia: m.devolucoes for m in servicos.historico_da_loja(db, norte.id)}[MES_SOLICITAR] == 1

    # depois de aprovada, não volta mais pelo portal
    interno.aprovar_solicitacao(db, reenviada.id, "Equipe")
    with pytest.raises(TransicaoInvalida, match="aprovação"):
        interno.devolver_solicitacao(db, reenviada.id, "Equipe", "Tarde demais.")


@pytest.mark.parametrize("motivo", ["", "   ", None, "x" * 301])
def test_devolucao_exige_motivo_curto(db, lojas, motivo):
    enviada = servicos.obter_solicitacao(db, lojas["norte"].id, MES_SOLICITAR)
    with pytest.raises(DadoInvalido, match="otivo"):
        interno.devolver_solicitacao(db, enviada.id, "Equipe", motivo)
    db.expire_all()
    assert servicos.obter_solicitacao(db, lojas["norte"].id, MES_SOLICITAR).status == "enviada"


def test_mes_travado_explica_como_corrigir(db, lojas, funcionario):
    norte = lojas["norte"]
    aline = funcionario("norte", "Aline Cardoso Freitas")
    assert servicos.obter_solicitacao(db, norte.id, MES_SOLICITAR).status == "enviada"
    with pytest.raises(MesTravado, match="devolver a solicitação para correção"):
        servicos.salvar_lancamento(db, norte.id, aline.id, MES_SOLICITAR, 1, 1, 1, "Renato Prado")
    assert servicos.obter_solicitacao(db, norte.id, "2026-10").status == "aprovada"
    with pytest.raises(MesTravado, match="fale com o time interno"):
        servicos.salvar_lancamento(db, norte.id, aline.id, "2026-10", 1, 1, 1, "Renato Prado")


# ------------------------------------------------------------------ aviso à diretoria (decisão de 15/12/2026)
def test_ajuste_no_aprovado_vira_aviso_a_diretoria(db, lojas):
    ajustes = interno.ajustes_no_aprovado(db)  # o do seed: R$ 8,00 a menos para o Lucas, num mês da Serra
    assert [(a.item.nome, a.diferenca, a.solicitacao.loja_id) for a in ajustes] == [
        ("Lucas Tavares Bueno", Decimal("-8.00"), lojas["serra"].id)]
    assert "garantia" in ajustes[0].solicitacao.obs_interna

    enviada = servicos.obter_solicitacao(db, lojas["norte"].id, MES_SOLICITAR)
    item = next(i for i in enviada.itens if i.valor_estimado > 0)
    interno.aprovar_solicitacao(db, enviada.id, "Equipe", {item.id: item.valor_estimado + Decimal("15")},
                                "Refis da campanha de dezembro.")
    ajustes = interno.ajustes_no_aprovado(db)
    assert len(ajustes) == 2
    novo = ajustes[0]  # a aprovação mais recente vem primeiro
    assert (novo.item.id, novo.diferenca, novo.solicitacao.aprovada_por) == (item.id, Decimal("15.00"), "Equipe")
    assert novo.solicitacao.obs_interna == "Refis da campanha de dezembro."


def test_aprovar_sem_ajuste_nao_gera_aviso(db, lojas):
    enviada = servicos.obter_solicitacao(db, lojas["norte"].id, MES_SOLICITAR)
    interno.aprovar_solicitacao(db, enviada.id, "Equipe")
    assert len(interno.ajustes_no_aprovado(db)) == 1  # só o do seed


def test_linhas_para_o_app_interno(db, lojas, funcionario):
    serra = lojas["serra"]
    aprovada = servicos.obter_solicitacao(db, serra.id, "2026-10")
    assert aprovada.status == "aprovada"

    apuracao = interno.linhas_apuracao(aprovada)
    assert len(apuracao) == len(aprovada.itens)
    assert all(l["origem"] == "portal" and l["competencia"] == "2026-10" for l in apuracao)
    assert sum(l["qtd_dianteira"] + l["qtd_traseira"] for l in apuracao) == sum(
        i.refil_dianteiro + i.refil_traseiro for i in aprovada.itens)
    # passagens vão para a coluna nova apuracoes.qtd_passagens (decisão de 15/12/2026)
    assert sum(l["qtd_passagens (coluna nova)"] for l in apuracao) == sum(i.passagens for i in aprovada.itens) > 0

    infiniti = interno.linhas_infiniti(db, aprovada)
    assert all(len(linha) == len(interno.COLUNAS_INFINITI) == 13 for linha in infiniti)
    com_valor = [i for i in aprovada.itens if i.valor_aprovado > 0]
    assert len(infiniti) == len(com_valor)  # quem tem R$ 0 não entra no arquivo
    assert sum(linha[-1] for linha in infiniti) == aprovada.valor_aprovado
    # dados de pagamento do cadastro atual, como texto e com os zeros à esquerda
    kleber = funcionario("serra", "Kléber Ribas Monteiro")
    linha = next(l for l in infiniti if l[0] == kleber.cpf)
    colunas = dict(zip(interno.COLUNAS_INFINITI, linha))
    assert (colunas["CODIGO_BANCO"], colunas["AGENCIA"], colunas["CONTA"], colunas["DIGITO_CONTA"]) == (
        "104", "0452", "00079934", "1")
