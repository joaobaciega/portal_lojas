"""(b) O cashback estimado bate com casos calculados à mão a partir das regras do seed.

Regras do seed (portal/dados_ficticios.py, REGRAS):
  Grupo Horizonte (Centro e Norte): Consultor R$ 10,00 por refil dianteiro e R$ 5,00 por traseiro, sobre as próprias
  vendas; Gerente R$ 2,50 por dianteiro e R$ 1,25 por traseiro sobre a SOMA dos Consultores; Técnico R$ 2,00 por
  refil (qualquer um), sobre as próprias vendas.
  Grupo Serra Azul: Consultor R$ 12,00 por refil; Vendedor de Peças R$ 8,00; Técnico R$ 4,00; Chefe de Oficina
  R$ 2,00 por refil sobre a SOMA dos Técnicos.
Dezembro/2026 começa sem vendas no seed, então o mês contém só o que o teste lança.
"""
from decimal import Decimal

import pytest

from conftest import MES_ATUAL, MES_SOLICITAR
from portal import calculo, servicos
from portal.modelos import Solicitacao


def lancar(db, loja, funcionario, vendas: dict[str, tuple[int, int, int]]):
    for nome, (passagens, dianteiro, traseiro) in vendas.items():
        servicos.salvar_lancamento(db, loja.id, funcionario(nome).id, MES_ATUAL, passagens, dianteiro, traseiro,
                                   "Teste")


def valores(resumo) -> dict[str, Decimal]:
    return {l.nome: l.valor_estimado for l in resumo.linhas if l.valor_estimado}


def test_centro_regras_do_grupo_horizonte(db, lojas, funcionario):
    loja = lojas["centro"]
    lancar(db, loja, lambda nome: funcionario("centro", nome), {
        "Ana Paula Ribeiro": (40, 12, 4),     # Consultor: 12 × 10,00 + 4 × 5,00 = 140,00
        "Bruno Henrique Lopes": (25, 7, 3),   # Consultor:  7 × 10,00 + 3 × 5,00 =  85,00
        "Jéssica Moura Campos": (0, 3, 2),    # Técnico: (3 + 2) × 2,00 = 10,00
    })
    # Gerente (Ricardo): soma dos Consultores = 19 dianteiros × 2,50 + 7 traseiros × 1,25 = 47,50 + 8,75 = 56,25
    resumo = servicos.resumo_do_mes(db, loja.id, MES_ATUAL)
    assert valores(resumo) == {
        "Ana Paula Ribeiro": Decimal("140.00"),
        "Bruno Henrique Lopes": Decimal("85.00"),
        "Jéssica Moura Campos": Decimal("10.00"),
        "Ricardo Mendes Barros": Decimal("56.25"),
    }
    assert resumo.total_estimado == Decimal("291.25")
    ricardo = next(l for l in resumo.linhas if l.nome == "Ricardo Mendes Barros")
    assert ricardo.como_calculado == ("dianteira: 19 (soma: Consultor) × R$ 2,50 = R$ 47,50 · "
                                      "traseira: 7 (soma: Consultor) × R$ 1,25 = R$ 8,75")


def test_serra_regras_do_grupo_serra_azul(db, lojas, funcionario):
    loja = lojas["serra"]
    lancar(db, loja, lambda nome: funcionario("serra", nome), {
        "Beatriz Fonseca Rangel": (30, 6, 3),  # Consultor: 9 refis × 12,00 = 108,00
        "Hugo Valadares Pires": (0, 4, 1),     # Vendedor de Peças: 5 × 8,00 = 40,00
        "João Pedro Arantes": (0, 2, 1),       # Técnico: 3 × 4,00 = 12,00
        "Lucas Tavares Bueno": (0, 3, 0),      # Técnico: 3 × 4,00 = 12,00
    })
    # Chefe de Oficina (Márcio): soma dos Técnicos = 6 refis × 2,00 = 12,00
    resumo = servicos.resumo_do_mes(db, loja.id, MES_ATUAL)
    assert valores(resumo) == {
        "Beatriz Fonseca Rangel": Decimal("108.00"),
        "Hugo Valadares Pires": Decimal("40.00"),
        "João Pedro Arantes": Decimal("12.00"),
        "Lucas Tavares Bueno": Decimal("12.00"),
        "Márcio Albuquerque Leal": Decimal("12.00"),
    }
    assert resumo.total_estimado == Decimal("184.00")


