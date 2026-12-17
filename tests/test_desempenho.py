"""Desempenho: cada tela faz o mesmo número de consultas ao banco com pouco ou com muito uso, e a abertura não
carrega o que a tela de login não usa.

No protótipo (SQLite no próprio notebook) uma consulta custa menos de 1 ms; no app de verdade, com o MySQL na rede,
cada consulta é uma ida e volta. Tela que faz uma consulta por aviso, por mês ou por gravação (o "N+1") fica mais
lenta a cada mês de uso. Aqui cada tela é medida no banco do seed e de novo depois de muito uso: o número tem de
ser o mesmo.
"""
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import event, select
from sqlalchemy.engine import Engine
from streamlit.testing.v1 import AppTest

from portal import interno, servicos
from portal.dados_ficticios import INICIO_REGRAS, INTERNO
from portal.db import criar_engine, nova_sessao
from portal.modelos import Loja, UsuarioInterno
from portal.texto import competencia_de, mes_anterior, meses_recentes

PASTA_PORTAL = Path(__file__).resolve().parent.parent
ABA_SOLICITACOES = {"interno_aba": "Solicitações recebidas"}
ABA_AJUSTES = {"interno_aba": "Ajustes no aprovado"}
TELAS = [  # (nome do caso, módulo, função, quem entra, estado extra)
    ("funcionarios", "telas.funcionarios", "tela_funcionarios", "loja", {}),
    ("lancamento", "telas.lancamento", "tela_lancamento", "loja", {}),
    ("solicitacao", "telas.solicitacao", "tela_solicitacao", "loja", {}),
    ("historico", "telas.historico", "tela_historico", "loja", {}),
    ("interno-alteracoes", "telas.interno", "tela_interno", "interno", {}),
    ("interno-solicitacoes", "telas.interno", "tela_interno", "interno", ABA_SOLICITACOES),
    ("interno-ajustes", "telas.interno", "tela_interno", "interno", ABA_AJUSTES),
]


def _pagina(modulo, funcao):
    import importlib

    getattr(importlib.import_module(modulo), funcao)()


def consultas_da_tela(modulo: str, funcao: str, estado: dict) -> int:
    """Quantas consultas uma execução da tela faz (a segunda: a primeira só aquece imports e a conexão)."""
    at = AppTest.from_function(_pagina, args=(modulo, funcao), default_timeout=90)
    for chave, valor in estado.items():
        at.session_state[chave] = valor
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    contagem = []

    def contar(*_args):
        contagem.append(1)

    event.listen(Engine, "before_cursor_execute", contar)
    try:
        at.run()
    finally:
        event.remove(Engine, "before_cursor_execute", contar)
    assert not at.exception, [e.value for e in at.exception]
    return len(contagem)


def _dados(f, **mudar) -> servicos.DadosFuncionario:
    """O cadastro atual de `f`, com as mudanças pedidas."""
    dados = servicos.DadosFuncionario(
        nome=f.nome, cpf=f.cpf, cargo=f.cargo, email=f.email or "", forma_pagamento="pix" if f.chave_pix else "conta",
        tipo_chave_pix=f.tipo_chave_pix, chave_pix=f.chave_pix or "", codigo_banco=f.codigo_banco or "",
        tipo_conta=f.tipo_conta, agencia=f.agencia or "", digito_agencia=f.digito_agencia or "", conta=f.conta or "",
        digito_conta=f.digito_conta or "")
    for campo, valor in mudar.items():
        setattr(dados, campo, valor)
    return dados


