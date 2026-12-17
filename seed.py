"""Recria do zero o banco do portal (SQLite) com os dados fictícios de demonstração.

Rode da pasta do projeto:
    .\\.venv\\Scripts\\python.exe portal_lojas\\seed.py

Pode rodar com o portal aberto: o banco é apagado e criado de novo; recarregue a página (F5) depois.
Banco com os dados reais do app interno (importar_app_interno.py) não é apagado: o seed para e explica. Para a
demonstração, aponte PORTAL_DB para outro arquivo; --forcar apaga mesmo assim, depois de copiar o banco para
portal_lojas/dados/copias.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from portal.config import caminho_banco  # noqa: E402
from portal.dados_ficticios import INTERNO, LOJAS, recriar_banco, senha_do_grupo  # noqa: E402
from portal.db import copia_de_seguranca  # noqa: E402
from portal.erros import BancoComDadosReais  # noqa: E402
from portal.texto import cnpj_com_dv, formatar_cnpj  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Recria o banco do portal com os dados fictícios.")
    parser.add_argument("--forcar", action="store_true", help="apaga mesmo um banco com os dados reais (com cópia)")
    args = parser.parse_args(argv)
    caminho = caminho_banco()
    try:
        if args.forcar:
            copia = copia_de_seguranca(caminho, "antes_do_seed")
            if copia:
                print(f"Copia do banco anterior: {copia}")
        resumo = recriar_banco(caminho, forcar=args.forcar)
    except BancoComDadosReais as exc:
        print(f"NADA FOI APAGADO. {exc}")
        print("Exemplo, no PowerShell:\n  $env:PORTAL_DB = \"$PWD\\portal_lojas\\dados\\demo.db\"\n"
              "  .\\.venv\\Scripts\\python.exe portal_lojas\\seed.py")
        return 1
    print(f"Banco recriado do zero: {caminho}")
    for nome, quantidade in resumo.items():
        print(f"  {nome}: {quantidade}")
    print("\nLogins de teste (dados ficticios). A senha e a do grupo, a mesma para as lojas dele:")
    for _chave, nome, _razao, _cidade, _ddd, grupo, raiz, filial, _operador in LOJAS:
        print(f"  {nome}: CNPJ {formatar_cnpj(cnpj_com_dv(raiz, filial))}  senha {senha_do_grupo(grupo)}"
              f"  (grupo {grupo})")
    print(f"  Time interno (simulacao): login {INTERNO[0]}  senha {INTERNO[2]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
