"""Carrega no portal os dados reais do app interno de Controle de Verbas.

Rode da pasta do projeto (o MySQL do app interno precisa estar ligado):
    .\\.venv\\Scripts\\python.exe portal_lojas\\importar_app_interno.py            # importa
    .\\.venv\\Scripts\\python.exe portal_lojas\\importar_app_interno.py --simular  # só mostra o que importaria

O app interno é lido em modo SÓ LEITURA, com a conexão do próprio app (o .env da pasta do projeto): nada é gravado
lá e a senha do banco não aparece. O banco do portal (portal_lojas/dados/portal.db, ou PORTAL_DB) é montado de novo
num arquivo à parte, conferido, e só então substitui o atual, que fica copiado em portal_lojas/dados/copias.
Pode rodar com o portal aberto: recarregue a página (F5) depois.

Depois que as lojas começarem a usar o portal, rodar de novo apagaria o que elas fizeram: o importador recusa e
diz o que encontrou. --forcar importa mesmo assim (a cópia do banco anterior continua em dados/copias).

A lista do que falta preencher sai no fim e fica em portal_lojas/dados/pendencias_importacao.md (a pasta dados/ não
vai para o controle de versão: tem nomes de pessoas).
"""
import argparse
import sys
from pathlib import Path

PASTA = Path(__file__).resolve().parent
sys.path.insert(0, str(PASTA))

from portal.config import caminho_banco  # noqa: E402
from portal.erros import UsoDepoisDaCarga  # noqa: E402
from portal.importacao import engine_so_leitura, importar, ler_app_interno, texto_pendencias  # noqa: E402


def _url_do_app_interno():
    """A conexão do app interno, lida pela configuração dele (verbas/config.py, que lê o .env)."""
    sys.path.insert(0, str(PASTA.parent))
    from verbas.config import url_banco

    return url_banco()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Carrega no portal os dados reais do app interno.")
    parser.add_argument("--simular", action="store_true", help="monta e confere sem trocar o banco do portal")
    parser.add_argument("--forcar", action="store_true",
                        help="importa mesmo que as lojas já tenham usado o portal depois da última carga")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # saída redirecionada no Windows: caractere fora do cp1252 vira "?"
        sys.stdout.reconfigure(errors="replace")

    destino = caminho_banco()
    engine = engine_so_leitura(_url_do_app_interno())
    try:
        origem = ler_app_interno(engine)
    finally:
        engine.dispose()
    print(f"Lido do app interno (só leitura): {len(origem.clientes)} clientes, {len(origem.regras)} regras, "
          f"{len(origem.pessoas)} premiados, {len(origem.vinculos)} vínculos, {len(origem.apuracoes)} apurações, "
          f"{len(origem.verbas)} verbas, {len(origem.usuarios)} usuários.")
    try:
        resultado = importar(origem, destino, forcar=args.forcar, simular=args.simular)
    except UsoDepoisDaCarga as exc:
        print(f"\nNADA FOI IMPORTADO. {exc}")
        return 1

    print("\nSIMULAÇÃO: o banco do portal não foi trocado." if args.simular else f"\nBanco do portal: {destino}")
    if resultado.copia:
        print(f"Cópia do banco anterior: {resultado.copia}")
    for nome, quantidade in resultado.resumo.items():
        print(f"  {nome}: {quantidade}")
    print("\nConferência (o portal recalcula cada mês importado e compara com o app interno, pessoa a pessoa): "
          + ("tudo bate." if not resultado.diferencas else f"{len(resultado.diferencas)} diferença(s):"))
    for linha in resultado.diferencas:
        print(f"  - {linha}")

    texto = texto_pendencias(resultado.pendencias)
    print("\nO QUE FALTA PREENCHER\n\n" + texto)
    if not args.simular:
        arquivo = destino.parent / "pendencias_importacao.md"
        arquivo.write_text("# O que falta preencher (importação do app interno)\n\n" + texto, encoding="utf-8")
        print(f"(a lista também ficou em {arquivo})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
