"""Telas (streamlit.testing.AppTest): cada página abre sem erro, o login funciona, a tela da loja não mostra dados
de outra loja e o ciclo inteiro funciona pelas telas — o mesmo fluxo percorrido no navegador.

Usam um banco semeado com a data de hoje, porque as telas escolhem os meses a partir de hoje."""
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import select
from streamlit.testing.v1 import AppTest

from portal.dados_ficticios import EQUIPES, INTERNO, LOJAS, senha_do_grupo
from portal.db import criar_engine, nova_sessao
from portal.modelos import Funcionario, Loja, UsuarioInterno
from portal.texto import cnpj_com_dv, competencia_de, formatar_cnpj, mes_anterior, rotulo_mes

APP = Path(__file__).resolve().parent.parent / "app.py"
PAGINAS_DA_LOJA = [("telas.funcionarios", "tela_funcionarios", "Funcionários"),
                   ("telas.lancamento", "tela_lancamento", "Lançamento de vendas"),
                   ("telas.solicitacao", "tela_solicitacao", "Solicitação do mês"),
                   ("telas.historico", "tela_historico", "Histórico")]
MES_SOLICITAR = mes_anterior(competencia_de(date.today()))


def _pagina(modulo, funcao):
    import importlib

    getattr(importlib.import_module(modulo), funcao)()


def abrir(modulo: str, funcao: str, **estado) -> AppTest:
    at = AppTest.from_function(_pagina, args=(modulo, funcao), default_timeout=90)
    for chave, valor in estado.items():
        at.session_state[chave] = valor
    return at.run()


def ids(caminho) -> tuple[dict[str, int], int]:
    engine = criar_engine(caminho)
    with nova_sessao(engine) as db:
        por_cnpj = {l.cnpj: l.id for l in db.scalars(select(Loja))}
        interno = db.scalar(select(UsuarioInterno.id))
    engine.dispose()
    return {l[0]: por_cnpj[cnpj_com_dv(l[6], l[7])] for l in LOJAS}, interno


def sem_erro(at: AppTest) -> None:
    assert not at.exception, [e.value for e in at.exception]


def botao(at: AppTest, rotulo: str):
    return next(b for b in at.button if b.label == rotulo)


def textos_das_tabelas(at: AppTest) -> str:
    return " ".join(df.value.astype(str).to_string() for df in at.dataframe if isinstance(df.value, pd.DataFrame))


# O navegador guarda o TEXTO do rótulo escolhido num selectbox e só o troca quando o servidor manda um valor novo
# (set_value). O AppTest, ao contrário, sempre manda o rótulo atual: por isso estes dois auxiliares reproduzem o
# navegador. Achado no navegador: depois de gravar, o rótulo mudava ("falta lançar" sumia) e a interação seguinte
# voltava a seleção para o primeiro funcionário, sem aviso.
def rotulo_escolhido(at: AppTest, chave: str) -> str:
    sb = at.selectbox(key=chave)
    return sb.options[sb.index]


def rotulo_no_navegador(at: AppTest, chave: str, antes: str) -> str:
    proto = at.selectbox(key=chave).proto
    return proto.raw_value if proto.set_value else antes


def devolver_rotulo(at: AppTest, chave: str, rotulo: str) -> None:
    """Na próxima execução, o selectbox manda o rótulo que o navegador guardou, mesmo que já não esteja nas opções."""
    sb = at.selectbox(key=chave)
    if rotulo not in sb.options:
        sb.options.append(rotulo)
    sb.set_value(rotulo)


# ------------------------------------------------------------------ login e páginas
def test_login_da_loja(caminho_db_de_hoje):
    centro = LOJAS[0]
    at = AppTest.from_file(str(APP), default_timeout=90).run()
    sem_erro(at)
    assert at.title[0].value == "Portal das Lojas"
    at.text_input(key="login_cnpj").input(formatar_cnpj(cnpj_com_dv(centro[6], centro[7])))
    at.text_input(key="login_senha").input("senha-errada")
    at.text_input(key="login_nome").input("Marina Couto")
    botao(at, "Entrar").click().run()
    assert [e.value for e in at.error] == ["CNPJ ou senha inválidos."]
    assert "loja_id" not in at.session_state

    at.text_input(key="login_senha").input(senha_do_grupo(centro[5]))  # a senha do grupo Horizonte
    botao(at, "Entrar").click().run()
    sem_erro(at)
    assert at.title[0].value == "Funcionários"
    assert any(centro[1] in m.value for m in at.sidebar.markdown)
    assert any("Grupo Horizonte" in c.value for c in at.sidebar.caption)


