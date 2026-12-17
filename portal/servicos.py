"""O que a loja faz no portal.

Regra de ouro: toda função recebe o `loja_id` da sessão (o CNPJ logado) e só lê ou grava dados dessa loja.
Registro de outra loja responde como "não encontrado", sem dizer que existe. tests/test_isolamento.py
confere cada função pública que recebe `loja_id`.
"""
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

import bcrypt
from sqlalchemy import select
from sqlalchemy.orm import joinedload, selectinload

from portal import calculo
from portal.erros import DadoInvalido, MesTravado, NaoEncontrado, TransicaoInvalida
from portal.modelos import (
    PRODUTOS,
    Aviso,
    AvisoCampo,
    Carga,
    Funcionario,
    Lancamento,
    LancamentoHistorico,
    Loja,
    Regra,
    Solicitacao,
    SolicitacaoItem,
    UsuarioInterno,
)
from portal.texto import (
    email_valido,
    formatar_cpf,
    formatar_telefone,
    limpar_espacos,
    normalizar_cnpj,
    normalizar_conta,
    normalizar_cpf,
    normalizar_nome,
    normalizar_pix,
    rotulo_mes,
    datahora,
    ultimo_dia,
    validar_competencia,
)

ZERO = Decimal("0.00")
CAMPOS_PIX = ("tipo_chave_pix", "chave_pix")
CAMPOS_BANCO = ("codigo_banco", "tipo_conta", "agencia", "digito_agencia", "conta", "digito_conta")
CAMPOS_CADASTRO = ("nome", "cpf", "cargo", "email", *CAMPOS_PIX, *CAMPOS_BANCO)
ROTULOS_CAMPO = {
    "nome": "Nome", "cpf": "CPF", "cargo": "Cargo", "email": "E-mail", "tipo_chave_pix": "Tipo de chave PIX",
    "chave_pix": "Chave PIX", "codigo_banco": "Banco", "tipo_conta": "Tipo de conta", "agencia": "Agência",
    "digito_agencia": "Dígito da agência", "conta": "Conta", "digito_conta": "Dígito da conta", "ativo": "Situação",
}
ROTULOS_PIX = {"cpf": "CPF", "telefone": "telefone", "email": "e-mail"}
ROTULOS_CONTA = {"CC": "corrente", "PP": "poupança", "PG": "de pagamento"}  # os códigos de TIPO_CONTA do Infiniti
SENHA_MINIMA = 6  # o modelo aprovado (nome do grupo + "00$") dá 7 caracteres para um grupo de nome com 4 letras
# Hash de uma senha aleatória que ninguém sabe (foi descartada), com o mesmo custo (12) das senhas gravadas: com CNPJ
# desconhecido, a conferência contra ele gasta o mesmo tempo de uma senha errada. Pronto no código porque calcular na
# abertura custava 0,3 s (tests/test_desempenho.py confere o custo).
_HASH_FALSO = "$2b$12$GhnQKzvgtUxjk2xsGrTere5yO4ukTL/CdSRIGdJVlCok8tRUSvdHq"


