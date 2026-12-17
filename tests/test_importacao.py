"""Carga dos dados reais do app interno (portal/importacao.py), com um app interno inventado que tem os casos difíceis
do banco de verdade: loja sem CNPJ, loja sem regra, pessoa sem CPF, conta sem tipo, mesma pessoa em duas lojas,
vínculo inativo, refil sem separar dianteiro e traseiro, complemento pago e a pagar, regra anulada.

Nada aqui toca o MySQL: a leitura do app interno (ler_app_interno) é a única parte que fala com ele, e o resto
recebe a Origem pronta. Os meses são relativos a hoje, porque as telas escolhem os meses a partir de hoje.
"""
import os
import re
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select
from streamlit.testing.v1 import AppTest

from portal import importacao, servicos
from portal.dados_ficticios import recriar_banco
from portal.db import criar_engine, nova_sessao
from portal.erros import BancoComDadosReais, UsoDepoisDaCarga
from portal.importacao import (ORIGEM, ApuracaoOrigem, ClienteOrigem, Origem, PessoaOrigem, RegraOrigem, UsuarioOrigem,
                               VerbaOrigem, VinculoOrigem, importar)
from portal.modelos import Funcionario, Lancamento, LancamentoHistorico, Loja, Regra, Solicitacao, UsuarioInterno
from portal.texto import cnpj_com_dv, competencia_de, cpf_com_dv, mes_anterior, ultimo_dia

PASTA_PORTAL = Path(__file__).resolve().parent.parent
M1 = mes_anterior(competencia_de(date.today()))  # o mês a solicitar (papel do "novembro")
M2 = mes_anterior(M1)  # o mês anterior (papel do "outubro")
INICIO = date(2020, 1, 1)
CNPJ = {"centro": cnpj_com_dv("11222333", "0001"), "sul": cnpj_com_dv("11222333", "0002"),
        "vale": cnpj_com_dv("44555666", "0001"), "pecas": cnpj_com_dv("44555666", "0002"),
        "solar": cnpj_com_dv("77888999", "0001"), "antiga": cnpj_com_dv("12121212", "0001")}
CPF = {n: cpf_com_dv(base) for n, base in (("ana", "123456789"), ("bruno", "234567891"), ("carla", "345678912"),
                                            ("elisa", "456789123"), ("fabio", "567891234"), ("gil", "678912345"))}
CPF_INVALIDO = cpf_com_dv("789123456")[:-1] + str((int(cpf_com_dv("789123456")[-1]) + 1) % 10)
SENHA_INTERNA = "segredo123"
ID = {"centro": 1, "sul": 2, "vale": 3, "solar": 4, "leste": 5, "antiga": 6, "pecas": 7}
D, T, R = "dianteira", "traseira", "refil"


ONTEM = datetime.combine(date.today() - timedelta(days=1), datetime.min.time())


def _momento(competencia: str, dias_depois: int, hora: int = 10) -> datetime:
    """Dias depois do fim do mês, nunca depois de ontem: o app interno só tem cálculo e pagamento no passado (num
    dia 3, "6 dias depois do fim do mês anterior" seria futuro, e a carga veria um pagamento posterior a ela)."""
    momento = datetime.combine(ultimo_dia(competencia), datetime.min.time()) + timedelta(days=dias_depois, hours=hora)
    return min(momento, ONTEM + timedelta(hours=hora))