def test_login_exige_o_nome_de_quem_usa(caminho_db_de_hoje):
    centro = LOJAS[0]
    at = AppTest.from_file(str(APP), default_timeout=90).run()
    at.text_input(key="login_cnpj").input(cnpj_com_dv(centro[6], centro[7]))
    at.text_input(key="login_senha").input(senha_do_grupo(centro[5]))
    botao(at, "Entrar").click().run()
    assert "loja_id" not in at.session_state and at.error


@pytest.mark.parametrize("loja", [l[0] for l in LOJAS])
@pytest.mark.parametrize("modulo, funcao, titulo", PAGINAS_DA_LOJA)
def test_paginas_da_loja_abrem(caminho_db_de_hoje, loja, modulo, funcao, titulo):
    lojas, _ = ids(caminho_db_de_hoje)
    at = abrir(modulo, funcao, loja_id=lojas[loja], operador="Teste")
    sem_erro(at)
    assert at.title[0].value == titulo


def test_visao_interna_abre_nas_tres_abas(caminho_db_de_hoje):
    _, interno = ids(caminho_db_de_hoje)
    equipe = {"interno_id": interno, "operador": INTERNO[1]}
    at = abrir("telas.interno", "tela_interno", **equipe)
    sem_erro(at)
    avisos = at.dataframe[0].value
    # o antes e o depois vêm antes da loja (cabem num notebook); o time interno vê as três lojas
    assert list(avisos.columns[:6]) == ["Quando", "Funcionário", "Campo", "Antes", "Depois", "Loja"]
    assert set(avisos["Loja"]) == {l[1] for l in LOJAS}
    # o mesmo CPF com PIX diferente no Centro e no Norte: vale o mais recente (o do Norte)
    divergencia = next(w.value for w in at.warning if "Mesma pessoa" in w.value)
    assert "Ricardo Mendes Barros" in divergencia and f"vale o de **{LOJAS[1][1]}**" in divergencia

    at = abrir("telas.interno", "tela_interno", interno_aba="Solicitações recebidas", **equipe)
    sem_erro(at)
    assert {"Aprovar solicitação", "Devolver para correção"} <= {b.label for b in at.button}
    # a primeira da lista é Outubro do Centro, que o seed devolveu uma vez para correção
    assert any("Reenviada depois de devolução" in i.value for i in at.info)

    at = abrir("telas.interno", "tela_interno", interno_aba="Ajustes no aprovado", **equipe)
    sem_erro(at)
    ajustes = at.dataframe[0].value
    assert list(ajustes["Funcionário"]) == ["Lucas Tavares Bueno"] and list(ajustes["Diferença"]) == ["R$ -8,00"]
    # um aviso por aprovação, com loja e motivo à vista (numa coluna da tabela, o motivo ficava fora da tela)
    assert len(at.dataframe) == 1
    assert any("Serra Azul Automóveis" in m.value for m in at.markdown)
    assert any("Motivo" in m.value and "garantia" in m.value for m in at.markdown)


def test_devolucao_para_correcao_pelas_telas(caminho_db_de_hoje):
    """Time interno devolve a solicitação enviada do Norte → a loja vê o motivo, as vendas destravam e ela reenvia."""
    lojas, interno = ids(caminho_db_de_hoje)
    equipe = {"interno_id": interno, "operador": INTERNO[1]}
    at = abrir("telas.interno", "tela_interno", interno_aba="Solicitações recebidas", **equipe)
    opcao = f"{LOJAS[1][1]} · {rotulo_mes(MES_SOLICITAR)} · enviada"
    escolha = at.selectbox(key="int_solicitacao")
    escolha.select_index(escolha.options.index(opcao)).run()
    sid = at.selectbox(key="int_solicitacao").value
    botao(at, "Devolver para correção").click().run()
    assert any("motivo" in e.value for e in at.error)  # sem motivo, não devolve
    at.text_input(key=f"int_dev_motivo_{sid}").input("Faltou lançar os refis do Igor.")
    botao(at, "Devolver para correção").click().run()
    sem_erro(at)
    assert any("devolvida para correção" in s.value for s in at.success)
    assert opcao not in at.selectbox(key="int_solicitacao").options
    assert any("Faltou lançar os refis do Igor." in i.value for i in at.info)  # na lista de devolvidas

    loja = {"loja_id": lojas["norte"], "operador": "Renato Prado"}
    at = abrir("telas.solicitacao", "tela_solicitacao", **loja)
    sem_erro(at)
    assert any("Faltou lançar os refis do Igor." in w.value for w in at.warning)
    assert any(b.label == f"Enviar solicitação de {rotulo_mes(MES_SOLICITAR)}" for b in at.button)
    at = abrir("telas.lancamento", "tela_lancamento", lanc_mes=MES_SOLICITAR, **loja)
    sem_erro(at)
    assert any("devolvido para correção" in w.value for w in at.warning)
    assert not botao(at, "Salvar lançamento").disabled  # destravou


