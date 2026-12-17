"""Normalização, validação e formatação. Funções puras.

CPF, chave PIX e conta bancária seguem as mesmas regras do app interno (verbas/dominio/texto.py e
verbas/servicos/cadastros.py), e os tamanhos máximos são os das colunas de `premiados` (verbas/modelos.py):
o que a loja grava aqui entra lá sem ajuste.
"""
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal

from portal.erros import DadoInvalido

CENTAVO = Decimal("0.01")
TIPOS_CHAVE_PIX = ("cpf", "telefone", "email")  # os mesmos de verbas/modelos.py (TIPOS_CHAVE_PIX)
TIPOS_CONTA = ("CC", "PP", "PG")  # o que o Infiniti aceita em TIPO_CONTA: corrente, poupança, conta de pagamento
NOMES_MES = ("", "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro",
             "Outubro", "Novembro", "Dezembro")


# ---------------------------------------------------------------- texto
def normalizar_nome(s) -> str:
    """Maiúsculas, sem acento, espaços colapsados. Só para comparar por igualdade."""
    if s is None:
        return ""
    sem_acento = unicodedata.normalize("NFKD", str(s))
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return " ".join(sem_acento.upper().split())


def limpar_espacos(s) -> str:
    return " ".join(str(s or "").split())


def so_digitos(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\D", "", str(v))


# ---------------------------------------------------------------- CPF e CNPJ
def _dv_cpf(digitos: str) -> str:
    soma = sum(int(c) * peso for c, peso in zip(digitos, range(len(digitos) + 1, 1, -1)))
    resto = (soma * 10) % 11
    return str(0 if resto == 10 else resto)


def cpf_com_dv(nove_digitos: str) -> str:
    """Completa 9 dígitos com os 2 verificadores (o seed usa para inventar CPFs válidos)."""
    parcial = nove_digitos + _dv_cpf(nove_digitos)
    return parcial + _dv_cpf(parcial)


def normalizar_cpf(v) -> str | None:
    """11 dígitos com verificadores válidos, ou None (mesma regra do app interno)."""
    d = so_digitos(v)
    if not d or len(d) > 11 or len(d) < 9:
        return None
    d = d.zfill(11)
    if d == d[0] * 11:
        return None
    if _dv_cpf(d[:9]) != d[9] or _dv_cpf(d[:10]) != d[10]:
        return None
    return d


def _dv_cnpj(base: str) -> str:
    pesos = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)[-len(base):]
    resto = sum(int(c) * p for c, p in zip(base, pesos)) % 11
    return "0" if resto < 2 else str(11 - resto)


def cnpj_com_dv(raiz: str, filial: str) -> str:
    """Raiz (8) + filial (4) + os 2 verificadores."""
    base = raiz + filial
    base += _dv_cnpj(base)
    return base + _dv_cnpj(base)


def normalizar_cnpj(v) -> str | None:
    """14 dígitos com verificadores válidos, ou None. Aceita com ou sem pontuação."""
    d = so_digitos(v)
    if not d or len(d) > 14 or len(d) < 12:
        return None
    d = d.zfill(14)
    if d == d[0] * 14:
        return None
    if _dv_cnpj(d[:12]) != d[12] or _dv_cnpj(d[:13]) != d[13]:
        return None
    return d


def formatar_cpf(cpf: str | None) -> str:
    if not cpf:
        return ""
    return f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"


def formatar_cnpj(cnpj: str | None) -> str:
    if not cnpj:
        return ""
    return f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"


def formatar_telefone(d: str | None) -> str:
    if not d:
        return ""
    if len(d) == 11:
        return f"({d[:2]}) {d[2:7]}-{d[7:]}"
    if len(d) == 10:
        return f"({d[:2]}) {d[2:6]}-{d[6:]}"
    return d


# ---------------------------------------------------------------- dados de pagamento
def email_valido(email: str) -> bool:
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email))


def normalizar_pix(tipo, chave) -> tuple[str, str]:
    """(tipo, chave) como o app interno grava: CPF e telefone só com dígitos, e-mail em minúsculas."""
    if tipo not in TIPOS_CHAVE_PIX:
        raise DadoInvalido("Escolha o tipo da chave PIX: CPF, telefone ou e-mail.")
    if chave is None or str(chave).strip() == "":
        raise DadoInvalido("Informe a chave PIX.")
    if tipo == "cpf":
        cpf = normalizar_cpf(chave)
        if cpf is None:
            raise DadoInvalido("Chave PIX do tipo CPF inválida (confira os dígitos).")
        return tipo, cpf
    if tipo == "telefone":
        digitos = so_digitos(chave)
        if len(digitos) in (12, 13) and digitos.startswith("55"):
            digitos = digitos[2:]
        if len(digitos) not in (10, 11):
            raise DadoInvalido("Chave PIX do tipo telefone: informe DDD + número (10 ou 11 dígitos).")
        return tipo, digitos
    email = str(chave).strip().lower()
    if not email_valido(email) or len(email) > 160:
        raise DadoInvalido("Chave PIX do tipo e-mail inválida.")
    return tipo, email