def origem_de_teste() -> Origem:
    clientes = [
        ClienteOrigem(ID["centro"], CNPJ["centro"], "AURORA VEICULOS LTDA", "Aurora Centro", "São Paulo", "Aurora", True),
        ClienteOrigem(ID["sul"], CNPJ["sul"], "AURORA VEICULOS LTDA", "Aurora Sul", "São Paulo", "Aurora", True),
        ClienteOrigem(ID["vale"], CNPJ["vale"], "VALE VERDE AUTO LTDA", "Vale Verde Matriz", "Goiânia", "Vale Verde",
                      True),
        ClienteOrigem(ID["solar"], CNPJ["solar"], "SOLAR MOTORS LTDA", "Solar Motors", "Campinas", None, True),
        ClienteOrigem(ID["leste"], None, "", "Aurora Leste", None, "Aurora", True),  # CNPJ pendente
        ClienteOrigem(ID["antiga"], CNPJ["antiga"], "ANTIGA LTDA", "Antiga Ltda", "Goiânia", None, False),
        ClienteOrigem(ID["pecas"], CNPJ["pecas"], "PECAS DO NORTE COMERCIO LTDA", "PECAS DO NORTE COMERCIO LTDA",
                      "Goiânia", "Vale Verde", True),  # sem nome curto, sem regra e sem equipe
    ]
    aurora = [("Consultor", D, "10.00", "proprias", ()), ("Consultor", T, "5.00", "proprias", ()),
              ("Gerente", D, "2.50", "soma_cargos", ("Consultor",)),
              ("Gerente", T, "1.25", "soma_cargos", ("Consultor",))]
    regras = [RegraOrigem(ID[loja], c, p, Decimal(v), b, cb, INICIO) for loja in ("centro", "sul", "leste")
              for c, p, v, b, cb in aurora]
    regras.append(RegraOrigem(ID["centro"], "Gerente", D, Decimal("1.25"), "soma_cargos", ("Consultor",), INICIO,
                              INICIO - timedelta(days=1)))  # anulada: nunca valeu
    regras += [RegraOrigem(ID["vale"], "Consultor", R, Decimal("20.00"), "proprias", (), INICIO),
               RegraOrigem(ID["vale"], "Técnico", R, Decimal("5.00"), "proprias", (), INICIO),
               RegraOrigem(ID["solar"], "Consultor", D, Decimal("15.00"), "proprias", (), INICIO),
               RegraOrigem(ID["solar"], "Consultor", T, Decimal("7.00"), "proprias", (), INICIO)]
    pessoas = [
        PessoaOrigem(1, "Ana Lima Souza", CPF["ana"], tipo_chave_pix="telefone", chave_pix="11987654321"),
        PessoaOrigem(2, "Bruno Reis Alves", CPF["bruno"], codigo_banco="077", agencia="0001", conta="0012345",
                     digito_conta="6"),  # conta sem o tipo
        PessoaOrigem(3, "Carla Duarte Gomes", CPF["carla"], tipo_chave_pix="email", chave_pix="carla@example.com"),
        PessoaOrigem(4, "Davi", None),  # uma palavra, sem CPF, sem pagamento
        PessoaOrigem(5, "Elisa Prado Lima", CPF["elisa"], tipo_chave_pix="cpf", chave_pix=CPF["elisa"]),
        PessoaOrigem(6, "Fabio Torres Neto", CPF["fabio"], tipo_chave_pix="telefone", chave_pix="62987650000"),
        PessoaOrigem(7, "Gil Mota Ramos", CPF["gil"], tipo_chave_pix="telefone", chave_pix="62987651111"),
        PessoaOrigem(8, "Hugo Nunes Costa", None),
        PessoaOrigem(9, "Iris Campos Leal", None),
        PessoaOrigem(10, "Joana Prates Dias", CPF_INVALIDO, tipo_chave_pix="telefone", chave_pix="123"),
    ]
    vinculos = [VinculoOrigem(1, 1, ID["centro"], "Consultor", True), VinculoOrigem(2, 2, ID["centro"], "Consultor", True),
                VinculoOrigem(3, 3, ID["centro"], "Gerente", True), VinculoOrigem(4, 3, ID["sul"], "Gerente", True),
                VinculoOrigem(5, 4, ID["sul"], "Consultor", True), VinculoOrigem(6, 5, ID["sul"], "Consultor", False),
                VinculoOrigem(7, 6, ID["vale"], "Consultor", True), VinculoOrigem(8, 7, ID["vale"], "Técnico", True),
                VinculoOrigem(9, 8, ID["solar"], "Consultor", True), VinculoOrigem(10, 10, ID["solar"], "Consultor", True),
                VinculoOrigem(11, 9, ID["leste"], "Consultor", True)]
    apuracoes = [ApuracaoOrigem(1, M2, 10, 4), ApuracaoOrigem(2, M2, 6, 2), ApuracaoOrigem(3, M2, 0, 0),
                 ApuracaoOrigem(5, M2, 3, 1), ApuracaoOrigem(6, M2, 5, 0),
                 ApuracaoOrigem(7, M2, refil=7), ApuracaoOrigem(8, M2, refil=4),
                 ApuracaoOrigem(9, M2, 2, 1), ApuracaoOrigem(10, M2, 0, 0), ApuracaoOrigem(11, M2, 1, 0),
                 ApuracaoOrigem(1, M1, 8, 3), ApuracaoOrigem(2, M1, 4, 1)]  # em M1 a gerente não tem linha
    pago_m2, pago_m1 = _momento(M2, 20), _momento(M1, 6)

    def paga(vinculo, comp, valor, quando, complemento=False):
        return VerbaOrigem(vinculo, comp, Decimal(valor), "paga", _momento(comp, 2), complemento, quando)

    def gerada(vinculo, comp, valor, complemento=False):
        return VerbaOrigem(vinculo, comp, Decimal(valor), "gerada", _momento(comp, 2), complemento)

    verbas = [
        # Centro, M2: paga; a gerente recebeu pela regra antiga e tem o complemento ainda a pagar (20,00)
        paga(1, M2, "100.00", pago_m2), paga(1, M2, "20.00", pago_m2), paga(2, M2, "60.00", pago_m2),
        paga(2, M2, "10.00", pago_m2), paga(3, M2, "20.00", pago_m2), paga(3, M2, "7.50", pago_m2),
        gerada(3, M2, "20.00", complemento=True),
        # Sul, M2: calculada e não paga (no portal: enviada); a inativa vendeu e conta na soma da gerente
        gerada(5, M2, "30.00"), gerada(5, M2, "5.00"), gerada(6, M2, "50.00"), gerada(4, M2, "20.00"),
        gerada(4, M2, "1.25"),
        # Vale Verde, M2: paga, refil sem separar
        paga(7, M2, "140.00", pago_m2), paga(8, M2, "20.00", pago_m2),
        # Solar, M2: calculada
        gerada(9, M2, "30.00"), gerada(9, M2, "7.00"),
        # Leste (sem CNPJ): não entra
        gerada(11, M2, "10.00"),
        # Centro, M1: paga, com complemento já pago (15,00) para a gerente, que não tem linha de apuração
        paga(1, M1, "80.00", pago_m1), paga(1, M1, "15.00", pago_m1), paga(2, M1, "40.00", pago_m1),
        paga(2, M1, "5.00", pago_m1), paga(3, M1, "15.00", pago_m1), paga(3, M1, "5.00", pago_m1),
        paga(3, M1, "15.00", pago_m1, complemento=True),
    ]
    hash_interno = servicos.hash_senha(SENHA_INTERNA)
    usuarios = [UsuarioOrigem("Admin", "Equipe Teste", hash_interno, True),
                UsuarioOrigem("suporte", "Seu Nome", hash_interno, True),  # o exemplo do README do app interno
                UsuarioOrigem("antigo", "Ex Usuário", "!desativado", False)]
    return Origem(clientes, regras, pessoas, vinculos, apuracoes, verbas, usuarios)