@pytest.mark.parametrize("loja", [l[0] for l in LOJAS])
def test_tela_da_loja_nao_mostra_funcionario_de_outra(caminho_db_de_hoje, loja):
    lojas, _ = ids(caminho_db_de_hoje)
    proprios = {nome for nome, _c, _f in EQUIPES[loja]}
    de_outras = {nome for chave, equipe in EQUIPES.items() if chave != loja for nome, _c, _f in equipe} - proprios
    for modulo, funcao, _titulo in PAGINAS_DA_LOJA:
        at = abrir(modulo, funcao, loja_id=lojas[loja], operador="Teste")
        visivel = textos_das_tabelas(at) + " ".join(o for s in at.selectbox for o in s.options)
        assert not [nome for nome in de_outras if nome in visivel], modulo


# ------------------------------------------------------------------ a escolha não muda sozinha depois de gravar
def test_lancamento_continua_no_funcionario_depois_de_gravar(caminho_db_de_hoje):
    lojas, _ = ids(caminho_db_de_hoje)
    at = abrir("telas.lancamento", "tela_lancamento", loja_id=lojas["centro"], operador="Marina Couto")
    sb = at.selectbox(key="lanc_funcionario")
    antes = next(r for r in reversed(sb.options) if r.endswith("· falta lançar"))
    assert sb.options.index(antes) > 0  # não é a primeira opção, para onde a seleção voltaria
    sb.set_value(antes).run()
    fid, mes = at.selectbox(key="lanc_funcionario").value, at.selectbox(key="lanc_mes").value
    p = f"lanc_{fid}_{mes}_"
    at.number_input(key=p + "passagens").set_value(30)
    at.number_input(key=p + "dianteiro").set_value(6)
    at.number_input(key=p + "traseiro").set_value(2)
    botao(at, "Salvar lançamento").click().run()
    sem_erro(at)
    assert any("1ª gravação do mês" in s.value for s in at.success)

    no_navegador = rotulo_no_navegador(at, "lanc_funcionario", antes)
    assert not no_navegador.endswith("· falta lançar")  # o navegador recebeu o rótulo novo
    devolver_rotulo(at, "lanc_funcionario", no_navegador)
    at.number_input(key=p + "passagens").increment().run()  # a correção logo depois de gravar
    sem_erro(at)
    assert at.selectbox(key="lanc_funcionario").value == fid
    assert at.number_input(key=p + "passagens").value == 31


def test_funcionarios_continua_no_funcionario_depois_de_mudar_o_cargo(caminho_db_de_hoje):
    lojas, _ = ids(caminho_db_de_hoje)
    at = abrir("telas.funcionarios", "tela_funcionarios", loja_id=lojas["centro"], operador="Marina Couto")
    sb = at.selectbox(key="func_escolhido")
    antes = next(r for r in reversed(sb.options) if r.endswith("— Consultor"))
    sb.set_value(antes).run()
    fid = at.selectbox(key="func_escolhido").value
    at.selectbox(key=f"func_{fid}_cargo").select("Técnico")
    botao(at, "Salvar alterações").click().run()
    sem_erro(at)
    assert any("Consultor → Técnico" in s.value for s in at.success)

    no_navegador = rotulo_no_navegador(at, "func_escolhido", antes)
    assert no_navegador.endswith("— Técnico")
    devolver_rotulo(at, "func_escolhido", no_navegador)
    at.radio(key=f"func_{fid}_forma").set_value("conta").run()  # qualquer interação seguinte
    sem_erro(at)
    assert at.selectbox(key="func_escolhido").value == fid


