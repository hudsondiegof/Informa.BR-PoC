"""Nó de RAG: busca pedidos LAI parecidos já respondidos pela administração federal.

Os precedentes NÃO são fonte de resposta (o dado vem sempre da API). Servem para:
- o supervisor escolher especialistas/endpoints olhando onde o órgão disse que a informação está;
- os especialistas saberem que tela do Portal foi indicada em casos parecidos;
- o redator mostrar ao cidadão onde a administração já indicou a informação.
"""

from __future__ import annotations

import os

from langchain_core.messages import HumanMessage

from informa.rag import buscar_precedentes
from informa.state import InformaState


def _ultima_fala(messages) -> str:
    return next((m.text for m in reversed(messages) if isinstance(m, HumanMessage)), "")


def precedentes(state: InformaState) -> dict:
    ent = state.get("entidades", {})
    # RAG_ATIVO=0 desliga o RAG sem mudar o grafo (comparação com/sem RAG no artigo).
    if os.getenv("RAG_ATIVO", "1") == "0" or ent.get("tema") == "conversa":
        return {"precedentes": []}
    # Resumo da triagem resolve follow-ups ("e em 2024?"); a fala original traz o vocabulário do cidadão.
    consulta = f"{ent.get('resumo_pedido', '')} {_ultima_fala(state['messages'])}"
    return {"precedentes": buscar_precedentes(consulta)}


def formatar(precs: list[dict], tamanho_resposta: int = 300) -> str:
    """Bloco de texto para prompts."""
    if not precs:
        return "(nenhum pedido parecido na base)"
    partes = []
    for i, p in enumerate(precs, 1):
        grupos = f" | especialista sugerido: {', '.join(p['grupos'])}" if p["grupos"] else ""
        links = f"\n   links indicados: {' '.join(p['links'][:3])}" if p["links"] else ""
        partes.append(
            f"P{i}. protocolo {p['protocolo']} ({p['orgao']}, {p['data']}){grupos}\n"
            f"   pedido: {p['pergunta'][:250]}\n"
            f"   resposta do órgão: {p['resposta'][:tamanho_resposta]}{links}"
        )
    return "\n".join(partes)
