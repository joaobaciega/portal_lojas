"""Tela Solicitação do mês: resumo por funcionário com o cashback estimado e o envio ao time interno."""
import streamlit as st

from portal import servicos
from portal.texto import brl, datahora, inteiro, meses_recentes, normalizar_nome, rotulo_mes
from telas.comum import (PRODUTO_TEXTO, acao, avisar_depois, banco, cargos_que_lancam, etapas, hoje, loja_logada,
                         manter_escolha, mes_atual, mes_da_solicitacao, mostrar_mensagens, operador, tabela)


def tela_solicitacao() -> None:
    loja_id = loja_logada()
    st.title("Solicitação do mês")
    st.info(f"**A solicitação é feita no início de cada mês e se refere ao mês anterior.** Agora, em "
            f"{rotulo_mes(mes_atual()).split('/')[0].lower()}, a solicitação é a de {rotulo_mes(mes_da_solicitacao())}. "
            "Confira as vendas lançadas, revise o resumo e envie. Não há data travada: a loja envia quando quiser.",
            icon=":material/event:")
    with banco() as db:
        meses = meses_recentes(hoje(), 6)
        existentes = servicos.solicitacoes_dos_meses(db, loja_id, meses)
        rotulos = {m: f"{rotulo_mes(m)} · " + (s.status if s else "sem lançamento") for m, s in existentes.items()}
        manter_escolha("sol_mes", meses, mes_da_solicitacao())  # o rótulo mostra o status, que muda ao enviar
        mes = st.selectbox("Mês", meses, key="sol_mes", format_func=lambda x: rotulos[x])
        mostrar_mensagens("solicitacao")
        resumo = servicos.resumo_do_mes(db, loja_id, mes)
        etapas(resumo.solicitacao, resumo.status)
        devolucao = resumo.solicitacao.ultima_devolucao if resumo.solicitacao is not None else None
        if resumo.status == "rascunho" and devolucao is not None:
            st.warning(f"**Devolvida para correção** pelo time interno em {datahora(devolucao.quando)}, por "
                       f"{devolucao.quem}. Motivo: {devolucao.motivo}  \n"
                       f"Tinha sido enviada em {datahora(devolucao.enviada_em)} por {devolucao.enviada_por}, com "
                       f"{brl(devolucao.valor_estimado)} estimados. Corrija na página Lançamento de vendas (ou em "
                       "Funcionários) e envie de novo.", icon=":material/undo:")

        if resumo.status == "rascunho" and mes >= mes_atual():
            st.warning(f"{rotulo_mes(mes)} ainda não terminou. O normal é enviar no início do mês seguinte, com o mês "
                       f"fechado: se enviar agora, as vendas de {rotulo_mes(mes)} travam.")

        # três colunas: com quatro, o total em R$ fica cortado numa tela de notebook (1280 px)
        c1, c2, c3 = st.columns(3)
        c1.metric("Cashback estimado", brl(resumo.total_estimado), border=True,
                  help="Estimado até a aprovação, pelas regras de cargo × produto da loja.")
        c2.metric("Aprovado", brl(resumo.total_aprovado), border=True)
        c3.metric("Pago", brl(resumo.total_pago), border=True)

        st.subheader("Resumo por funcionário")
        n = sum(1 for l in resumo.linhas if l.valor_estimado > 0)
        st.caption(f"{n} {'funcionário' if n == 1 else 'funcionários'} com cashback. Valores **estimados até a "
                   "aprovação**: o que vale é o valor aprovado pelo time interno.")
        lancam = cargos_que_lancam(resumo.regras)
        mostrar_aprovado = resumo.status in ("aprovada", "paga")
        linhas = []
        for l in resumo.linhas:
            linha = {
                "Funcionário": l.nome + ("" if l.ativo else " (inativo)"),
                "Cargo": l.cargo,
                "Passagens": inteiro(l.passagens),
                "Refil dianteiro": inteiro(l.refil_dianteiro),
                "Refil traseiro": inteiro(l.refil_traseiro),
                "Cashback estimado": brl(l.valor_estimado),
            }
            if mostrar_aprovado:
                linha["Aprovado"] = brl(l.valor_aprovado)
            if resumo.status == "rascunho":
                linha["Lançamento"] = ("ok" if l.tem_lancamento else
                                       "falta lançar" if normalizar_nome(l.cargo) in lancam else "não lança")
            linha["Pagamento"] = l.forma_pagamento if l.pagamento_ok else "⚠ falta CPF e PIX ou conta"
            linha["Como foi calculado"] = l.como_calculado  # a mais larga vai por último
            linhas.append(linha)
        tabela(linhas, vazio="Nenhum funcionário neste mês.",
               direita=("Passagens", "Refil dianteiro", "Refil traseiro", "Cashback estimado", "Aprovado"))

        with st.expander("Regras de cashback da loja (cargo × produto)"):
            tabela([{
                "Cargo": r.cargo,
                "Produto": PRODUTO_TEXTO.get(r.produto, r.produto),
                "Valor por unidade": brl(r.valor),
                "Sobre": "as próprias vendas" if r.base == "proprias"
                else "a soma das vendas de: " + ", ".join(r.lista_cargos_base),
                "Vale desde": r.vigencia_inicio.strftime("%d/%m/%Y"),
            } for r in resumo.regras], direita=("Valor por unidade",), vazio="A loja não tem regra vigente.")

        if resumo.status == "rascunho":
            _enviar(db, loja_id, mes, resumo, lancam)
        else:
            _situacao(resumo)