@pytest.fixture(scope="module")
def banco_importado_modelo(tmp_path_factory) -> tuple[Path, importacao.Resultado]:
    caminho = tmp_path_factory.mktemp("importado") / "portal.db"
    return caminho, importar(origem_de_teste(), caminho)


@pytest.fixture
def importado(banco_importado_modelo, tmp_path, monkeypatch) -> Path:
    caminho = tmp_path / "portal.db"
    shutil.copyfile(banco_importado_modelo[0], caminho)
    monkeypatch.setenv("PORTAL_DB", str(caminho))
    return caminho


@pytest.fixture
def resultado(banco_importado_modelo) -> importacao.Resultado:
    return banco_importado_modelo[1]


@pytest.fixture
def db_importado(importado):
    engine = criar_engine(importado)
    sessao = nova_sessao(engine)
    yield sessao
    sessao.close()
    engine.dispose()


def _loja(db, chave: str) -> Loja:
    return db.scalar(select(Loja).where(Loja.cnpj == CNPJ[chave]))


def _tipos(resultado, loja: str = None) -> set[str]:
    return {p.tipo for p in resultado.pendencias if loja is None or p.loja == loja}


# ------------------------------------------------------------------ lojas, grupos e senhas
def test_lojas_com_cnpj_entram_e_a_sem_cnpj_fica_na_lista(db_importado, resultado):
    nomes = {l.nome for l in db_importado.scalars(select(Loja))}
    assert nomes == {"Aurora Centro", "Aurora Sul", "Vale Verde Matriz", "Solar Motors", "Antiga Ltda",
                     "PECAS DO NORTE COMERCIO LTDA"}
    [sem_cnpj] = [p for p in resultado.pendencias if p.tipo == "loja_sem_cnpj"]
    assert sem_cnpj.loja == "Aurora Leste" and "1 funcionário(s) ativo(s)" in sem_cnpj.texto
    assert resultado.resumo["lojas fora (sem CNPJ)"] == 1


