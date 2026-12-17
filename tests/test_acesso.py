"""Login: o CNPJ da loja + a senha do grupo, guardada em hash bcrypt como no app interno.

Decisão de 15/12/2026: uma senha comum por grupo, no modelo nome do grupo + "00$" ("horizonte00$"). O CNPJ escolhe
a loja e é ele que define o que a sessão vê. Loja sem grupo tem senha própria.
"""
import bcrypt
import pytest
from sqlalchemy import select

from portal import servicos
from portal.dados_ficticios import INTERNO, LOJAS, senha_do_grupo
from portal.erros import DadoInvalido
from portal.modelos import Grupo, Loja, UsuarioInterno
from portal.texto import cnpj_com_dv, formatar_cnpj

CENTRO, NORTE, SERRA = LOJAS


def cnpj(loja) -> str:
    return cnpj_com_dv(loja[6], loja[7])


def test_modelo_da_senha_do_grupo():
    assert senha_do_grupo("Horizonte") == "horizonte00$"
    assert senha_do_grupo("Serra Azul") == "serraazul00$"
    assert senha_do_grupo("São Bento") == "saobento00$"  # sem acento e sem espaço


@pytest.mark.parametrize("loja", LOJAS, ids=lambda l: l[0])
def test_loja_entra_com_o_cnpj_e_a_senha_do_grupo(db, lojas, loja):
    senha = senha_do_grupo(loja[5])
    assert servicos.autenticar_loja(db, formatar_cnpj(cnpj(loja)), senha).id == lojas[loja[0]].id  # com pontuação
    assert servicos.autenticar_loja(db, cnpj(loja), senha).id == lojas[loja[0]].id  # só dígitos
    assert servicos.autenticar_loja(db, cnpj(loja), senha + "x") is None
    assert servicos.autenticar_loja(db, cnpj(loja), senha.upper()) is None
    assert servicos.autenticar_loja(db, cnpj(loja), "") is None


def test_lojas_do_mesmo_grupo_tem_a_mesma_senha_e_o_cnpj_escolhe_a_loja(db, lojas):
    senha = senha_do_grupo("Horizonte")
    assert (CENTRO[5], NORTE[5]) == ("Horizonte", "Horizonte")
    assert servicos.autenticar_loja(db, cnpj(CENTRO), senha).id == lojas["centro"].id
    assert servicos.autenticar_loja(db, cnpj(NORTE), senha).id == lojas["norte"].id


def test_senha_de_outro_grupo_nao_entra(db):
    assert servicos.autenticar_loja(db, cnpj(CENTRO), senha_do_grupo(SERRA[5])) is None
    assert servicos.autenticar_loja(db, cnpj(SERRA), senha_do_grupo(CENTRO[5])) is None


@pytest.mark.parametrize("valor", ["11.222.333/0001-81", "41.872.305/0001-00", "abc", "", None])
def test_cnpj_desconhecido_ou_invalido_nao_entra(db, valor):
    assert servicos.autenticar_loja(db, valor, senha_do_grupo("Horizonte")) is None


def test_senhas_guardadas_em_bcrypt_no_grupo(db):
    grupos = list(db.scalars(select(Grupo)))
    assert len(grupos) == 2
    for grupo in grupos:
        senha = senha_do_grupo(grupo.nome)
        assert grupo.senha_hash.startswith("$2b$") and senha not in grupo.senha_hash
        assert bcrypt.checkpw(senha.encode(), grupo.senha_hash.encode())
    assert all(loja.senha_hash is None for loja in db.scalars(select(Loja)))  # todas têm grupo
    usuario = db.scalar(select(UsuarioInterno))
    assert usuario.senha_hash.startswith("$2b$") and bcrypt.checkpw(INTERNO[2].encode(), usuario.senha_hash.encode())


def test_loja_sem_grupo_entra_com_a_senha_propria(db, lojas):
    serra = lojas["serra"]
    serra.grupo_id, serra.senha_hash = None, servicos.hash_senha("serraloja00$")
    db.commit()
    assert servicos.autenticar_loja(db, serra.cnpj, "serraloja00$").id == serra.id
    assert servicos.autenticar_loja(db, serra.cnpj, senha_do_grupo("Serra Azul")) is None


def test_login_do_time_interno(db):
    assert servicos.autenticar_interno(db, INTERNO[0], INTERNO[2]).nome == INTERNO[1]
    assert servicos.autenticar_interno(db, INTERNO[0].upper() + " ", INTERNO[2]) is not None
    assert servicos.autenticar_interno(db, INTERNO[0], "errada123") is None
    assert servicos.autenticar_interno(db, "ninguem", INTERNO[2]) is None


def test_loja_desativada_nao_entra_e_a_outra_do_grupo_continua(db, lojas):
    lojas["norte"].ativo = False
    db.commit()
    senha = senha_do_grupo("Horizonte")
    assert servicos.autenticar_loja(db, cnpj(NORTE), senha) is None
    assert servicos.autenticar_loja(db, cnpj(CENTRO), senha).id == lojas["centro"].id


@pytest.mark.parametrize("senha", ["curta", "x" * 73, None])
def test_senha_curta_ou_longa_demais_e_recusada(senha):
    with pytest.raises(DadoInvalido):
        servicos.hash_senha(senha)


def test_modelo_aceito_para_grupo_de_nome_curto():
    """Um grupo de 4 letras dá uma senha de 7 caracteres no modelo aprovado: o mínimo do portal aceita."""
    assert servicos.hash_senha(senha_do_grupo("Abcd")).startswith("$2b$")
