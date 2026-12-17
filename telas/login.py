"""Tela de entrada: a loja entra com o CNPJ dela + a senha do grupo; o time interno (só na simulação) com login +
senha."""
import time

import streamlit as st

from portal import servicos
from portal.texto import limpar_espacos
from telas.comum import banco, origem_dos_dados

LIMITE_TENTATIVAS = 5
ESPERA_SEGUNDOS = 60


def _espera() -> int:
    """Segundos que faltam depois de muitas tentativas erradas neste navegador. No app de verdade o limite
    fica no servidor, por CNPJ e por endereço: aqui é só a demonstração do comportamento."""
    return max(0, int(st.session_state.get("_login_bloqueado_ate", 0) - time.time()))


def _errou() -> None:
    falhas = st.session_state.get("_login_falhas", 0) + 1
    if falhas >= LIMITE_TENTATIVAS:
        st.session_state["_login_bloqueado_ate"] = time.time() + ESPERA_SEGUNDOS
        falhas = 0
    st.session_state["_login_falhas"] = falhas


def _entrar(chave: str, valor: int, nome: str) -> None:
    for k in [k for k in st.session_state if not str(k).startswith("login_")]:
        del st.session_state[k]
    st.session_state[chave] = valor
    st.session_state["operador"] = limpar_espacos(nome)[:120]
    st.rerun()


def tela_login() -> None:
    _, meio, _ = st.columns([1, 1.4, 1])
    with meio:
        st.title("Portal das Lojas")
        st.caption("Cadastro de funcionários, vendas do mês e solicitação do cashback de refis.")
        aba_loja, aba_interno = st.tabs(["Loja", "Time interno (simulação)"])
        with aba_loja, st.form("login_loja"):
            cnpj = st.text_input("CNPJ da loja", placeholder="00.000.000/0000-00", max_chars=18, key="login_cnpj",
                                 help="Só números, com ou sem a pontuação. O CNPJ escolhe a loja que você vai ver.")
            senha = st.text_input("Senha do grupo", type="password", key="login_senha",
                                  help="A mesma senha para todas as lojas do grupo. Loja sem grupo tem senha própria.")
            nome = st.text_input("Seu nome", key="login_nome", max_chars=120,
                                 help="Fica registrado em cada alteração de cadastro e em cada lançamento.")
            entrar_loja = st.form_submit_button("Entrar", type="primary", width="stretch")
        with aba_interno, st.form("login_interno"):
            st.caption("Só para demonstrar o ciclo: no app de verdade, a aprovação e o pagamento ficam no "
                       "app interno de Controle de Verbas.")
            login = st.text_input("Login", key="login_usuario")
            senha_interno = st.text_input("Senha", type="password", key="login_senha_interno")
            entrar_interno = st.form_submit_button("Entrar na visão interna", width="stretch")
        reais, rotulo = origem_dos_dados()
        st.caption(f"{rotulo}. A senha de cada grupo segue o modelo combinado (veja portal_lojas/README.md); o time "
                   "interno entra com o login e a senha do app interno." if reais else
                   "Protótipo com dados fictícios. Os logins de teste estão em portal_lojas/README.md.")

        if entrar_loja or entrar_interno:
            if _espera():
                st.error(f"Muitas tentativas erradas. Tente de novo em {_espera()} segundos.")
                return
            if entrar_loja and not limpar_espacos(nome):
                st.error("Informe seu nome: ele fica registrado em cada alteração e lançamento.")
                return
            with banco() as db:
                if entrar_loja:
                    loja = servicos.autenticar_loja(db, cnpj, senha)
                    destino = ("loja_id", loja.id, nome) if loja else None
                else:
                    usuario = servicos.autenticar_interno(db, login, senha_interno)
                    destino = ("interno_id", usuario.id, usuario.nome) if usuario else None
            if destino is None:
                _errou()
                st.error("CNPJ ou senha inválidos." if entrar_loja else "Login ou senha inválidos.")
                return
            _entrar(*destino)
