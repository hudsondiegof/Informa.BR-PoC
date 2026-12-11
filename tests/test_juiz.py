"""Juiz: checagens determinísticas e laço redator ⇄ juiz (LLM falso)."""

import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from informa.agents import juiz as no_juiz
from informa.agents import redator as no_redator
from informa.agents.juiz import Avaliacao, apos_juiz, checar_citacoes, numeros_sem_lastro


def test_citacao_inexistente_e_detectada():
    assert checar_citacoes("Valor X [1] e Y [3].", 2) == ["Citação inexistente: [3] (há 2 fonte(s))."]
    assert checar_citacoes("Ok [1, 2].", 2) == []


def test_numeros_sem_lastro_ignora_anos_datas_e_acha_inventado():
    fontes = '{"valor": 150405463.42, "quantidade": 101648}'
    texto = "Em 2023 (até 31/12/2023) foram R$ 150.405.463,42 para 101.648 pessoas [1], média de R$ 9.999,99."
    assert numeros_sem_lastro(texto, fontes) == ["9.999,99"]


def test_valor_ja_formatado_pela_api_nao_e_falso_positivo():
    fontes = '{"empenhado": "226.124.995.012,36", "cnpj": "12.402.709/0001-90", "pago": 1000.5}'
    texto = "Empenhado R$ 226.124.995.012,36 e pago R$ 1.000,50 [1]; CNPJ 12.402.709 [1]. Inventado: R$ 3.007.491,55."
    assert numeros_sem_lastro(texto, fontes) == ["3.007.491,55"]


def test_totais_e_soma_errada():
    from informa.agents.juiz import somas_erradas, totais_das_fontes

    conteudo = json.dumps({"dados": [{"codigoOrgao": "36000", "pago": "100.000.000,49"}, {"codigoOrgao": "36000", "pago": 200000000.50}]})
    totais = totais_das_fontes([{"conteudo": conteudo}])
    assert [(t["campo"], str(t["soma"])) for t in totais] == [("pago", "300000000.99")]  # código não é somado
    # Soma certa tem lastro; errada por R$ 1 é pega; valor longe de qualquer total só vira alerta.
    lastro = "x"
    assert numeros_sem_lastro("Total R$ 300.000.000,99 [1].", lastro, {t["soma"] for t in totais}) == []
    errados = numeros_sem_lastro("Total R$ 300.000.001,99 e média 12.345,67.", lastro, {t["soma"] for t in totais})
    assert errados == ["300.000.001,99", "12.345,67"]
    assert len(somas_erradas(errados, totais)) == 1 and "300.000.000,99" in somas_erradas(errados, totais)[0]


class LLMSequencia:
    """Devolve as saídas em ordem a cada invoke."""

    def __init__(self, saidas):
        self.saidas = list(saidas)

    def invoke(self, _):
        return self.saidas.pop(0)


class TextoFalso:
    def __init__(self, textos):
        self.textos = list(textos)

    def invoke(self, msgs):
        self.ultimo = msgs[-1].content
        return AIMessage(self.textos.pop(0))


def _grafo_redator_juiz():
    from langgraph.graph import END, START, StateGraph

    from informa.state import InformaState

    g = StateGraph(InformaState)
    g.add_node("redator", no_redator.redator)
    g.add_node("juiz", no_juiz.juiz)
    g.add_node("entregar", no_redator.entregar)
    g.add_edge(START, "redator")
    g.add_edge("redator", "juiz")
    g.add_conditional_edges("juiz", apos_juiz, ["redator", "entregar"])
    g.add_edge("entregar", END)
    return g.compile()


FONTE = [{"endpoint": "bpc-por-municipio", "url": "https://api.portaldatransparencia.gov.br/x", "erro": None,
          "conteudo": '{"valor": 1000.5}'}]


@pytest.fixture
def estado():
    return {"messages": [HumanMessage("BPC em Recife?")], "entidades": {"tema": "beneficios"},
            "resultados_api": FONTE, "tentativas_redacao": 0}


def test_reprova_revisa_e_aprova(monkeypatch, estado):
    llm = TextoFalso(["Foram R$ 5.000,00 [2].", "Foram R$ 1.000,50 [1]."])
    monkeypatch.setattr(no_redator, "get_llm", lambda *a, **k: llm)
    avaliacoes = [
        Avaliacao(fidelidade=4, cobertura=5, clareza=5, aprovado=True),  # LLM aprova, mas a citação [2] é inválida
        Avaliacao(fidelidade=5, cobertura=5, clareza=5, aprovado=True),
    ]
    monkeypatch.setattr(no_juiz, "estruturado", lambda *a, **k: LLMSequencia(avaliacoes))

    out = _grafo_redator_juiz().invoke(estado)

    assert out["tentativas_redacao"] == 2
    assert "REVISÃO OBRIGATÓRIA" in llm.ultimo and "Citação inexistente" in llm.ultimo
    final = out["messages"][-1].content
    assert final.startswith("Foram R$ 1.000,50 [1].") and "Atenção" not in final and "Fontes" in final


def test_esgota_revisoes_e_entrega_com_aviso(monkeypatch, estado):
    monkeypatch.setenv("JUIZ_MAX_CICLOS", "1")
    monkeypatch.setattr(no_redator, "get_llm", lambda *a, **k: TextoFalso(["A [1].", "B [1]."]))
    ruim = Avaliacao(fidelidade=2, cobertura=4, clareza=4, problemas=["valor inventado"], aprovado=False)
    monkeypatch.setattr(no_juiz, "estruturado", lambda *a, **k: LLMSequencia([ruim, ruim]))

    out = _grafo_redator_juiz().invoke(estado)

    assert out["tentativas_redacao"] == 2
    assert "Atenção" in out["messages"][-1].content and "valor inventado" in out["messages"][-1].content


def test_juiz_desligado_nao_chama_llm(monkeypatch, estado):
    monkeypatch.setenv("JUIZ_ATIVO", "0")
    monkeypatch.setattr(no_juiz, "estruturado", lambda *a, **k: pytest.fail("não devia chamar o LLM"))
    assert no_juiz.juiz({**estado, "rascunho": "x"})["avaliacao"]["aprovado"] is True
