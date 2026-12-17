"""Tela "Visão interna (simulação)": o que chegaria ao app interno, as ações de aprovar, devolver para correção e
marcar como paga, e o aviso à diretoria quando o aprovado fica diferente do estimado.

Só abre com o login do time interno. No app de verdade, esta tela não existe no portal: as alterações de
cadastro e as solicitações entram no app interno de Controle de Verbas (ver INTEGRACAO.md).
"""
from datetime import datetime, time
from decimal import Decimal

import streamlit as st

from portal import interno
from portal.modelos import Funcionario
from portal.servicos import ROTULOS_CAMPO, descrever_pagamento
from portal.texto import brl, datahora, formatar_cnpj, formatar_cpf, inteiro, rotulo_mes, ultimo_dia
from telas.comum import (LINHAS_SEM_ROLAGEM, acao, avisar_depois, banco, etapas, manter_escolha, mostrar_mensagens,
                         nome_do_grupo, operador, origem_dos_dados, status_texto, tabela)

ACOES = {"cadastro": "cadastro", "alteracao": "alteração", "desativacao": "desativação", "reativacao": "reativação"}
CAMPOS_PAGAMENTO = set(interno.CAMPOS_PAGAMENTO)
ABAS = ["Alterações de cadastro", "Solicitações recebidas", "Ajustes no aprovado"]


def tela_interno() -> None:
    st.title("Visão interna (simulação)")
    st.caption("O que chegaria ao app interno de Controle de Verbas. No app de verdade, esta tela não fica no portal: "
               "as alterações de cadastro e as solicitações entram no app interno (ver portal_lojas/INTEGRACAO.md).")
    if origem_dos_dados()[0]:
        st.warning("**Dados reais.** Aprovar, devolver ou marcar como paga aqui muda só o portal (a loja vê na hora), "
                   "não o app interno, que continua sendo onde se aprova e se paga. Os meses que vieram do app interno "
                   "aparecem com \"por app interno (antes do portal)\".", icon=":material/info:")
    with banco() as db:
        aba_avisos, aba_solicitacoes, aba_ajustes = st.tabs(ABAS, key="interno_aba", on_change="rerun")
        if aba_avisos.open:
            with aba_avisos:
                _avisos(db)
        if aba_solicitacoes.open:
            with aba_solicitacoes:
                _solicitacoes(db)
        if aba_ajustes.open:
            with aba_ajustes:
                _ajustes(db)


# ------------------------------------------------------------------ alterações de cadastro
def _avisos(db) -> None:
    # rótulos em texto pronto: depois de um erro (rollback), os objetos do banco expiram e não podem ser relidos
    nomes = {None: "Todas as lojas", **{l.id: l.nome for l in interno.listar_lojas(db)}}
    c1, c2 = st.columns([2, 1])
    loja_id = c1.selectbox("Loja", list(nomes), key="int_aviso_loja", format_func=lambda x: nomes[x])
    so_pagamento = c2.toggle("Só dados de pagamento", key="int_aviso_pagamento",
                             help="PIX, banco, agência e conta: as mudanças que merecem conferência antes de pagar.")
    _divergencias(db, loja_id)
    linhas = []
    for aviso in interno.avisos_recentes(db, loja_id, limite=100):
        for campo in aviso.campos:
            pagamento = campo.campo in CAMPOS_PAGAMENTO
            if so_pagamento and not pagamento:
                continue
            linhas.append({  # o antes e o depois logo no começo: numa tela de notebook (1280 px) as colunas
                "Quando": datahora(aviso.quando),  # depois de "Depois" rolam; a loja também tem o filtro acima
                "Funcionário": aviso.funcionario.nome,
                "Campo": ROTULOS_CAMPO.get(campo.campo, campo.campo),
                "Antes": campo.antes or "—",
                "Depois": campo.depois or "—",
                **({"Loja": aviso.loja.nome} if loja_id is None else {}),  # com uma loja filtrada, a coluna sobra
                "Pagamento?": "⚠ sim" if pagamento and aviso.acao == "alteracao" else "",
                "Quem mudou": aviso.quem,
                "Ação": ACOES.get(aviso.acao, aviso.acao),
                "CPF": formatar_cpf(aviso.funcionario.cpf),
            })
    st.caption("A alteração já vale no portal quando o aviso chega (a loja tem a palavra final). Uma linha por campo "
               "alterado, da mais recente para a mais antiga.")
    tabela(linhas, vazio="Nenhuma alteração de cadastro.", largas=("Antes", "Depois"))


