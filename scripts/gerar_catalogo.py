"""Gera src/informa/catalogo.json a partir do OpenAPI oficial do Portal da Transparência.

Uso:
    python scripts/gerar_catalogo.py            # baixa /v3/api-docs
    python scripts/gerar_catalogo.py spec.json  # usa um arquivo local

Rode de novo sempre que a API mudar: os especialistas leem endpoints,
parâmetros e descrições deste arquivo.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

import httpx

SPEC_URL = "https://api.portaldatransparencia.gov.br/v3/api-docs"
PREFIXO = "/api-de-dados/"
SAIDA = Path(__file__).resolve().parents[1] / "src" / "informa" / "catalogo.json"

# tag do OpenAPI (sem acento, minúscula) -> grupo/especialista
TAG_PARA_GRUPO = {
    "orgaos": "orgaos",
    "despesas publicas": "despesas",
    "api-funcional-programatica-controller": "despesas",
    "emendas parlamentares": "despesas",
    "coronavirus": "despesas",
    "gastos por meio de cartao de pagamento": "despesas",
    "licitacoes do poder executivo federal": "compras",
    "contratos do poder executivo federal": "compras",
    "notas fiscais": "compras",
    "convenios do poder executivo federal": "transferencias",
    "renuncias fiscais": "transferencias",
    "servidores do poder executivo federal": "pessoal",
    "viagens a servico": "pessoal",
    "imoveis funcionais": "pessoal",
    "beneficios": "beneficios",
    "sancoes": "sancoes",
    "pessoas fisicas e juridicas": "sancoes",
}


def _sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower()


def _limpa(s: str | None) -> str:
    s = re.sub(r"<[^>]+>", "", s or "")
    s = s.replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", s).strip()


def gerar(spec: dict) -> dict:
    catalogo: dict[str, list[dict]] = {}
    for caminho, metodos in spec["paths"].items():
        op = metodos["get"]
        tag = _sem_acento(op["tags"][0])
        grupo = TAG_PARA_GRUPO.get(tag)
        if grupo is None:
            raise SystemExit(f"Tag sem grupo: {op['tags'][0]!r} ({caminho}). Atualize TAG_PARA_GRUPO.")
        params = [
            {
                "nome": p["name"],
                "em": p["in"],
                "obrigatorio": bool(p.get("required")),
                "tipo": p.get("schema", {}).get("type", "string"),
                "descricao": _limpa(p.get("description")),
            }
            for p in op.get("parameters", [])
        ]
        catalogo.setdefault(grupo, []).append(
            {
                "endpoint": caminho.removeprefix(PREFIXO),
                "resumo": _limpa(op.get("summary")),
                "descricao": _limpa(op.get("description")),
                "paginado": any(p["nome"] == "pagina" for p in params),
                "parametros": params,
            }
        )
    for lista in catalogo.values():
        lista.sort(key=lambda e: e["endpoint"])
    return dict(sorted(catalogo.items()))


def main() -> None:
    # Console do Windows em cp1252 quebra ao imprimir "→" e outros símbolos: força UTF-8.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) > 1:
        spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    else:
        spec = httpx.get(SPEC_URL, timeout=60).json()
    catalogo = gerar(spec)
    SAIDA.write_text(json.dumps(catalogo, ensure_ascii=False, indent=1), encoding="utf-8")
    total = sum(len(v) for v in catalogo.values())
    print(f"{total} endpoints -> {SAIDA}")
    for g, v in catalogo.items():
        print(f"  {g:15s} {len(v)}")


if __name__ == "__main__":
    main()
