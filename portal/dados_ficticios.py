"""Dados fictícios do protótipo e a criação do banco do zero.

3 lojas de 2 grupos, 8 a 12 funcionários por loja com cargos variados, regras cargo × produto, 3 meses de
histórico em status diferentes e o mês a solicitar (o anterior ao atual). Tudo inventado: nomes, CNPJs, CPFs,
telefones e e-mails (domínio reservado example.com). CPF e CNPJ têm dígito verificador válido, para passar na
mesma validação do app interno. Os sorteios usam semente fixa: no mesmo dia, o banco sai sempre igual.
"""
import random
import unicodedata
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from portal import calculo
from portal.db import criar_engine
from portal.erros import BancoComDadosReais
from portal.modelos import (
    STATUS,
    Aviso,
    AvisoCampo,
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
from portal.servicos import CAMPOS_BANCO, CAMPOS_PIX, hash_senha, senha_do_grupo  # noqa: F401 (os testes importam daqui)
from portal.texto import cnpj_com_dv, competencia_de, cpf_com_dv, datahora, mes_anterior, normalizar_cpf, proximo_mes

SEMENTE = 20261215
INICIO_REGRAS = date(2026, 1, 1)
P, S = "proprias", "soma_cargos"

# chave, nome da loja, razão social, cidade, DDD, grupo, raiz do CNPJ, filial, quem opera na loja.
# A senha é a do grupo (senha_do_grupo): a mesma para as lojas do mesmo grupo.
LOJAS = [
    ("centro", "Horizonte Veículos Centro", "HORIZONTE COMERCIO DE VEICULOS LTDA", "São Paulo", "11",
     "Horizonte", "41872305", "0001", "Marina Couto"),
    ("norte", "Horizonte Veículos Norte", "HORIZONTE COMERCIO DE VEICULOS LTDA", "São Paulo", "11",
     "Horizonte", "41872305", "0002", "Renato Prado"),
    ("serra", "Serra Azul Automóveis", "SERRA AZUL AUTOMOVEIS LTDA", "Goiânia", "62",
     "Serra Azul", "58126947", "0001", "Luciana Faria"),
]
INTERNO = ("interno", "Equipe de verbas (simulação)", "interno2026")  # login, nome, senha de teste

# cargo, produto, valor por unidade, base, cargos somados (quando a base é a soma de outros cargos)
REGRAS = {
    "Horizonte": [
        ("Consultor", "dianteira", "10.00", P, ""),
        ("Consultor", "traseira", "5.00", P, ""),
        ("Gerente", "dianteira", "2.50", S, "Consultor"),
        ("Gerente", "traseira", "1.25", S, "Consultor"),
        ("Técnico", "refil", "2.00", P, ""),
    ],
    "Serra Azul": [
        ("Consultor", "refil", "12.00", P, ""),
        ("Vendedor de Peças", "refil", "8.00", P, ""),
        ("Técnico", "refil", "4.00", P, ""),
        ("Chefe de Oficina", "refil", "2.00", S, "Técnico"),
    ],
}

# nome, cargo, forma de pagamento (telefone | cpf | email = tipo da chave PIX; conta = conta bancária)
EQUIPES = {
    "centro": [
        ("Ana Paula Ribeiro", "Consultor", "telefone"),
        ("Bruno Henrique Lopes", "Consultor", "cpf"),
        ("Camila Teixeira Duarte", "Consultor", "email"),
        ("Diego Martins Rocha", "Consultor", "telefone"),
        ("Fernanda Alves Pinto", "Consultor", "conta"),
        ("Gustavo Nogueira Lima", "Consultor", "telefone"),
        ("Ricardo Mendes Barros", "Gerente", "cpf"),  # gerente das duas lojas Horizonte: o mesmo CPF nas duas
        ("Jéssica Moura Campos", "Técnico", "telefone"),
        ("Leandro Siqueira Gomes", "Técnico", "email"),
        ("Paulo Vitor Azevedo", "Técnico", "conta"),  # cadastrado pela loja no começo do mês atual
    ],
    "norte": [
        ("Aline Cardoso Freitas", "Consultor", "telefone"),
        ("Caio Fernandes Vidal", "Consultor", "cpf"),
        ("Daniela Prates Souza", "Consultor", "email"),  # trocou a chave PIX de telefone para e-mail
        ("Eduardo Lacerda Neves", "Consultor", "telefone"),
        ("Flávia Rezende Cunha", "Consultor", "conta"),
        ("Marcos Antônio Furtado", "Consultor", "telefone"),  # desativado no fim do mês passado
        ("Ricardo Mendes Barros", "Gerente", "cpf"),
        ("Henrique Batista Melo", "Técnico", "telefone"),
        ("Igor Santana Reis", "Técnico", "telefone"),
        ("Juliana Peixoto Brandão", "Técnico", "email"),
    ],
    "serra": [
        ("Beatriz Fonseca Rangel", "Consultor", "telefone"),
        ("Carlos Eduardo Paiva", "Consultor", "cpf"),
        ("Débora Quintela Assis", "Consultor", "email"),
        ("Fábio Junqueira Matos", "Consultor", "telefone"),
        ("Gabriela Toledo Sampaio", "Consultor", "telefone"),
        ("Hugo Valadares Pires", "Vendedor de Peças", "cpf"),
        ("Isabela Moreira Dantas", "Vendedor de Peças", "telefone"),
        ("João Pedro Arantes", "Técnico", "email"),
        ("Kléber Ribas Monteiro", "Técnico", "conta"),  # trocou agência e conta no mês passado
        ("Lucas Tavares Bueno", "Técnico", "telefone"),
        ("Márcio Albuquerque Leal", "Chefe de Oficina", "cpf"),
    ],
}
SEM_VENDA_PROPRIA = {"Gerente", "Chefe de Oficina"}  # ganham sobre a soma de outro cargo: não lançam venda
FALTA_LANCAR = {"centro": {"Gustavo Nogueira Lima", "Leandro Siqueira Gomes"},  # mês a solicitar ainda incompleto
                "serra": {"Gabriela Toledo Sampaio", "Isabela Moreira Dantas", "Lucas Tavares Bueno"}}
BANCOS = ("001", "033", "077", "104", "237", "260", "341")
CONTA_KLEBER_ANTES = {"codigo_banco": "104", "tipo_conta": "CC", "agencia": "0451", "digito_agencia": None,
                      "conta": "00078912", "digito_conta": "3"}
CONTA_KLEBER_DEPOIS = {**CONTA_KLEBER_ANTES, "agencia": "0452", "conta": "00079934", "digito_conta": "1"}
MOTIVO_DEVOLUCAO = "Confirmar com a loja as vendas lançadas do Diego Martins Rocha antes de aprovar."


def _ascii(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))