def test_senha_do_grupo_no_modelo_aprovado_e_loja_sem_grupo_com_a_dela(db_importado):
    entrar = servicos.autenticar_loja
    assert entrar(db_importado, CNPJ["centro"], "aurora00$").nome == "Aurora Centro"
    assert entrar(db_importado, CNPJ["sul"], "aurora00$").nome == "Aurora Sul"  # a mesma senha, outra loja
    assert entrar(db_importado, CNPJ["vale"], "valeverde00$").nome == "Vale Verde Matriz"
    assert entrar(db_importado, CNPJ["solar"], "solarmotors00$").nome == "Solar Motors"
    assert entrar(db_importado, CNPJ["centro"], "valeverde00$") is None  # senha de outro grupo
    assert entrar(db_importado, CNPJ["antiga"], "antigaltda00$") is None  # loja inativa não entra


def test_usuario_interno_ativo_entra_com_a_senha_do_app_interno(db_importado, resultado):
    assert [u.login for u in db_importado.scalars(select(UsuarioInterno))] == ["admin", "suporte"]
    assert servicos.autenticar_interno(db_importado, "ADMIN", SENHA_INTERNA).nome == "Equipe Teste"
    assert servicos.autenticar_interno(db_importado, "antigo", "qualquer") is None
    [exemplo] = [p for p in resultado.pendencias if p.tipo == "usuario_nome_exemplo"]
    assert exemplo.texto == "login suporte"  # o nome do exemplo do README vai para a lista do que preencher


def test_loja_sem_regra_sem_equipe_e_sem_nome_curto_vai_para_a_lista(resultado):
    assert {"loja_sem_regra", "loja_sem_equipe", "loja_sem_nome"} <= _tipos(resultado, "PECAS DO NORTE COMERCIO LTDA")


# ------------------------------------------------------------------ regras e funcionários
def test_regras_entram_sem_a_anulada(db_importado, resultado):
    centro = _loja(db_importado, "centro")
    regras = list(db_importado.scalars(select(Regra).where(Regra.loja_id == centro.id)))
    assert len(regras) == 4 and resultado.resumo["regras anuladas (não entram)"] == 1
    gerente = next(r for r in regras if r.cargo == "Gerente" and r.produto == D)
    assert (gerente.valor, gerente.base, gerente.lista_cargos_base) == (Decimal("2.50"), "soma_cargos", ["Consultor"])


def test_um_funcionario_por_vinculo_com_os_dados_de_pagamento(db_importado):
    todos = list(db_importado.scalars(select(Funcionario)))
    assert len(todos) == 10  # os 11 vínculos menos o da loja sem CNPJ
    carla = [f for f in todos if f.nome == "Carla Duarte Gomes"]
    assert len(carla) == 2 and {f.cpf for f in carla} == {CPF["carla"]}  # mesma pessoa em duas lojas
    bruno = next(f for f in todos if f.nome == "Bruno Reis Alves")
    assert (bruno.codigo_banco, bruno.agencia, bruno.conta, bruno.tipo_conta) == ("077", "0001", "0012345", None)
    assert servicos.pagamento_ok(bruno)  # paga pela conta; o tipo fica na lista do que falta
    elisa = next(f for f in todos if f.nome == "Elisa Prado Lima")
    assert not elisa.ativo  # o vínculo inativo entra inativo


def test_sem_cpf_entra_vazio_e_nao_recebe(db_importado, resultado):
    davi = db_importado.scalar(select(Funcionario).where(Funcionario.nome == "Davi"))
    assert davi.cpf is None and not servicos.pagamento_ok(davi)
    assert {"sem_cpf", "sem_pagamento", "nome_curto"} <= _tipos(resultado, "Aurora Sul")
    joana = db_importado.scalar(select(Funcionario).where(Funcionario.nome == "Joana Prates Dias"))
    assert joana.cpf is None and joana.chave_pix is None  # inválidos no app interno entram vazios
    assert {"cpf_invalido", "pix_invalido", "sem_pagamento", "sem_cpf"} & _tipos(resultado, "Solar Motors") == {
        "cpf_invalido", "pix_invalido", "sem_pagamento", "sem_cpf"}
    assert "conta_sem_tipo" in _tipos(resultado, "Aurora Centro")


