"""Teste ponta a ponta do grafo com LLM e API falsos (não gasta tokens nem chave)."""

import itertools

import httpx
import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from informa import catalogo, portal_client
from informa.agents import especialistas, juiz, redator, supervisor, triagem
from informa.agents.juiz import Avaliacao
from informa.state import Entidades, Plano, Tarefa


class LLMFalso(BaseChatModel):
    """1ª chamada de cada especialista: pede a tool; 2ª: responde texto."""

    contador: dict = {}

    @property
    def _llm_type(self):
        return "falso"

    def bind_tools(self, tools, **kw):
        self.contador["tools"] = [t.name for t in tools]
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        ja_chamou = any(getattr(m, "type", "") == "tool" for m in messages)
        if ja_chamou or "FONTES" in str(messages[-1].content):
            msg = AIMessage("Resposta: 3 sanções encontradas [1].")
        else:
            grupo = next(t for t in self.contador["tools"] if t.startswith("consultar_")).removeprefix("consultar_")
            ep = {"sancoes": "ceis", "beneficios": "bpc-por-municipio"}[grupo]
            params = {"nomeSancionado": "ACME"} if grupo == "sancoes" else {"mesAno": 202401, "codigoIbge": "2611606"}
            msg = AIMessage("", tool_calls=[{"id": f"c{next(_ids)}", "name": f"consultar_{grupo}", "args": {"endpoint": ep, "parametros": params}}])
        return ChatResult(generations=[ChatGeneration(message=msg)])


_ids = itertools.count()


class Estruturado:
    def __init__(self, saida):
        self.saida = saida

    def invoke(self, _):
        return self.saida


@pytest.fixture
def ambiente(monkeypatch):
    api = httpx.MockTransport(lambda req: httpx.Response(200, json=[{"nome": "ACME"}] if req.url.params.get("pagina") == "1" else []))
    monkeypatch.setattr(portal_client, "_cliente", portal_client.PortalClient("k", por_minuto=1000, transport=api))
    monkeypatch.setattr(especialistas, "get_llm", lambda *a, **k: LLMFalso())
    monkeypatch.setattr(redator, "get_llm", lambda *a, **k: LLMFalso())
    aprovado = Avaliacao(fidelidade=5, cobertura=5, clareza=5, aprovado=True)
    monkeypatch.setattr(juiz, "estruturado", lambda *a, **k: Estruturado(aprovado))

    def fixar(entidades, plano):
        monkeypatch.setattr(triagem, "estruturado", lambda schema: Estruturado(entidades))
        monkeypatch.setattr(supervisor, "estruturado", lambda schema: Estruturado(plano))

    return fixar


def test_dois_especialistas_em_paralelo(ambiente):
    from informa.graph import construir

    ambiente(
        Entidades(tema="varios", resumo_pedido="x", municipio="Recife", uf="PE"),
        Plano(tarefas=[Tarefa(especialista="sancoes", instrucao="a"), Tarefa(especialista="beneficios", instrucao="b")], justificativa="j"),
    )
    out = construir().compile().invoke({"messages": [HumanMessage("A ACME foi punida? E o BPC em Recife?")]})

    assert out["entidades"]["municipio_ibge"][0]["codigo_ibge"] == "2611606"
    assert sorted(r["especialista"] for r in out["resultados_api"]) == ["beneficios", "sancoes"]
    assert all(r["url"].startswith("https://api.portaldatransparencia.gov.br") for r in out["resultados_api"])
    final = out["messages"][-1].content
    assert "[1]" in final and "Fontes" in final


def test_fora_do_escopo_vai_direto_ao_redator(ambiente):
    from informa.graph import construir

    ambiente(Entidades(tema="fora_do_escopo", resumo_pedido="x"), None)
    out = construir().compile().invoke({"messages": [HumanMessage("Qual o salário do prefeito?")]})
    assert out["resultados_api"] == [] and out["plano"]["tarefas"] == []


def test_so_nome_dispara_varredura_sem_llm_no_supervisor(ambiente):
    from informa.agents.busca_nome import POR_NOME
    from informa.graph import construir

    ambiente(Entidades(tema="pessoa_ou_empresa", resumo_pedido="x", nome_pessoa_ou_empresa="ACME"), None)
    out = construir().compile().invoke({"messages": [HumanMessage("ACME")]})

    assert out["plano"]["varredura"] is True
    assert out["varredura"]["consultados"] == len(POR_NOME)
    # O MockTransport devolve 1 item em todo endpoint: todos viram fonte, nenhum "sem resultado".
    assert len(out["resultados_api"]) == len(POR_NOME) and out["varredura"]["sem_resultado"] == []
    assert all(r["especialista"] == "busca_nome" for r in out["resultados_api"])