def _email(nome: str) -> str:
    partes = _ascii(nome).lower().split()
    return f"{partes[0]}.{partes[-1]}@example.com"


def _momento(competencia: str, dia: int, hora: int, minuto: int) -> datetime:
    ano, mes = (int(p) for p in competencia.split("-"))
    return datetime(ano, mes, dia, hora, minuto)


class _Gerador:
    """Sorteios com semente fixa e a memória de quem já tem CPF e dados de pagamento."""

    def __init__(self, hoje: date):
        self.rng = random.Random(SEMENTE)
        self.limite = datetime.combine(hoje, time(7, 0))  # nada fica no futuro
        self.cpfs: dict[str, str] = {}
        self.pagamentos: dict[str, dict] = {}

    def ate_hoje(self, momento: datetime) -> datetime:
        return min(momento, self.limite)

    def cpf(self, nome: str) -> str:
        if nome not in self.cpfs:
            while True:
                cpf = cpf_com_dv(str(self.rng.randrange(100_000_000, 1_000_000_000)))
                if normalizar_cpf(cpf) and cpf not in self.cpfs.values():
                    break
            self.cpfs[nome] = cpf
        return self.cpfs[nome]

    def telefone(self, ddd: str) -> str:
        return f"{ddd}9{self.rng.randrange(10_000_000, 100_000_000)}"

    def pagamento(self, nome: str, forma: str, ddd: str) -> dict:
        """A mesma pessoa em duas lojas sai com os mesmos dados de pagamento."""
        if nome not in self.pagamentos:
            vazio = {c: None for c in (*CAMPOS_PIX, *CAMPOS_BANCO)}
            if forma == "telefone":
                dados = {**vazio, "tipo_chave_pix": "telefone", "chave_pix": self.telefone(ddd)}
            elif forma == "cpf":
                dados = {**vazio, "tipo_chave_pix": "cpf", "chave_pix": self.cpf(nome)}
            elif forma == "email":
                dados = {**vazio, "tipo_chave_pix": "email", "chave_pix": _email(nome)}
            else:
                dados = {**vazio, "codigo_banco": self.rng.choice(BANCOS),  # 3 opções: mantém a sequência do sorteio
                         "tipo_conta": self.rng.choice(("CC", "PP", "PG")),
                         "agencia": f"{self.rng.randrange(1, 4000):04d}",
                         "digito_agencia": self.rng.choice((None, str(self.rng.randrange(10)))),
                         "conta": f"{self.rng.randrange(1, 1_000_000):08d}", "digito_conta": str(self.rng.randrange(10))}
            self.pagamentos[nome] = dados
        return dict(self.pagamentos[nome])

    def vendas(self, grupo: str, cargo: str) -> tuple[int, int, int]:
        """(passagens, refil dianteiro, refil traseiro) plausíveis para o cargo."""
        r = self.rng
        if cargo == "Consultor":
            d, t = (r.randint(8, 28), r.randint(2, 12)) if grupo == "Horizonte" else (r.randint(5, 18), r.randint(2, 9))
            return d + r.randint(15, 60), d, t
        if cargo == "Vendedor de Peças":
            return 0, r.randint(3, 12), r.randint(1, 6)
        if grupo == "Horizonte":  # técnico
            return 0, r.randint(0, 6), r.randint(0, 3)
        return 0, r.randint(2, 8), r.randint(0, 4)

    def eventos(self, competencia: str, inicio: datetime, fim: datetime) -> list[datetime]:
        """De 1 a 3 gravações: as parciais nos dias 8/15/22 do mês, a última em `fim`."""
        quantas = self.rng.choice((1, 2, 3))
        parciais = [_momento(competencia, dia, self.rng.randint(9, 18), self.rng.randint(0, 59))
                    for dia in (8, 15, 22)[:quantas - 1]]
        return [m for m in parciais if inicio < m < fim] + [fim]


