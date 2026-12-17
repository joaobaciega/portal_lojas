"""Tela Funcionários: cadastrar, editar e desativar. A alteração vale na hora e grava um aviso."""
import streamlit as st

from portal import servicos
from portal.servicos import ROTULOS_CAMPO, DadosFuncionario
from portal.texto import TIPOS_CHAVE_PIX, TIPOS_CONTA, datahora, formatar_cpf
from telas.comum import (acao, avisar_depois, banco, loja_logada, manter_escolha, mostrar_mensagens, operador,
                         tabela)

NOVO = 0  # a opção "Novo funcionário" do seletor
ACOES = {"cadastro": "cadastro", "alteracao": "alteração", "desativacao": "desativação", "reativacao": "reativação"}
PIX_TEXTO = {"cpf": "CPF", "telefone": "Telefone", "email": "E-mail"}
CONTA_TEXTO = {"CC": "CC – corrente", "PP": "PP – poupança", "PG": "PG – pagamento"}
FORMA_TEXTO = {"pix": "Chave PIX", "conta": "Conta bancária"}


def tela_funcionarios() -> None:
    loja_id = loja_logada()
    st.title("Funcionários")
    st.caption("Quem recebe o cashback da loja. A alteração vale na hora; cada mudança gera um aviso para o time "
               "interno com o antes, o depois, quem mudou e quando.")
    with banco() as db:
        todos = servicos.listar_funcionarios(db, loja_id, incluir_inativos=True)
        ativos = [f for f in todos if f.ativo]
        c1, c2, c3 = st.columns(3)
        c1.metric("Ativos", len(ativos), border=True)
        c2.metric("Sem dados de pagamento", sum(1 for f in ativos if not servicos.pagamento_ok(f)), border=True,
                  help="Sem CPF e chave PIX, ou sem CPF e banco + agência + conta. Sem isso o cashback não pode ser pago.")
        c3.metric("Inativos", len(todos) - len(ativos), border=True)

        mostrar_inativos = st.toggle("Mostrar inativos", key="func_mostrar_inativos")
        tabela([{
            "Nome": f.nome,
            "CPF": formatar_cpf(f.cpf),
            "Cargo": f.cargo,
            "Pagamento": servicos.descrever_pagamento(f) if servicos.pagamento_ok(f) else "⚠ falta",
            "E-mail": f.email or "",
            "Situação": "ativo" if f.ativo else "inativo",
        } for f in (todos if mostrar_inativos else ativos)], vazio="Nenhum funcionário cadastrado.")

        st.subheader("Cadastrar ou editar")
        _editor(db, loja_id, todos)

        st.subheader("Avisos enviados ao time interno")
        st.caption("Cada alteração de cadastro desta loja, como o time interno recebe.")
        _avisos(db, loja_id)