def test_quem_nao_tem_cpf_nao_vira_a_mesma_pessoa_na_visao_interna(db_importado):
    from portal import interno

    sem_cpf = db_importado.scalars(select(Funcionario).where(Funcionario.cpf.is_(None))).all()
    assert len({f.loja_id for f in sem_cpf}) >= 2  # gente sem CPF em mais de uma loja
    assert interno.divergencias_de_pagamento(db_importado) == []  # e a Carla, nas duas lojas, tem o mesmo PIX


def test_a_loja_completa_o_cpf_e_o_aviso_registra(db_importado):
    sul = _loja(db_importado, "sul")
    davi = db_importado.scalar(select(Funcionario).where(Funcionario.nome == "Davi"))
    dados = servicos.DadosFuncionario(nome="Davi Souza Melo", cpf=cpf_com_dv("891234567"), cargo="Consultor",
                                      tipo_chave_pix="cpf", chave_pix="")
    aviso = servicos.alterar_funcionario(db_importado, sul.id, davi.id, dados, "Operador da loja")
    campos = {c.campo: (c.antes, c.depois) for c in aviso.campos}
    assert campos["cpf"] == (None, cpf_com_dv("891234567")) and servicos.pagamento_ok(davi)


# ------------------------------------------------------------------ os meses que o app interno já calculou
def _solicitacao(db, chave: str, competencia: str) -> Solicitacao:
    return db.scalar(select(Solicitacao).where(Solicitacao.loja_id == _loja(db, chave).id,
                                               Solicitacao.competencia == competencia))


def test_mes_pago_com_complemento_a_pagar(db_importado, resultado):
    s = _solicitacao(db_importado, "centro", M2)
    assert s.status == "paga" and s.enviada_por == ORIGEM
    assert (s.valor_estimado, s.valor_aprovado, s.valor_pago) == (Decimal("237.50"), Decimal("237.50"),
                                                                 Decimal("217.50"))
    assert "R$ 20,00 de complemento" in s.obs_interna and "ainda a pagar" in s.obs_interna
    assert s.paga_por == "time interno" and s.paga_em == _momento(M2, 20)
    carla = next(i for i in s.itens if i.cargo == "Gerente")
    assert (carla.valor_estimado, carla.valor_aprovado) == (Decimal("47.50"), Decimal("47.50"))
    assert "complemento_a_pagar" in _tipos(resultado, "Aurora Centro")


def test_mes_pago_com_complemento_ja_pago_e_gerente_sem_linha_de_apuracao(db_importado):
    s = _solicitacao(db_importado, "centro", M1)
    assert (s.status, s.valor_pago) == ("paga", Decimal("175.00")) and "já pago" in s.obs_interna
    carla = next(i for i in s.itens if i.cargo == "Gerente")
    assert (carla.refil_dianteiro, carla.refil_traseiro, carla.valor_estimado) == (0, 0, Decimal("35.00"))


def test_mes_calculado_e_nao_pago_vira_enviada(db_importado, resultado):
    s = _solicitacao(db_importado, "sul", M2)
    assert (s.status, s.valor_estimado, s.valor_aprovado, s.valor_pago) == ("enviada", Decimal("106.25"), None, None)
    assert {i.nome for i in s.itens} == {"Davi", "Elisa Prado Lima", "Carla Duarte Gomes"}
    assert {p.loja for p in resultado.pendencias if p.tipo == "mes_enviado"} == {"Aurora Sul", "Solar Motors"}


def test_refil_sem_separar_aparece_como_dianteiro_com_observacao(db_importado):
    s = _solicitacao(db_importado, "vale", M2)
    assert {(i.nome, i.refil_dianteiro, i.refil_traseiro) for i in s.itens} == {("Fabio Torres Neto", 7, 0),
                                                                              ("Gil Mota Ramos", 4, 0)}
    assert "sem separar dianteiro e traseiro" in s.obs_interna


