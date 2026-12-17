"""Apoio comum às telas: banco, login da sessão, mensagens e componentes repetidos.

A loja logada vem só de st.session_state["loja_id"], gravado no login. Nenhuma tela aceita loja vinda
da URL ou de um campo: é isso que garante que cada loja veja só os próprios dados.
"""
from contextlib import contextmanager
from datetime import date

import streamlit as st

from portal import servicos
from portal.config import caminho_banco
from portal.db import criar_engine, nova_sessao
from portal.erros import ErroPortal, NaoEncontrado
from portal.modelos import UsuarioInterno
from portal.texto import competencia_de, datahora, formatar_cnpj, mes_anterior, normalizar_nome

STATUS_COR = {"rascunho": "gray", "enviada": "blue", "aprovada": "orange", "paga": "green"}
STATUS_ICONE = {"rascunho": "⚪", "enviada": "🔵", "aprovada": "🟠", "paga": "🟢"}
ETAPAS = (("rascunho", "Rascunho"), ("enviada", "Enviada"), ("aprovada", "Aprovada"), ("paga", "Paga"))
PRODUTO_TEXTO = {"dianteira": "refil dianteiro", "traseira": "refil traseiro",
                 "refil": "qualquer refil (dianteiro + traseiro)"}


# ------------------------------------------------------------------ banco
@st.cache_resource(show_spinner=False)
def _engine(caminho: str):
    return criar_engine(caminho)


def garantir_banco() -> None:
    """Na primeira abertura (sem o arquivo do banco), cria o banco com os dados fictícios."""
    caminho = caminho_banco()
    if not caminho.exists():
        from portal.dados_ficticios import recriar_banco

        with st.spinner("Criando o banco de demonstração com dados fictícios…"):
            recriar_banco(caminho)


@contextmanager
def banco():
    """Sessão do banco para uma execução da página; fechada ao sair do bloco (inclusive em st.rerun)."""
    db = nova_sessao(_engine(str(caminho_banco())))
    try:
        yield db
    finally:
        db.close()


@contextmanager
def acao(db):
    """Roda uma ação de serviço; erro de negócio vira mensagem na tela em vez de quebrar a página."""
    try:
        yield
    except ErroPortal as exc:
        db.rollback()
        st.error(str(exc))


# ------------------------------------------------------------------ sessão
def loja_logada() -> int | None:
    return st.session_state.get("loja_id")


def interno_logado() -> int | None:
    return st.session_state.get("interno_id")


def origem_dos_dados() -> tuple[bool, str]:
    """(dados reais?, rótulo) do banco aberto: os dados reais do app interno (tabela cargas) ou os fictícios do seed.
    Uma consulta por sessão: o resultado fica guardado na sessão."""
    if "_origem_dados" not in st.session_state:
        with banco() as db:
            carga = servicos.ultima_carga(db)
        st.session_state["_origem_dados"] = (
            (True, f"Dados reais do app interno · importados em {datahora(carga.feita_em)}") if carga is not None
            else (False, "Protótipo · dados fictícios"))
    return st.session_state["_origem_dados"]


def operador() -> str:
    """Quem está usando o portal agora (informado no login). Vai em cada aviso e em cada gravação."""
    return st.session_state.get("operador", "")


def sair() -> None:
    st.session_state.clear()
    st.rerun()


def barra_lateral() -> None:
    if not (loja_logada() or interno_logado()):
        return
    with st.sidebar, banco() as db:
        if loja_logada():
            try:
                loja = servicos.obter_loja(db, loja_logada())
            except NaoEncontrado:  # o banco foi recriado e a loja não existe mais: volta para o login
                sair()
            st.markdown(f"**{loja.nome}**")
            st.caption(f"CNPJ {formatar_cnpj(loja.cnpj)}  \n{nome_do_grupo(loja)} · {loja.cidade}")
            st.caption(f"Usando agora: **{operador()}**")
        else:
            if db.get(UsuarioInterno, interno_logado()) is None:
                sair()
            st.markdown(f"**{operador()}**")
            st.caption("Simulação do app interno")
        if st.button("Sair", icon=":material/logout:"):
            sair()
        st.divider()
        st.caption(origem_dos_dados()[1])


# ------------------------------------------------------------------ mensagens que sobrevivem ao st.rerun
def avisar_depois(area: str, texto: str, tipo: str = "success") -> None:
    st.session_state.setdefault("_mensagens", {}).setdefault(area, []).append((tipo, texto))