def popular(db: Session, hoje: date) -> None:
    g = _Gerador(hoje)
    atual = competencia_de(hoje)
    m1 = mes_anterior(atual)  # o mês que a loja solicita agora
    m2, m3, m4 = mes_anterior(m1), mes_anterior(mes_anterior(m1)), mes_anterior(mes_anterior(mes_anterior(m1)))
    historia = [m4, m3, m2, m1]
    plano = {
        "centro": {m4: "paga", m3: "aprovada", m2: "enviada", m1: "rascunho"},
        "norte": {m4: "paga", m3: "paga", m2: "aprovada", m1: "enviada"},
        "serra": {m4: "paga", m3: "paga", m2: "aprovada", m1: "rascunho"},
    }
    interno_nome = INTERNO[1]
    inicio = _momento(mes_anterior(m4), 1, 9, 0)  # quando os cadastros foram trazidos para o portal

    grupos = {nome: Grupo(nome=nome, senha_hash=hash_senha(senha_do_grupo(nome))) for nome in REGRAS}
    db.add_all(grupos.values())
    db.flush()
    lojas, info = {}, {}
    for chave, nome, razao, cidade, ddd, grupo, raiz, filial, operador in LOJAS:
        loja = Loja(cnpj=cnpj_com_dv(raiz, filial), razao_social=razao, nome=nome, cidade=cidade,
                    grupo_id=grupos[grupo].id, senha_hash=None, ativo=True)  # a senha é a do grupo
        db.add(loja)
        lojas[chave], info[chave] = loja, {"ddd": ddd, "grupo": grupo, "operador": operador}
    db.add(UsuarioInterno(login=INTERNO[0], nome=interno_nome, senha_hash=hash_senha(INTERNO[2])))
    db.flush()
    regras_calc = {}
    for chave, loja in lojas.items():
        regras = [Regra(loja_id=loja.id, cargo=c, produto=p, valor=Decimal(v), base=b, cargos_base=cb,
                        vigencia_inicio=INICIO_REGRAS) for c, p, v, b, cb in REGRAS[info[chave]["grupo"]]]
        db.add_all(regras)
        db.flush()
        regras_calc[chave] = [calculo.RegraCalc(r.id, r.cargo, r.produto, r.valor, r.base, frozenset(r.lista_cargos_base))
                              for r in regras]

    # ---------------- funcionários (e os avisos de cadastro que a história pede)
    funcionarios: dict[tuple[str, str], Funcionario] = {}
    for chave, equipe in EQUIPES.items():
        for nome, cargo, forma in equipe:
            dados = g.pagamento(nome, forma, info[chave]["ddd"])
            email = dados["chave_pix"] if forma == "email" else (_email(nome) if g.rng.random() < 0.4 else None)
            criado = inicio
            if nome == "Paulo Vitor Azevedo":
                criado = g.ate_hoje(_momento(atual, 2, 14, 20))
            if nome == "Daniela Prates Souza":
                dados = {**dados, "tipo_chave_pix": "telefone", "chave_pix": g.telefone(info[chave]["ddd"])}  # antes
            if nome == "Kléber Ribas Monteiro":
                dados = {**dados, **CONTA_KLEBER_ANTES}
            f = Funcionario(loja_id=lojas[chave].id, nome=nome, cpf=g.cpf(nome), cargo=cargo, email=email, ativo=True,
                            criado_em=criado, atualizado_em=criado, **dados)
            db.add(f)
            funcionarios[(chave, nome)] = f
    db.flush()

    def avisar(chave, nome, acao, mudancas, quando):
        f = funcionarios[(chave, nome)]
        db.add(Aviso(loja_id=f.loja_id, funcionario_id=f.id, acao=acao, quem=info[chave]["operador"], quando=quando,
                     campos=[AvisoCampo(campo=c, antes=a, depois=d) for c, a, d in mudancas]))
        f.atualizado_em = quando

    paulo = funcionarios[("centro", "Paulo Vitor Azevedo")]
    avisar("centro", paulo.nome, "cadastro",
           [(c, None, getattr(paulo, c)) for c in ("nome", "cpf", "cargo", "email", *CAMPOS_PIX, *CAMPOS_BANCO)
            if getattr(paulo, c) is not None], paulo.criado_em)
    daniela = funcionarios[("norte", "Daniela Prates Souza")]
    telefone_antes, email_depois = daniela.chave_pix, _email(daniela.nome)
    daniela.tipo_chave_pix, daniela.chave_pix = "email", email_depois
    avisar("norte", daniela.nome, "alteracao", [("tipo_chave_pix", "telefone", "email"),
                                                ("chave_pix", telefone_antes, email_depois)], _momento(m1, 18, 10, 42))
    kleber = funcionarios[("serra", "Kléber Ribas Monteiro")]
    for campo, valor in CONTA_KLEBER_DEPOIS.items():
        setattr(kleber, campo, valor)
    avisar("serra", kleber.nome, "alteracao",
           [(c, CONTA_KLEBER_ANTES[c], CONTA_KLEBER_DEPOIS[c]) for c in CAMPOS_BANCO
            if CONTA_KLEBER_ANTES[c] != CONTA_KLEBER_DEPOIS[c]], _momento(m1, 25, 9, 13))
    # o mesmo CPF no Centro e no Norte: o Norte trocou a chave PIX e o Centro ficou com a antiga (vale a mais recente)
    ricardo = funcionarios[("norte", "Ricardo Mendes Barros")]
    tipo_antes, chave_antes = ricardo.tipo_chave_pix, ricardo.chave_pix
    ricardo.tipo_chave_pix, ricardo.chave_pix = "email", _email(ricardo.nome)
    avisar("norte", ricardo.nome, "alteracao", [("tipo_chave_pix", tipo_antes, "email"),
                                                ("chave_pix", chave_antes, ricardo.chave_pix)], _momento(m1, 20, 16, 30))
    marcos = funcionarios[("norte", "Marcos Antônio Furtado")]
    marcos.ativo = False
    avisar("norte", marcos.nome, "desativacao", [("ativo", "ativo", "inativo")], _momento(m1, 28, 17, 5))

    # ---------------- vendas, trilha e solicitações mês a mês
    for chave, loja in lojas.items():
        operador, grupo = info[chave]["operador"], info[chave]["grupo"]
        for competencia in historia:
            status = plano[chave][competencia]
            equipe = [f for (c, _n), f in funcionarios.items() if c == chave
                      and f.criado_em <= _momento(proximo_mes(competencia), 2, 23, 59)]
            vendas: dict[int, tuple[int, int, int]] = {}
            for f in equipe:
                if f.cargo in SEM_VENDA_PROPRIA:
                    continue
                if status == "rascunho" and f.nome in FALTA_LANCAR.get(chave, set()):
                    continue
                p, d, t = g.vendas(grupo, f.cargo)
                if chave == "serra" and competencia == m4 and f.nome == "Lucas Tavares Bueno":
                    p, d, t = 0, 5, 3  # o mês do ajuste: 2 desses traseiros eram de garantia
                vendas[f.id] = (p, d, t)
                fim = _momento(proximo_mes(competencia), 2, g.rng.randint(9, 17), g.rng.randint(0, 59))
                if f is marcos and competencia == m1:
                    fim = _momento(m1, 22, 18, 0)  # lançou antes de ser desativado
                if f is paulo:
                    fim = _momento(atual, 2, 15, 5)
                momentos = [g.ate_hoje(m) for m in g.eventos(competencia, f.criado_em, g.ate_hoje(fim))]
                for i, momento in enumerate(momentos, start=1):
                    fracao = i / len(momentos)
                    parcial = (p, d, t) if i == len(momentos) else tuple(round(x * fracao) for x in (p, d, t))
                    db.add(LancamentoHistorico(loja_id=loja.id, funcionario_id=f.id, competencia=competencia,
                                               tipo="lancamento", passagens=parcial[0], refil_dianteiro=parcial[1],
                                               refil_traseiro=parcial[2], funcionario_nome=f.nome, quem=operador,
                                               registrado_em=momento))
                db.add(Lancamento(loja_id=loja.id, funcionario_id=f.id, competencia=competencia, passagens=p,
                                  refil_dianteiro=d, refil_traseiro=t, atualizado_em=momentos[-1], atualizado_por=operador))

            primeiro = _momento(competencia, 8, 9, 0)
            solicitacao = Solicitacao(loja_id=loja.id, competencia=competencia, status="rascunho",
                                      criada_em=g.ate_hoje(primeiro))
            db.add(solicitacao)
            if status == "rascunho":
                continue
            itens = calculo.calcular(regras_calc[chave], [calculo.VendaCalc(f.id, f.cargo, *vendas.get(f.id, (0, 0, 0))[1:])
                                                          for f in equipe])
            totais = calculo.total_por_funcionario(itens)
            seguinte = proximo_mes(competencia)
            solicitacao.status = status
            solicitacao.enviada_em = g.ate_hoje(_momento(seguinte, 3, 9, g.rng.randint(5, 55)))
            solicitacao.enviada_por = operador
            for f in sorted(equipe, key=lambda x: (x.cargo, x.nome)):
                p, d, t = vendas.get(f.id, (0, 0, 0))
                estimado = totais.get(f.id, Decimal("0.00"))
                solicitacao.itens.append(SolicitacaoItem(funcionario_id=f.id, nome=f.nome, cpf=f.cpf, cargo=f.cargo,
                                                         passagens=p, refil_dianteiro=d, refil_traseiro=t,
                                                         valor_estimado=estimado))
            solicitacao.valor_estimado = sum((i.valor_estimado for i in solicitacao.itens), Decimal("0.00"))
            if chave == "centro" and competencia == m2:  # devolvida uma vez para conferência e reenviada sem mudança
                solicitacao.devolucoes.append(Devolucao(
                    quem=interno_nome, quando=g.ate_hoje(_momento(seguinte, 4, 10, 15)), motivo=MOTIVO_DEVOLUCAO,
                    enviada_em=solicitacao.enviada_em, enviada_por=operador, valor_estimado=solicitacao.valor_estimado))
                solicitacao.enviada_em = g.ate_hoje(_momento(seguinte, 4, 16, 40))
            if status in ("aprovada", "paga"):
                for item in solicitacao.itens:
                    item.valor_aprovado = item.valor_estimado
                    if chave == "serra" and competencia == m4 and item.nome == "Lucas Tavares Bueno":
                        item.valor_aprovado = item.valor_estimado - Decimal("8.00")
                        solicitacao.obs_interna = ("Conferência: 2 refis traseiros do Lucas Tavares Bueno eram de "
                                                   "garantia e saíram do cálculo (2 × R$ 4,00).")
                solicitacao.valor_aprovado = sum((i.valor_aprovado for i in solicitacao.itens), Decimal("0.00"))
                solicitacao.aprovada_em = g.ate_hoje(_momento(seguinte, 9, 15, g.rng.randint(0, 59)))
                solicitacao.aprovada_por = interno_nome
            if status == "paga":
                solicitacao.valor_pago = solicitacao.valor_aprovado
                solicitacao.paga_em = g.ate_hoje(_momento(seguinte, 15, 11, g.rng.randint(0, 59)))
                solicitacao.paga_por = interno_nome
    db.commit()


