"""RAG de precedentes: pedidos LAI já respondidos pela administração federal (base da CGU).

Recuperação lexical BM25, em memória, sem dependências nem chamadas externas: é grátis,
rápida (~8 mil documentos) e determinística, o que ajuda a reproduzir os resultados do artigo.
A base é gerada por scripts/construir_precedentes.py.
"""

from __future__ import annotations

import gzip
import json
import math
import os
import re
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

BASE = Path(__file__).resolve().parent / "data" / "precedentes_lai.jsonl.gz"
K1, B = 1.5, 0.75
BONUS_PORTAL = 1.3  # precedentes que apontam o Portal da Transparência valem mais neste sistema
# Cada ano de idade tira 5% da pontuação: páginas e programas mudam, e um precedente recente
# aponta com mais chance para a tela atual do Portal. RAG_PESO_RECENCIA=0 desliga.
PESO_RECENCIA = float(os.getenv("RAG_PESO_RECENCIA", "0.05"))

STOPWORDS = set(
    """a ao aos as ate com como da das de dei do dos e ela ele em entre era essa esse esta este eu foi
    for ha isso isto ja la lhe mais mas me meu minha muito na nas nao no nos nossa nosso num numa o os
    ou para pela pelas pelo pelos por qual quais quando que quem se sem ser seu seus sua suas sao so
    tambem te tem ter um uma umas uns voce voces gostaria solicito solicitar solicitacao saber informar
    informacao informacoes pedido favor sobre acesso lei referente dados poderia gentileza preciso
    desejo atenciosamente prezados prezado senhor senhora obrigado bom dia boa tarde""".split()
)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def tokens(texto: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", _norm(texto)) if len(t) > 2 and t not in STOPWORDS]


def _ano(doc: dict) -> int:
    """Ano do registro (data dd/mm/aaaa); 0 se faltar."""
    m = re.search(r"(\d{4})", doc.get("data", ""))
    return int(m.group(1)) if m else 0


class IndiceBM25:
    def __init__(self, docs: list[dict]):
        self.docs = docs
        self.tf: list[Counter] = []
        self.df: Counter = Counter()
        self.postings: dict[str, list[int]] = defaultdict(list)
        for i, d in enumerate(docs):
            # Pergunta pesa mais; a resposta ajuda com o vocabulário do órgão ("viagens a serviço").
            tf = Counter(tokens(d["pergunta"]) * 2 + tokens(d.get("assunto", "")) + tokens(d["resposta"][:600]))
            self.tf.append(tf)
            for t in tf:
                self.df[t] += 1
                self.postings[t].append(i)
        self.tam = [sum(tf.values()) for tf in self.tf]
        self.media = sum(self.tam) / max(1, len(self.tam))
        anos = [_ano(d) for d in docs]
        mais_recente = max((a for a in anos if a), default=0)
        self.fator_idade = [max(0.5, 1 - PESO_RECENCIA * (mais_recente - a)) if a else 1.0 for a in anos]
        n = len(docs)
        self.idf = {t: math.log(1 + (n - df + 0.5) / (df + 0.5)) for t, df in self.df.items()}

    def buscar(self, consulta: str, k: int = 4) -> list[tuple[float, dict]]:
        termos = set(tokens(consulta))
        pontos: dict[int, float] = defaultdict(float)
        for t in termos:
            idf = self.idf.get(t)
            if idf is None:
                continue
            for i in self.postings[t]:
                f = self.tf[i][t]
                pontos[i] += idf * f * (K1 + 1) / (f + K1 * (1 - B + B * self.tam[i] / self.media))
        for i in pontos:
            if self.docs[i].get("cita_portal"):
                pontos[i] *= BONUS_PORTAL
            pontos[i] *= self.fator_idade[i]
        melhores = sorted(pontos.items(), key=lambda x: -x[1])[:k]
        return [(round(p, 2), self.docs[i]) for i, p in melhores]


@lru_cache
def indice() -> IndiceBM25 | None:
    if not BASE.exists():
        return None
    with gzip.open(BASE, "rt", encoding="utf-8") as f:
        return IndiceBM25([json.loads(linha) for linha in f])


def buscar_precedentes(consulta: str, k: int | None = None, score_minimo: float | None = None) -> list[dict]:
    """Top-k precedentes parecidos com a consulta. Lista vazia se a base não existir."""
    idx = indice()
    if idx is None or not consulta.strip():
        return []
    k = k or int(os.getenv("RAG_K", "4"))
    minimo = score_minimo if score_minimo is not None else float(os.getenv("RAG_SCORE_MINIMO", "15"))
    saida = []
    for score, d in idx.buscar(consulta, k):
        if score < minimo:
            continue
        saida.append(
            {
                "protocolo": d["protocolo"],
                "orgao": d["orgao"],
                "data": d["data"],
                "pergunta": d["pergunta"][:400],
                "resposta": d["resposta"][:500],
                "links": d["links"],
                "grupos": d["grupos"],
                "cita_portal": d["cita_portal"],
                "score": score,
            }
        )
    return saida