def mostrar_mensagens(area: str) -> None:
    for tipo, texto in st.session_state.get("_mensagens", {}).pop(area, []):
        getattr(st, tipo)(texto)


# ------------------------------------------------------------------ datas
def hoje() -> date:
    return date.today()


def mes_atual() -> str:
    return competencia_de(hoje())


def mes_da_solicitacao() -> str:
    """A solicitação feita agora é a do mês anterior."""
    return mes_anterior(mes_atual())


# ------------------------------------------------------------------ componentes
def manter_escolha(chave: str, opcoes: list, padrao=None) -> None:
    """Chamar logo antes de um selectbox cujo rótulo muda depois de uma gravação (status do mês, "falta lançar",
    cargo editado).

    O navegador guarda o TEXTO do rótulo escolhido. Quando o rótulo muda, o texto guardado deixa de bater com as
    opções e, na interação seguinte, o Streamlit volta para a primeira opção sem avisar. Regravar a escolha antes de
    criar o selectbox faz o Streamlit mandar o rótulo atual ao navegador. Escolha que saiu da lista vira `padrao`
    (ou a primeira opção)."""
    if not opcoes:
        st.session_state.pop(chave, None)
        return
    atual = st.session_state.get(chave, padrao)
    if atual not in opcoes:
        atual = padrao if padrao in opcoes else opcoes[0]
    st.session_state[chave] = atual


LINHAS_SEM_ROLAGEM = 15  # a equipe inteira de uma loja (8 a 12) aparece sem rolar dentro da tabela


def tabela(linhas: list[dict], vazio: str = "Nada para mostrar.", direita: tuple[str, ...] = (),
           altura: int | None = None, largas: tuple[str, ...] = ()) -> None:
    """Tabela; as colunas em `direita` (números e valores já formatados como texto) ficam alinhadas à direita e as
    em `largas` abrem com largura média (ex.: o antes e o depois de um aviso, que podem ser um e-mail).
    Sem `altura`, mostra até LINHAS_SEM_ROLAGEM linhas inteiras (35 px por linha, mais o cabeçalho)."""
    if not linhas:
        st.caption(vazio)
        return
    config = {c: st.column_config.TextColumn(c, alignment="right") for c in direita if c in linhas[0]}
    config |= {c: st.column_config.TextColumn(c, width="medium") for c in largas if c in linhas[0]}
    if altura is None:
        altura = (min(len(linhas), LINHAS_SEM_ROLAGEM) + 1) * 35 + 3
    st.dataframe(linhas, width="stretch", height=altura, hide_index=True, column_config=config or None)


cargos_que_lancam = servicos.cargos_que_lancam  # a regra fica em portal/servicos.py (o importador também usa)


def status_texto(status: str) -> str:
    return f"{STATUS_ICONE.get(status, '')} {status}"


def nome_do_grupo(loja) -> str:
    return f"Grupo {loja.grupo.nome}" if loja.grupo is not None else "Loja sem grupo"


def etapas(solicitacao, status: str) -> None:
    """rascunho → enviada → aprovada → paga, com a etapa atual destacada e as datas de cada uma."""
    ordem = [chave for chave, _ in ETAPAS]
    atual = ordem.index(status)
    partes = []
    for i, (chave, titulo) in enumerate(ETAPAS):
        if i < atual:
            partes.append(f":green-badge[:material/check: {titulo}]")
        elif i == atual:
            partes.append(f":{STATUS_COR[chave]}-badge[:material/radio_button_checked: **{titulo}**]")
        else:
            partes.append(f":gray-badge[{titulo}]")
    st.markdown(" → ".join(partes))
    if solicitacao is not None:
        datas = [("devolvida para correção", d.quando, d.quem) for d in solicitacao.devolucoes]
        datas += [("enviada", solicitacao.enviada_em, solicitacao.enviada_por),
                  ("aprovada", solicitacao.aprovada_em, solicitacao.aprovada_por),
                  ("paga", solicitacao.paga_em, solicitacao.paga_por)]
        texto = " · ".join(f"{nome} em {datahora(quando)} por {quem}"
                           for nome, quando, quem in sorted((d for d in datas if d[1]), key=lambda d: d[1]))
        if texto:
            st.caption(texto[0].upper() + texto[1:])