# ------------------------------------------------------------------ o fluxo completo pelas telas
def test_fluxo_completo_pelas_telas(caminho_db_de_hoje):
    """login → cadastrar funcionário → alterar o PIX → lançar vendas → enviar a solicitação → visão interna: ver o
    aviso, aprovar e marcar como paga → histórico mostrando "paga"."""
    lojas, interno = ids(caminho_db_de_hoje)
    loja = {"loja_id": lojas["centro"], "operador": "Marina Couto"}

    # cadastrar funcionário (Consultor, PIX por telefone)
    at = abrir("telas.funcionarios", "tela_funcionarios", **loja)
    at.text_input(key="func_0_nome").input("Rafael Moreira Lins")
    at.text_input(key="func_0_cpf").input("390.533.447-05")
    at.selectbox(key="func_0_cargo").select("Consultor")
    at.selectbox(key="func_0_tipo_pix").select("telefone")
    at.text_input(key="func_0_chave_pix").input("(11) 97777-1234")
    botao(at, "Cadastrar funcionário").click().run()
    sem_erro(at)
    assert any("Rafael Moreira Lins cadastrado" in s.value for s in at.success)
    engine = criar_engine(caminho_db_de_hoje)
    with nova_sessao(engine) as db:
        rafael = db.scalar(select(Funcionario).where(Funcionario.nome == "Rafael Moreira Lins"))
    engine.dispose()
    assert at.session_state["func_escolhido"] == rafael.id

    # alterar o PIX dele: telefone → e-mail
    p = f"func_{rafael.id}_"
    at.selectbox(key=p + "tipo_pix").select("email")
    at.text_input(key=p + "chave_pix").input("rafael.lins@example.com")
    botao(at, "Salvar alterações").click().run()
    sem_erro(at)
    assert any("Chave PIX: 11977771234 → rafael.lins@example.com" in s.value for s in at.success)

    # lançar vendas no mês a solicitar
    at = abrir("telas.lancamento", "tela_lancamento", **loja)
    at.selectbox(key="lanc_mes").select(MES_SOLICITAR)
    at.selectbox(key="lanc_funcionario").select(rafael.id)
    at.run()
    p = f"lanc_{rafael.id}_{MES_SOLICITAR}_"
    at.number_input(key=p + "passagens").set_value(38)
    at.number_input(key=p + "dianteiro").set_value(9)
    at.number_input(key=p + "traseiro").set_value(4)
    at.run()
    assert next(m for m in at.metric if m.label == "Cashback estimado").value == "R$ 110,00"  # 9 × 10 + 4 × 5
    botao(at, "Salvar lançamento").click().run()
    sem_erro(at)
    assert any("1ª gravação do mês" in s.value for s in at.success)

    # enviar a solicitação do mês anterior
    at = abrir("telas.solicitacao", "tela_solicitacao", **loja)
    assert at.selectbox(key="sol_mes").value == MES_SOLICITAR
    antes = rotulo_escolhido(at, "sol_mes")
    at.checkbox(key=f"sol_confirma_{MES_SOLICITAR}").check().run()
    botao(at, f"Enviar solicitação de {rotulo_mes(MES_SOLICITAR)}").click().run()
    sem_erro(at)
    assert any(f"Solicitação de {rotulo_mes(MES_SOLICITAR)} enviada" in s.value for s in at.success)
    assert rotulo_no_navegador(at, "sol_mes", antes) == f"{rotulo_mes(MES_SOLICITAR)} · enviada"

    # visão interna: o aviso com o antes e o depois, aprovar e marcar como paga
    equipe = {"interno_id": interno, "operador": INTERNO[1]}
    at = abrir("telas.interno", "tela_interno", **equipe)
    avisos = at.dataframe[0].value
    pix = avisos[(avisos["Funcionário"] == "Rafael Moreira Lins") & (avisos["Campo"] == "Chave PIX")]
    assert list(pix["Antes"]) == ["11977771234", "—"] and list(pix["Depois"]) == ["rafael.lins@example.com",
                                                                                 "11977771234"]
    at = abrir("telas.interno", "tela_interno", interno_aba="Solicitações recebidas", **equipe)
    centro_nome = LOJAS[0][1]
    opcao = f"{centro_nome} · {rotulo_mes(MES_SOLICITAR)} · enviada"
    escolha = at.selectbox(key="int_solicitacao")
    escolha.select_index(escolha.options.index(opcao)).run()
    botao(at, "Aprovar solicitação").click().run()
    sem_erro(at)
    assert any("Solicitação aprovada" in s.value for s in at.success)
    aprovada = rotulo_no_navegador(at, "int_solicitacao", opcao)
    assert aprovada == f"{centro_nome} · {rotulo_mes(MES_SOLICITAR)} · aprovada"
    devolver_rotulo(at, "int_solicitacao", aprovada)  # o clique em "Marcar como paga" leva o rótulo do navegador
    botao(at, "Marcar como paga").click().run()
    sem_erro(at)
    assert any("marcada como paga" in s.value for s in at.success)

    # histórico da loja mostrando "paga"
    at = abrir("telas.historico", "tela_historico", **loja)
    historico = at.dataframe[0].value
    assert historico.loc[historico["Mês"] == rotulo_mes(MES_SOLICITAR), "Status"].item() == "🟢 paga"