def resumo_do_banco(db: Session) -> dict[str, int]:
    def contar(modelo, *filtros) -> int:
        return db.scalar(select(func.count()).select_from(modelo).where(*filtros))

    resumo = {"grupos": contar(Grupo), "lojas": contar(Loja), "funcionarios": contar(Funcionario),
              "regras": contar(Regra), "lancamentos (acumulado do mes)": contar(Lancamento),
              "gravacoes na trilha": contar(LancamentoHistorico), "avisos de cadastro": contar(Aviso),
              "devolucoes para correcao": contar(Devolucao), "solicitacoes": contar(Solicitacao)}
    for status in STATUS:
        resumo[f"  {status}"] = contar(Solicitacao, Solicitacao.status == status)
    return resumo


def carga_no_banco(caminho: Path | str) -> Carga | None:
    """A última carga de dados reais gravada no arquivo (None se o arquivo não existe ou tem só dados fictícios)."""
    caminho = Path(caminho)
    if not caminho.exists():
        return None
    engine = criar_engine(caminho)
    try:
        if not inspect(engine).has_table(Carga.__tablename__):
            return None
        with Session(engine, expire_on_commit=False) as db:
            return db.scalar(select(Carga).order_by(Carga.feita_em.desc(), Carga.id.desc()).limit(1))
    finally:
        engine.dispose()


def recriar_banco(caminho: Path | str, hoje: date | None = None, forcar: bool = False) -> dict[str, int]:
    """Apaga o banco e cria de novo, com os dados fictícios. Se o portal estiver aberto e o Windows não deixar
    apagar o arquivo, apaga as tabelas dentro dele: o resultado é o mesmo.
    Banco com os dados reais do app interno (tabela cargas) só é apagado com forcar=True."""
    caminho = Path(caminho)
    carga = None if forcar else carga_no_banco(caminho)
    if carga is not None:
        raise BancoComDadosReais(
            f"{caminho} tem os dados reais importados do app interno em {datahora(carga.feita_em)}: o seed de "
            "demonstração não apaga esse banco. Para a demonstração, use outro arquivo (variável PORTAL_DB).")
    caminho.parent.mkdir(parents=True, exist_ok=True)
    try:
        caminho.unlink(missing_ok=True)
        apagou = True
    except PermissionError:
        apagou = False
    engine = criar_engine(caminho)
    try:
        if not apagou:
            Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        with Session(engine, expire_on_commit=False) as db:
            popular(db, hoje or date.today())
            return resumo_do_banco(db)
    finally:
        engine.dispose()
