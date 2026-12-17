"""Tela Lançamento de vendas: o mesmo comportamento da aba Lançamento do dash da Dahruj.

O valor informado é o ACUMULADO do mês e substitui o anterior; cada gravação fica guardada na trilha.
"""
import streamlit as st

from portal import servicos
from portal.texto import brl, datahora, inteiro, meses_recentes, normalizar_nome, pct, rotulo_mes, ultimo_dia
from telas.comum import (acao, avisar_depois, banco, cargos_que_lancam, hoje, loja_logada, manter_escolha,
                         mostrar_mensagens, operador, tabela)

TODOS = "__todos__"


def tela_lancamento() -> None:
    loja_id = loja_logada()
    st.title("Lançamento de vendas")
    st.caption("Informe o acumulado do mês de cada funcionário: cada gravação substitui a anterior e fica guardada "
               "na trilha, no fim da página.")
    with banco() as db:
        meses = meses_recentes(hoje(), 6)
        solicitacoes = servicos.solicitacoes_dos_meses(db, loja_id, meses)
        status = {m: s.status if s else None for m, s in solicitacoes.items()}
        todos = servicos.listar_funcionarios(db, loja_id, incluir_inativos=True)  # a lista da loja, lida uma vez
        funcionarios = [f for f in todos if f.ativo]  # só ativos lançam
        c1, c2 = st.columns([1, 2])
        manter_escolha("lanc_mes", meses)  # o rótulo mostra o status da solicitação
        mes = c1.selectbox("Mês", meses, key="lanc_mes", format_func=lambda m: rotulo_mes(m) + (
            f" · solicitação {status[m]}" if status[m] and status[m] != "rascunho" else ""))
        lancados = {l.funcionario_id: l for l in servicos.lancamentos_do_mes(db, loja_id, mes)}
        regras = servicos.regras_vigentes(db, loja_id, ultimo_dia(mes))
        lancam = cargos_que_lancam(regras)
        if not funcionarios:
            st.info("Nenhum funcionário ativo. Cadastre na página Funcionários.")
            return
        por_id = {f.id: f for f in funcionarios}
        rotulos = {f.id: f"{f.nome} — {f.cargo}"  # em texto: depois de um erro (rollback) o cadastro em memória expira
                   + (" · falta lançar" if f.id not in lancados and normalizar_nome(f.cargo) in lancam else "")
                   for f in funcionarios}

        manter_escolha("lanc_funcionario", list(por_id))  # "falta lançar" some do rótulo ao gravar
        fid = c2.selectbox("Funcionário", list(por_id), format_func=lambda x: rotulos[x], key="lanc_funcionario")
        f = por_id[fid]
        mostrar_mensagens("lancamento")

        travado = status[mes] not in (None, "rascunho")
        solicitacao = solicitacoes[mes]
        if travado:
            st.warning(f"A solicitação de {rotulo_mes(mes)} foi enviada em {datahora(solicitacao.enviada_em)} (status: "
                       f"{solicitacao.status}). As vendas desse mês não mudam mais pelo portal; "
                       f"{servicos.como_corrigir(solicitacao.status)}.", icon=":material/lock:")
        elif solicitacao is not None and solicitacao.ultima_devolucao is not None:
            d = solicitacao.ultima_devolucao
            st.warning(f"{rotulo_mes(mes)} foi devolvido para correção em {datahora(d.quando)}, por {d.quem}. "
                       f"Motivo: {d.motivo} Corrija aqui e envie de novo na página Solicitação do mês.",
                       icon=":material/undo:")
        if normalizar_nome(f.cargo) not in lancam:
            st.info(f"{f.cargo} ganha sobre a soma das vendas de outro cargo: não precisa de lançamento próprio. "
                    "O cashback estimado abaixo já considera as vendas lançadas da equipe.")

        existente = lancados.get(f.id)
        if existente is not None:
            st.info(f"Já existe lançamento de **{f.nome}** em {rotulo_mes(mes)}: {existente.passagens} passagens, "
                    f"{existente.refil_dianteiro} refis dianteiros e {existente.refil_traseiro} traseiros "
                    f"(gravado em {datahora(existente.atualizado_em)} por {existente.atualizado_por}). Informe o "
                    "**acumulado do mês**: o novo valor substitui este, e o anterior fica guardado na trilha.")

        p = f"lanc_{f.id}_{mes}_"
        c1, c2, c3 = st.columns(3)
        passagens = c1.number_input("Passagens", min_value=0, max_value=99_999, step=1, disabled=travado,
                                    value=existente.passagens if existente else 0, key=p + "passagens")
        dianteiro = c2.number_input("Refil dianteiro", min_value=0, max_value=99_999, step=1, disabled=travado,
                                    value=existente.refil_dianteiro if existente else 0, key=p + "dianteiro")
        traseiro = c3.number_input("Refil traseiro", min_value=0, max_value=99_999, step=1, disabled=travado,
                                   value=existente.refil_traseiro if existente else 0, key=p + "traseiro")

        st.markdown("**Prévia (calculada)**")
        m1, m2, m3 = st.columns(3)
        m1.metric("Aproveitamento", pct(dianteiro / passagens) if passagens else "—",
                  help="Refil dianteiro ÷ passagens, como no dash da Dahruj.")
        m2.metric("Refis no mês", inteiro(dianteiro + traseiro))
        estimado = servicos.estimar_funcionario(db, loja_id, mes, f.id, dianteiro, traseiro)
        m3.metric("Cashback estimado", brl(estimado),
                  help="Estimado até a aprovação, pelas regras de cargo × produto da loja. Vale o que o time "
                       "interno aprovar.")
        if passagens and dianteiro > passagens:
            st.warning("Refil dianteiro maior que o número de passagens: confira antes de salvar.")

        if st.button("Salvar lançamento", type="primary", disabled=travado, key=p + "salvar"):
            with acao(db):
                servicos.salvar_lancamento(db, loja_id, f.id, mes, passagens, dianteiro, traseiro, operador())
                n = sum(1 for e in servicos.trilha(db, loja_id, mes, f.id) if e.tipo == "lancamento")
                avisar_depois("lancamento", f"Lançamento de {f.nome} em {rotulo_mes(mes)} gravado: {passagens} "
                                            f"passagens, {dianteiro} refis dianteiros e {traseiro} traseiros "
                                            f"({n}ª gravação do mês).")
                st.rerun()

        if existente is not None and not travado:
            with st.expander("Excluir este lançamento"):
                st.write("Use só para lançamento feito por engano (funcionário ou mês errado). A exclusão também "
                         "fica na trilha.")
                confirma = st.checkbox("Confirmo a exclusão", key=p + "confirma_excluir")
                if st.button("Excluir lançamento", key=p + "excluir", disabled=not confirma):
                    with acao(db):
                        servicos.excluir_lancamento(db, loja_id, f.id, mes, operador())
                        avisar_depois("lancamento", f"Lançamento de {f.nome} em {rotulo_mes(mes)} excluído.")
                        st.rerun()

        _vendas_do_mes(todos, mes, lancados, lancam)
        _trilha(db, loja_id, todos, meses, mes)


