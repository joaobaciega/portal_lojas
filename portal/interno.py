"""Simulação do lado do app interno: o que chega do portal e as ações de aprovar, devolver para correção e marcar
como paga, mais o aviso à diretoria quando o aprovado fica diferente do estimado.

No app de verdade nada disto fica no portal: é o app interno de Controle de Verbas que recebe as
solicitações e os avisos (ver INTEGRACAO.md). Aqui serve para demonstrar o ciclo completo. Estas funções
enxergam todas as lojas e só são chamadas pela tela "Visão interna", que exige o login do time interno.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import joinedload, selectinload

from portal.erros import DadoInvalido, NaoEncontrado, TransicaoInvalida
from portal.modelos import CENTAVO, Aviso, AvisoCampo, Devolucao, Funcionario, Loja, Solicitacao, SolicitacaoItem
from portal.servicos import CAMPOS_BANCO, CAMPOS_PIX, pagamento_ok
from portal.texto import limpar_espacos, normalizar_nome

ZERO = Decimal("0.00")
CAMPOS_PAGAMENTO = (*CAMPOS_PIX, *CAMPOS_BANCO)
# As 13 colunas da aba "Conta Corrente" do arquivo do Infiniti (verbas/servicos/infiniti.py, COLUNAS)
COLUNAS_INFINITI = ["CPF_CNPJ", "NOME", "EMAIL", "CNPJ_EMPRESA", "CODIGO_BANCO", "TIPO_CONTA", "AGENCIA",
                    "DIGITO_AGENCIA", "CONTA", "DIGITO_CONTA", "TIPO_CHAVE_PIX", "CHAVE_PIX", "VALOR"]


def listar_lojas(db) -> list[Loja]:
    return list(db.scalars(select(Loja).order_by(Loja.nome)))


def avisos_recentes(db, loja_id: int | None = None, limite: int = 100) -> list[Aviso]:
    """Já com os campos, o funcionário e a loja de cada aviso: duas consultas, com 5 ou com 500 avisos."""
    consulta = (select(Aviso).options(selectinload(Aviso.campos), joinedload(Aviso.funcionario), joinedload(Aviso.loja))
                .order_by(Aviso.quando.desc(), Aviso.id.desc()).limit(limite))
    if loja_id is not None:
        consulta = consulta.where(Aviso.loja_id == loja_id)
    return list(db.scalars(consulta))


def pagamento_alterado_desde(db, loja_id: int, desde: datetime, funcionario_ids) -> list[str]:
    """Nomes (de hoje) de quem, entre `funcionario_ids`, teve dado de pagamento mudado pela loja a partir de `desde`.
    Uma consulta só: antes eram os 200 avisos mais recentes da loja, lidos um a um."""
    funcionario_ids = list(funcionario_ids)
    if not funcionario_ids:
        return []
    consulta = (select(Funcionario.nome).join(Aviso, Aviso.funcionario_id == Funcionario.id)
                .where(Aviso.loja_id == loja_id, Aviso.quando >= desde, Aviso.funcionario_id.in_(funcionario_ids),
                       Aviso.campos.any(AvisoCampo.campo.in_(CAMPOS_PAGAMENTO)))
                .distinct())
    return sorted(db.scalars(consulta))


# =================================================================== solicitações
def solicitacoes(db, status: tuple[str, ...] = ("enviada", "aprovada", "paga")) -> list[Solicitacao]:
    """Rascunho não aparece: ainda não chegou ao time interno (ou voltou para a loja corrigir). Já com a loja, o grupo
    e as devoluções de cada uma."""
    consulta = (select(Solicitacao).where(Solicitacao.status.in_(status))
                .options(joinedload(Solicitacao.loja).joinedload(Loja.grupo), selectinload(Solicitacao.devolucoes)))
    ordem = {"enviada": 0, "aprovada": 1, "paga": 2}
    return sorted(db.scalars(consulta), key=lambda s: (ordem.get(s.status, 9), s.competencia, normalizar_nome(s.loja.nome)))


def obter_solicitacao(db, solicitacao_id: int) -> Solicitacao:
    solicitacao = db.get(Solicitacao, solicitacao_id)
    if solicitacao is None or (solicitacao.status == "rascunho" and not solicitacao.devolucoes):
        raise NaoEncontrado("Solicitação não encontrada.")
    if solicitacao.status == "rascunho":
        raise TransicaoInvalida("Esta solicitação foi devolvida para a loja corrigir. Ela volta para cá quando a "
                                "loja reenviar.")
    return solicitacao


def aprovar_solicitacao(db, solicitacao_id: int, quem: str, valores: dict[int, Decimal] | None = None,
                        observacao: str | None = None) -> Solicitacao:
    """enviada → aprovada. valores: {id do item: valor aprovado}; o que faltar fica igual ao estimado.
    Ajuste em relação ao estimado exige observação (a loja vê no histórico, e a diretoria recebe o aviso)."""
    solicitacao = obter_solicitacao(db, solicitacao_id)
    if solicitacao.status != "enviada":
        raise TransicaoInvalida(f"Só solicitação enviada pode ser aprovada (esta está {solicitacao.status}).")
    valores = valores or {}
    total, ajustou = ZERO, False
    for item in solicitacao.itens:
        valor = Decimal(str(valores.get(item.id, item.valor_estimado))).quantize(CENTAVO)
        if valor < 0:
            raise DadoInvalido("O valor aprovado não pode ser negativo.")
        ajustou = ajustou or valor != item.valor_estimado
        item.valor_aprovado = valor
        total += valor
    observacao = limpar_espacos(observacao)[:300] or None
    if ajustou and not observacao:
        db.rollback()
        raise DadoInvalido("O aprovado ficou diferente do estimado: escreva o motivo do ajuste (a loja vê).")
    solicitacao.valor_aprovado, solicitacao.obs_interna = total, observacao
    solicitacao.status, solicitacao.aprovada_em, solicitacao.aprovada_por = "aprovada", datetime.now(), limpar_espacos(quem)
    db.commit()
    return solicitacao


def devolver_solicitacao(db, solicitacao_id: int, quem: str, motivo: str) -> Solicitacao:
    """enviada → rascunho (decisão de 15/12/2026: correção depois do envio). O time interno devolve para a loja
    corrigir, com motivo, que a loja vê. O envio desfeito fica guardado em `devolucoes`; as vendas do mês destravam;
    a loja corrige e envia de novo. Depois da aprovação, a correção segue pelo app interno."""
    solicitacao = obter_solicitacao(db, solicitacao_id)
    if solicitacao.status != "enviada":
        raise TransicaoInvalida(f"Só solicitação enviada pode ser devolvida (esta está {solicitacao.status}). "
                                "Depois da aprovação, a correção segue pelo app interno (estorno ou complemento).")
    motivo = limpar_espacos(motivo)
    if not motivo:
        raise DadoInvalido("Escreva o motivo da devolução: é por ele que a loja sabe o que corrigir.")
    if len(motivo) > 300:
        raise DadoInvalido("Motivo muito longo: use no máximo 300 caracteres.")
    solicitacao.devolucoes.append(Devolucao(
        quem=limpar_espacos(quem), quando=datetime.now(), motivo=motivo, enviada_em=solicitacao.enviada_em,
        enviada_por=solicitacao.enviada_por, valor_estimado=solicitacao.valor_estimado))
    solicitacao.itens = []  # o retrato do envio sai; o rascunho volta a ser calculado com as vendas lançadas
    solicitacao.status, solicitacao.valor_estimado = "rascunho", None
    solicitacao.enviada_em = solicitacao.enviada_por = None
    db.commit()
    return solicitacao


def em_correcao(db) -> list[Solicitacao]:
    """Devolvidas que a loja ainda não reenviou, da devolução mais recente para a mais antiga."""
    consulta = (select(Solicitacao).where(Solicitacao.status == "rascunho", Solicitacao.devolucoes.any())
                .options(joinedload(Solicitacao.loja), selectinload(Solicitacao.devolucoes)))
    return sorted(db.scalars(consulta), key=lambda s: s.ultima_devolucao.quando, reverse=True)


def marcar_paga(db, solicitacao_id: int, quem: str) -> Solicitacao:
    """aprovada → paga (no app interno: confirmar o envio do arquivo do Infiniti)."""
    solicitacao = obter_solicitacao(db, solicitacao_id)
    if solicitacao.status != "aprovada":
        raise TransicaoInvalida(f"Só solicitação aprovada pode ser marcada como paga (esta está {solicitacao.status}).")
    solicitacao.valor_pago = solicitacao.valor_aprovado
    solicitacao.status, solicitacao.paga_em, solicitacao.paga_por = "paga", datetime.now(), limpar_espacos(quem)
    db.commit()
    return solicitacao


# =================================================================== aviso à diretoria
@dataclass
class Ajuste:
    """Uma pessoa com aprovado diferente do estimado pela loja."""
    solicitacao: Solicitacao
    item: SolicitacaoItem

    @property
    def diferenca(self) -> Decimal:
        return self.item.valor_aprovado - self.item.valor_estimado


def ajustes_no_aprovado(db) -> list[Ajuste]:
    """Cada pessoa aprovada com valor diferente do estimado, da aprovação mais recente para a mais antiga. É o aviso à
    diretoria (decisão de 15/12/2026); no app de verdade, uma mensagem a cada aprovação com ajuste."""
    consulta = (select(SolicitacaoItem, Solicitacao)
                .join(Solicitacao, SolicitacaoItem.solicitacao_id == Solicitacao.id)
                .where(Solicitacao.status.in_(("aprovada", "paga")), SolicitacaoItem.valor_aprovado.is_not(None))
                .options(joinedload(Solicitacao.loja)))
    ajustes = [Ajuste(s, i) for i, s in db.execute(consulta) if i.valor_aprovado != i.valor_estimado]
    return sorted(ajustes, key=lambda a: (a.solicitacao.aprovada_em or datetime.min, a.solicitacao.id, -a.item.id),
                  reverse=True)


# =================================================================== dados de pagamento: vale o mais recente
def dados_de_pagamento(funcionario: Funcionario) -> tuple:
    return tuple(getattr(funcionario, campo) for campo in CAMPOS_PAGAMENTO)


@dataclass
class PagamentoInformado:
    """Os dados de pagamento de um cadastro (pessoa × loja) e quando a loja os informou pela última vez."""
    funcionario: Funcionario
    quando: datetime
    quem: str | None  # None: o dado veio da carga inicial do portal, sem aviso

    @property
    def dados(self) -> tuple:
        return dados_de_pagamento(self.funcionario)


@dataclass
class Divergencia:
    """A mesma pessoa (CPF) com dados de pagamento diferentes em mais de uma loja."""
    vale: PagamentoInformado  # o informado por último: é o que vai para o Infiniti
    outros: list[PagamentoInformado] = field(default_factory=list)


def _pagamentos_informados(db, cpfs) -> dict[str, list[PagamentoInformado]]:
    """Para cada CPF, os cadastros com dados de pagamento completos, do informado por último para o mais antigo.
    "Informado" = o último aviso que mexeu em PIX ou conta; sem aviso, a data do cadastro."""
    cpfs = [c for c in set(cpfs) if c]
    if not cpfs:
        return {}
    cadastros = [f for f in db.scalars(select(Funcionario).where(Funcionario.cpf.in_(cpfs))
                                       .options(joinedload(Funcionario.loja))) if pagamento_ok(f)]
    ultimo_aviso: dict[int, Aviso] = {}
    if cadastros:
        avisos = db.scalars(select(Aviso).where(Aviso.funcionario_id.in_([f.id for f in cadastros]),
                                                Aviso.campos.any(AvisoCampo.campo.in_(CAMPOS_PAGAMENTO)))
                            .order_by(Aviso.quando, Aviso.id))
        for aviso in avisos:
            ultimo_aviso[aviso.funcionario_id] = aviso  # o último da ordem é o mais recente
    por_cpf: dict[str, list[PagamentoInformado]] = defaultdict(list)
    for f in cadastros:
        aviso = ultimo_aviso.get(f.id)
        por_cpf[f.cpf].append(PagamentoInformado(f, aviso.quando if aviso else f.criado_em, aviso.quem if aviso else None))
    for lista in por_cpf.values():
        lista.sort(key=lambda p: (p.quando, p.funcionario.id), reverse=True)
    return dict(por_cpf)


def pagamentos_da_solicitacao(db, solicitacao: Solicitacao) -> dict[str, PagamentoInformado]:
    """CPF → o dado de pagamento que vale para cada pessoa da solicitação: o informado por último entre as lojas onde
    ela está cadastrada (decisão de 15/12/2026; no app interno, `premiados` fica com o último informado)."""
    informados = _pagamentos_informados(db, [i.cpf for i in solicitacao.itens])
    return {cpf: lista[0] for cpf, lista in informados.items()}


def divergencias_de_pagamento(db) -> list[Divergencia]:
    """CPFs cadastrados em mais de uma loja com dados de pagamento diferentes, da divergência mais recente para a
    mais antiga."""
    repetidos = db.scalars(select(Funcionario.cpf).where(Funcionario.cpf.is_not(None))  # sem CPF não é "a mesma pessoa"
                           .group_by(Funcionario.cpf).having(func.count(Funcionario.id) > 1))
    saida = []
    for informados in _pagamentos_informados(db, list(repetidos)).values():
        if len({p.dados for p in informados}) > 1:
            saida.append(Divergencia(informados[0], [p for p in informados[1:] if p.dados != informados[0].dados]))
    return sorted(saida, key=lambda d: d.vale.quando, reverse=True)


# =================================================================== o que iria para o app interno
def linhas_apuracao(solicitacao: Solicitacao) -> list[dict]:
    """Como cada item entraria em `apuracoes` do app interno (uma linha por vínculo e mês)."""
    return [{
        "competencia": solicitacao.competencia,
        "cpf (premiados.cpf)": item.cpf,
        "nome (premiados.nome)": item.nome,
        "cargo (vinculos → cargos.nome)": item.cargo,
        "qtd_dianteira": item.refil_dianteiro,
        "qtd_traseira": item.refil_traseiro,
        "qtd_refil": 0,
        "qtd_passagens (coluna nova)": item.passagens,
        "origem": "portal",
    } for item in solicitacao.itens]


def linhas_infiniti(db, solicitacao: Solicitacao) -> list[list]:
    """As linhas do arquivo do Infiniti: uma por CPF, só quem tem valor. CPF, nome e e-mail do cadastro da loja;
    dados de pagamento: o informado por último entre as lojas da pessoa. Usa o aprovado; antes da aprovação, o
    estimado."""
    vigentes = pagamentos_da_solicitacao(db, solicitacao)
    cadastros = {f.id: f for f in db.scalars(select(Funcionario).where(
        Funcionario.id.in_([i.funcionario_id for i in solicitacao.itens])))}  # uma consulta para todos
    linhas = []
    for item in solicitacao.itens:
        valor = item.valor_aprovado if item.valor_aprovado is not None else item.valor_estimado
        if valor <= 0:
            continue
        proprio = cadastros[item.funcionario_id]
        pagamento = vigentes[item.cpf].funcionario if item.cpf in vigentes else proprio
        linhas.append([proprio.cpf, proprio.nome, proprio.email, None,
                       *(getattr(pagamento, campo) for campo in (*CAMPOS_BANCO, *CAMPOS_PIX)), valor])
    return sorted(linhas, key=lambda linha: normalizar_nome(linha[1]))