def _enviar(db, loja_id: int, mes: str, resumo, lancam: set[str]) -> None:
    st.subheader("Enviar ao time interno")
    faltam = [l.nome for l in resumo.linhas
              if l.ativo and not l.tem_lancamento and normalizar_nome(l.cargo) in lancam]
    sem_pagamento = [l.nome for l in resumo.linhas if l.valor_estimado > 0 and not l.pagamento_ok]
    if not any(l.tem_lancamento for l in resumo.linhas):
        st.info(f"Ainda não há vendas lançadas em {rotulo_mes(mes)}. Lance na página Lançamento de vendas.")
        return
    if faltam:
        st.warning(f"Sem lançamento em {rotulo_mes(mes)}: {', '.join(faltam)}. Se enviar assim, "
                   + ("ele fica" if len(faltam) == 1 else "eles ficam") + " sem cashback neste mês.")
    if sem_pagamento:
        st.error("Complete os dados de pagamento na página Funcionários antes de enviar: "
                 + ", ".join(sem_pagamento) + ".")
    confirma = st.checkbox(f"Conferi as vendas de {rotulo_mes(mes)} e quero enviar a solicitação. Depois do envio, "
                           "as vendas do mês travam; para corrigir antes da aprovação, peça ao time interno para "
                           "devolver a solicitação.", key=f"sol_confirma_{mes}")
    if st.button(f"Enviar solicitação de {rotulo_mes(mes)}", type="primary", disabled=not confirma,
                 icon=":material/send:", key=f"sol_enviar_{mes}"):
        with acao(db):
            enviada = servicos.enviar_solicitacao(db, loja_id, mes, operador())
            pessoas = sum(1 for i in enviada.itens if i.valor_estimado > 0)
            avisar_depois("solicitacao", f"Solicitação de {rotulo_mes(mes)} enviada: {brl(enviada.valor_estimado)} "
                                         f"estimados para {pessoas} funcionários. Agora é com o time interno; o "
                                         "andamento aparece aqui e no Histórico.")
            st.rerun()


def _situacao(resumo) -> None:
    s = resumo.solicitacao
    if s.status == "enviada":
        st.info(f"Enviada em {datahora(s.enviada_em)} por {s.enviada_por}, com {brl(s.valor_estimado)} estimados. "
                f"Aguardando a aprovação do time interno. As vendas do mês estão travadas: "
                f"{servicos.como_corrigir(s.status)}.", icon=":material/hourglass_top:")
    elif s.status == "aprovada":
        st.info(f"Aprovada em {datahora(s.aprovada_em)}: {brl(s.valor_aprovado)}. O pagamento sai pelo Infiniti.",
                icon=":material/task_alt:")
    else:
        st.success(f"Paga em {datahora(s.paga_em)}: {brl(s.valor_pago)}.", icon=":material/paid:")
    if s.obs_interna:
        st.warning(f"Observação do time interno: {s.obs_interna}")