def _informado(p) -> str:
    if p.quem is None:
        return f"desde a carga inicial ({datahora(p.quando)})"
    return f"informado em {datahora(p.quando)} por {p.quem}"


def _divergencias(db, loja_id: int | None) -> None:
    """A mesma pessoa (CPF) com dados de pagamento diferentes em mais de uma loja: vale o informado por último."""
    divergencias = [d for d in interno.divergencias_de_pagamento(db)
                    if loja_id is None or loja_id in {p.funcionario.loja_id for p in (d.vale, *d.outros)}]
    if not divergencias:
        return
    itens = []
    for d in divergencias:
        f = d.vale.funcionario
        outros = "; ".join(f"{p.funcionario.loja.nome} tem {descrever_pagamento(p.funcionario)}, {_informado(p)}"
                           for p in d.outros)
        itens.append(f"- **{f.nome}** (CPF {formatar_cpf(f.cpf)}): vale o de **{f.loja.nome}**, "
                     f"{descrever_pagamento(f)}, {_informado(d.vale)}. {outros}.")
    st.warning("**Mesma pessoa com dados de pagamento diferentes em mais de uma loja.** Vale o informado por último: "
               "é o que vai para o arquivo do Infiniti.\n\n" + "\n".join(itens), icon=":material/sync_problem:")


# ------------------------------------------------------------------ solicitações
def _solicitacoes(db) -> None:
    mostrar_mensagens("interno_lista")
    status = st.pills("Status", ["enviada", "aprovada", "paga"], selection_mode="multi",
                      default=["enviada", "aprovada", "paga"], key="int_status")
    solicitacoes = interno.solicitacoes(db, tuple(status) or ("enviada", "aprovada", "paga"))
    tabela([{
        "Loja": s.loja.nome,
        "Grupo": s.loja.grupo.nome if s.loja.grupo else "",
        "Mês": rotulo_mes(s.competencia),
        "Status": status_texto(s.status),
        "Estimado": brl(s.valor_estimado),
        "Aprovado": brl(s.valor_aprovado),
        "Pago": brl(s.valor_pago),
        "Enviada em": datahora(s.enviada_em),
        "Por": s.enviada_por or "",
        "Devoluções": str(len(s.devolucoes)) if s.devolucoes else "",
    } for s in solicitacoes], direita=("Estimado", "Aprovado", "Pago", "Devoluções"),
        vazio="Nenhuma solicitação com este status.")
    _em_correcao(db)
    if not solicitacoes:
        return

    por_id = {s.id: s for s in solicitacoes}
    pendente = st.session_state.pop("_int_abrir", None)
    if pendente in por_id:
        st.session_state["int_solicitacao"] = pendente
    manter_escolha("int_solicitacao", list(por_id))  # o rótulo mostra o status, que muda ao aprovar e ao pagar
    rotulos = {i: f"{s.loja.nome} · {rotulo_mes(s.competencia)} · {s.status}" for i, s in por_id.items()}
    escolhida = st.selectbox("Abrir solicitação", list(por_id), key="int_solicitacao", format_func=lambda x: rotulos[x])
    _detalhe(db, interno.obter_solicitacao(db, escolhida))


def _em_correcao(db) -> None:
    voltaram = interno.em_correcao(db)
    if voltaram:
        st.info("**Devolvidas para a loja corrigir** (voltam para a lista acima quando a loja reenviar):\n\n" + "\n".join(
            f"- {s.loja.nome} · {rotulo_mes(s.competencia)}: devolvida em {datahora(d.quando)} por {d.quem} — {d.motivo}"
            for s in voltaram for d in [s.ultima_devolucao]), icon=":material/undo:")


