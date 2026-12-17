"""(c) Alterar o PIX de um funcionário gera um aviso com o antes e o depois — e os demais avisos de cadastro.

A loja tem a palavra final: a alteração vale na hora, e o aviso registra o que mudou, quem mudou e quando.
"""
from datetime import datetime

import pytest

from portal import interno, servicos
from portal.erros import DadoInvalido, TransicaoInvalida
from portal.servicos import DadosFuncionario


def dados_de(f, **mudancas) -> DadosFuncionario:
    """O formulário preenchido com os dados atuais do funcionário, mais as mudanças."""
    forma = "pix" if f.chave_pix else "conta"
    base = dict(nome=f.nome, cpf=f.cpf, cargo=f.cargo, email=f.email or "", forma_pagamento=forma,
                tipo_chave_pix=f.tipo_chave_pix, chave_pix=f.chave_pix or "", codigo_banco=f.codigo_banco or "",
                tipo_conta=f.tipo_conta, agencia=f.agencia or "", digito_agencia=f.digito_agencia or "",
                conta=f.conta or "", digito_conta=f.digito_conta or "")
    return DadosFuncionario(**{**base, **mudancas})


def campos(aviso) -> dict[str, tuple]:
    return {c.campo: (c.antes, c.depois) for c in aviso.campos}


def test_alterar_pix_gera_aviso_com_antes_e_depois(db, lojas, funcionario):
    ana = funcionario("centro", "Ana Paula Ribeiro")
    assert ana.tipo_chave_pix == "telefone"
    telefone_antes = ana.chave_pix
    inicio = datetime.now()

    aviso = servicos.alterar_funcionario(db, lojas["centro"].id, ana.id, dados_de(
        ana, tipo_chave_pix="email", chave_pix="Ana.Ribeiro@Example.com"), "Marina Couto")

    assert aviso is not None and aviso.acao == "alteracao"
    assert campos(aviso) == {"tipo_chave_pix": ("telefone", "email"),
                             "chave_pix": (telefone_antes, "ana.ribeiro@example.com")}
    assert aviso.quem == "Marina Couto"
    assert inicio <= aviso.quando <= datetime.now()
    assert (aviso.loja_id, aviso.funcionario_id) == (lojas["centro"].id, ana.id)
    # vale na hora: o cadastro já tem a chave nova
    db.expire_all()
    atual = servicos.obter_funcionario(db, lojas["centro"].id, ana.id)
    assert (atual.tipo_chave_pix, atual.chave_pix) == ("email", "ana.ribeiro@example.com")
    # a loja vê o aviso; o time interno recebe; a outra loja não vê
    assert aviso.id in {a.id for a in servicos.avisos_da_loja(db, lojas["centro"].id)}
    assert aviso.id in {a.id for a in interno.avisos_recentes(db)}
    assert aviso.id not in {a.id for a in servicos.avisos_da_loja(db, lojas["norte"].id)}


def test_trocar_so_a_chave_registra_so_a_chave(db, lojas, funcionario):
    ana = funcionario("centro", "Ana Paula Ribeiro")
    antes = ana.chave_pix
    aviso = servicos.alterar_funcionario(db, lojas["centro"].id, ana.id,
                                         dados_de(ana, chave_pix="(11) 91234-5678"), "Marina Couto")
    assert campos(aviso) == {"chave_pix": (antes, "11912345678")}


def test_sem_mudanca_nao_grava_aviso(db, lojas, funcionario):
    ana = funcionario("centro", "Ana Paula Ribeiro")
    antes = len(servicos.avisos_da_loja(db, lojas["centro"].id, limite=1000))
    assert servicos.alterar_funcionario(db, lojas["centro"].id, ana.id, dados_de(ana), "Marina Couto") is None
    assert len(servicos.avisos_da_loja(db, lojas["centro"].id, limite=1000)) == antes


def test_trocar_pix_por_conta_registra_os_dois_lados(db, lojas, funcionario):
    ana = funcionario("centro", "Ana Paula Ribeiro")
    aviso = servicos.alterar_funcionario(db, lojas["centro"].id, ana.id, dados_de(
        ana, forma_pagamento="conta", codigo_banco="77", tipo_conta="CC", agencia="0001",
        conta="0012345", digito_conta="6"), "Marina Couto")
    mudou = campos(aviso)
    assert mudou["tipo_chave_pix"] == ("telefone", None) and mudou["chave_pix"][1] is None
    # texto com zeros à esquerda, como o Infiniti aceita (banco 077, agência 0001, conta 0012345)
    assert mudou["codigo_banco"] == (None, "077")
    assert mudou["tipo_conta"] == (None, "CC")
    assert mudou["agencia"] == (None, "0001")
    assert mudou["conta"] == (None, "0012345")
    assert mudou["digito_conta"] == (None, "6")