# =================================================================== acesso
def senha_do_grupo(nome: str) -> str:
    """O modelo de senha aprovado (15/12/2026): o nome do grupo em minúsculas, sem acento e sem espaço, + "00$".
    "Horizonte" → "horizonte00$"; "Serra Azul" → "serraazul00$". Loja sem grupo: o mesmo modelo com o nome da loja."""
    sem_acento = "".join(c for c in unicodedata.normalize("NFKD", nome) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", sem_acento.lower()) + "00$"


def ultima_carga(db) -> Carga | None:
    """A carga mais recente dos dados reais do app interno; None = banco com os dados fictícios do seed."""
    return db.scalar(select(Carga).order_by(Carga.feita_em.desc(), Carga.id.desc()).limit(1))


def hash_senha(senha: str) -> str:
    if not isinstance(senha, str) or len(senha) < SENHA_MINIMA:
        raise DadoInvalido(f"A senha precisa ter pelo menos {SENHA_MINIMA} caracteres.")
    if len(senha.encode("utf-8")) > 72:
        raise DadoInvalido("A senha pode ter no máximo 72 bytes.")
    return bcrypt.hashpw(senha.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def _senha_confere(senha: str | None, senha_hash: str) -> bool:
    if not senha:
        return False
    try:
        return bcrypt.checkpw(senha.encode("utf-8"), senha_hash.encode("ascii"))
    except ValueError:
        return False


def autenticar_loja(db, cnpj, senha) -> Loja | None:
    """CNPJ da loja (com ou sem pontuação) + a senha do grupo dela, a mesma para todas as lojas do grupo (decisão de
    15/12/2026). O CNPJ escolhe a loja: é ele que define o que a sessão vê. Loja sem grupo tem senha própria.
    Resposta igual para CNPJ desconhecido, loja inativa e senha errada."""
    cnpj = normalizar_cnpj(cnpj)
    loja = db.scalar(select(Loja).where(Loja.cnpj == cnpj)) if cnpj else None
    senha_hash = None
    if loja is not None and loja.ativo:
        senha_hash = loja.grupo.senha_hash if loja.grupo is not None else loja.senha_hash
    if not senha_hash:
        _senha_confere(senha, _HASH_FALSO)  # mesmo tempo de resposta: não revela quais CNPJs existem
        return None
    return loja if _senha_confere(senha, senha_hash) else None


def autenticar_interno(db, login, senha) -> UsuarioInterno | None:
    usuario = db.scalar(select(UsuarioInterno).where(UsuarioInterno.login == (login or "").strip().lower()))
    if usuario is None:
        _senha_confere(senha, _HASH_FALSO)
        return None
    return usuario if _senha_confere(senha, usuario.senha_hash) else None


def obter_loja(db, loja_id: int) -> Loja:
    loja = db.get(Loja, loja_id, options=[joinedload(Loja.grupo)])  # a barra lateral mostra o grupo
    if loja is None:
        raise NaoEncontrado("Loja não encontrada.")
    return loja


def _quem(quem) -> str:
    quem = limpar_espacos(quem)[:120]
    if not quem:
        raise DadoInvalido("Informe quem está fazendo a alteração.")
    return quem


# =================================================================== regras
def regras_vigentes(db, loja_id: int, em: date) -> list[Regra]:
    """Para cada cargo + produto, a regra de início mais recente que ainda vale na data (como o app interno)."""
    candidatas = db.scalars(
        select(Regra).where(Regra.loja_id == loja_id, Regra.vigencia_inicio <= em)
        .order_by(Regra.vigencia_inicio.desc(), Regra.id.desc())
    )
    escolhidas: dict[tuple[str, str], Regra] = {}
    for regra in candidatas:
        escolhidas.setdefault((normalizar_nome(regra.cargo), regra.produto), regra)
    vigentes = [r for r in escolhidas.values() if r.vigencia_fim is None or r.vigencia_fim >= em]
    return sorted(vigentes, key=lambda r: (normalizar_nome(r.cargo), PRODUTOS.index(r.produto)))


def cargos_da_loja(db, loja_id: int, em: date | None = None) -> list[str]:
    """Os cargos que aparecem nas regras da loja: é a lista fechada que o cadastro oferece."""
    nomes: dict[str, str] = {}
    for regra in regras_vigentes(db, loja_id, em or date.today()):
        for cargo in (regra.cargo, *regra.lista_cargos_base):
            nomes.setdefault(normalizar_nome(cargo), cargo)
    return sorted(nomes.values(), key=normalizar_nome)


def cargos_que_lancam(regras) -> set[str]:
    """Cargos (normalizados) cujas vendas contam para algum cashback: os que ganham sobre as próprias vendas e
    os que entram na soma de outro cargo. Quem só ganha sobre a soma de outros (ex.: gerente) não lança."""
    cargos = {normalizar_nome(r.cargo) for r in regras if r.base == "proprias"}
    cargos |= {normalizar_nome(c) for r in regras for c in r.lista_cargos_base}
    return cargos


def _regras_calc(regras: list[Regra]) -> list[calculo.RegraCalc]:
    return [calculo.RegraCalc(r.id, r.cargo, r.produto, r.valor, r.base, frozenset(r.lista_cargos_base)) for r in regras]


# =================================================================== funcionários
@dataclass
class DadosFuncionario:
    """O que vem do formulário. forma_pagamento: "pix" ou "conta"."""
    nome: str = ""
    cpf: str = ""
    cargo: str = ""
    email: str = ""
    forma_pagamento: str = "pix"
    tipo_chave_pix: str | None = None
    chave_pix: str = ""
    codigo_banco: str = ""
    tipo_conta: str | None = None
    agencia: str = ""
    digito_agencia: str = ""
    conta: str = ""
    digito_conta: str = ""


def validar_funcionario(dados: DadosFuncionario, cargos: list[str]) -> dict[str, str | None]:
    """Valores prontos para gravar. Só uma forma de pagamento fica preenchida (PIX ou conta)."""
    nome = limpar_espacos(dados.nome)
    if len(nome.split()) < 2:
        raise DadoInvalido("Informe o nome completo (nome e sobrenome), como está no banco.")
    if len(nome) > 160:
        raise DadoInvalido("Nome muito longo (máximo de 160 caracteres).")
    cpf = normalizar_cpf(dados.cpf)
    if cpf is None:
        raise DadoInvalido("CPF inválido: confira os 11 dígitos.")
    if not cargos:
        raise DadoInvalido("A loja ainda não tem regra de cashback, e os cargos vêm das regras: peça ao time interno "
                           "para cadastrar as regras da loja.")
    cargo = next((c for c in cargos if normalizar_nome(c) == normalizar_nome(dados.cargo)), None)
    if cargo is None:
        raise DadoInvalido("Escolha um dos cargos da loja: " + ", ".join(cargos) + ".")
    email = (dados.email or "").strip().lower() or None
    if email and (not email_valido(email) or len(email) > 160):
        raise DadoInvalido("E-mail inválido.")

    valores: dict[str, str | None] = {"nome": nome, "cpf": cpf, "cargo": cargo, "email": email,
                                      **{c: None for c in (*CAMPOS_PIX, *CAMPOS_BANCO)}}
    if dados.forma_pagamento == "pix":
        chave = dados.chave_pix
        if dados.tipo_chave_pix == "cpf" and not (chave or "").strip():
            chave = cpf  # chave CPF em branco = o CPF do próprio funcionário
        tipo, chave = normalizar_pix(dados.tipo_chave_pix, chave)
        if tipo == "cpf" and chave != cpf:
            raise DadoInvalido("A chave PIX do tipo CPF precisa ser o CPF do próprio funcionário.")
        valores.update(tipo_chave_pix=tipo, chave_pix=chave)
    elif dados.forma_pagamento == "conta":
        valores.update(normalizar_conta(dados.codigo_banco, dados.tipo_conta, dados.agencia, dados.digito_agencia,
                                        dados.conta, dados.digito_conta))
    else:
        raise DadoInvalido("Escolha a forma de pagamento: PIX ou conta bancária.")
    return valores


def pagamento_ok(funcionario: Funcionario) -> bool:
    """A mesma conferência do app interno (dados_de_pagamento_ok): CPF e PIX, ou CPF e banco + agência + conta."""
    tem_pix = bool(funcionario.tipo_chave_pix and funcionario.chave_pix)
    tem_conta = bool(funcionario.codigo_banco and funcionario.agencia and funcionario.conta)
    return bool(funcionario.cpf) and (tem_pix or tem_conta)


def descrever_pagamento(funcionario: Funcionario) -> str:
    f = funcionario
    if f.tipo_chave_pix and f.chave_pix:
        chave = {"telefone": formatar_telefone, "cpf": formatar_cpf}.get(f.tipo_chave_pix, str)(f.chave_pix)
        return f"PIX ({ROTULOS_PIX.get(f.tipo_chave_pix, f.tipo_chave_pix)}) {chave}"
    if f.codigo_banco and f.agencia and f.conta:
        agencia = f.agencia + (f"-{f.digito_agencia}" if f.digito_agencia else "")
        conta = f.conta + (f"-{f.digito_conta}" if f.digito_conta else "")
        tipo = f"{ROTULOS_CONTA[f.tipo_conta]} ({f.tipo_conta})" if f.tipo_conta in ROTULOS_CONTA else (f.tipo_conta or "")
        return f"Conta {tipo} · banco {f.codigo_banco} · ag. {agencia} · {conta}"
    return "falta"


def listar_funcionarios(db, loja_id: int, incluir_inativos: bool = False) -> list[Funcionario]:
    consulta = select(Funcionario).where(Funcionario.loja_id == loja_id)
    if not incluir_inativos:
        consulta = consulta.where(Funcionario.ativo.is_(True))
    return sorted(db.scalars(consulta), key=lambda f: (not f.ativo, normalizar_nome(f.nome)))


def obter_funcionario(db, loja_id: int, funcionario_id: int) -> Funcionario:
    funcionario = db.scalar(select(Funcionario).where(Funcionario.id == funcionario_id,
                                                      Funcionario.loja_id == loja_id))
    if funcionario is None:
        raise NaoEncontrado("Funcionário não encontrado nesta loja.")
    return funcionario


def _valores_atuais(funcionario: Funcionario) -> dict[str, str | None]:
    return {campo: getattr(funcionario, campo) for campo in CAMPOS_CADASTRO}


def _avisar(db, funcionario: Funcionario, acao: str, mudancas: list[tuple[str, str | None, str | None]],
            quem: str, quando: datetime) -> Aviso:
    aviso = Aviso(loja_id=funcionario.loja_id, funcionario_id=funcionario.id, acao=acao, quem=quem, quando=quando,
                  campos=[AvisoCampo(campo=c, antes=a, depois=d) for c, a, d in mudancas])
    db.add(aviso)
    return aviso


def _cpf_em_uso(db, loja_id: int, cpf: str, exceto_id: int | None = None) -> bool:
    consulta = select(Funcionario.id).where(Funcionario.loja_id == loja_id, Funcionario.cpf == cpf)
    if exceto_id is not None:
        consulta = consulta.where(Funcionario.id != exceto_id)
    return db.scalar(consulta) is not None


def cadastrar_funcionario(db, loja_id: int, dados: DadosFuncionario, quem: str) -> Funcionario:
    """Vale na hora e grava um aviso de cadastro com todos os campos preenchidos."""
    quem = _quem(quem)
    valores = validar_funcionario(dados, cargos_da_loja(db, loja_id))
    if _cpf_em_uso(db, loja_id, valores["cpf"]):
        raise DadoInvalido("Já existe um funcionário com este CPF nesta loja. Para mudar os dados dele, use a edição.")
    agora = datetime.now()
    funcionario = Funcionario(loja_id=loja_id, ativo=True, criado_em=agora, atualizado_em=agora, **valores)
    db.add(funcionario)
    db.flush()
    _avisar(db, funcionario, "cadastro", [(c, None, v) for c, v in valores.items() if v is not None], quem, agora)
    db.commit()
    return funcionario


def alterar_funcionario(db, loja_id: int, funcionario_id: int, dados: DadosFuncionario, quem: str) -> Aviso | None:
    """Vale na hora. Grava um aviso com cada campo que mudou (antes → depois). Sem mudança, não grava nada."""
    quem = _quem(quem)
    funcionario = obter_funcionario(db, loja_id, funcionario_id)
    valores = validar_funcionario(dados, cargos_da_loja(db, loja_id))
    if _cpf_em_uso(db, loja_id, valores["cpf"], exceto_id=funcionario.id):
        raise DadoInvalido("Outro funcionário desta loja já usa este CPF.")
    antes = _valores_atuais(funcionario)
    mudancas = [(campo, antes[campo], valores[campo]) for campo in CAMPOS_CADASTRO if antes[campo] != valores[campo]]
    if not mudancas:
        return None
    agora = datetime.now()
    for campo, _antes, depois in mudancas:
        setattr(funcionario, campo, depois)
    funcionario.atualizado_em = agora
    aviso = _avisar(db, funcionario, "alteracao", mudancas, quem, agora)
    db.commit()
    return aviso


def desativar_funcionario(db, loja_id: int, funcionario_id: int, quem: str) -> Aviso:
    """Sai do lançamento e das próximas solicitações; os meses já lançados continuam valendo."""
    quem = _quem(quem)
    funcionario = obter_funcionario(db, loja_id, funcionario_id)
    if not funcionario.ativo:
        raise TransicaoInvalida(f"{funcionario.nome} já está inativo.")
    agora = datetime.now()
    funcionario.ativo, funcionario.atualizado_em = False, agora
    aviso = _avisar(db, funcionario, "desativacao", [("ativo", "ativo", "inativo")], quem, agora)
    db.commit()
    return aviso


def reativar_funcionario(db, loja_id: int, funcionario_id: int, quem: str) -> Aviso:
    quem = _quem(quem)
    funcionario = obter_funcionario(db, loja_id, funcionario_id)
    if funcionario.ativo:
        raise TransicaoInvalida(f"{funcionario.nome} já está ativo.")
    agora = datetime.now()
    funcionario.ativo, funcionario.atualizado_em = True, agora
    aviso = _avisar(db, funcionario, "reativacao", [("ativo", "inativo", "ativo")], quem, agora)
    db.commit()
    return aviso


def avisos_da_loja(db, loja_id: int, limite: int = 50) -> list[Aviso]:
    """Os avisos que esta loja gerou (a loja vê o que o time interno recebeu), já com os campos e o funcionário de
    cada um: duas consultas, com 5 ou com 500 avisos."""
    return list(db.scalars(select(Aviso).where(Aviso.loja_id == loja_id)
                           .options(selectinload(Aviso.campos), joinedload(Aviso.funcionario))
                           .order_by(Aviso.quando.desc(), Aviso.id.desc()).limit(limite)))


# =================================================================== lançamento de vendas
def obter_solicitacao(db, loja_id: int, competencia: str) -> Solicitacao | None:
    validar_competencia(competencia)
    return db.scalar(select(Solicitacao).where(Solicitacao.loja_id == loja_id,
                                               Solicitacao.competencia == competencia))


def solicitacoes_dos_meses(db, loja_id: int, meses: list[str]) -> dict[str, Solicitacao | None]:
    """A solicitação de cada mês (None se o mês ainda não tem), numa consulta só, com as devoluções: é o status que
    os seletores de mês mostram."""
    meses = [validar_competencia(m) for m in meses]
    encontradas = {s.competencia: s for s in db.scalars(
        select(Solicitacao).where(Solicitacao.loja_id == loja_id, Solicitacao.competencia.in_(meses))
        .options(selectinload(Solicitacao.devolucoes)))}
    return {m: encontradas.get(m) for m in meses}


def como_corrigir(status: str) -> str:
    """O caminho de correção de um mês já enviado: antes da aprovação, o time interno devolve a solicitação para a
    loja (decisão de 15/12/2026); depois, a correção segue pelo app interno."""
    if status == "enviada":
        return "para corrigir antes da aprovação, peça ao time interno para devolver a solicitação para correção"
    return "para corrigir, fale com o time interno"


def _exigir_mes_aberto(db, loja_id: int, competencia: str) -> None:
    solicitacao = obter_solicitacao(db, loja_id, competencia)
    if solicitacao is not None and solicitacao.status != "rascunho":
        raise MesTravado(
            f"A solicitação de {rotulo_mes(competencia)} foi enviada em {datahora(solicitacao.enviada_em)} "
            f"(status: {solicitacao.status}). As vendas desse mês não mudam mais pelo portal; "
            f"{como_corrigir(solicitacao.status)}."
        )


def _garantir_solicitacao(db, loja_id: int, competencia: str, agora: datetime) -> Solicitacao:
    solicitacao = obter_solicitacao(db, loja_id, competencia)
    if solicitacao is None:
        solicitacao = Solicitacao(loja_id=loja_id, competencia=competencia, status="rascunho", criada_em=agora)
        db.add(solicitacao)
        db.flush()
    return solicitacao


def _quantidade(valor, rotulo: str) -> int:
    if isinstance(valor, bool):
        raise DadoInvalido(f"{rotulo}: informe um número inteiro.")
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    if isinstance(valor, str) and valor.strip().isdigit():
        valor = int(valor.strip())
    if not isinstance(valor, int):
        raise DadoInvalido(f"{rotulo}: informe um número inteiro.")
    if valor < 0:
        raise DadoInvalido(f"{rotulo}: não pode ser negativo.")
    if valor > 99_999:
        raise DadoInvalido(f"{rotulo}: número alto demais; confira a digitação.")
    return valor


def obter_lancamento(db, loja_id: int, funcionario_id: int, competencia: str) -> Lancamento | None:
    obter_funcionario(db, loja_id, funcionario_id)  # é desta loja?
    return db.scalar(select(Lancamento).where(Lancamento.loja_id == loja_id,
                                              Lancamento.funcionario_id == funcionario_id,
                                              Lancamento.competencia == validar_competencia(competencia)))


def lancamentos_do_mes(db, loja_id: int, competencia: str) -> list[Lancamento]:
    return list(db.scalars(select(Lancamento).where(Lancamento.loja_id == loja_id,
                                                    Lancamento.competencia == validar_competencia(competencia))))


def salvar_lancamento(db, loja_id: int, funcionario_id: int, competencia: str, passagens, refil_dianteiro,
                      refil_traseiro, quem: str) -> Lancamento:
    """Grava o ACUMULADO do mês (substitui o anterior) e acrescenta um evento na trilha.
    Toda gravação vira evento, mesmo sem mudança: uma semana sem venda também é informação."""
    quem = _quem(quem)
    validar_competencia(competencia)
    funcionario = obter_funcionario(db, loja_id, funcionario_id)
    if not funcionario.ativo:
        raise DadoInvalido(f"{funcionario.nome} está inativo. Reative o cadastro para lançar vendas.")
    _exigir_mes_aberto(db, loja_id, competencia)
    p = _quantidade(passagens, "Passagens")
    d = _quantidade(refil_dianteiro, "Refil dianteiro")
    t = _quantidade(refil_traseiro, "Refil traseiro")
    agora = datetime.now()
    lancamento = obter_lancamento(db, loja_id, funcionario.id, competencia)
    if lancamento is None:
        lancamento = Lancamento(loja_id=loja_id, funcionario_id=funcionario.id, competencia=competencia)
        db.add(lancamento)
    lancamento.passagens, lancamento.refil_dianteiro, lancamento.refil_traseiro = p, d, t
    lancamento.atualizado_em, lancamento.atualizado_por = agora, quem
    db.add(LancamentoHistorico(loja_id=loja_id, funcionario_id=funcionario.id, competencia=competencia,
                               tipo="lancamento", passagens=p, refil_dianteiro=d, refil_traseiro=t,
                               funcionario_nome=funcionario.nome, quem=quem, registrado_em=agora))
    _garantir_solicitacao(db, loja_id, competencia, agora)
    db.commit()
    return lancamento


def excluir_lancamento(db, loja_id: int, funcionario_id: int, competencia: str, quem: str) -> None:
    """Remove o lançamento do mês (feito por engano). A exclusão entra na trilha com zeros."""
    quem = _quem(quem)
    funcionario = obter_funcionario(db, loja_id, funcionario_id)
    _exigir_mes_aberto(db, loja_id, competencia)
    lancamento = obter_lancamento(db, loja_id, funcionario.id, competencia)
    if lancamento is None:
        raise NaoEncontrado("Não há lançamento deste funcionário neste mês.")
    db.delete(lancamento)
    db.add(LancamentoHistorico(loja_id=loja_id, funcionario_id=funcionario.id, competencia=competencia,
                               tipo="exclusao", passagens=0, refil_dianteiro=0, refil_traseiro=0,
                               funcionario_nome=funcionario.nome, quem=quem, registrado_em=datetime.now()))
    db.commit()


@dataclass
class EventoTrilha:
    """Uma gravação. n = ordem do lançamento no mês (por funcionário); *_periodo = diferença para o anterior."""
    id: int
    n: int
    tipo: str
    registrado_em: datetime
    competencia: str
    funcionario_id: int
    funcionario: str
    passagens: int
    refil_dianteiro: int
    refil_traseiro: int
    passagens_periodo: int
    dianteiro_periodo: int
    traseiro_periodo: int
    quem: str


def trilha(db, loja_id: int, competencia: str | None = None, funcionario_id: int | None = None) -> list[EventoTrilha]:
    """A trilha de gravações da loja, calculada como a view vw_lancamentos_historico da Dahruj."""
    consulta = select(LancamentoHistorico).where(LancamentoHistorico.loja_id == loja_id)
    if competencia is not None:
        consulta = consulta.where(LancamentoHistorico.competencia == validar_competencia(competencia))
    if funcionario_id is not None:
        consulta = consulta.where(LancamentoHistorico.funcionario_id == funcionario_id)
    eventos = sorted(db.scalars(consulta), key=lambda h: (h.funcionario_id, h.competencia, h.registrado_em, h.id))
    anterior: dict[tuple[int, str], tuple[int, int, int]] = {}
    contagem: dict[tuple[int, str], int] = defaultdict(int)
    saida = []
    for h in eventos:
        chave = (h.funcionario_id, h.competencia)
        p0, d0, t0 = anterior.get(chave, (0, 0, 0))
        if h.tipo == "lancamento":
            contagem[chave] += 1
        saida.append(EventoTrilha(h.id, contagem[chave], h.tipo, h.registrado_em, h.competencia, h.funcionario_id,
                                  h.funcionario_nome, h.passagens, h.refil_dianteiro, h.refil_traseiro,
                                  h.passagens - p0, h.refil_dianteiro - d0, h.refil_traseiro - t0, h.quem))
        anterior[chave] = (h.passagens, h.refil_dianteiro, h.refil_traseiro)
    return sorted(saida, key=lambda e: (e.competencia, normalizar_nome(e.funcionario), e.registrado_em, e.id))


# =================================================================== solicitação do mês
@dataclass
class LinhaResumo:
    funcionario_id: int
    nome: str
    cpf: str | None
    cargo: str
    ativo: bool
    passagens: int
    refil_dianteiro: int
    refil_traseiro: int
    tem_lancamento: bool
    valor_estimado: Decimal
    valor_aprovado: Decimal | None
    pagamento_ok: bool
    forma_pagamento: str
    detalhe: list[calculo.ItemCalc] = field(default_factory=list)

    @property
    def como_calculado(self) -> str:
        if self.detalhe:
            return " · ".join(item.explicar() for item in self.detalhe)
        if self.refil_dianteiro or self.refil_traseiro:
            return "nenhuma regra da loja paga estas vendas"
        return "sem venda no mês"


@dataclass
class ResumoMes:
    competencia: str
    status: str  # rascunho também quando ainda não há solicitação
    solicitacao: Solicitacao | None
    linhas: list[LinhaResumo]
    regras: list[Regra]

    @property
    def total_estimado(self) -> Decimal:
        return sum((l.valor_estimado for l in self.linhas), ZERO)

    @property
    def total_aprovado(self) -> Decimal | None:
        return self.solicitacao.valor_aprovado if self.solicitacao else None

    @property
    def total_pago(self) -> Decimal | None:
        return self.solicitacao.valor_pago if self.solicitacao else None


def _vendas_do_mes(db, loja_id: int, competencia: str, substituir: dict[int, tuple[int, int, int]] | None = None):
    """Funcionários que entram no mês (ativos ou com venda lançada) e as vendas de cada um."""
    lancamentos = {l.funcionario_id: l for l in lancamentos_do_mes(db, loja_id, competencia)}
    funcionarios = [f for f in listar_funcionarios(db, loja_id, incluir_inativos=True)
                    if f.ativo or f.id in lancamentos or f.id in (substituir or {})]
    vendas = {}
    for f in funcionarios:
        l = lancamentos.get(f.id)
        vendas[f.id] = (l.passagens, l.refil_dianteiro, l.refil_traseiro) if l else (0, 0, 0)
    vendas.update(substituir or {})
    return funcionarios, lancamentos, vendas


def estimar_funcionario(db, loja_id: int, competencia: str, funcionario_id: int, refil_dianteiro: int,
                        refil_traseiro: int) -> Decimal:
    """Prévia do lançamento: o cashback deste funcionário se as vendas dele forem as digitadas
    (as dos outros são as já gravadas, o que importa para quem ganha sobre a soma de um cargo)."""
    funcionario = obter_funcionario(db, loja_id, funcionario_id)
    regras = regras_vigentes(db, loja_id, ultimo_dia(competencia))
    funcionarios, _, vendas = _vendas_do_mes(db, loja_id, competencia,
                                             {funcionario.id: (0, int(refil_dianteiro), int(refil_traseiro))})
    itens = calculo.calcular(_regras_calc(regras), [calculo.VendaCalc(f.id, f.cargo, vendas[f.id][1], vendas[f.id][2])
                                                    for f in funcionarios])
    return calculo.total_por_funcionario(itens).get(funcionario.id, ZERO)


def resumo_do_mes(db, loja_id: int, competencia: str) -> ResumoMes:
    """Resumo por funcionário com o cashback estimado. Em rascunho, é calculado na hora com as vendas
    lançadas; depois do envio, mostra o retrato gravado no envio (e o aprovado, quando houver)."""
    validar_competencia(competencia)
    solicitacao = obter_solicitacao(db, loja_id, competencia)
    regras = regras_vigentes(db, loja_id, ultimo_dia(competencia))
    cadastro = {f.id: f for f in listar_funcionarios(db, loja_id, incluir_inativos=True)}

    if solicitacao is not None and solicitacao.status != "rascunho":
        itens_calc = calculo.calcular(_regras_calc(regras), [
            calculo.VendaCalc(i.funcionario_id, i.cargo, i.refil_dianteiro, i.refil_traseiro) for i in solicitacao.itens])
        por_funcionario = defaultdict(list)
        for item in itens_calc:
            por_funcionario[item.funcionario_id].append(item)
        linhas = []
        for item in solicitacao.itens:
            atual = cadastro.get(item.funcionario_id)
            linhas.append(LinhaResumo(
                item.funcionario_id, item.nome, item.cpf, item.cargo, bool(atual and atual.ativo), item.passagens,
                item.refil_dianteiro, item.refil_traseiro, True, item.valor_estimado, item.valor_aprovado,
                bool(atual and pagamento_ok(atual)), descrever_pagamento(atual) if atual else "—",
                por_funcionario[item.funcionario_id]))
        status = solicitacao.status
    else:
        funcionarios, lancamentos, vendas = _vendas_do_mes(db, loja_id, competencia)
        itens_calc = calculo.calcular(_regras_calc(regras), [
            calculo.VendaCalc(f.id, f.cargo, vendas[f.id][1], vendas[f.id][2]) for f in funcionarios])
        por_funcionario = defaultdict(list)
        for item in itens_calc:
            por_funcionario[item.funcionario_id].append(item)
        linhas = [LinhaResumo(
            f.id, f.nome, f.cpf, f.cargo, f.ativo, *vendas[f.id], f.id in lancamentos,
            sum((i.valor for i in por_funcionario[f.id]), ZERO), None, pagamento_ok(f), descrever_pagamento(f),
            por_funcionario[f.id]) for f in funcionarios]
        status = "rascunho"
    linhas.sort(key=lambda l: (normalizar_nome(l.cargo), normalizar_nome(l.nome)))
    return ResumoMes(competencia, status, solicitacao, linhas, regras)


def enviar_solicitacao(db, loja_id: int, competencia: str, quem: str) -> Solicitacao:
    """rascunho → enviada. Grava o retrato de cada funcionário (quantidades e estimado) e trava as vendas do mês.
    Sem trava de data: a loja envia quando quiser."""
    quem = _quem(quem)
    validar_competencia(competencia)
    existente = obter_solicitacao(db, loja_id, competencia)
    if existente is not None and existente.status != "rascunho":
        raise TransicaoInvalida(f"A solicitação de {rotulo_mes(competencia)} já foi enviada em "
                                f"{datahora(existente.enviada_em)} (status: {existente.status}).")
    resumo = resumo_do_mes(db, loja_id, competencia)
    if not any(l.tem_lancamento for l in resumo.linhas):
        raise DadoInvalido(f"Não há vendas lançadas em {rotulo_mes(competencia)}. Lance as vendas antes de enviar.")
    faltando = [l.nome for l in resumo.linhas if l.valor_estimado > 0 and not l.pagamento_ok]
    if faltando:
        raise DadoInvalido("Complete os dados de pagamento (CPF e PIX, ou CPF e conta) de: " + ", ".join(faltando) + ".")
    agora = datetime.now()
    solicitacao = _garantir_solicitacao(db, loja_id, competencia, agora)
    solicitacao.itens = [SolicitacaoItem(
        funcionario_id=l.funcionario_id, nome=l.nome, cpf=l.cpf, cargo=l.cargo, passagens=l.passagens,
        refil_dianteiro=l.refil_dianteiro, refil_traseiro=l.refil_traseiro, valor_estimado=l.valor_estimado,
    ) for l in resumo.linhas]
    solicitacao.valor_estimado = resumo.total_estimado
    solicitacao.status, solicitacao.enviada_em, solicitacao.enviada_por = "enviada", agora, quem
    db.commit()
    return solicitacao


@dataclass
class MesHistorico:
    solicitacao_id: int
    competencia: str
    status: str
    valor_estimado: Decimal
    valor_aprovado: Decimal | None
    valor_pago: Decimal | None
    enviada_em: datetime | None
    aprovada_em: datetime | None
    paga_em: datetime | None
    obs_interna: str | None
    devolucoes: int = 0  # quantas vezes o time interno devolveu o mês para correção


def historico_da_loja(db, loja_id: int) -> list[MesHistorico]:
    """Um item por mês com solicitação, do mais recente para o mais antigo. Em rascunho, o estimado é o de agora."""
    saida = []
    for s in db.scalars(select(Solicitacao).where(Solicitacao.loja_id == loja_id)
                        .options(selectinload(Solicitacao.devolucoes))
                        .order_by(Solicitacao.competencia.desc())):
        estimado = s.valor_estimado if s.status != "rascunho" else resumo_do_mes(db, loja_id, s.competencia).total_estimado
        saida.append(MesHistorico(s.id, s.competencia, s.status, estimado, s.valor_aprovado, s.valor_pago,
                                  s.enviada_em, s.aprovada_em, s.paga_em, s.obs_interna, len(s.devolucoes)))
    return saida