def _detalhe(db, s) -> None:
    st.subheader(f"{s.loja.nome} · {rotulo_mes(s.competencia)}")
    st.caption(f"CNPJ {formatar_cnpj(s.loja.cnpj)} · {nome_do_grupo(s.loja)}")
    etapas(s, s.status)
    mostrar_mensagens("interno")
    if s.devolucoes:
        st.info("**Reenviada depois de devolução para correção.**\n\n" + "\n".join(
            f"- {n}ª devolução em {datahora(d.quando)} por {d.quem}: {d.motivo} (tinha sido enviada em "
            f"{datahora(d.enviada_em)} com {brl(d.valor_estimado)} estimados)"
            for n, d in enumerate(s.devolucoes, start=1)) + f"\n\nEstimado agora: {brl(s.valor_estimado)}.",
            icon=":material/history:")
    _alertas_de_pagamento(db, s)

    if s.status == "enviada":
        import pandas as pd  # aqui, e não no topo: na abertura do portal ele atrasava a tela de login em 0,8 s

        st.markdown("**Conferência e aprovação.** O aprovado começa igual ao estimado; ajuste a coluna *Aprovado (R$)* "
                    "se precisar (exige o motivo, que a loja vê no Histórico, e a diretoria recebe o aviso do ajuste).")
        tabela_itens = pd.DataFrame([{
            "Funcionário": i.nome, "Cargo": i.cargo, "Refil D": i.refil_dianteiro, "Refil T": i.refil_traseiro,
            "Estimado (R$)": float(i.valor_estimado), "Aprovado (R$)": float(i.valor_estimado),
        } for i in s.itens], index=[i.id for i in s.itens])
        editado = st.data_editor(
            tabela_itens, hide_index=True, key=f"int_editor_{s.id}", width="stretch",
            height=(min(len(tabela_itens), LINHAS_SEM_ROLAGEM) + 1) * 35 + 3,  # quem aprova vê todo mundo
            disabled=["Funcionário", "Cargo", "Refil D", "Refil T", "Estimado (R$)"],
            column_config={"Estimado (R$)": st.column_config.NumberColumn(format="%.2f"),
                           "Aprovado (R$)": st.column_config.NumberColumn(min_value=0.0, step=0.01, format="%.2f")})
        observacao = st.text_input("Motivo do ajuste (obrigatório se o aprovado ficar diferente do estimado)",
                                   key=f"int_obs_{s.id}", max_chars=300)
        if st.button("Aprovar solicitação", type="primary", icon=":material/task_alt:", key=f"int_aprovar_{s.id}"):
            valores = {int(item_id): Decimal(str(round(float(v), 2)))
                       for item_id, v in editado["Aprovado (R$)"].items()}
            with acao(db):
                aprovada = interno.aprovar_solicitacao(db, s.id, operador(), valores, observacao)
                ajustados = sum(1 for i in aprovada.itens if i.valor_aprovado != i.valor_estimado)
                texto = (f"Solicitação aprovada: {brl(aprovada.valor_aprovado)}. No app interno, isto é a aprovação "
                         "das verbas do mês (status aprovada).")
                if ajustados:
                    texto += (f" Ajuste em {ajustados} {'pessoa' if ajustados == 1 else 'pessoas'}: o aviso à "
                              "diretoria está na aba Ajustes no aprovado.")
                avisar_depois("interno", texto)
                st.session_state["_int_abrir"] = s.id
                st.rerun()
        _devolver(db, s)
    else:
        tabela([{
            "Funcionário": i.nome, "Cargo": i.cargo, "Refil dianteiro": inteiro(i.refil_dianteiro),
            "Refil traseiro": inteiro(i.refil_traseiro), "Estimado": brl(i.valor_estimado),
            "Aprovado": brl(i.valor_aprovado),
        } for i in s.itens], direita=("Refil dianteiro", "Refil traseiro", "Estimado", "Aprovado"))
        if s.obs_interna:
            st.warning(f"Observação enviada à loja: {s.obs_interna}")
        if s.status == "aprovada":
            st.caption("No app interno, \"paga\" é a confirmação do envio do arquivo do Infiniti "
                       "(Cálculo e Pagamento → confirmar envio).")
            if st.button("Marcar como paga", type="primary", icon=":material/paid:", key=f"int_pagar_{s.id}"):
                with acao(db):
                    paga = interno.marcar_paga(db, s.id, operador())
                    avisar_depois("interno", f"Solicitação marcada como paga: {brl(paga.valor_pago)}. A loja já vê "
                                             "\"paga\" no Histórico.")
                    st.session_state["_int_abrir"] = s.id
                    st.rerun()
        else:
            st.success(f"Paga em {datahora(s.paga_em)} por {s.paga_por}: {brl(s.valor_pago)}.")

    with st.expander("Como entraria na apuração do app interno (tabela apuracoes)"):
        st.caption("Uma linha por vínculo (pessoa × loja × cargo) e mês, com origem \"portal\". As passagens vão para "
                   "a coluna nova apuracoes.qtd_passagens (aprovada em 15/12/2026), para o aproveitamento.")
        tabela(interno.linhas_apuracao(s))
    with st.expander("Linhas do arquivo do Infiniti (aba Conta Corrente)"):
        st.caption("Uma linha por CPF com valor. Dados de pagamento: o informado por último entre as lojas da pessoa "
                   "(aprovado em 15/12/2026). CNPJ_EMPRESA fica com o app interno. Antes da aprovação, o valor é o "
                   "estimado.")
        tabela([dict(zip(interno.COLUNAS_INFINITI, ["" if v is None else v for v in linha[:-1]] + [f"{linha[-1]:.2f}"]))
                for linha in interno.linhas_infiniti(db, s)], direita=("VALOR",))


