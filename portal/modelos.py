"""Tabelas do portal (SQLAlchemy 2), num banco próprio (SQLite no protótipo).

Os dados de pagamento do funcionário usam os mesmos nomes e tamanhos de coluna de `premiados` no app
interno (verbas/modelos.py). A correspondência campo a campo está em INTEGRACAO.md.
"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

PRODUTOS = ("dianteira", "traseira", "refil")  # refil = qualquer refil (dianteira + traseira), como no app interno
BASES = ("proprias", "soma_cargos")
STATUS = ("rascunho", "enviada", "aprovada", "paga")
ACOES_AVISO = ("cadastro", "alteracao", "desativacao", "reativacao")
TIPOS_EVENTO = ("lancamento", "exclusao")
CENTAVO = Decimal("0.01")


class Dinheiro(TypeDecorator):
    """Decimal exato. NUMERIC(12,2) no MySQL, como o app interno; texto no SQLite, que não tem decimal."""

    impl = String(20)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "sqlite":
            return dialect.type_descriptor(String(20))
        return dialect.type_descriptor(Numeric(12, 2))

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        valor = Decimal(str(value)).quantize(CENTAVO)
        return str(valor) if dialect.name == "sqlite" else valor

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(str(value)).quantize(CENTAVO)


class Base(DeclarativeBase):
    pass


def _pk() -> Mapped[int]:
    return mapped_column(Integer, primary_key=True, autoincrement=True)


class Grupo(Base):
    """Grupo de lojas (como `grupos` do app interno). A senha do portal é do grupo: todas as lojas dele entram com
    ela, cada uma pelo próprio CNPJ (decisão de 15/12/2026)."""
    __tablename__ = "grupos"
    id: Mapped[int] = _pk()
    nome: Mapped[str] = mapped_column(String(120), unique=True)
    senha_hash: Mapped[str | None] = mapped_column(String(100))  # bcrypt; modelo aprovado: nome do grupo + "00$"


class Loja(Base):
    """Uma loja cliente: entra com o CNPJ dela + a senha do grupo. No app interno é uma linha de `clientes`."""
    __tablename__ = "lojas"
    id: Mapped[int] = _pk()
    cnpj: Mapped[str] = mapped_column(String(14), unique=True)
    razao_social: Mapped[str] = mapped_column(String(200))
    nome: Mapped[str] = mapped_column(String(200))
    cidade: Mapped[str | None] = mapped_column(String(120))
    grupo_id: Mapped[int | None] = mapped_column(ForeignKey("grupos.id"))
    senha_hash: Mapped[str | None] = mapped_column(String(100))  # só para loja sem grupo (`clientes.grupo_id` vazio)
    ativo: Mapped[bool] = mapped_column(default=True)
    grupo: Mapped[Grupo | None] = relationship()


class Carga(Base):
    """Cada carga dos dados reais do app interno (importar_app_interno.py). Banco sem linha aqui = dados fictícios
    do seed: é por esta tabela que o seed se recusa a apagar dados reais e que as telas dizem de onde vêm os dados."""
    __tablename__ = "cargas"
    id: Mapped[int] = _pk()
    origem: Mapped[str] = mapped_column(String(60))
    feita_em: Mapped[datetime] = mapped_column(DateTime)
    resumo: Mapped[str] = mapped_column(String(1000), default="")


class UsuarioInterno(Base):
    """Login da tela "Visão interna (simulação)". No app de verdade esse papel é do app interno."""
    __tablename__ = "usuarios_internos"
    id: Mapped[int] = _pk()
    login: Mapped[str] = mapped_column(String(60), unique=True)
    nome: Mapped[str] = mapped_column(String(120))
    senha_hash: Mapped[str] = mapped_column(String(100))


class Regra(Base):
    """Loja × cargo × produto, como `regras` + `regra_cargos_base` do app interno."""
    __tablename__ = "regras"
    id: Mapped[int] = _pk()
    loja_id: Mapped[int] = mapped_column(ForeignKey("lojas.id"), index=True)
    cargo: Mapped[str] = mapped_column(String(80))
    produto: Mapped[str] = mapped_column(String(20))
    valor: Mapped[Decimal] = mapped_column(Dinheiro())
    base: Mapped[str] = mapped_column(String(20))
    cargos_base: Mapped[str] = mapped_column(String(400), default="")  # "Consultor;Técnico" quando base = soma_cargos
    vigencia_inicio: Mapped[date] = mapped_column(Date)
    vigencia_fim: Mapped[date | None] = mapped_column(Date)

    @property
    def lista_cargos_base(self) -> list[str]:
        return [c.strip() for c in (self.cargos_base or "").split(";") if c.strip()]


class Funcionario(Base):
    """Quem recebe o cashback. No app interno: `premiados` (a pessoa) + `vinculos` (loja × cargo)."""
    __tablename__ = "funcionarios"
    __table_args__ = (UniqueConstraint("loja_id", "cpf"),)
    id: Mapped[int] = _pk()
    loja_id: Mapped[int] = mapped_column(ForeignKey("lojas.id"), index=True)
    nome: Mapped[str] = mapped_column(String(160))
    # Vazio só em quem veio do app interno sem CPF (premiados.cpf vazio): a loja completa ao editar, e sem CPF o
    # cashback não é pago (pagamento_ok). O cadastro feito pela loja sempre exige CPF válido.
    cpf: Mapped[str | None] = mapped_column(String(11))
    cargo: Mapped[str] = mapped_column(String(80))
    email: Mapped[str | None] = mapped_column(String(160))
    tipo_chave_pix: Mapped[str | None] = mapped_column(String(20))
    chave_pix: Mapped[str | None] = mapped_column(String(160))
    codigo_banco: Mapped[str | None] = mapped_column(String(10))
    tipo_conta: Mapped[str | None] = mapped_column(String(20))
    agencia: Mapped[str | None] = mapped_column(String(10))
    digito_agencia: Mapped[str | None] = mapped_column(String(2))
    conta: Mapped[str | None] = mapped_column(String(20))
    digito_conta: Mapped[str | None] = mapped_column(String(2))
    ativo: Mapped[bool] = mapped_column(default=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime)
    loja: Mapped[Loja] = relationship()


class AvisoCampo(Base):
    __tablename__ = "avisos_cadastro_campos"
    id: Mapped[int] = _pk()
    aviso_id: Mapped[int] = mapped_column(ForeignKey("avisos_cadastro.id"), index=True)
    campo: Mapped[str] = mapped_column(String(40))
    antes: Mapped[str | None] = mapped_column(String(200))
    depois: Mapped[str | None] = mapped_column(String(200))


class Aviso(Base):
    """Aviso de alteração de cadastro: o que mudou (antes → depois), quem mudou e quando.
    A alteração já vale quando o aviso é gravado: a loja tem a palavra final."""
    __tablename__ = "avisos_cadastro"
    id: Mapped[int] = _pk()
    loja_id: Mapped[int] = mapped_column(ForeignKey("lojas.id"), index=True)
    funcionario_id: Mapped[int] = mapped_column(ForeignKey("funcionarios.id"), index=True)
    acao: Mapped[str] = mapped_column(String(20))  # cadastro | alteracao | desativacao | reativacao
    quem: Mapped[str] = mapped_column(String(120))
    quando: Mapped[datetime] = mapped_column(DateTime)
    funcionario: Mapped[Funcionario] = relationship()
    loja: Mapped[Loja] = relationship()
    campos: Mapped[list[AvisoCampo]] = relationship(cascade="all, delete-orphan", order_by=AvisoCampo.id)


class Lancamento(Base):
    """Estado atual: o acumulado do mês por funcionário. Cada gravação substitui a anterior."""
    __tablename__ = "lancamentos"
    __table_args__ = (UniqueConstraint("funcionario_id", "competencia"),)
    id: Mapped[int] = _pk()
    loja_id: Mapped[int] = mapped_column(ForeignKey("lojas.id"), index=True)
    funcionario_id: Mapped[int] = mapped_column(ForeignKey("funcionarios.id"))
    competencia: Mapped[str] = mapped_column(String(7))
    passagens: Mapped[int] = mapped_column(default=0)
    refil_dianteiro: Mapped[int] = mapped_column(default=0)
    refil_traseiro: Mapped[int] = mapped_column(default=0)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime)
    atualizado_por: Mapped[str] = mapped_column(String(120))
    funcionario: Mapped[Funcionario] = relationship()


class LancamentoHistorico(Base):
    """Trilha: uma linha por gravação (e por exclusão, com zeros), nunca alterada.
    Mesmo desenho de `lancamentos_historico` do dash da Dahruj."""
    __tablename__ = "lancamentos_historico"
    id: Mapped[int] = _pk()
    loja_id: Mapped[int] = mapped_column(ForeignKey("lojas.id"), index=True)
    funcionario_id: Mapped[int] = mapped_column(ForeignKey("funcionarios.id"))
    competencia: Mapped[str] = mapped_column(String(7))
    tipo: Mapped[str] = mapped_column(String(12))  # lancamento | exclusao
    passagens: Mapped[int] = mapped_column(default=0)  # estado depois do evento (na exclusão, zeros)
    refil_dianteiro: Mapped[int] = mapped_column(default=0)
    refil_traseiro: Mapped[int] = mapped_column(default=0)
    funcionario_nome: Mapped[str] = mapped_column(String(160))  # retrato do nome no momento
    quem: Mapped[str] = mapped_column(String(120))
    registrado_em: Mapped[datetime] = mapped_column(DateTime)


class SolicitacaoItem(Base):
    """Retrato de cada funcionário no envio: quantidades e cashback estimado; o aprovado vem do time interno."""
    __tablename__ = "solicitacao_itens"
    id: Mapped[int] = _pk()
    solicitacao_id: Mapped[int] = mapped_column(ForeignKey("solicitacoes.id"), index=True)
    funcionario_id: Mapped[int] = mapped_column(ForeignKey("funcionarios.id"))
    nome: Mapped[str] = mapped_column(String(160))
    cpf: Mapped[str | None] = mapped_column(String(11))
    cargo: Mapped[str] = mapped_column(String(80))
    passagens: Mapped[int] = mapped_column(default=0)
    refil_dianteiro: Mapped[int] = mapped_column(default=0)
    refil_traseiro: Mapped[int] = mapped_column(default=0)
    valor_estimado: Mapped[Decimal] = mapped_column(Dinheiro())
    valor_aprovado: Mapped[Decimal | None] = mapped_column(Dinheiro())


class Devolucao(Base):
    """Solicitação enviada que o time interno devolveu para a loja corrigir: ela volta a rascunho, com o motivo, que a
    loja vê. Guarda o envio desfeito (quando, por quem e com quanto de estimado)."""
    __tablename__ = "solicitacao_devolucoes"
    id: Mapped[int] = _pk()
    solicitacao_id: Mapped[int] = mapped_column(ForeignKey("solicitacoes.id"), index=True)
    quem: Mapped[str] = mapped_column(String(120))
    quando: Mapped[datetime] = mapped_column(DateTime)
    motivo: Mapped[str] = mapped_column(String(300))
    enviada_em: Mapped[datetime | None] = mapped_column(DateTime)
    enviada_por: Mapped[str | None] = mapped_column(String(120))
    valor_estimado: Mapped[Decimal | None] = mapped_column(Dinheiro())


class Solicitacao(Base):
    """Pedido de cashback de uma loja num mês: rascunho → enviada → aprovada → paga. Enviada pode voltar a
    rascunho quando o time interno devolve para correção (ver Devolucao)."""
    __tablename__ = "solicitacoes"
    __table_args__ = (UniqueConstraint("loja_id", "competencia"),)
    id: Mapped[int] = _pk()
    loja_id: Mapped[int] = mapped_column(ForeignKey("lojas.id"), index=True)
    competencia: Mapped[str] = mapped_column(String(7))
    status: Mapped[str] = mapped_column(String(12), default="rascunho")
    valor_estimado: Mapped[Decimal | None] = mapped_column(Dinheiro())  # gravado no envio
    valor_aprovado: Mapped[Decimal | None] = mapped_column(Dinheiro())
    valor_pago: Mapped[Decimal | None] = mapped_column(Dinheiro())
    criada_em: Mapped[datetime] = mapped_column(DateTime)
    enviada_em: Mapped[datetime | None] = mapped_column(DateTime)
    enviada_por: Mapped[str | None] = mapped_column(String(120))
    aprovada_em: Mapped[datetime | None] = mapped_column(DateTime)
    aprovada_por: Mapped[str | None] = mapped_column(String(120))
    paga_em: Mapped[datetime | None] = mapped_column(DateTime)
    paga_por: Mapped[str | None] = mapped_column(String(120))
    obs_interna: Mapped[str | None] = mapped_column(String(300))  # motivo de ajuste do time interno
    loja: Mapped[Loja] = relationship()
    itens: Mapped[list[SolicitacaoItem]] = relationship(cascade="all, delete-orphan", order_by=SolicitacaoItem.id)
    devolucoes: Mapped[list[Devolucao]] = relationship(cascade="all, delete-orphan",
                                                       order_by=[Devolucao.quando, Devolucao.id])

    @property
    def ultima_devolucao(self) -> Devolucao | None:
        return self.devolucoes[-1] if self.devolucoes else None
