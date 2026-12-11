"""Roda as consultas de tests/consultas.jsonl no grafo e salva tudo para análise.

Uso:
    python scripts/rodar_consultas.py               # todas
    python scripts/rodar_consultas.py 1 5 33        # só alguns ids
    python scripts/rodar_consultas.py --arquivo tests/consultas_faceis_2026.jsonl   # outra bateria

Saída: relatorios/execucao_<provider>_<modelo>_<timestamp>.jsonl, uma linha por
consulta, com tema previsto x esperado, plano, chamadas, erros, resposta, tokens e tempo.
Rode uma vez com LLM_PROVIDER=openai e outra com maritaca para comparar.

Se PARAR_APOS_ERROS (padrão 3) consultas seguidas falharem com exceção, a bateria para:
quase sempre é cota de LLM esgotada ou chave inválida, e continuar só gastaria tempo.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.callbacks import get_usage_metadata_callback
from langchain_core.messages import HumanMessage

RAIZ = Path(__file__).resolve().parents[1]
load_dotenv(RAIZ / ".env")

from informa.graph import graph  # noqa: E402
from informa.llm import modelo_atual, provider_atual  # noqa: E402


def somar_tokens(uso: dict) -> dict:
    """Soma o uso de tokens de todos os modelos chamados numa consulta."""
    total = {"entrada": 0, "saida": 0, "total": 0, "por_modelo": {}}
    for modelo, u in (uso or {}).items():
        e, s = int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0))
        t = int(u.get("total_tokens", e + s))
        total["entrada"] += e
        total["saida"] += s
        total["total"] += t
        total["por_modelo"][modelo] = {"entrada": e, "saida": s, "total": t}
    return total


def linha_relatorio(c: dict, out: dict, erro: str | None, segundos: float, tokens: dict, provider: str, modelo: str) -> dict:
    resultados = out.get("resultados_api", [])
    return {
        **c,
        "provider": provider,
        "modelo": modelo,
        "tema_previsto": out.get("entidades", {}).get("tema"),
        "entidades": out.get("entidades"),
        "plano": out.get("plano"),
        "chamadas_api": len(resultados),
        "chamadas_com_erro": sum(1 for r in resultados if r.get("erro")),
        "endpoints": [r.get("endpoint") for r in resultados],
        "resposta": out["messages"][-1].content if out.get("messages") else None,
        "precedentes": [x.get("protocolo") for x in out.get("precedentes", [])],
        "juiz": {k: v for k, v in (out.get("avaliacao") or {}).items() if k != "correcao"},
        "revisoes": max(0, out.get("tentativas_redacao", 1) - 1),
        "decisoes_juiz": [h["decisao"] for h in out.get("historico_juiz", [])],
        "tokens": tokens,
        "erro_execucao": erro,
        "segundos": round(segundos, 1),
    }


def main() -> None:
    # Console do Windows em cp1252 quebra ao imprimir "→" e outros símbolos: força UTF-8.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:]
    arquivo = RAIZ / "tests" / "consultas.jsonl"
    if "--arquivo" in args:
        i = args.index("--arquivo")
        arquivo = Path(args[i + 1]).resolve()
        del args[i : i + 2]
    ids = {int(x) for x in args}
    consultas = [json.loads(l) for l in arquivo.read_text(encoding="utf-8").splitlines() if l.strip()]
    if ids:
        consultas = [c for c in consultas if c["id"] in ids]

    provider, modelo = provider_atual(), modelo_atual()
    pasta = RAIZ / "relatorios"
    pasta.mkdir(exist_ok=True)
    # RODADA (opcional) entra no nome: separa rodadas simultâneas, como as da ablação do RAG.
    rodada = f"_{os.environ['RODADA']}" if os.getenv("RODADA") else ""
    saida = pasta / f"execucao_{provider}_{modelo}{rodada}_{datetime.now():%Y%m%d-%H%M%S}.jsonl"
    parar_apos = int(os.getenv("PARAR_APOS_ERROS", "3"))
    acertos = erros_seguidos = tokens_total = 0

    with open(saida, "w", encoding="utf-8") as f:
        for c in consultas:
            t0 = time.perf_counter()
            with get_usage_metadata_callback() as uso:
                try:
                    out = graph.invoke({"messages": [HumanMessage(c["pergunta"])]})
                    erro = None
                except Exception as e:  # registra e segue
                    out, erro = {}, f"{e.__class__.__name__}: {e}"
            dt = time.perf_counter() - t0
            tokens = somar_tokens(uso.usage_metadata)
            tokens_total += tokens["total"]
            linha = linha_relatorio(c, out, erro, dt, tokens, provider, modelo)
            acertos += linha["tema_previsto"] == c["tema_esperado"]
            f.write(json.dumps(linha, ensure_ascii=False) + "\n")
            f.flush()
            print(f"[{c['id']:>2}] {linha['tema_previsto']!s:15s} esperado={c['tema_esperado']:15s} "
                  f"api={linha['chamadas_api']} tokens={tokens['total']:>6} {dt:5.1f}s {erro or ''}")

            erros_seguidos = erros_seguidos + 1 if erro else 0
            if parar_apos and erros_seguidos >= parar_apos:
                print(f"\n{erros_seguidos} consultas seguidas falharam; parei a bateria. Último erro: {erro[:200]}")
                break

    print(f"\nTriagem: {acertos}/{len(consultas)} temas corretos. Tokens: {tokens_total}. Arquivo: {saida}")


if __name__ == "__main__":
    main()
