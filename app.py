"""Portal das Lojas (protótipo): a loja cadastra os funcionários, lança as vendas e pede o cashback do mês.

Da pasta do projeto:
    .\\.venv\\Scripts\\python.exe -m streamlit run portal_lojas\\app.py --server.address localhost --server.port 8502
ou dois cliques em "Abrir portal.bat". Como entrar: portal_lojas/README.md. No Streamlit Community Cloud, o arquivo
de entrada é este app.py, na raiz do repositório (a pasta portal_lojas), e o portal abre com a demonstração.

Banco próprio (SQLite em portal_lojas/dados/portal.db), com os dados reais copiados do app interno por
portal_lojas/importar_app_interno.py (só ele lê o MySQL, em modo só leitura). Aberto, o portal não se conecta ao
MySQL nem lê o .env do app interno. Sem o arquivo do banco, a primeira abertura cria um com os dados fictícios.
"""
import sys
from pathlib import Path

_PASTA = str(Path(__file__).resolve().parent)
if _PASTA not in sys.path:
    sys.path.insert(0, _PASTA)

import streamlit as st  # noqa: E402

from telas import comum  # noqa: E402
from telas.funcionarios import tela_funcionarios  # noqa: E402
from telas.historico import tela_historico  # noqa: E402
from telas.interno import tela_interno  # noqa: E402
from telas.lancamento import tela_lancamento  # noqa: E402
from telas.login import tela_login  # noqa: E402
from telas.solicitacao import tela_solicitacao  # noqa: E402

logado = bool(comum.loja_logada() or comum.interno_logado())
# recolhida no login: sem isto, depois do "Sair" a barra lateral continua aberta e vazia, espremendo o login
st.set_page_config(page_title="Portal das Lojas", page_icon=":material/storefront:", layout="wide",
                   initial_sidebar_state="expanded" if logado else "collapsed")
comum.garantir_banco()

if comum.loja_logada():
    paginas = {"Sua loja": [
        st.Page(tela_funcionarios, title="Funcionários", icon=":material/badge:", url_path="funcionarios",
                default=True),
        st.Page(tela_lancamento, title="Lançamento de vendas", icon=":material/edit_note:", url_path="lancamento"),
        st.Page(tela_solicitacao, title="Solicitação do mês", icon=":material/send:", url_path="solicitacao"),
        st.Page(tela_historico, title="Histórico", icon=":material/history:", url_path="historico"),
    ]}
    posicao = "sidebar"
elif comum.interno_logado():
    paginas = [st.Page(tela_interno, title="Visão interna (simulação)", icon=":material/admin_panel_settings:",
                       url_path="interno", default=True)]
    posicao = "sidebar"
else:
    paginas = [st.Page(tela_login, title="Entrar", icon=":material/login:", url_path="entrar", default=True)]
    posicao = "hidden"

pagina = st.navigation(paginas, position=posicao)
comum.barra_lateral()
pagina.run()

if not logado and "pandas" not in sys.modules:
    # As tabelas usam o pandas, que leva 0,8 s para carregar. Aqui, com a tela de login já desenhada, ele carrega
    # enquanto a pessoa digita: a tela de login aparece antes, e a primeira tela depois do login não espera por ele.
    import pandas  # noqa: E402, F401