def test_vendas_e_trilha_dos_meses_importados(db_importado, resultado):
    lancamentos = list(db_importado.scalars(select(Lancamento)))
    assert len(lancamentos) == resultado.resumo["lancamentos (vendas dos meses importados)"] == 10
    assert all(l.atualizado_por == ORIGEM for l in lancamentos)
    gerente_centro = db_importado.scalar(select(Funcionario).where(
        Funcionario.nome == "Carla Duarte Gomes", Funcionario.loja_id == _loja(db_importado, "centro").id))
    assert not any(l.funcionario_id == gerente_centro.id for l in lancamentos)  # gerente não lança
    trilha = list(db_importado.scalars(select(LancamentoHistorico)))
    assert len(trilha) == 10 and {h.quem for h in trilha} == {ORIGEM}


def test_o_mes_importado_trava_as_vendas_e_o_envio(db_importado):
    centro = _loja(db_importado, "centro")
    ana = db_importado.scalar(select(Funcionario).where(Funcionario.nome == "Ana Lima Souza"))
    with pytest.raises(Exception, match="não mudam mais"):
        servicos.salvar_lancamento(db_importado, centro.id, ana.id, M1, 0, 1, 1, "Loja")
    with pytest.raises(Exception, match="já foi enviada"):
        servicos.enviar_solicitacao(db_importado, centro.id, M1, "Loja")


def test_conferencia_o_portal_recalcula_igual_ao_app_interno(db_importado, resultado):
    assert resultado.diferencas == []
    s = _solicitacao(db_importado, "sul", M2)
    s.itens[0].valor_estimado += Decimal("1.00")  # uma diferença de propósito: a conferência acha
    db_importado.flush()
    assert len(importacao.conferir(db_importado)) == 1


def test_pendencias_nao_tem_cpf_nem_chave_pix(resultado):
    texto = importacao.texto_pendencias(resultado.pendencias)
    assert not re.search(r"\d{11}", texto) and "example.com" not in texto
    assert "Davi" in texto and "O que fazer" in texto


# ------------------------------------------------------------------ proteção do banco real
def test_importar_guarda_copia_e_substitui_o_banco_ficticio(tmp_path):
    caminho = tmp_path / "portal.db"
    recriar_banco(caminho)
    resultado = importar(origem_de_teste(), caminho)
    assert resultado.copia is not None and resultado.copia.exists()
    engine = criar_engine(caminho)
    with nova_sessao(engine) as db:
        assert servicos.ultima_carga(db) is not None
        assert db.scalar(select(func.count()).select_from(Loja)) == 6
    engine.dispose()
    engine = criar_engine(resultado.copia)
    with nova_sessao(engine) as db:  # a cópia é o banco fictício de antes
        assert servicos.ultima_carga(db) is None
    engine.dispose()


def test_simular_nao_troca_o_banco(tmp_path):
    caminho = tmp_path / "portal.db"
    recriar_banco(caminho)
    antes = caminho.read_bytes()
    resultado = importar(origem_de_teste(), caminho, simular=True)
    assert resultado.copia is None and caminho.read_bytes() == antes and resultado.resumo["lojas"] == 6


def test_nova_carga_recusa_se_as_lojas_ja_usaram_o_portal(importado, db_importado):
    centro = _loja(db_importado, "centro")
    ana = db_importado.scalar(select(Funcionario).where(Funcionario.nome == "Ana Lima Souza"))
    servicos.salvar_lancamento(db_importado, centro.id, ana.id, competencia_de(date.today()), 10, 3, 1, "Loja")
    assert importacao.uso_depois_da_carga(db_importado) == ["1 gravação(ões) de vendas",
                                                            "1 solicitação(ões) abertas ou enviadas pelas lojas"]
    db_importado.close()
    with pytest.raises(UsoDepoisDaCarga, match="--forcar"):
        importar(origem_de_teste(), importado)
    forcado = importar(origem_de_teste(), importado, forcar=True)
    assert forcado.copia is not None and forcado.copia.exists()