def _editor(db, loja_id: int, todos: list) -> None:
    # depois de cadastrar, o seletor abre o funcionário novo e o formulário de "novo" volta em branco
    pendente = st.session_state.pop("_func_selecionar", None)
    if pendente is not None:
        for chave in [k for k in st.session_state if str(k).startswith(f"func_{NOVO}_")]:
            del st.session_state[chave]
        st.session_state["func_escolhido"] = pendente
    por_id = {f.id: f for f in todos}
    opcoes = [NOVO, *por_id]
    manter_escolha("func_escolhido", opcoes, NOVO)  # o rótulo muda quando o nome, o cargo ou a situação mudam
    rotulos = {NOVO: "➕ Novo funcionário",  # em texto: depois de um erro (rollback) o cadastro em memória expira
               **{i: f"{f.nome} — {f.cargo}" + ("" if f.ativo else " (inativo)") for i, f in por_id.items()}}
    escolhido = st.selectbox("Funcionário", opcoes, format_func=lambda x: rotulos[x], key="func_escolhido")
    f = por_id.get(escolhido)
    mostrar_mensagens("funcionarios")

    cargos = servicos.cargos_da_loja(db, loja_id)
    if not cargos:
        st.warning("Esta loja ainda não tem regra de cashback. Os cargos do cadastro vêm das regras: peça ao time "
                   "interno para cadastrar as regras da loja.", icon=":material/rule:")
    if f is not None and not f.cpf:
        st.warning(f"{f.nome} veio do app interno sem CPF: informe o CPF para ele poder receber.",
                   icon=":material/badge:")
    p = f"func_{escolhido}_"  # um conjunto de campos por funcionário: cada um abre com os próprios dados
    forma_atual = "conta" if f is not None and f.codigo_banco and not f.chave_pix else "pix"
    forma = st.radio("Forma de pagamento", list(FORMA_TEXTO), index=list(FORMA_TEXTO).index(forma_atual),
                     format_func=FORMA_TEXTO.get, horizontal=True, key=p + "forma",
                     help="O Infiniti paga por chave PIX ou por conta bancária. Fica gravada só a forma escolhida. "
                          "Se a pessoa também trabalha em outra loja cliente, vale o dado de pagamento informado "
                          "por último.")
    with st.form(p + "form"):
        c1, c2 = st.columns([2, 1])
        nome = c1.text_input("Nome completo", value=f.nome if f else "", max_chars=160, key=p + "nome")
        cpf = c2.text_input("CPF", value=formatar_cpf(f.cpf) if f else "", max_chars=14,
                            placeholder="000.000.000-00", key=p + "cpf")
        c3, c4 = st.columns([1, 2])
        cargo = c3.selectbox("Cargo", cargos, index=cargos.index(f.cargo) if f and f.cargo in cargos else None,
                             placeholder="Escolha o cargo", key=p + "cargo",
                             help="Os cargos que têm regra de cashback nesta loja.")
        email = c4.text_input("E-mail (opcional)", value=(f.email or "") if f else "", max_chars=160, key=p + "email")
        dados = DadosFuncionario(nome=nome, cpf=cpf, cargo=cargo or "", email=email, forma_pagamento=forma)
        if forma == "pix":
            c5, c6 = st.columns([1, 2])
            tipo_atual = f.tipo_chave_pix if f and f.tipo_chave_pix in TIPOS_CHAVE_PIX else "cpf"
            dados.tipo_chave_pix = c5.selectbox("Tipo da chave PIX", TIPOS_CHAVE_PIX, format_func=PIX_TEXTO.get,
                                                index=TIPOS_CHAVE_PIX.index(tipo_atual), key=p + "tipo_pix")
            dados.chave_pix = c6.text_input(
                "Chave PIX", value=(f.chave_pix or "") if f else "", max_chars=160, key=p + "chave_pix",
                help="CPF: deixe em branco para usar o CPF do funcionário (não pode ser o CPF de outra pessoa). "
                     "Telefone: DDD + número. E-mail: o endereço cadastrado no banco.")
        else:
            c5, c6, c7, c8, c9, c10 = st.columns([1.1, 1.2, 1.1, 0.9, 1.6, 0.9])
            dados.codigo_banco = c5.text_input("Banco (código)", value=(f.codigo_banco or "") if f else "",
                                               max_chars=3, placeholder="001", key=p + "banco",
                                               help="Código do banco com 3 dígitos, com os zeros: 001, 077, 341.")
            # conta que veio do app interno sem o tipo: fica sem escolha, para ninguém gravar "CC" sem conferir
            sem_tipo = f is not None and bool(f.conta) and f.tipo_conta not in TIPOS_CONTA
            tipo_conta = f.tipo_conta if f and f.tipo_conta in TIPOS_CONTA else "CC"
            dados.tipo_conta = c6.selectbox("Tipo de conta", TIPOS_CONTA, format_func=CONTA_TEXTO.get,
                                            index=None if sem_tipo else TIPOS_CONTA.index(tipo_conta),
                                            placeholder="Escolha o tipo", key=p + "tipo_conta",
                                            help="Os códigos que o Infiniti aceita: CC = conta corrente, "
                                                 "PP = poupança, PG = conta de pagamento.")
            dados.agencia = c7.text_input("Agência", value=(f.agencia or "") if f else "", max_chars=10,
                                          key=p + "agencia", help="Só números, com os zeros à esquerda.")
            dados.digito_agencia = c8.text_input("Dígito ag.", value=(f.digito_agencia or "") if f else "",
                                                 max_chars=1, key=p + "dig_agencia")
            dados.conta = c9.text_input("Conta", value=(f.conta or "") if f else "", max_chars=20, key=p + "conta",
                                        help="Só números, com os zeros à esquerda; o dígito vai no campo ao lado.")
            dados.digito_conta = c10.text_input("Dígito conta", value=(f.digito_conta or "") if f else "",
                                                max_chars=1, key=p + "dig_conta")
        salvar = st.form_submit_button("Cadastrar funcionário" if f is None else "Salvar alterações", type="primary")

    if salvar:
        with acao(db):
            if f is None:
                novo = servicos.cadastrar_funcionario(db, loja_id, dados, operador())
                avisar_depois("funcionarios", f"{novo.nome} cadastrado e já disponível no lançamento de vendas. "
                                              "O time interno recebeu o aviso de cadastro.")
                st.session_state["_func_selecionar"] = novo.id
            else:
                aviso = servicos.alterar_funcionario(db, loja_id, f.id, dados, operador())
                if aviso is None:
                    st.info("Nada mudou: nenhum aviso foi gravado.")
                    return
                mudancas = "; ".join(f"{ROTULOS_CAMPO.get(c.campo, c.campo)}: {c.antes or '—'} → {c.depois or '—'}"
                                     for c in aviso.campos)
                avisar_depois("funcionarios", f"Alteração de {f.nome} gravada e já valendo. Aviso enviado ao time "
                                              f"interno — {mudancas}.")
            st.rerun()

    if f is not None:
        _ativacao(db, loja_id, f, p)