def _so_numeros(valor, rotulo: str, maximo: int, obrigatorio: bool = True) -> str | None:
    texto = re.sub(r"\s", "", str(valor or ""))
    if not texto:
        if obrigatorio:
            raise DadoInvalido(f"Informe {rotulo}.")
        return None
    if not texto.isdigit():
        raise DadoInvalido(f"{rotulo.capitalize()}: use só números (o dígito vai no campo ao lado).")
    if len(texto) > maximo:
        raise DadoInvalido(f"{rotulo.capitalize()}: no máximo {maximo} dígitos.")
    return texto  # texto, com os zeros à esquerda como a loja digitou


def _digito(valor, rotulo: str) -> str | None:
    texto = str(valor or "").strip().upper()
    if not texto:
        return None
    if not re.fullmatch(r"[0-9X]", texto):
        raise DadoInvalido(f"{rotulo}: um número de 0 a 9 ou X.")
    return texto


def normalizar_conta(codigo_banco, tipo_conta, agencia, digito_agencia, conta, digito_conta) -> dict:
    """Conta bancária como o Infiniti aceita: tudo texto, zeros à esquerda preservados (ex.: banco 077)."""
    banco = _so_numeros(codigo_banco, "o código do banco (3 dígitos, ex.: 001, 077, 341)", 3)
    tipo = str(tipo_conta or "").strip().upper()
    if tipo not in TIPOS_CONTA:
        raise DadoInvalido("Escolha o tipo de conta: CC (corrente), PP (poupança) ou PG (conta de pagamento).")
    return {
        "codigo_banco": banco.zfill(3),
        "tipo_conta": tipo,
        "agencia": _so_numeros(agencia, "a agência", 10),
        "digito_agencia": _digito(digito_agencia, "Dígito da agência"),
        "conta": _so_numeros(conta, "o número da conta", 20),
        "digito_conta": _digito(digito_conta, "Dígito da conta"),
    }


# ---------------------------------------------------------------- números e datas
def brl(valor) -> str:
    """Decimal → 'R$ 1.234,56'."""
    if valor is None:
        return "—"
    texto = f"{Decimal(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"


def inteiro(n) -> str:
    return "" if n is None else f"{int(n):,}".replace(",", ".")


def pct(x) -> str:
    return "—" if x is None else f"{x * 100:.1f}%".replace(".", ",")


def datahora(momento: datetime | None) -> str:
    return "" if momento is None else momento.strftime("%d/%m/%Y %H:%M")


def competencia_de(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def validar_competencia(s) -> str:
    if not isinstance(s, str) or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", s):
        raise DadoInvalido(f"Mês inválido: {s!r}. Use AAAA-MM.")
    return s


def ultimo_dia(competencia: str) -> date:
    ano, mes = (int(p) for p in validar_competencia(competencia).split("-"))
    proximo = date(ano + 1, 1, 1) if mes == 12 else date(ano, mes + 1, 1)
    return date.fromordinal(proximo.toordinal() - 1)


def mes_anterior(competencia: str) -> str:
    ano, mes = (int(p) for p in validar_competencia(competencia).split("-"))
    return f"{ano - 1:04d}-12" if mes == 1 else f"{ano:04d}-{mes - 1:02d}"


def proximo_mes(competencia: str) -> str:
    ano, mes = (int(p) for p in validar_competencia(competencia).split("-"))
    return f"{ano + 1:04d}-01" if mes == 12 else f"{ano:04d}-{mes + 1:02d}"


def rotulo_mes(competencia: str) -> str:
    """'2026-11' → 'Novembro/2026'."""
    ano, mes = (int(p) for p in validar_competencia(competencia).split("-"))
    return f"{NOMES_MES[mes]}/{ano}"


def meses_recentes(hoje: date, n: int = 6) -> list[str]:
    """Os últimos n meses, do atual para trás (como o Lançamento da Dahruj)."""
    meses = [competencia_de(hoje)]
    while len(meses) < n:
        meses.append(mes_anterior(meses[-1]))
    return meses
