"""Resume um relatório de rodar_consultas.py (métricas para o artigo).

Uso:
    python scripts/resumir_execucao.py                      # o relatório mais recente
    python scripts/resumir_execucao.py relatorios/execucao_X.jsonl
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import Counter
from pathlib import Path


def carregar(caminho: str | None) -> tuple[Path, list[dict]]:
    pasta = Path(__file__).resolve().parents[1] / "relatorios"  # funciona de qualquer pasta
    p = Path(caminho) if caminho else max(pasta.glob("execucao_*.jsonl"), key=lambda x: x.stat().st_mtime)
    return p, [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def main() -> None:
    # Console do Windows em cp1252 quebra ao imprimir "→" e outros símbolos: força UTF-8.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p, linhas = carregar(sys.argv[1] if len(sys.argv) > 1 else None)
    n = len(linhas)
    pct = lambda x: f"{x}/{n} ({100 * x / max(n, 1):.0f}%)"
    ok = [l for l in linhas if not l.get("erro_execucao")]
    juiz = [l["juiz"] for l in ok if l.get("juiz") and not l["juiz"].get("pulado")]

    print(f"Relatório: {p}\nConsultas: {n}")
    print(f"Execuções sem exceção:        {pct(len(ok))}")
    print(f"Tema correto (triagem):        {pct(sum(l['tema_previsto'] == l['tema_esperado'] for l in linhas))}")
    com_api = [l for l in ok if l['chamadas_api']]
    print(f"Consultaram a API:             {pct(len(com_api))}")
    total_cham = sum(l["chamadas_api"] for l in ok)
    total_err = sum(l["chamadas_com_erro"] for l in ok)
    print(f"Chamadas à API:                {total_cham} ({total_err} com erro, {100 * total_err / max(total_cham, 1):.0f}%)")
    print(f"Com precedente do RAG:         {pct(sum(bool(l.get('precedentes')) for l in ok))}")
    if juiz:
        aprov1 = sum(1 for l in ok if l.get("juiz") and l["juiz"].get("aprovado") and l.get("revisoes", 0) == 0)
        print(f"Juiz aprovou de primeira:      {aprov1}/{len(juiz)}")
        print(f"Precisou de revisão:           {sum(1 for l in ok if l.get('revisoes', 0) > 0)}/{len(juiz)}")
        print(f"Entregue sem aprovação:        {sum(1 for j in juiz if not j.get('aprovado'))}/{len(juiz)}")
        rotas = Counter(d for l in ok for d in l.get("decisoes_juiz", [])[:-1])
        if rotas:
            print("Ordens do juiz (antes da entrega): " + ", ".join(f"{k} {v}×" for k, v in rotas.most_common()))
        somas = sum(1 for j in juiz for pr in j.get("problemas", []) if pr.startswith("Soma errada"))
        print(f"Somas erradas pegas pelo código (na última verificação): {somas}")
        for k in ("fidelidade", "cobertura", "clareza"):
            notas = [j[k] for j in juiz if isinstance(j.get(k), int)]
            if notas:
                print(f"Nota média {k:11s}        {statistics.mean(notas):.2f}")
    tempos = [l["segundos"] for l in ok]
    if tempos:
        print(f"Tempo por consulta:            mediana {statistics.median(tempos):.0f}s, máx {max(tempos):.0f}s")
    tokens = [l["tokens"]["total"] for l in ok if l.get("tokens")]  # relatórios antigos não têm tokens
    if tokens:
        entrada = sum(l["tokens"]["entrada"] for l in ok if l.get("tokens"))
        saida = sum(l["tokens"]["saida"] for l in ok if l.get("tokens"))
        print(f"Tokens por consulta:           mediana {statistics.median(tokens):.0f}, máx {max(tokens)}")
        print(f"Tokens no total:               {sum(tokens)} ({entrada} de entrada, {saida} de saída)")

    print("\nConfusão de temas (esperado → previsto), só os erros:")
    for (e, pr), c in Counter((l["tema_esperado"], l["tema_previsto"]) for l in linhas if l["tema_previsto"] != l["tema_esperado"]).most_common():
        print(f"  {c}× {e} → {pr}")

    print("\nCasos para olhar:")
    for l in linhas:
        motivos = []
        if l.get("erro_execucao"):
            motivos.append(f"exceção: {l['erro_execucao'][:90]}")
        if l["tema_previsto"] != l["tema_esperado"]:
            motivos.append(f"tema {l['tema_previsto']} (esperado {l['tema_esperado']})")
        if l.get("chamadas_api") and l["chamadas_com_erro"] == l["chamadas_api"]:
            motivos.append("todas as chamadas à API falharam")
        j = l.get("juiz") or {}
        if j and not j.get("aprovado") and not j.get("pulado"):
            motivos.append("juiz não aprovou: " + "; ".join(j.get("problemas", []))[:140])
        elif l.get("revisoes"):
            motivos.append("aprovado após " + " → ".join(l.get("decisoes_juiz", [])[:-1] or ["revisão"]))
        if motivos:
            print(f"  [{l['id']:>2}] {l['pergunta'][:70]}\n       " + " | ".join(motivos))


if __name__ == "__main__":
    main()