def _ativacao(db, loja_id: int, f, p: str) -> None:
    if f.ativo:
        with st.expander("Desativar este funcionário"):
            st.write("Ele sai do lançamento de vendas e das próximas solicitações. Os meses já lançados continuam "
                     "valendo, e dá para reativar depois.")
            confirma = st.checkbox(f"Confirmo a desativação de {f.nome}", key=p + "confirma_desativar")
            if st.button("Desativar", key=p + "desativar", disabled=not confirma):
                with acao(db):
                    servicos.desativar_funcionario(db, loja_id, f.id, operador())
                    avisar_depois("funcionarios", f"{f.nome} desativado. O time interno recebeu o aviso.")
                    st.rerun()
    else:
        st.info(f"{f.nome} está inativo: não aparece no lançamento nem nas próximas solicitações.")
        if st.button("Reativar", key=p + "reativar"):
            with acao(db):
                servicos.reativar_funcionario(db, loja_id, f.id, operador())
                avisar_depois("funcionarios", f"{f.nome} reativado. O time interno recebeu o aviso.")
                st.rerun()


def _avisos(db, loja_id: int) -> None:
    linhas = []
    for aviso in servicos.avisos_da_loja(db, loja_id, limite=30):
        for campo in aviso.campos:
            linhas.append({  # o que o pedido exige (quando, antes, depois, quem) vem antes; a ação vai por último
                "Quando": datahora(aviso.quando),
                "Funcionário": aviso.funcionario.nome,
                "Campo": ROTULOS_CAMPO.get(campo.campo, campo.campo),
                "Antes": campo.antes or "—",
                "Depois": campo.depois or "—",
                "Quem": aviso.quem,
                "Ação": ACOES.get(aviso.acao, aviso.acao),
            })
    # largura pelo conteúdo: com largura fixa em Antes/Depois, "Quem" sai da tela num notebook (1280 px)
    tabela(linhas, vazio="Nenhuma alteração de cadastro ainda.")
