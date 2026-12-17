"""Tela Histórico: os meses com solicitação, com status, estimado, aprovado e pago."""
from decimal import Decimal

import streamlit as st

from portal import servicos
from portal.texto import brl, datahora, inteiro, rotulo_mes
from telas.comum import banco, loja_logada, status_texto, tabela

ZERO = Decimal("0.00")


def tela_historico() -> None:
    loja_id = loja_logada()
    st.title("Histórico")
    st.caption("Os meses com solicitação: o status, o valor estimado pela loja e o valor aprovado e pago pelo time "
               "interno. Em rascunho, o estimado é o de agora (o mês ainda não foi enviado).")
    with banco() as db:
        meses = servicos.historico_da_loja(db, loja_id)
        if not meses:
            st.info("Ainda não há meses com lançamento.")
            return
        pagos = [m for m in meses if m.status == "paga"]
        em_andamento = [m for m in meses if m.status in ("enviada", "aprovada")]
        c1, c2, c3 = st.columns(3)
        c1.metric("Total pago", brl(sum((m.valor_pago or ZERO for m in pagos), ZERO)), border=True,
                  help=f"{len(pagos)} mês(es) pago(s).")
        c2.metric("Em andamento (enviada ou aprovada)",
                  brl(sum((m.valor_aprovado or m.valor_estimado or ZERO for m in em_andamento), ZERO)), border=True)
        c3.metric("Meses no histórico", len(meses), border=True)

        tabela([{
            "Mês": rotulo_mes(m.competencia),
            "Status": status_texto(m.status),
            "Estimado": brl(m.valor_estimado),
            "Aprovado": brl(m.valor_aprovado),
            "Pago": brl(m.valor_pago),
            "Enviada em": datahora(m.enviada_em),
            "Aprovada em": datahora(m.aprovada_em),
            "Paga em": datahora(m.paga_em),
            "Devoluções": str(m.devolucoes) if m.devolucoes else "",
            "Observação do time interno": m.obs_interna or "",
        } for m in meses], direita=("Estimado", "Aprovado", "Pago", "Devoluções"))
        st.caption("Devoluções: quantas vezes o time interno devolveu o mês para correção antes de aprovar.")

        st.subheader("Detalhe do mês")
        competencia = st.selectbox("Mês", [m.competencia for m in meses], format_func=rotulo_mes, key="hist_mes")
        resumo = servicos.resumo_do_mes(db, loja_id, competencia)
        linhas = []
        for l in resumo.linhas:
            diferenca = (l.valor_aprovado - l.valor_estimado) if l.valor_aprovado is not None else None
            linhas.append({
                "Funcionário": l.nome,
                "Cargo": l.cargo,
                "Refil dianteiro": inteiro(l.refil_dianteiro),
                "Refil traseiro": inteiro(l.refil_traseiro),
                "Estimado": brl(l.valor_estimado),
                "Aprovado": brl(l.valor_aprovado),
                "Diferença": brl(diferenca) if diferenca else "",
            })
        tabela(linhas, direita=("Refil dianteiro", "Refil traseiro", "Estimado", "Aprovado", "Diferença"))
