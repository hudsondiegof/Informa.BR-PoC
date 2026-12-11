"""Sonda os 109 endpoints com a sua chave para descobrir quais respondem e quais dão 403.

Uso:
    python scripts/testar_endpoints.py              # todos
    python scripts/testar_endpoints.py beneficios   # só um grupo

Usa valores de exemplo nos parâmetros obrigatórios. Um 400/404 com valor de
exemplo ainda prova que a chave tem acesso; o que importa aqui é 401/403.
Gera relatorios/endpoints_<data>.csv.
"""

from __future__ import annotations

import csv
import os
import sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from informa import catalogo
from informa.portal_client import PortalClient

EXEMPLOS = {
    "ano": 2024,
    "anoInicio": 2024,
    "mesAno": 202401,
    "mesAnoLancamento": 202005,
    "mesAnoInicio": "01/2024",
    "mesAnoFim": "01/2024",
    "dataEmissao": "02/01/2024",
    "dataIdaDe": "01/01/2024",
    "dataIdaAte": "31/01/2024",
    "dataRetornoDe": "01/01/2024",
    "dataRetornoAte": "31/01/2024",
    "fase": 1,
    "codigoIbge": "2611606",  # Recife
    "codigoOrgao": "26000",  # Ministério da Educação (SIAFI)
    "codigoUG": "170013",
    "codigoModalidade": "5",
    "codigo": "00000000000",
    "nis": "00000000000",
    "cpf": "00000000000",
    "cpfCnpj": "00000000000191",
    "cnpj": "00000000000191",
    "codigoPessoa": "00000000000191",
    "codigoDocumento": "170013000012024NE000001",
    "sequencial": 1,
    "id": 1,
    "numero": "1",
    "numeroOriginal": "1",
    "numeroProcesso": "1",
    "processo": "1",
    "chaveUnicaNotaFiscal": "0" * 44,
}


def classificar(status: int | None) -> str:
    if status == 200:
        return "ok"
    if status in (401, 403):
        return "BLOQUEADO"
    if status in (400, 404, 422):
        return "acessivel (exemplo invalido)"
    return "erro"


def main() -> None:
    # Console do Windows em cp1252 quebra ao imprimir "→" e outros símbolos: força UTF-8.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_dotenv()
    if not os.getenv("PORTAL_API_KEY"):
        sys.exit("Defina PORTAL_API_KEY no .env antes de rodar.")
    grupos = sys.argv[1:] or list(catalogo.carregar())
    cliente = PortalClient()
    pasta = Path("relatorios")
    pasta.mkdir(exist_ok=True)
    arquivo = pasta / f"endpoints_{date.today():%Y-%m-%d}.csv"
    contagem: dict[str, int] = {}

    with open(arquivo, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["grupo", "endpoint", "status", "classificacao", "itens", "url", "erro"])
        for grupo in grupos:
            for e in catalogo.endpoints(grupo):
                params = {p["nome"]: EXEMPLOS.get(p["nome"], "1") for p in e["parametros"] if p["obrigatorio"] and p["nome"] != "pagina"}
                if grupo == "sancoes" and e["endpoint"] == "pessoa-fisica":
                    params = {"cpf": EXEMPLOS["cpf"]}
                res = cliente.consultar(e["endpoint"], params, paginado=e["paginado"], max_paginas=1)
                classe = classificar(res.status)
                contagem[classe] = contagem.get(classe, 0) + 1
                itens = len(res.dados) if isinstance(res.dados, list) else int(res.dados is not None)
                w.writerow([grupo, e["endpoint"], res.status, classe, itens, res.url, (res.erro or "")[:200]])
                print(f"{classe:30s} {res.status!s:5s} {grupo:15s} {e['endpoint']}")

    print("\nResumo:", contagem)
    print("Relatório:", arquivo)


if __name__ == "__main__":
    main()