def test_cnpj_usa_endpoints_de_documento():
    from informa.agents.busca_nome import POR_CNPJ, montar_consultas

    consultas = montar_consultas({"cpf_cnpj": "12.345.678/0001-90", "nome_pessoa_ou_empresa": "ACME"})
    assert [c[0] for c in consultas] == [e for e, _, _ in POR_CNPJ]
    assert consultas[0][1] == {"cnpj": "12345678000190"}


def test_catalogo_tem_109_endpoints():
    assert sum(len(v) for v in catalogo.carregar().values()) == 109


class Sequencia:
    """Saídas em ordem; guarda as mensagens recebidas."""

    def __init__(self, saidas):
        self.saidas, self.recebido = list(saidas), []

    def invoke(self, msgs):
        self.recebido.append(msgs)
        return self.saidas.pop(0) if len(self.saidas) > 1 else self.saidas[0]


def test_juiz_manda_buscar_mais_dados_e_mantem_os_anteriores(ambiente, monkeypatch):
    from informa.graph import construir

    plano = Plano(tarefas=[Tarefa(especialista="sancoes", instrucao="a")], justificativa="j")
    ambiente(Entidades(tema="sancoes", resumo_pedido="x", nome_pessoa_ou_empresa="ACME"), plano)
    sup = Sequencia([plano])
    monkeypatch.setattr(supervisor, "estruturado", lambda schema: sup)
    decisoes = Sequencia([
        Avaliacao(fidelidade=3, cobertura=2, clareza=5, aprovado=False, decisao="buscar_mais_dados",
                  correcao="consultar também o CNEP"),
        Avaliacao(fidelidade=5, cobertura=5, clareza=5, aprovado=True),
    ])
    monkeypatch.setattr(juiz, "estruturado", lambda *a, **k: decisoes)

    out = construir().compile().invoke({"messages": [HumanMessage("A ACME foi punida?")]})

    assert len(sup.recebido) == 2 and "ORDEM DO VERIFICADOR" in sup.recebido[1][-1].content
    assert "consultar também o CNEP" in sup.recebido[1][-1].content
    assert len(out["resultados_api"]) == 2  # 1ª rodada mantida + a nova
    assert out["plano"]["tarefas_anteriores"] and out["ordem_juiz"] == {}
    assert [h["decisao"] for h in out["historico_juiz"]] == ["buscar_mais_dados", "entregar"]
    assert "Atenção" not in out["messages"][-1].content


def test_juiz_replaneja_fora_do_escopo_e_limita_buscas(ambiente, monkeypatch):
    from informa.graph import construir

    monkeypatch.setenv("JUIZ_MAX_BUSCAS", "1")
    monkeypatch.setenv("JUIZ_MAX_CICLOS", "2")
    plano = Plano(tarefas=[Tarefa(especialista="sancoes", instrucao="a")], justificativa="j")
    ambiente(Entidades(tema="fora_do_escopo", resumo_pedido="x"), plano)
    replanejar = Avaliacao(fidelidade=5, cobertura=1, clareza=5, aprovado=False, decisao="replanejar",
                           correcao="o Portal tem isso")
    seq = Sequencia([replanejar, replanejar, Avaliacao(fidelidade=5, cobertura=5, clareza=5, aprovado=True)])
    monkeypatch.setattr(juiz, "estruturado", lambda *a, **k: seq)

    out = construir().compile().invoke({"messages": [HumanMessage("Quais as modalidades de licitação?")]})

    # 1ª: fora do escopo, sem API. Juiz manda replanejar → supervisor ignora o atalho e consulta.
    # 2ª: juiz pede replanejar de novo, mas o limite de buscas rebaixa para reescrever. 3ª: aprova.
    hist = out["historico_juiz"]
    assert [h["decisao"] for h in hist] == ["replanejar", "reescrever", "entregar"]
    assert out["avaliacao"]["aprovado"] is True
    assert [r["especialista"] for r in out["resultados_api"]] == ["sancoes"]
