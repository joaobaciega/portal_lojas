"""Onde fica o banco do portal. Não lê o .env do app interno: o protótipo não conhece o MySQL."""
import os
from pathlib import Path

PASTA_PORTAL = Path(__file__).resolve().parent.parent  # portal_lojas/


def caminho_banco() -> Path:
    """SQLite próprio do portal. PORTAL_DB troca o lugar (os testes usam um arquivo temporário)."""
    return Path(os.environ.get("PORTAL_DB") or PASTA_PORTAL / "dados" / "portal.db")