def _devolver(db, s) -> None:
    with st.expander("Devolver para a loja corrigir"):
        st.caption("A solicitação volta para rascunho: as vendas do mês destravam na loja, que corrige e envia de novo. "
                   "O motivo aparece para a loja. Só antes da aprovação.")
        motivo = st.text_input("Motivo da devolução (a loja vê)", key=f"int_dev_motivo_{s.id}", max_chars=300)
        if st.button("Devolver para correção", icon=":material/undo:", key=f"int_devolver_{s.id}"):
            rotulo = f"{s.loja.nome} · {rotulo_mes(s.competencia)}"
            with acao(db):
                interno.devolver_solicitacao(db, s.id, operador(), motivo)
                avisar_depois("interno_lista", f"Solicitação de {rotulo} devolvida para correção. Ela sai da lista e "
                                               "volta quando a loja reenviar; a loja já vê o motivo.")
                st.rerun()


def _alertas_de_pagamento(db, s) -> None:
    """Conferir antes de pagar: dados de pagamento que a loja mudou desde o começo do mês da solicitação, e pessoas
    cujo dado mais recente veio de outra loja (vale o informado por último)."""
    inicio = datetime.combine(ultimo_dia(s.competencia).replace(day=1), time.min)
    com_valor = [i for i in s.itens if (i.valor_aprovado or i.valor_estimado or 0) > 0]
    mudaram = interno.pagamento_alterado_desde(db, s.loja_id, inicio, {i.funcionario_id for i in com_valor})
    if mudaram:
        st.warning("Dados de pagamento alterados pela loja desde o início do mês: " + ", ".join(mudaram)
                   + ". Veja o antes e o depois na aba Alterações de cadastro.", icon=":material/warning:")
    vigentes = interno.pagamentos_da_solicitacao(db, s)
    de_outra_loja = []
    for item in com_valor:
        vale = vigentes.get(item.cpf)
        if vale is None or vale.funcionario.id == item.funcionario_id:
            continue
        if interno.dados_de_pagamento(db.get(Funcionario, item.funcionario_id)) != vale.dados:
            de_outra_loja.append(f"{item.nome} (vale o de {vale.funcionario.loja.nome}: "
                                 f"{descrever_pagamento(vale.funcionario)}, {_informado(vale)})")
    if de_outra_loja:
        st.warning("O dado de pagamento mais recente destas pessoas veio de outra loja, e é ele que vai para o Infiniti: "
                   + "; ".join(de_outra_loja) + ".", icon=":material/sync_problem:")


# ------------------------------------------------------------------ aviso à diretoria
def _ajustes(db) -> None:
    st.info("**Aviso à diretoria.** Cada vez que o time interno aprova para alguém um valor diferente do estimado pela "
            "loja, o ajuste entra aqui, com o motivo. No app de verdade vira uma mensagem para a diretoria a cada "
            "aprovação com ajuste (o e-mail é da próxima fase).", icon=":material/notifications:")
    ajustes = interno.ajustes_no_aprovado(db)
    if not ajustes:
        st.caption("Nenhum ajuste: tudo foi aprovado como a loja estimou.")
        return
    # um aviso por aprovação, como a mensagem que a diretoria receberia: loja, mês e motivo em texto, sempre à vista
    # (numa coluna da tabela, o motivo ficava depois da rolagem lateral); a lista já vem da mais recente
    por_aprovacao: dict[int, list] = {}
    for a in ajustes:
        por_aprovacao.setdefault(a.solicitacao.id, []).append(a)
    for lista in por_aprovacao.values():
        s = lista[0].solicitacao
        with st.container(border=True):
            st.markdown(f"**{s.loja.nome} · {rotulo_mes(s.competencia)}** · aprovada em {datahora(s.aprovada_em)} "
                        f"por {s.aprovada_por or '—'}")
            st.markdown(f"**Motivo:** {s.obs_interna or '—'}")
            tabela([{
                "Funcionário": a.item.nome,
                "Cargo": a.item.cargo,
                "Estimado pela loja": brl(a.item.valor_estimado),
                "Aprovado": brl(a.item.valor_aprovado),
                "Diferença": brl(a.diferenca),
            } for a in lista], direita=("Estimado pela loja", "Aprovado", "Diferença"))
            st.caption(f"Total da solicitação: estimado {brl(s.valor_estimado)} · aprovado {brl(s.valor_aprovado)}.")
