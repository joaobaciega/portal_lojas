"""Mesma pessoa (CPF) em mais de uma loja com dados de pagamento diferentes: vale o informado por último (decisão de
15/12/2026).

O seed tem o caso: Ricardo Mendes Barros, gerente do Centro e do Norte, trocou a chave PIX só no Norte. O cadastro de
cada loja continua só dela (uma loja não mexe na outra); quem resolve é o lado interno, ao montar o pagamento — como
`premiados` do app interno, que guarda um só PIX ou conta por CPF.
"""
from conftest import MES_SOLICITAR
from portal import interno, servicos
from test_avisos import dados_de

EMAIL_DO_NORTE = "ricardo.barros@example.com"


def colunas_do_infiniti(db, solicitacao, cpf) -> dict:
    linha = next(l for l in interno.linhas_infiniti(db, solicitacao) if l[0] == cpf)
    return dict(zip(interno.COLUNAS_INFINITI, linha))


def test_seed_tem_o_ricardo_com_pix_diferente_nas_duas_lojas(db, funcionario):
    centro, norte = funcionario("centro", "Ricardo Mendes Barros"), funcionario("norte", "Ricardo Mendes Barros")
    assert centro.cpf == norte.cpf
    assert (centro.tipo_chave_pix, centro.chave_pix) == ("cpf", centro.cpf)
    assert (norte.tipo_chave_pix, norte.chave_pix) == ("email", EMAIL_DO_NORTE)
    [divergencia] = interno.divergencias_de_pagamento(db)
    assert (divergencia.vale.funcionario.id, divergencia.vale.quem) == (norte.id, "Renato Prado")
    assert [p.funcionario.id for p in divergencia.outros] == [centro.id]
    assert divergencia.outros[0].quem is None  # o do Centro é o da carga inicial, sem aviso


def test_infiniti_usa_o_mais_recente_tambem_na_solicitacao_da_outra_loja(db, lojas, funcionario):
    ricardo_centro = funcionario("centro", "Ricardo Mendes Barros")
    outubro_centro = servicos.obter_solicitacao(db, lojas["centro"].id, "2026-10")
    assert outubro_centro.status == "enviada" and ricardo_centro.id in {i.funcionario_id for i in outubro_centro.itens}
    colunas = colunas_do_infiniti(db, outubro_centro, ricardo_centro.cpf)
    assert (colunas["TIPO_CHAVE_PIX"], colunas["CHAVE_PIX"]) == ("email", EMAIL_DO_NORTE)
    assert (colunas["CPF_CNPJ"], colunas["NOME"]) == (ricardo_centro.cpf, ricardo_centro.nome)
    # a loja Centro continua vendo o que ela cadastrou
    assert servicos.obter_funcionario(db, lojas["centro"].id, ricardo_centro.id).tipo_chave_pix == "cpf"


def test_quando_o_centro_informa_depois_passa_a_valer_o_do_centro(db, lojas, funcionario):
    ricardo_centro = funcionario("centro", "Ricardo Mendes Barros")
    servicos.alterar_funcionario(db, lojas["centro"].id, ricardo_centro.id, dados_de(
        ricardo_centro, tipo_chave_pix="telefone", chave_pix="(11) 98888-7777"), "Marina Couto")
    novembro_norte = servicos.obter_solicitacao(db, lojas["norte"].id, MES_SOLICITAR)
    assert novembro_norte.status == "enviada"
    colunas = colunas_do_infiniti(db, novembro_norte, ricardo_centro.cpf)
    assert (colunas["TIPO_CHAVE_PIX"], colunas["CHAVE_PIX"]) == ("telefone", "11988887777")
    [divergencia] = interno.divergencias_de_pagamento(db)
    assert (divergencia.vale.funcionario.id, divergencia.vale.quem) == (ricardo_centro.id, "Marina Couto")


def test_mudar_so_o_email_nao_conta_como_dado_de_pagamento_novo(db, lojas, funcionario):
    ricardo_centro = funcionario("centro", "Ricardo Mendes Barros")
    servicos.alterar_funcionario(db, lojas["centro"].id, ricardo_centro.id, dados_de(
        ricardo_centro, email="ricardo.mb@example.com"), "Marina Couto")
    [divergencia] = interno.divergencias_de_pagamento(db)
    assert divergencia.vale.funcionario.loja_id == lojas["norte"].id


def test_dados_iguais_nas_duas_lojas_nao_sao_divergencia(db, lojas, funcionario):
    ricardo_centro = funcionario("centro", "Ricardo Mendes Barros")
    servicos.alterar_funcionario(db, lojas["centro"].id, ricardo_centro.id, dados_de(
        ricardo_centro, tipo_chave_pix="email", chave_pix=EMAIL_DO_NORTE), "Marina Couto")
    assert interno.divergencias_de_pagamento(db) == []