@pytest.mark.parametrize("tipo, gravado", [("CC", "CC"), ("PP", "PP"), ("PG", "PG"), ("pg", "PG")])
def test_tipo_de_conta_com_os_codigos_do_infiniti(db, lojas, funcionario, tipo, gravado):
    """Decisão de 15/12/2026: TIPO_CONTA do Infiniti aceita CC, PP e PG; o portal grava o código."""
    ana = funcionario("centro", "Ana Paula Ribeiro")
    servicos.alterar_funcionario(db, lojas["centro"].id, ana.id, dados_de(
        ana, forma_pagamento="conta", codigo_banco="341", tipo_conta=tipo, agencia="1234", conta="56789",
        digito_conta="0"), "Marina Couto")
    db.expire_all()
    ana = servicos.obter_funcionario(db, lojas["centro"].id, ana.id)
    assert ana.tipo_conta == gravado
    assert servicos.descrever_pagamento(ana).startswith(f"Conta {servicos.ROTULOS_CONTA[gravado]} ({gravado})")


@pytest.mark.parametrize("tipo", ["corrente", "poupanca", "CX", "", None])
def test_tipo_de_conta_fora_dos_codigos_e_recusado(db, lojas, funcionario, tipo):
    ana = funcionario("centro", "Ana Paula Ribeiro")
    with pytest.raises(DadoInvalido, match="CC .*PP .*PG "):
        servicos.alterar_funcionario(db, lojas["centro"].id, ana.id, dados_de(
            ana, forma_pagamento="conta", codigo_banco="341", tipo_conta=tipo, agencia="1234", conta="56789",
            digito_conta="0"), "Marina Couto")


def test_cadastro_gera_aviso_com_todos_os_campos(db, lojas):
    novo = servicos.cadastrar_funcionario(db, lojas["centro"].id, DadosFuncionario(
        nome="Rafael Moreira Lins", cpf="123.456.789-09", cargo="consultor", forma_pagamento="pix",
        tipo_chave_pix="telefone", chave_pix="(11) 97777-1234"), "Marina Couto")
    aviso = next(a for a in servicos.avisos_da_loja(db, lojas["centro"].id) if a.funcionario_id == novo.id)
    assert (aviso.acao, aviso.quem) == ("cadastro", "Marina Couto")
    assert campos(aviso) == {"nome": (None, "Rafael Moreira Lins"), "cpf": (None, "12345678909"),
                             "cargo": (None, "Consultor"), "tipo_chave_pix": (None, "telefone"),
                             "chave_pix": (None, "11977771234")}


def test_desativar_e_reativar_geram_aviso(db, lojas, funcionario):
    bruno = funcionario("centro", "Bruno Henrique Lopes")
    desativou = servicos.desativar_funcionario(db, lojas["centro"].id, bruno.id, "Marina Couto")
    assert (desativou.acao, campos(desativou)) == ("desativacao", {"ativo": ("ativo", "inativo")})
    assert bruno.id not in {f.id for f in servicos.listar_funcionarios(db, lojas["centro"].id)}
    with pytest.raises(TransicaoInvalida):
        servicos.desativar_funcionario(db, lojas["centro"].id, bruno.id, "Marina Couto")
    reativou = servicos.reativar_funcionario(db, lojas["centro"].id, bruno.id, "Marina Couto")
    assert (reativou.acao, campos(reativou)) == ("reativacao", {"ativo": ("inativo", "ativo")})


@pytest.mark.parametrize("mudancas, mensagem", [
    ({"tipo_chave_pix": "cpf", "chave_pix": "529.982.247-25"}, "CPF do próprio funcionário"),
    ({"tipo_chave_pix": "telefone", "chave_pix": "1234"}, "10 ou 11 dígitos"),
    ({"tipo_chave_pix": "email", "chave_pix": "sem-arroba"}, "e-mail inválida"),
    ({"cpf": "111.111.111-11"}, "CPF inválido"),
    ({"nome": "Ana"}, "nome completo"),
    ({"cargo": "Diretor"}, "cargos da loja"),
])
def test_dado_invalido_nao_muda_nada_nem_gera_aviso(db, lojas, funcionario, mudancas, mensagem):
    ana = funcionario("centro", "Ana Paula Ribeiro")
    antes = (ana.nome, ana.cpf, ana.cargo, ana.tipo_chave_pix, ana.chave_pix)
    avisos = len(servicos.avisos_da_loja(db, lojas["centro"].id, limite=1000))
    with pytest.raises(DadoInvalido, match=mensagem):
        servicos.alterar_funcionario(db, lojas["centro"].id, ana.id, dados_de(ana, **mudancas), "Marina Couto")
    db.expire_all()
    ana = servicos.obter_funcionario(db, lojas["centro"].id, ana.id)
    assert (ana.nome, ana.cpf, ana.cargo, ana.tipo_chave_pix, ana.chave_pix) == antes
    assert len(servicos.avisos_da_loja(db, lojas["centro"].id, limite=1000)) == avisos


def test_alteracao_exige_quem(db, lojas, funcionario):
    ana = funcionario("centro", "Ana Paula Ribeiro")
    with pytest.raises(DadoInvalido, match="quem"):
        servicos.alterar_funcionario(db, lojas["centro"].id, ana.id, dados_de(ana, email="x@example.com"), "  ")