def _vendas_do_mes(todos: list, mes: str, lancados: dict, lancam: set[str]) -> None:
    st.subheader(f"Vendas de {rotulo_mes(mes)}")
    linhas, tp, td, tt = [], 0, 0, 0
    for f in todos:
        l = lancados.get(f.id)
        if l is None and not f.ativo:
            continue
        if l is not None:
            tp, td, tt = tp + l.passagens, td + l.refil_dianteiro, tt + l.refil_traseiro
            situacao = f"{datahora(l.atualizado_em)} · {l.atualizado_por}"
        else:
            situacao = "falta lançar" if normalizar_nome(f.cargo) in lancam else "não lança (ganha sobre a soma)"
        linhas.append({
            "Funcionário": f.nome + ("" if f.ativo else " (inativo)"),
            "Cargo": f.cargo,
            "Passagens": inteiro(l.passagens) if l else "",
            "Refil dianteiro": inteiro(l.refil_dianteiro) if l else "",
            "Refil traseiro": inteiro(l.refil_traseiro) if l else "",
            "Aproveitamento": pct(l.refil_dianteiro / l.passagens) if l and l.passagens else "",
            "Última gravação": situacao,
        })
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Passagens", inteiro(tp))
    c2.metric("Refil dianteiro", inteiro(td))
    c3.metric("Refil traseiro", inteiro(tt))
    c4.metric("Aproveitamento", pct(td / tp) if tp else "—")
    tabela(linhas, direita=("Passagens", "Refil dianteiro", "Refil traseiro", "Aproveitamento"))


def _trilha(db, loja_id: int, todos: list, meses: list[str], mes: str) -> None:
    st.subheader("Trilha de gravações")
    st.caption("Cada gravação fica guardada, mesmo quando o valor é substituído. Nº é a ordem do lançamento do "
               "funcionário no mês; \"no período\" é quanto mudou em relação à gravação anterior.")
    nomes = {f.id: f.nome for f in todos}
    c1, c2, c3 = st.columns([1, 2, 1])
    mes_trilha = c1.selectbox("Mês da trilha", [TODOS, *meses], index=meses.index(mes) + 1, key=f"trilha_mes_{mes}",
                              format_func=lambda m: "Todos os meses" if m == TODOS else rotulo_mes(m))
    func_trilha = c2.selectbox("Funcionário da trilha", [TODOS, *nomes], key="trilha_funcionario",
                               format_func=lambda i: "Todos" if i == TODOS else nomes[i])
    ocultar = c3.toggle("Ocultar exclusões", key="trilha_ocultar")
    eventos = servicos.trilha(db, loja_id, None if mes_trilha == TODOS else mes_trilha,
                              None if func_trilha == TODOS else func_trilha)
    if ocultar:
        eventos = [e for e in eventos if e.tipo == "lancamento"]
    eventos.sort(key=lambda e: (e.registrado_em, e.id), reverse=True)
    tabela([{
        "Nº": str(e.n) if e.tipo == "lancamento" else "",
        "Registrado em": datahora(e.registrado_em),
        "Tipo": "lançamento" if e.tipo == "lancamento" else "exclusão",
        "Funcionário": e.funcionario,
        "Mês": rotulo_mes(e.competencia),
        "Passagens (acum.)": inteiro(e.passagens),
        "Refil D (acum.)": inteiro(e.refil_dianteiro),
        "Refil T (acum.)": inteiro(e.refil_traseiro),
        "Passagens no período": f"{e.passagens_periodo:+d}",
        "Refil D no período": f"{e.dianteiro_periodo:+d}",
        "Refil T no período": f"{e.traseiro_periodo:+d}",
        "Por": e.quem,
    } for e in eventos], vazio="Nenhuma gravação com estes filtros.",
        direita=("Nº", "Passagens (acum.)", "Refil D (acum.)", "Refil T (acum.)", "Passagens no período",
                 "Refil D no período", "Refil T no período"))
