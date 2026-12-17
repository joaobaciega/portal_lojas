"""Cashback estimado por funcionário. Puro: não conhece banco nem tela.

É a mesma regra do motor do app interno (verbas/dominio/calculo.py), copiada para o portal não importar
nada de lá: loja × cargo × produto, com valor por unidade sobre as vendas próprias ou sobre a soma das
vendas de outros cargos da loja. "refil" quer dizer qualquer refil (dianteiro + traseiro).
O valor que vale é o que o app interno calcular na aprovação; aqui é estimativa.
"""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from portal.texto import brl, normalizar_nome

CENTAVO = Decimal("0.01")
PRODUTOS = ("dianteira", "traseira", "refil")
BASES = ("proprias", "soma_cargos")


@dataclass(frozen=True)
class RegraCalc:
    regra_id: int | None
    cargo: str
    produto: str  # dianteira | traseira | refil
    valor: Decimal
    base: str  # proprias | soma_cargos
    cargos_base: frozenset[str] = frozenset()


@dataclass(frozen=True)
class VendaCalc:
    funcionario_id: int
    cargo: str
    dianteira: int = 0
    traseira: int = 0
    refil: int = 0  # o portal não usa (a loja informa dianteiro e traseiro); existe para casar com o app interno


@dataclass(frozen=True)
class ItemCalc:
    funcionario_id: int
    regra_id: int | None
    cargo: str
    produto: str
    base: str
    cargos_base: frozenset[str]
    quantidade: int
    valor_unitario: Decimal
    valor: Decimal

    def explicar(self) -> str:
        """'dianteira: 12 × R$ 10,00 = R$ 120,00' ou com '(soma dos Consultores)'."""
        origem = f" (soma: {', '.join(sorted(self.cargos_base))})" if self.base == "soma_cargos" else ""
        return f"{self.produto}: {self.quantidade}{origem} × {brl(self.valor_unitario)} = {brl(self.valor)}"


def _quantidade(venda: VendaCalc, produto: str) -> int:
    if produto == "dianteira":
        return venda.dianteira
    if produto == "traseira":
        return venda.traseira
    return venda.dianteira + venda.traseira + venda.refil


def calcular(regras: list[RegraCalc], vendas: list[VendaCalc]) -> list[ItemCalc]:
    """Aplica as regras de UMA loja às vendas dessa loja no mês."""
    itens: list[ItemCalc] = []
    for regra in regras:
        if regra.produto not in PRODUTOS or regra.base not in BASES:
            raise ValueError(f"Regra inválida: produto={regra.produto!r} base={regra.base!r}")
        cargo_regra = normalizar_nome(regra.cargo)
        soma = 0
        if regra.base == "soma_cargos":
            cargos_base = {normalizar_nome(c) for c in regra.cargos_base}
            soma = sum(_quantidade(v, regra.produto) for v in vendas if normalizar_nome(v.cargo) in cargos_base)
        for venda in vendas:
            if normalizar_nome(venda.cargo) != cargo_regra:
                continue
            quantidade = soma if regra.base == "soma_cargos" else _quantidade(venda, regra.produto)
            valor = (Decimal(quantidade) * regra.valor).quantize(CENTAVO)
            if valor == 0:
                continue
            itens.append(ItemCalc(venda.funcionario_id, regra.regra_id, venda.cargo.strip(), regra.produto, regra.base,
                                  regra.cargos_base, quantidade, regra.valor, valor))
    return itens


def total_por_funcionario(itens: list[ItemCalc]) -> dict[int, Decimal]:
    totais: dict[int, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for item in itens:
        totais[item.funcionario_id] += item.valor
    return dict(totais)
