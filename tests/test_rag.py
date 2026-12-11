"""RAG de precedentes: índice BM25 e nó do grafo (sem rede)."""

from langchain_core.messages import HumanMessage

from informa import rag
from informa.agents import precedentes as no_precedentes

DOCS = [
    {"protocolo": "1", "orgao": "UFX", "data": "01/01/2026", "assunto": "Pessoal", "pergunta": "Gastos com diárias e passagens da reitoria",
     "resposta": "Disponível no Portal da Transparência, Viagens a Serviço", "links": ["https://portaldatransparencia.gov.br/viagens"],
     "grupos": ["pessoal"], "cita_portal": True},
    {"protocolo": "2", "orgao": "MDS", "data": "02/01/2026", "assunto": "Assistência", "pergunta": "Quantas famílias recebem Bolsa Família em Franca",
     "resposta": "Consulte o painel do MDS", "links": [], "grupos": [], "cita_portal": False},
]


def test_bm25_acha_o_pedido_certo():
    idx = rag.IndiceBM25(DOCS)
    assert idx.buscar("bolsa família em Recife", k=1)[0][1]["protocolo"] == "2"
    assert idx.buscar("passagens aéreas e diárias", k=1)[0][1]["protocolo"] == "1"
    assert idx.buscar("xyzw", k=3) == []


def test_tokens_sem_acento_e_sem_stopwords():
    assert rag.tokens("Solicito informações sobre o Bolsa Família") == ["bolsa", "familia"]


def test_no_respeita_rag_ativo_e_conversa(monkeypatch):
    monkeypatch.setattr(no_precedentes, "buscar_precedentes", lambda q: [{"protocolo": "9"}])
    estado = {"messages": [HumanMessage("diárias da UFPE")], "entidades": {"tema": "pessoal", "resumo_pedido": "x"}}
    assert no_precedentes.precedentes(estado) == {"precedentes": [{"protocolo": "9"}]}
    monkeypatch.setenv("RAG_ATIVO", "0")
    assert no_precedentes.precedentes(estado) == {"precedentes": []}
    monkeypatch.delenv("RAG_ATIVO")
    assert no_precedentes.precedentes({**estado, "entidades": {"tema": "conversa"}}) == {"precedentes": []}


def test_base_real_existe_e_carrega():
    idx = rag.indice()
    assert idx is not None and len(idx.docs) > 1000


def test_recencia_desempata_a_favor_do_mais_novo():
    velho = {**DOCS[0], "protocolo": "velho", "data": "05/05/2024"}
    novo = {**DOCS[0], "protocolo": "novo", "data": "05/05/2026"}
    idx = rag.IndiceBM25([velho, novo, DOCS[1]])
    (p1, d1), (p2, d2) = idx.buscar("diárias e passagens", k=2)
    assert d1["protocolo"] == "novo" and p2 < p1
    # Recência é um ajuste fino (5%/ano), não um filtro: o antigo continua na lista.
    assert d2["protocolo"] == "velho" and p2 >= 0.85 * p1


def test_base_real_tem_tres_anos():
    anos = {d["data"][6:10] for d in rag.indice().docs}
    assert {"2024", "2025", "2026"} <= anos