def test_seed_nao_apaga_o_banco_com_dados_reais(importado):
    with pytest.raises(BancoComDadosReais, match="PORTAL_DB"):
        recriar_banco(importado)
    resultado = subprocess.run([sys.executable, str(PASTA_PORTAL / "seed.py")], capture_output=True, text=True,
                               env={**os.environ, "PORTAL_DB": str(importado)}, timeout=180)
    assert resultado.returncode == 1 and "NADA FOI APAGADO" in resultado.stdout
    engine = criar_engine(importado)
    with nova_sessao(engine) as db:
        assert servicos.ultima_carga(db) is not None  # continua com os dados reais
    engine.dispose()
    recriar_banco(importado, forcar=True)  # com ordem expressa, apaga
    engine = criar_engine(importado)
    with nova_sessao(engine) as db:
        assert servicos.ultima_carga(db) is None
    engine.dispose()


# ------------------------------------------------------------------ telas com os dados importados
def _pagina(modulo, funcao):
    import importlib

    getattr(importlib.import_module(modulo), funcao)()


def _abrir(modulo: str, funcao: str, **estado) -> AppTest:
    at = AppTest.from_function(_pagina, args=(modulo, funcao), default_timeout=90)
    for chave, valor in estado.items():
        at.session_state[chave] = valor
    return at.run()


def _textos(at) -> str:
    partes = [e.value for e in (*at.caption, *at.warning, *at.info, *at.success, *at.markdown)]
    partes += [df.value.astype(str).to_string() for df in at.dataframe]
    return " ".join(str(p) for p in partes)


def test_login_diz_que_os_dados_sao_reais(importado):
    at = AppTest.from_file(str(PASTA_PORTAL / "app.py"), default_timeout=90).run()
    assert not at.exception
    assert any("Dados reais do app interno" in c.value for c in at.caption)


def test_telas_da_loja_com_dados_importados(importado, db_importado):
    sul = _loja(db_importado, "sul").id
    for modulo, funcao in (("telas.funcionarios", "tela_funcionarios"), ("telas.lancamento", "tela_lancamento"),
                           ("telas.solicitacao", "tela_solicitacao"), ("telas.historico", "tela_historico")):
        at = _abrir(modulo, funcao, loja_id=sul, operador="Teste")
        assert not at.exception, (modulo, [e.value for e in at.exception])
    at = _abrir("telas.funcionarios", "tela_funcionarios", loja_id=sul, operador="Teste")
    assert "⚠ falta" in _textos(at)  # o Davi, sem CPF e sem pagamento
    at = _abrir("telas.solicitacao", "tela_solicitacao", loja_id=sul, operador="Teste", sol_mes=M2)
    assert "por app interno (antes do portal)" in _textos(at)


def test_mes_pago_importado_na_tela_sem_data_de_aprovacao(importado, db_importado):
    """O app interno não guarda quando aprovou: a tela pula a etapa sem data, sem "None" no texto."""
    centro = _loja(db_importado, "centro").id
    at = _abrir("telas.solicitacao", "tela_solicitacao", loja_id=centro, operador="Teste", sol_mes=M2)
    texto = _textos(at)
    assert not at.exception and "por time interno" in texto and "ainda a pagar" in texto
    assert "None" not in texto
    at = _abrir("telas.historico", "tela_historico", loja_id=centro, operador="Teste")
    assert not at.exception and "None" not in _textos(at)


def test_loja_sem_regra_ve_o_aviso_no_cadastro(importado, db_importado):
    pecas = _loja(db_importado, "pecas").id
    at = _abrir("telas.funcionarios", "tela_funcionarios", loja_id=pecas, operador="Teste")
    assert not at.exception and "ainda não tem regra de cashback" in _textos(at)


def test_conta_sem_tipo_abre_sem_tipo_escolhido(importado, db_importado):
    centro = _loja(db_importado, "centro").id
    bruno = db_importado.scalar(select(Funcionario).where(Funcionario.nome == "Bruno Reis Alves")).id
    at = _abrir("telas.funcionarios", "tela_funcionarios", loja_id=centro, operador="Teste", func_escolhido=bruno)
    assert not at.exception
    assert at.selectbox(key=f"func_{bruno}_tipo_conta").value is None


def test_visao_interna_avisa_que_os_dados_sao_reais(importado, db_importado):
    usuario = db_importado.scalar(select(UsuarioInterno.id))
    at = _abrir("telas.interno", "tela_interno", interno_id=usuario, operador="Equipe Teste")
    assert not at.exception and "Dados reais." in _textos(at)
