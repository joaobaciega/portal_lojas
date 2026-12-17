"""Carga dos dados reais do app interno de Controle de Verbas no portal (pedido de 17/12/2026).

O portal continua com banco próprio e sem conexão com o MySQL em funcionamento: só este importador lê o app interno,
numa sessão SÓ LEITURA (nada é gravado lá), e monta um banco novo do portal com:

- grupos e lojas (os clientes com CNPJ), cada grupo com a senha do modelo aprovado (nome do grupo + "00$"; loja sem
  grupo: nome da loja + "00$");
- as regras (loja × cargo × produto), menos as anuladas (fim antes do início, que nunca valeram);
- os funcionários: um por vínculo (premiado × loja × cargo), com os dados de pagamento do premiado;
- os meses que o app interno já calculou, como solicitações: verbas geradas ou solicitadas = enviada, aprovadas =
  aprovada, pagas = paga, com os valores do app interno por pessoa, as vendas da apuração e uma gravação na trilha;
- os usuários internos ativos, para o login da visão interna (o mesmo login e senha do app interno).

O que não cabe no portal ou está faltando vira uma pendência (Pendencia): é a lista do que falta preencher.
Dado pessoal (CPF, chave PIX, conta) nunca entra no texto das pendências nem no resumo.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.orm import Session

from portal import calculo, servicos
from portal.db import copia_de_seguranca, copiar_banco, criar_engine
from portal.erros import DadoInvalido, UsoDepoisDaCarga
from portal.modelos import (
    Aviso,
    Base,
    Carga,
    Devolucao,
    Funcionario,
    Grupo,
    Lancamento,
    LancamentoHistorico,
    Loja,
    Regra,
    Solicitacao,
    SolicitacaoItem,
    UsuarioInterno,
)
from portal.texto import (
    TIPOS_CONTA,
    brl,
    datahora,
    email_valido,
    normalizar_cnpj,
    normalizar_cpf,
    normalizar_nome,
    normalizar_pix,
    rotulo_mes,
    ultimo_dia,
)

ZERO = Decimal("0.00")
ORIGEM_CARGA = "app interno de Controle de Verbas"
# Quem "enviou" os meses e "gravou" as vendas que vieram do app interno: é o que a loja lê em "enviada em ... por ...".
ORIGEM = "app interno (antes do portal)"
STATUS_DO_MES = {"gerada": "enviada", "solicitada": "enviada", "aprovada": "aprovada", "paga": "paga"}
PREFIXOS_BCRYPT = ("$2a$", "$2b$", "$2y$")

# tipo → (título, o que fazer). A ordem aqui é a ordem do relatório.
TIPOS_PENDENCIA = {
    "loja_sem_cnpj": ("Lojas sem CNPJ: ficaram fora do portal (a loja entra pelo CNPJ)",
                      "O app interno ainda não tem tela para informar o CNPJ de uma loja já cadastrada (o serviço "
                      "existe: informar_cnpj, em verbas/servicos/clientes.py). Informe por ele e rode a importação de "
                      "novo. Não use o arquivo Clientes_*.xlsx para isso: ele procura a loja pelo CNPJ e criaria uma "
                      "segunda loja, sem a equipe e as regras da primeira."),
    "loja_sem_regra": ("Lojas sem regra de cashback: entram, mas não conseguem cadastrar ninguém (os cargos vêm das "
                       "regras) e não têm cashback estimado",
                       "Cadastre as regras no app interno (página Regras) e rode a importação de novo."),
    "loja_sem_equipe": ("Lojas sem funcionário ativo",
                        "A loja cadastra a equipe no portal (página Funcionários), ou você cadastra no app interno "
                        "(página Premiados) antes de importar."),
    "loja_sem_nome": ("Lojas com a razão social no lugar do nome da unidade (é o nome que a loja vê no portal)",
                      "No app interno, página Clientes → \"Nome curto da unidade\"; depois rode a importação de novo."),
    "senha": ("Lojas sem senha", "Veja o motivo ao lado."),
    "sem_cpf": ("Funcionários sem CPF: não recebem enquanto não tiverem",
                "Preencha no app interno (página Premiados) e rode a importação de novo, ou a loja completa no "
                "portal ao editar o funcionário."),
    "cpf_invalido": ("CPF com dígito verificador inválido no app interno (entrou vazio no portal)",
                     "Corrija no app interno (página Premiados), ou a loja informa o certo no portal."),
    "sem_pagamento": ("Funcionários sem chave PIX nem conta bancária: não recebem enquanto não tiverem",
                      "Preencha no app interno (página Premiados) e rode a importação de novo, ou a loja completa no "
                      "portal."),
    "pix_invalido": ("Chave PIX inválida no app interno (entrou vazia no portal)",
                     "Corrija no app interno (página Premiados), ou a loja informa a certa no portal."),
    "conta_sem_tipo": ("Conta bancária sem o tipo (CC corrente, PP poupança ou PG conta de pagamento)",
                       "No app interno, página Premiados → Dados bancários → Tipo conta; ou a loja escolhe ao editar "
                       "o funcionário no portal."),
    "email_invalido": ("E-mail inválido no app interno (entrou vazio no portal)",
                       "Corrija no app interno (página Premiados)."),
    "nome_curto": ("Nome com uma palavra só: o portal pede nome e sobrenome quando a loja edita o cadastro",
                   "Complete o nome no app interno (página Premiados), ou a loja completa no portal."),
    "cpf_repetido": ("Mesma pessoa em dois cargos da mesma loja: o portal aceita um cadastro por CPF em cada loja",
                     "Veja qual cargo vale e desative o outro vínculo no app interno."),
    "mes_enviado": ("Meses que o app interno calculou e ainda não aprovou nem pagou: no portal aparecem como "
                    "\"enviada\", aguardando aprovação",
                    "Se já foram pagos por fora, registre no app interno (página Calculo e Pagamento → \"Registrar "
                    "como pago fora do app\") e rode a importação de novo."),
    "mes_misto": ("Meses com verbas em status diferentes no app interno (parte paga, parte não)",
                  "Confira no app interno; no portal o mês ficou no status mais atrasado."),
    "mes_sem_verba": ("Meses com apuração e sem verba calculada no app interno", "Calcule o mês no app interno."),
    "complemento_a_pagar": ("Complementos calculados no app interno e ainda não pagos (a loja vê o pago menor que o "
                            "aprovado, com a observação)",
                            "Seguem o fluxo do app interno: solicitar → aprovar → arquivo do Infiniti."),
    "sem_email": ("E-mail dos funcionários", "Opcional no portal e no Infiniti; a loja pode preencher."),
    "sem_usuario_interno": ("Nenhum usuário interno ativo com senha: a visão interna fica sem login",
                            "Crie ou reative um usuário no app interno e rode a importação de novo."),
    "usuario_nome_exemplo": ("Usuário interno com o nome do exemplo do README do app interno (\"Seu Nome\"): é o nome "
                             "que as lojas leem quando o time interno aprova ou paga pela visão interna",
                             "A página Usuários do app interno não troca o nome: crie lá um usuário com o nome de "
                             "quem vai usar a visão interna (o portal leva todos os usuários ativos) e rode a "
                             "importação de novo."),
}
NOME_EXEMPLO = normalizar_nome("Seu Nome")  # o --nome do exemplo em README.md do app interno (criar_usuario.py)


# =================================================================== o que vem do app interno
@dataclass(frozen=True)
class ClienteOrigem:
    id: int
    cnpj: str | None
    razao_social: str
    unidade: str
    cidade: str | None
    grupo: str | None
    ativo: bool


@dataclass(frozen=True)
class RegraOrigem:
    cliente_id: int
    cargo: str
    produto: str
    valor: Decimal
    base: str
    cargos_base: tuple[str, ...]
    vigencia_inicio: date
    vigencia_fim: date | None = None


@dataclass(frozen=True)
class PessoaOrigem:
    """Um premiado: a pessoa, com os dados de pagamento (um só PIX ou conta por CPF no app interno)."""
    id: int
    nome: str
    cpf: str | None
    email: str | None = None
    tipo_chave_pix: str | None = None
    chave_pix: str | None = None
    codigo_banco: str | None = None
    tipo_conta: str | None = None
    agencia: str | None = None
    digito_agencia: str | None = None
    conta: str | None = None
    digito_conta: str | None = None


@dataclass(frozen=True)
class VinculoOrigem:
    """Pessoa × loja × cargo: no portal, um funcionário da loja."""
    id: int
    pessoa_id: int
    cliente_id: int
    cargo: str
    ativo: bool


@dataclass(frozen=True)
class ApuracaoOrigem:
    vinculo_id: int
    competencia: str
    dianteira: int = 0
    traseira: int = 0
    refil: int = 0  # o total de refis, quando a loja não separa dianteiro e traseiro


@dataclass(frozen=True)
class VerbaOrigem:
    vinculo_id: int
    competencia: str
    valor: Decimal
    status: str  # gerada | solicitada | aprovada | paga | estornada
    calculada_em: datetime
    complemento: bool = False  # verba que completa outra já paga (motivo_complemento preenchido)
    paga_em: datetime | None = None


@dataclass(frozen=True)
class UsuarioOrigem:
    login: str
    nome: str
    senha_hash: str
    ativo: bool


@dataclass
class Origem:
    clientes: list[ClienteOrigem]
    regras: list[RegraOrigem]
    pessoas: list[PessoaOrigem]
    vinculos: list[VinculoOrigem]
    apuracoes: list[ApuracaoOrigem] = field(default_factory=list)
    verbas: list[VerbaOrigem] = field(default_factory=list)
    usuarios: list[UsuarioOrigem] = field(default_factory=list)


def engine_so_leitura(url):
    """Engine do MySQL do app interno em que toda transação é SÓ LEITURA: uma gravação seria recusada pelo próprio
    MySQL ("Cannot execute statement in a READ ONLY transaction")."""
    engine = create_engine(url, pool_pre_ping=True)

    @event.listens_for(engine, "connect")
    def _so_leitura(conexao, _registro):
        cursor = conexao.cursor()
        cursor.execute("SET SESSION TRANSACTION READ ONLY")
        cursor.close()
        conexao.commit()  # fecha qualquer transação aberta: as próximas já nascem só leitura

    return engine


def _texto(v) -> str | None:
    v = None if v is None else str(v).strip()
    return v or None


def ler_app_interno(engine) -> Origem:
    """Lê o banco do app interno. Recusa seguir se a sessão não estiver em modo só leitura."""
    with engine.connect() as c:
        if int(c.execute(text("SELECT @@session.transaction_read_only")).scalar() or 0) != 1:
            raise RuntimeError("A sessão do MySQL não está em modo só leitura: a importação não lê o app interno assim.")

        def linhas(sql):
            return c.execute(text(sql)).all()

        clientes = [ClienteOrigem(i, _texto(cnpj), _texto(razao) or "", _texto(unidade) or "", _texto(cidade),
                                  _texto(grupo), bool(ativo))
                    for i, cnpj, razao, unidade, cidade, grupo, ativo in linhas(
                        "SELECT c.id, c.cnpj, c.razao_social, c.unidade, c.cidade, g.nome, c.ativo "
                        "FROM clientes c LEFT JOIN grupos g ON g.id = c.grupo_id ORDER BY c.id")]
        base = defaultdict(list)
        for regra_id, cargo in linhas("SELECT b.regra_id, cg.nome FROM regra_cargos_base b "
                                      "JOIN cargos cg ON cg.id = b.cargo_id ORDER BY b.id"):
            base[regra_id].append(cargo)
        regras = [RegraOrigem(cliente_id, cargo, produto, Decimal(str(valor)), b, tuple(base[i]), inicio, fim)
                  for i, cliente_id, cargo, produto, valor, b, inicio, fim in linhas(
                      "SELECT r.id, r.cliente_id, cg.nome, r.produto, r.valor, r.base, r.vigencia_inicio, "
                      "r.vigencia_fim FROM regras r JOIN cargos cg ON cg.id = r.cargo_id ORDER BY r.id")]
        pessoas = [PessoaOrigem(i, _texto(nome) or "", *(_texto(v) for v in resto))
                   for i, nome, *resto in linhas(
                       "SELECT id, nome, cpf, email, tipo_chave_pix, chave_pix, codigo_banco, tipo_conta, agencia, "
                       "digito_agencia, conta, digito_conta FROM premiados ORDER BY id")]
        vinculos = [VinculoOrigem(i, pessoa, cliente, cargo, bool(ativo))
                    for i, pessoa, cliente, cargo, ativo in linhas(
                        "SELECT v.id, v.premiado_id, v.cliente_id, cg.nome, v.ativo FROM vinculos v "
                        "JOIN cargos cg ON cg.id = v.cargo_id ORDER BY v.id")]
        apuracoes = [ApuracaoOrigem(vinculo, comp, int(d or 0), int(t or 0), int(r or 0))
                     for vinculo, comp, d, t, r in linhas(
                         "SELECT vinculo_id, competencia, qtd_dianteira, qtd_traseira, qtd_refil FROM apuracoes "
                         "ORDER BY id")]
        verbas = [VerbaOrigem(vinculo, comp, Decimal(str(valor)), status, calculada, motivo is not None, paga_em)
                  for vinculo, comp, valor, status, calculada, motivo, paga_em in linhas(
                      "SELECT vinculo_id, competencia, valor, status, calculada_em, motivo_complemento, paga_em "
                      "FROM verbas ORDER BY id")]
        usuarios = [UsuarioOrigem(login, nome, senha_hash or "", bool(ativo))
                    for login, nome, senha_hash, ativo in linhas(
                        "SELECT login, nome, senha_hash, ativo FROM usuarios ORDER BY id")]
        c.rollback()
    return Origem(clientes, regras, pessoas, vinculos, apuracoes, verbas, usuarios)


# =================================================================== montar o banco do portal
@dataclass(frozen=True)
class Pendencia:
    tipo: str  # chave de TIPOS_PENDENCIA
    loja: str  # "" quando vale para tudo
    texto: str  # o que falta: nomes e quantidades, nunca CPF, PIX ou conta


@dataclass
class Resultado:
    resumo: dict[str, int]
    pendencias: list[Pendencia]
    diferencas: list[str] = field(default_factory=list)  # conferência: o portal recalcula e compara
    copia: Path | None = None  # cópia do banco que foi substituído


def _status_do_mes(verbas: list[VerbaOrigem]) -> tuple[str, bool]:
    """(status no portal, misto?). Misto = verbas do mesmo mês em status diferentes: fica o mais atrasado."""
    status = {STATUS_DO_MES.get(v.status, "enviada") for v in verbas}
    for candidato in ("enviada", "aprovada", "paga"):
        if candidato in status:
            return candidato, len(status) > 1
    return "enviada", False


def _nome_de_razao(cliente: ClienteOrigem) -> bool:
    unidade, razao = normalizar_nome(cliente.unidade), normalizar_nome(cliente.razao_social)
    return bool(razao) and unidade.startswith(razao)


def _lista(nomes) -> str:
    nomes = sorted(nomes, key=normalizar_nome)
    return f"{len(nomes)}: " + ", ".join(nomes)


def montar(db, origem: Origem, agora: datetime | None = None) -> Resultado:
    """Grava tudo num banco do portal vazio (as tabelas já criadas) e devolve o resumo e as pendências."""
    agora = (agora or datetime.now()).replace(microsecond=0)
    pendencias: list[Pendencia] = []

    def pendencia(tipo: str, loja: str, texto: str) -> None:
        pendencias.append(Pendencia(tipo, loja, texto))

    pessoas = {p.id: p for p in origem.pessoas}
    vinculos = {v.id: v for v in origem.vinculos}
    vinculos_da_loja: dict[int, list[VinculoOrigem]] = defaultdict(list)
    for v in origem.vinculos:
        vinculos_da_loja[v.cliente_id].append(v)
    meses_da_loja: dict[int, set[str]] = defaultdict(set)
    for registro in (*origem.apuracoes, *origem.verbas):
        meses_da_loja[vinculos[registro.vinculo_id].cliente_id].add(registro.competencia)

    # ---------------- grupos e lojas
    com_cnpj, grupos = {}, {}
    for c in origem.clientes:
        cnpj = normalizar_cnpj(c.cnpj) if c.cnpj else None
        if cnpj is None or cnpj != c.cnpj:
            ativos = sum(1 for v in vinculos_da_loja[c.id] if v.ativo)
            meses = ", ".join(rotulo_mes(m) for m in sorted(meses_da_loja[c.id]))
            motivo = "CNPJ inválido no app interno" if c.cnpj else "sem CNPJ"
            pendencia("loja_sem_cnpj", c.unidade, f"{motivo}; grupo {c.grupo or '—'}; {ativos} funcionário(s) ativo(s)"
                      + (f"; meses no app interno: {meses}" if meses else ""))
            continue
        com_cnpj[c.id] = (c, cnpj)
        if c.grupo and c.grupo not in grupos:
            grupos[c.grupo] = Grupo(nome=c.grupo, senha_hash=servicos.hash_senha(servicos.senha_do_grupo(c.grupo)))
    db.add_all(grupos.values())
    db.flush()

    lojas: dict[int, Loja] = {}
    for cliente_id, (c, cnpj) in sorted(com_cnpj.items(), key=lambda par: normalizar_nome(par[1][0].unidade)):
        senha_hash = None
        if c.grupo is None and c.ativo:
            try:
                senha_hash = servicos.hash_senha(servicos.senha_do_grupo(c.unidade))
            except DadoInvalido as exc:
                pendencia("senha", c.unidade, f"loja sem grupo e a senha pelo modelo não serve: {exc}")
        lojas[cliente_id] = Loja(cnpj=cnpj, razao_social=c.razao_social or c.unidade, nome=c.unidade, cidade=c.cidade,
                                 grupo_id=grupos[c.grupo].id if c.grupo else None, senha_hash=senha_hash,
                                 ativo=c.ativo)
        if c.ativo and _nome_de_razao(c):
            pendencia("loja_sem_nome", c.unidade, f"CNPJ {cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}")
    db.add_all(lojas.values())
    db.flush()
    ativas = {cid: loja for cid, loja in lojas.items() if loja.ativo}

    # ---------------- regras
    anuladas = 0
    for r in origem.regras:
        loja = lojas.get(r.cliente_id)
        if loja is None:
            continue
        if r.vigencia_fim is not None and r.vigencia_fim < r.vigencia_inicio:
            anuladas += 1  # fim antes do início: a regra foi anulada e nunca valeu
            continue
        db.add(Regra(loja_id=loja.id, cargo=r.cargo, produto=r.produto, valor=r.valor, base=r.base,
                     cargos_base=";".join(r.cargos_base), vigencia_inicio=r.vigencia_inicio,
                     vigencia_fim=r.vigencia_fim))
    db.flush()
    for loja in ativas.values():
        if not servicos.regras_vigentes(db, loja.id, agora.date()):
            pendencia("loja_sem_regra", loja.nome, "nenhuma regra vigente hoje")

    # ---------------- funcionários (um por vínculo)
    funcionarios: dict[int, Funcionario] = {}
    cpfs_da_loja: dict[int, set[str]] = defaultdict(set)
    por_loja = defaultdict(lambda: defaultdict(list))  # loja → tipo de pendência → nomes
    for v in sorted(origem.vinculos, key=lambda x: (not x.ativo, x.id)):  # o ativo fica com o CPF, se repetir
        loja = lojas.get(v.cliente_id)
        if loja is None:
            continue
        p = pessoas[v.pessoa_id]
        conta_ativa = v.ativo and loja.ativo  # pendência só de quem está ativo numa loja ativa

        cpf = normalizar_cpf(p.cpf) if p.cpf else None
        if p.cpf and cpf != p.cpf:
            cpf = None
            if conta_ativa:
                por_loja[loja.nome]["cpf_invalido"].append(p.nome)
        if cpf is not None and cpf in cpfs_da_loja[loja.id]:
            if conta_ativa:
                por_loja[loja.nome]["cpf_repetido"].append(f"{p.nome} ({v.cargo})")
            cpf = None
        if cpf is not None:
            cpfs_da_loja[loja.id].add(cpf)

        email = (p.email or "").strip().lower() or None
        if email and (not email_valido(email) or len(email) > 160):
            email = None
            if conta_ativa:
                por_loja[loja.nome]["email_invalido"].append(p.nome)

        tipo_pix, chave = None, None
        if p.chave_pix:
            try:
                tipo_pix, chave = normalizar_pix(p.tipo_chave_pix, p.chave_pix)
            except DadoInvalido:
                if conta_ativa:
                    por_loja[loja.nome]["pix_invalido"].append(p.nome)

        tipo_conta = (p.tipo_conta or "").strip().upper() or None
        if p.conta and tipo_conta not in TIPOS_CONTA:
            tipo_conta = None
            if conta_ativa:
                por_loja[loja.nome]["conta_sem_tipo"].append(p.nome + (" (recebe pelo PIX enquanto isso)" if chave else ""))

        f = Funcionario(loja_id=loja.id, nome=p.nome, cpf=cpf, cargo=v.cargo, email=email, tipo_chave_pix=tipo_pix,
                        chave_pix=chave, codigo_banco=p.codigo_banco, tipo_conta=tipo_conta, agencia=p.agencia,
                        digito_agencia=p.digito_agencia, conta=p.conta, digito_conta=p.digito_conta, ativo=v.ativo,
                        criado_em=agora, atualizado_em=agora)
        funcionarios[v.id] = f
        if conta_ativa:
            if cpf is None and not p.cpf:
                por_loja[loja.nome]["sem_cpf"].append(p.nome)
            if not (chave or (p.codigo_banco and p.agencia and p.conta)):
                por_loja[loja.nome]["sem_pagamento"].append(p.nome)
            if len(p.nome.split()) < 2:
                por_loja[loja.nome]["nome_curto"].append(p.nome)
    db.add_all(funcionarios.values())
    db.flush()
    for nome_loja, tipos in por_loja.items():
        for tipo, nomes in tipos.items():
            pendencia(tipo, nome_loja, _lista(nomes))
    for loja in ativas.values():
        if not any(f.ativo for f in funcionarios.values() if f.loja_id == loja.id):
            pendencia("loja_sem_equipe", loja.nome, "nenhum funcionário ativo no app interno")
    sem_email = [f for f in funcionarios.values() if f.ativo and not f.email and f.loja_id in
                 {l.id for l in ativas.values()}]
    if sem_email:
        pendencia("sem_email", "", f"{len(sem_email)} funcionário(s) ativo(s) sem e-mail no app interno")

    # ---------------- meses que o app interno já calculou → solicitações, vendas e trilha
    apuracoes_do_mes: dict[tuple[int, str], dict[int, ApuracaoOrigem]] = defaultdict(dict)
    verbas_do_mes: dict[tuple[int, str], list[VerbaOrigem]] = defaultdict(list)
    for a in origem.apuracoes:
        cliente_id = vinculos[a.vinculo_id].cliente_id
        if cliente_id in lojas:
            apuracoes_do_mes[(cliente_id, a.competencia)][a.vinculo_id] = a
    for vb in origem.verbas:
        cliente_id = vinculos[vb.vinculo_id].cliente_id
        if cliente_id in lojas and vb.status != "estornada":
            verbas_do_mes[(cliente_id, vb.competencia)].append(vb)

    contagem = defaultdict(int)
    for chave in sorted(set(apuracoes_do_mes) | set(verbas_do_mes), key=lambda k: (k[1], k[0])):
        cliente_id, competencia = chave
        loja, aps, vbs = lojas[cliente_id], apuracoes_do_mes[chave], verbas_do_mes[chave]
        principais = [x for x in vbs if not x.complemento]
        if principais:
            status, misto = _status_do_mes(principais)
        else:
            status, misto = "enviada", False
            pendencia("mes_sem_verba", loja.nome, rotulo_mes(competencia))
        if misto:
            pendencia("mes_misto", loja.nome, f"{rotulo_mes(competencia)}: ficou \"{status}\"")
        enviada_em = min((x.calculada_em for x in principais or vbs), default=agora)
        regras = servicos.regras_vigentes(db, loja.id, ultimo_dia(competencia))
        lancam = servicos.cargos_que_lancam(regras)
        valor_por_vinculo: dict[int, Decimal] = defaultdict(lambda: ZERO)
        for x in vbs:
            valor_por_vinculo[x.vinculo_id] += x.valor

        aprovado = status in ("aprovada", "paga")
        itens, refil_sem_separar = [], False
        for vinculo_id in sorted(set(aps) | set(valor_por_vinculo)):
            f, a = funcionarios[vinculo_id], aps.get(vinculo_id)
            dianteiro, traseiro = (a.dianteira + a.refil, a.traseira) if a else (0, 0)
            refil_sem_separar = refil_sem_separar or bool(a and a.refil)
            if a is not None and (normalizar_nome(f.cargo) in lancam or dianteiro or traseiro):
                db.add(Lancamento(loja_id=loja.id, funcionario_id=f.id, competencia=competencia, passagens=0,
                                  refil_dianteiro=dianteiro, refil_traseiro=traseiro, atualizado_em=enviada_em,
                                  atualizado_por=ORIGEM))
                db.add(LancamentoHistorico(loja_id=loja.id, funcionario_id=f.id, competencia=competencia,
                                           tipo="lancamento", passagens=0, refil_dianteiro=dianteiro,
                                           refil_traseiro=traseiro, funcionario_nome=f.nome, quem=ORIGEM,
                                           registrado_em=enviada_em))
                contagem["lancamentos"] += 1
            valor = valor_por_vinculo.get(vinculo_id, ZERO)
            itens.append(SolicitacaoItem(funcionario_id=f.id, nome=f.nome, cpf=f.cpf, cargo=f.cargo, passagens=0,
                                         refil_dianteiro=dianteiro, refil_traseiro=traseiro, valor_estimado=valor,
                                         valor_aprovado=valor if aprovado else None))

        total = sum((i.valor_estimado for i in itens), ZERO)
        pagas = [x for x in vbs if x.status == "paga"]
        notas = []
        complemento_pago = sum((x.valor for x in vbs if x.complemento and x.status == "paga"), ZERO)
        complemento_aberto = sum((x.valor for x in vbs if x.complemento and x.status != "paga"), ZERO)
        # as notas juntas cabem nos 300 caracteres de obs_interna (as três somam uns 270)
        if complemento_pago:
            notas.append(f"Inclui {brl(complemento_pago)} de complemento (diferença de verba paga a menos), já pago.")
        if complemento_aberto:
            notas.append(f"Inclui {brl(complemento_aberto)} de complemento (diferença de verba paga a menos), ainda a "
                         "pagar.")
            pendencia("complemento_a_pagar", loja.nome, f"{rotulo_mes(competencia)}: {brl(complemento_aberto)}")
        if refil_sem_separar:
            notas.append("A loja informou o total de refis de cada pessoa, sem separar dianteiro e traseiro: o total "
                         "aparece em Refil dianteiro.")
        solicitacao = Solicitacao(
            loja_id=loja.id, competencia=competencia, status=status, valor_estimado=total,
            valor_aprovado=total if aprovado else None,
            valor_pago=sum((x.valor for x in pagas), ZERO) if status == "paga" else None,
            criada_em=enviada_em, enviada_em=enviada_em, enviada_por=ORIGEM,
            paga_em=max((x.paga_em for x in pagas if x.paga_em), default=None) if status == "paga" else None,
            # a loja lê "paga em ... por time interno": quem registrou no app interno não importa para ela
            paga_por="time interno" if status == "paga" else None,
            obs_interna=" ".join(notas)[:300] or None, itens=itens)
        db.add(solicitacao)
        contagem[f"solicitacoes {status}"] += 1
        if status == "enviada":
            pendencia("mes_enviado", loja.nome, f"{rotulo_mes(competencia)}: {brl(total)} calculados em "
                                                f"{datahora(enviada_em)}")

    # ---------------- usuários internos (login da visão interna)
    usuarios = 0
    for u in origem.usuarios:
        if u.ativo and u.senha_hash.startswith(PREFIXOS_BCRYPT) and u.login.strip():
            db.add(UsuarioInterno(login=u.login.strip().lower(), nome=u.nome, senha_hash=u.senha_hash))
            usuarios += 1
            if normalizar_nome(u.nome) == NOME_EXEMPLO:
                pendencia("usuario_nome_exemplo", "", f"login {u.login.strip().lower()}")
    if not usuarios:
        pendencia("sem_usuario_interno", "", "nenhum usuário ativo com senha no app interno")

    resumo = {
        "grupos": len(grupos),
        "lojas": len(lojas),
        "  ativas": len(ativas),
        "  inativas": len(lojas) - len(ativas),
        "lojas fora (sem CNPJ)": sum(1 for p in pendencias if p.tipo == "loja_sem_cnpj"),
        "regras": db.scalar(select(func.count()).select_from(Regra)),
        "regras anuladas (não entram)": anuladas,
        "funcionarios": len(funcionarios),
        "  ativos": sum(1 for f in funcionarios.values() if f.ativo),
        "lancamentos (vendas dos meses importados)": contagem["lancamentos"],
        **{chave: n for chave, n in sorted(contagem.items()) if chave.startswith("solicitacoes")},
        "usuarios internos": usuarios,
    }
    db.add(Carga(origem=ORIGEM_CARGA, feita_em=agora,
                 resumo="; ".join(f"{k.strip()}: {v}" for k, v in resumo.items())[:1000]))
    db.flush()
    ordem = list(TIPOS_PENDENCIA)
    pendencias.sort(key=lambda p: (ordem.index(p.tipo), normalizar_nome(p.loja)))
    return Resultado(resumo, pendencias)


# =================================================================== conferência
def conferir(db) -> list[str]:
    """O portal recalcula cada mês importado com as regras dele e as vendas importadas e compara, pessoa a pessoa, com
    o valor que veio do app interno. Vazio = tudo bate (as regras e as vendas entraram certas)."""
    diferencas = []
    solicitacoes = db.scalars(select(Solicitacao).where(Solicitacao.enviada_por == ORIGEM)
                              .order_by(Solicitacao.competencia, Solicitacao.loja_id))
    for s in solicitacoes:
        loja = db.get(Loja, s.loja_id)
        regras = servicos.regras_vigentes(db, s.loja_id, ultimo_dia(s.competencia))
        itens_calc = calculo.calcular(
            [calculo.RegraCalc(r.id, r.cargo, r.produto, r.valor, r.base, frozenset(r.lista_cargos_base))
             for r in regras],
            [calculo.VendaCalc(i.funcionario_id, i.cargo, i.refil_dianteiro, i.refil_traseiro) for i in s.itens])
        portal = calculo.total_por_funcionario(itens_calc)
        for item in s.itens:
            recalculado = portal.get(item.funcionario_id, ZERO)
            if recalculado != item.valor_estimado:
                diferencas.append(f"{loja.nome} · {rotulo_mes(s.competencia)} · {item.nome} ({item.cargo}): o portal "
                                  f"calcula {brl(recalculado)} e o app interno tem {brl(item.valor_estimado)}")
    return diferencas


# =================================================================== aplicar no banco do portal
def uso_depois_da_carga(db) -> list[str]:
    """O que lojas ou time interno fizeram no portal depois da última carga: é o que uma carga nova apagaria.
    Banco sem carga (dados fictícios do seed) não tem uso a proteger."""
    carga = servicos.ultima_carga(db)
    if carga is None:
        return []

    def contar(modelo, *filtros) -> int:
        return db.scalar(select(func.count()).select_from(modelo).where(*filtros))

    achados = []
    for n, texto_ in (
        (contar(Aviso), "aviso(s) de alteração de cadastro"),
        (contar(LancamentoHistorico, LancamentoHistorico.quem != ORIGEM), "gravação(ões) de vendas"),
        (contar(Solicitacao, (Solicitacao.enviada_por.is_(None)) | (Solicitacao.enviada_por != ORIGEM)),
         "solicitação(ões) abertas ou enviadas pelas lojas"),
        (contar(Solicitacao, (Solicitacao.aprovada_em > carga.feita_em) | (Solicitacao.paga_em > carga.feita_em)),
         "solicitação(ões) aprovadas ou pagas na visão interna"),
        (contar(Devolucao), "devolução(ões) para correção"),
    ):
        if n:
            achados.append(f"{n} {texto_}")
    return achados


def _uso_no_arquivo(caminho: Path) -> list[str]:
    engine = criar_engine(caminho)
    try:
        from sqlalchemy import inspect

        if not inspect(engine).has_table(Carga.__tablename__):
            return []
        with Session(engine) as db:
            return uso_depois_da_carga(db)
    finally:
        engine.dispose()


def importar(origem: Origem, destino: Path | str, forcar: bool = False, simular: bool = False,
             agora: datetime | None = None) -> Resultado:
    """Monta o banco novo num arquivo à parte, confere, guarda uma cópia do banco atual em dados/copias e só então
    substitui o conteúdo do destino. Recusa (UsoDepoisDaCarga) se as lojas já usaram o portal depois da última carga,
    a não ser com forcar=True. simular=True monta e confere sem tocar no destino."""
    destino = Path(destino)
    if destino.exists() and not simular:
        uso = _uso_no_arquivo(destino)
        if uso and not forcar:
            raise UsoDepoisDaCarga("O portal já foi usado depois da última carga (" + "; ".join(uso) + "). Uma carga "
                                   "nova apagaria isso. Para importar mesmo assim, use --forcar (fica uma cópia do "
                                   "banco atual em dados/copias).")
    temporario = destino.with_name(destino.stem + "_importando" + destino.suffix)
    temporario.unlink(missing_ok=True)
    engine = criar_engine(temporario)
    try:
        Base.metadata.create_all(engine)
        with Session(engine, expire_on_commit=False) as db:
            resultado = montar(db, origem, agora)
            db.commit()
            resultado.diferencas = conferir(db)
    finally:
        engine.dispose()
    try:
        if not simular:
            resultado.copia = copia_de_seguranca(destino, "antes_da_carga")
            copiar_banco(temporario, destino)
    finally:
        temporario.unlink(missing_ok=True)
    return resultado


# =================================================================== relatório
def texto_pendencias(pendencias: list[Pendencia]) -> str:
    """As pendências em Markdown, agrupadas pelo tipo, com o que fazer."""
    if not pendencias:
        return "Nenhuma pendência: tudo o que o portal precisa veio do app interno.\n"
    por_tipo: dict[str, list[Pendencia]] = defaultdict(list)
    for p in pendencias:
        por_tipo[p.tipo].append(p)
    partes = []
    for tipo, (titulo, o_que_fazer) in TIPOS_PENDENCIA.items():
        lista = por_tipo.get(tipo)
        if not lista:
            continue
        partes.append(f"### {titulo}\n")
        for p in lista:
            partes.append(f"- {p.loja + ': ' if p.loja else ''}{p.texto}")
        partes.append(f"\n**O que fazer:** {o_que_fazer}\n")
    return "\n".join(partes)
