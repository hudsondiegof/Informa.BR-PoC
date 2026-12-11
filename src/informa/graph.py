"""Grafo Informa.BR: triagem → precedentes (RAG) → supervisor → especialistas e/ou busca_nome (paralelo) → redator → juiz → (redator | supervisor | entregar) → END."""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph

from informa.agents.busca_nome import busca_nome
from informa.agents.especialistas import criar_no_especialista
from informa.agents.precedentes import precedentes
from informa.agents.juiz import apos_juiz, juiz
from informa.agents.redator import entregar, redator
from informa.agents.supervisor import rotear, supervisor
from informa.agents.triagem import triagem
from informa.catalogo import ESPECIALISTAS
from informa.state import InformaState, TarefaEspecialista

# .env da raiz do projeto, pelo caminho deste arquivo: funciona seja qual for a pasta
# de onde o `langgraph dev` ou um script foi iniciado. Não sobrescreve variáveis já definidas.
load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def construir():
    g = StateGraph(InformaState)
    g.add_node("triagem", triagem)
    g.add_node("precedentes", precedentes)
    g.add_node("supervisor", supervisor)
    for grupo in ESPECIALISTAS:
        g.add_node(grupo, criar_no_especialista(grupo), input_schema=TarefaEspecialista)
    g.add_node("busca_nome", busca_nome, input_schema=TarefaEspecialista)
    g.add_node("redator", redator)
    g.add_node("juiz", juiz)
    g.add_node("entregar", entregar)

    g.add_edge(START, "triagem")
    g.add_edge("triagem", "precedentes")
    g.add_edge("precedentes", "supervisor")
    g.add_conditional_edges("supervisor", rotear, [*ESPECIALISTAS, "busca_nome", "redator"])
    for grupo in ESPECIALISTAS:
        g.add_edge(grupo, "redator")
    g.add_edge("busca_nome", "redator")
    g.add_edge("redator", "juiz")
    # O juiz comanda o ciclo: reescrever (redator), buscar mais dados / replanejar (supervisor) ou entregar.
    g.add_conditional_edges("juiz", apos_juiz, ["redator", "supervisor", "entregar"])
    g.add_edge("entregar", END)
    return g


graph = construir().compile(name="informa")