def test_previa_do_lancamento_usa_o_valor_digitado(db, lojas, funcionario):
    loja = lojas["centro"]
    ana, ricardo = funcionario("centro", "Ana Paula Ribeiro"), funcionario("centro", "Ricardo Mendes Barros")
    assert servicos.estimar_funcionario(db, loja.id, MES_ATUAL, ana.id, 12, 4) == Decimal("140.00")
    servicos.salvar_lancamento(db, loja.id, ana.id, MES_ATUAL, 40, 12, 4, "Teste")
    # o gerente ganha sobre o que os consultores já gravaram: 12 × 2,50 + 4 × 1,25 = 35,00
    assert servicos.estimar_funcionario(db, loja.id, MES_ATUAL, ricardo.id, 0, 0) == Decimal("35.00")
    # na prévia, o valor digitado substitui o gravado (é o acumulado do mês): 20 × 10,00 + 5 × 5,00
    assert servicos.estimar_funcionario(db, loja.id, MES_ATUAL, ana.id, 20, 5) == Decimal("225.00")


def test_quem_nao_tem_venda_nem_regra_fica_em_zero(db, lojas, funcionario):
    loja = lojas["centro"]
    servicos.salvar_lancamento(db, loja.id, funcionario("centro", "Ana Paula Ribeiro").id, MES_ATUAL, 10, 0, 0, "Teste")
    linhas = {l.nome: l for l in servicos.resumo_do_mes(db, loja.id, MES_ATUAL).linhas}
    assert linhas["Ana Paula Ribeiro"].valor_estimado == Decimal("0.00")
    assert linhas["Ana Paula Ribeiro"].como_calculado == "sem venda no mês"
    assert linhas["Camila Teixeira Duarte"].tem_lancamento is False


def test_calculo_puro_bate_com_o_motor_do_app_interno():
    """Mesmo caso do Gerente, direto no motor (portal/calculo.py é cópia de verbas/dominio/calculo.py)."""
    regras = [calculo.RegraCalc(1, "Consultor", "dianteira", Decimal("10.00"), "proprias"),
              calculo.RegraCalc(2, "Gerente", "dianteira", Decimal("2.50"), "soma_cargos", frozenset({"Consultor"})),
              calculo.RegraCalc(3, "Técnico", "refil", Decimal("2.00"), "proprias")]
    vendas = [calculo.VendaCalc(10, "Consultor", 12, 4), calculo.VendaCalc(11, "consultor ", 7, 3),
              calculo.VendaCalc(12, "Gerente", 0, 0), calculo.VendaCalc(13, "Tecnico", 3, 2)]
    totais = calculo.total_por_funcionario(calculo.calcular(regras, vendas))
    assert totais == {10: Decimal("120.00"), 11: Decimal("70.00"), 12: Decimal("47.50"), 13: Decimal("10.00")}


@pytest.mark.parametrize("loja", ["centro", "norte", "serra"])
def test_estimado_gravado_no_envio_bate_com_o_recalculo(db, lojas, loja):
    """O seed grava o retrato de cada mês enviado; recalcular com as regras dá o mesmo valor."""
    for s in db.query(Solicitacao).filter(Solicitacao.loja_id == lojas[loja].id, Solicitacao.status != "rascunho"):
        resumo = servicos.resumo_do_mes(db, lojas[loja].id, s.competencia)
        recalculado = calculo.total_por_funcionario(calculo.calcular(
            servicos._regras_calc(resumo.regras),
            [calculo.VendaCalc(i.funcionario_id, i.cargo, i.refil_dianteiro, i.refil_traseiro) for i in s.itens]))
        assert sum(recalculado.values(), Decimal("0.00")) == s.valor_estimado == resumo.total_estimado
        assert {i.funcionario_id: i.valor_estimado for i in s.itens if i.valor_estimado} == recalculado


def test_mes_a_solicitar_do_centro_tem_estimado(db, lojas):
    resumo = servicos.resumo_do_mes(db, lojas["centro"].id, MES_SOLICITAR)
    assert resumo.status == "rascunho"
    assert resumo.total_estimado == sum((l.valor_estimado for l in resumo.linhas), Decimal("0.00")) > 0