def simular_uso(caminho: Path) -> None:
    """Muito uso, por alto, sem abrir mês novo em rascunho (isso muda o que a tela mostra, não o volume):
    - avisos em todas as lojas, metade deles de PIX;
    - mais gravações no mês a solicitar do Centro (já em rascunho);
    - três meses antigos do Centro enviados, um devolvido e reenviado, um aprovado com ajuste, todos pagos."""
    engine = criar_engine(caminho)
    db = nova_sessao(engine)
    try:
        lojas = list(db.scalars(select(Loja).order_by(Loja.id)))
        for loja in lojas:
            for n, f in enumerate(servicos.listar_funcionarios(db, loja.id)[:6]):
                if n % 2:
                    mudar = {"email": f"uso.{f.id}@exemplo.com.br"}
                else:
                    mudar = {"forma_pagamento": "pix", "tipo_chave_pix": "email", "chave_pix": f"pix.{f.id}@exemplo.com.br"}
                servicos.alterar_funcionario(db, loja.id, f.id, _dados(f, **mudar), "Uso")
        centro = lojas[0]
        funcionarios = servicos.listar_funcionarios(db, centro.id)
        mes_aberto = mes_anterior(competencia_de(date.today()))
        assert servicos.obter_solicitacao(db, centro.id, mes_aberto).status == "rascunho"
        for rodada in range(2):
            for f in funcionarios:
                servicos.salvar_lancamento(db, centro.id, f.id, mes_aberto, 30 + rodada, 5 + rodada, rodada, "Uso")
        equipe = INTERNO[1]
        # os 3 meses antes das regras do seed: estimado zero, então o envio não depende dos dados de pagamento
        for n, mes in enumerate(meses_recentes(INICIO_REGRAS, 4)[1:]):
            servicos.salvar_lancamento(db, centro.id, funcionarios[0].id, mes, 10, 3, 1, "Uso")
            enviada = servicos.enviar_solicitacao(db, centro.id, mes, "Uso")
            if n == 0:
                interno.devolver_solicitacao(db, enviada.id, equipe, "Conferir as passagens.")
                enviada = servicos.enviar_solicitacao(db, centro.id, mes, "Uso")
            ajuste = {enviada.itens[0].id: Decimal("5.00")} if n == 1 else None
            interno.aprovar_solicitacao(db, enviada.id, equipe, ajuste, "Ajuste de teste." if ajuste else None)
            interno.marcar_paga(db, enviada.id, equipe)
    finally:
        db.close()
        engine.dispose()


def _quem_entra(caminho: Path) -> dict[str, dict]:
    engine = criar_engine(caminho)
    with nova_sessao(engine) as db:
        centro = db.scalar(select(Loja.id).order_by(Loja.id))
        equipe = db.scalar(select(UsuarioInterno.id))
    engine.dispose()
    return {"loja": {"loja_id": centro, "operador": "Teste"}, "interno": {"interno_id": equipe, "operador": INTERNO[1]}}


@pytest.mark.parametrize("modulo, funcao, quem, extra", [t[1:] for t in TELAS], ids=[t[0] for t in TELAS])
def test_consultas_da_tela_nao_crescem_com_o_uso(caminho_db_de_hoje, modulo, funcao, quem, extra):
    estado = {**_quem_entra(caminho_db_de_hoje)[quem], **extra}
    antes = consultas_da_tela(modulo, funcao, estado)
    simular_uso(caminho_db_de_hoje)
    depois = consultas_da_tela(modulo, funcao, estado)
    assert depois == antes, f"{antes} consultas no seed e {depois} depois de muito uso: consulta repetida por item"


def test_hash_falso_custa_o_mesmo_que_uma_senha_de_verdade():
    """CNPJ desconhecido confere a senha contra um hash falso para responder no mesmo tempo que senha errada. O hash
    fica pronto no código (calcular na abertura custava 0,3 s) e precisa ter o mesmo custo das senhas gravadas."""
    custo = servicos._HASH_FALSO.split("$")[2]
    assert custo == servicos.hash_senha("qualquer-senha").split("$")[2]
    assert not servicos._senha_confere("horizonte00$", servicos._HASH_FALSO)


def test_abrir_o_portal_nao_carrega_o_pandas():
    """O pandas (0,8 s) só é usado na tabela editável da visão interna. Carregar na abertura atrasava a tela de login."""
    codigo = ("import sys; sys.path.insert(0, sys.argv[1]); import streamlit; antes = 'pandas' in sys.modules; "
              "import telas.comum, telas.funcionarios, telas.historico, telas.interno, telas.lancamento, telas.login, "
              "telas.solicitacao; print(antes, 'pandas' in sys.modules)")
    saida = subprocess.run([sys.executable, "-c", codigo, str(PASTA_PORTAL)], capture_output=True, text=True,
                           timeout=120, check=True).stdout.split()
    if saida[0] == "True":
        pytest.skip("esta versão do Streamlit já carrega o pandas sozinha")
    assert saida == ["False", "False"]
