"""Robustez e limites: falhas de LLM e de API não derrubam o pedido; limites do prompt viram regra.

Tudo offline: LLM e API falsos, sem gastar tokens nem chave.
"""

import json

import httpx
import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from informa import catalogo, portal_client
from informa.agents import especialistas, juiz, supervisor
from informa.agents.juiz import Avaliacao, numeros_sem_lastro, somas_erradas, totais_das_fontes
from informa.llm import SaidaEstruturadaVazia, invocar_estruturado
from informa.portal_client import PortalClient
from informa.state import RESET, Plano, Tarefa, acumular_resultados


class Fila:
    """Runnable falso: devolve as saídas em ordem (ou levanta, se a saída for uma exceção)."""

    def __init__(self, *saidas):
        self.saidas, self.chamadas = list(saidas), 0

    def invoke(self, _msgs):
        self.chamadas += 1
        s = self.saidas.pop(0) if len(self.saidas) > 1 else self.saidas[0]
        if isinstance(s, Exception):
            raise s
        return s


# ------------------------------------------------------------------ saída estruturada
def test_saida_estruturada_vazia_e_repetida_uma_vez():
    r = Fila(None, "ok")
    assert invocar_estruturado(r, []) == "ok" and r.chamadas == 2


def test_saida_estruturada_sempre_vazia_da_erro_claro():
    with pytest.raises(SaidaEstruturadaVazia):
        invocar_estruturado(Fila(None), [], tentativas=2)


# ------------------------------------------------------------------ supervisor
def test_supervisor_limita_a_3_especialistas(monkeypatch):
    grupos = ["despesas", "compras", "pessoal", "sancoes", "beneficios"]
    plano = Plano(tarefas=[Tarefa(especialista=g, instrucao=g) for g in grupos], justificativa="tudo")
    monkeypatch.setattr(supervisor, "estruturado", lambda schema: Fila(plano))
    out = supervisor.supervisor({"entidades": {"tema": "varios"}, "precedentes": []})
    assert [t["especialista"] for t in out["plano"]["tarefas"]] == grupos[:3]
    assert "sancoes, beneficios" in out["plano"]["justificativa"]


def test_supervisor_junta_tarefas_repetidas_do_mesmo_grupo(monkeypatch):
    plano = Plano(tarefas=[Tarefa(especialista="compras", instrucao="contratos"),
                           Tarefa(especialista="compras", instrucao="licitações")], justificativa="j")
    monkeypatch.setattr(supervisor, "estruturado", lambda schema: Fila(plano))
    out = supervisor.supervisor({"entidades": {"tema": "compras"}})
    assert out["plano"]["tarefas"] == [{"especialista": "compras", "instrucao": "contratos\nlicitações"}]


def test_rotear_sem_tarefas_vai_ao_redator_e_varredura_vai_a_busca_nome():
    assert supervisor.rotear({"plano": {"tarefas": []}}) == "redator"
    envios = supervisor.rotear({"plano": {"tarefas": [], "varredura": True}, "entidades": {"nome_pessoa_ou_empresa": "ACME"}})
    assert [s.node for s in envios] == ["busca_nome"]


# ------------------------------------------------------------------ juiz
def _estado_juiz(rascunho="Foram R$ 1.000,50 [1]."):
    fonte = {"endpoint": "x", "url": "https://api.portaldatransparencia.gov.br/x", "erro": None, "conteudo": '{"valor": 1000.5}'}
    return {"messages": [HumanMessage("quanto?")], "entidades": {"tema": "beneficios"}, "resultados_api": [fonte],
            "rascunho": rascunho, "tentativas_redacao": 1}


def test_juiz_reprova_quando_llm_aprova_com_fidelidade_baixa(monkeypatch):
    av = Avaliacao(fidelidade=2, cobertura=5, clareza=5, aprovado=True)
    monkeypatch.setattr(juiz, "estruturado", lambda *a, **k: Fila(av))
    out = juiz.juiz(_estado_juiz())["avaliacao"]
    assert out["aprovado"] is False and out["decisao"] == "reescrever"
    assert any("fidelidade 2" in p for p in out["problemas"])


def test_juiz_sem_llm_entrega_com_aviso_em_vez_de_quebrar(monkeypatch):
    monkeypatch.setattr(juiz, "estruturado", lambda *a, **k: Fila(RuntimeError("429 quota exceeded")))
    out = juiz.juiz(_estado_juiz())["avaliacao"]
    assert out["decisao"] == "entregar" and out["aprovado"] is False
    assert "quota" in out["erro_llm"] and out["fidelidade"] is None
    assert "verificação por LLM indisponível nesta resposta" in out["problemas"]


def test_juiz_sem_llm_ainda_manda_reescrever_se_o_codigo_achou_erro(monkeypatch):
    monkeypatch.setattr(juiz, "estruturado", lambda *a, **k: Fila(RuntimeError("sem rede")))
    out = juiz.juiz(_estado_juiz("Foram R$ 1.000,50 [7]."))["avaliacao"]
    assert out["decisao"] == "reescrever" and any("Citação inexistente" in p for p in out["problemas"])


def test_juiz_ultimo_ciclo_entrega_mesmo_reprovado(monkeypatch):
    monkeypatch.setenv("JUIZ_MAX_CICLOS", "2")
    ruim = Avaliacao(fidelidade=2, cobertura=2, clareza=2, aprovado=False, decisao="reescrever")
    monkeypatch.setattr(juiz, "estruturado", lambda *a, **k: Fila(ruim))
    out = juiz.juiz({**_estado_juiz(), "ciclos_juiz": 2})
    assert out["avaliacao"]["decisao"] == "entregar" and out["avaliacao"]["override"] == "limite de ciclos atingido"


def test_juiz_replanejar_apaga_dados_e_deixa_ordem(monkeypatch):
    av = Avaliacao(fidelidade=5, cobertura=1, clareza=5, aprovado=False, decisao="replanejar", correcao="use contratos")
    monkeypatch.setattr(juiz, "estruturado", lambda *a, **k: Fila(av))
    out = juiz.juiz(_estado_juiz())
    assert out["resultados_api"] == RESET and out["buscas_juiz"] == 1
    assert out["ordem_juiz"]["instrucao"] == "use contratos"
    assert juiz.apos_juiz({"avaliacao": out["avaliacao"]}) == "supervisor"


def test_arredondamento_para_reais_inteiros_nao_e_erro():
    fontes = '{"pago": 1234567.89}'
    # Sem centavos e arredondado (para cima ou truncado): ok. Com centavos, tem de ser exato.
    assert numeros_sem_lastro("Pagou R$ 1.234.568 [1].", fontes) == []
    assert numeros_sem_lastro("Pagou R$ 1.234.567 [1].", fontes) == []
    assert numeros_sem_lastro("Pagou R$ 1.234.567,80 [1].", fontes) == ["1.234.567,80"]
    assert numeros_sem_lastro("Pagou R$ 1.234.570 [1].", fontes) == ["1.234.570"]


def test_total_arredondado_nao_vira_soma_errada():
    conteudo = json.dumps({"dados": [{"pago": 100.25}, {"pago": 200.50}]})
    totais = totais_das_fontes([{"conteudo": conteudo}])
    extras = {t["soma"] for t in totais}
    assert numeros_sem_lastro("Total R$ 301 [1].", "x", extras) == []  # 300,75 arredondado
    sem = numeros_sem_lastro("Total R$ 300,70 [1].", "x", extras)
    assert len(somas_erradas(sem, totais)) == 1


def test_numeros_ignoram_lista_de_fontes_urls_e_protocolos():
    texto = ("Nada encontrado. Em pedido semelhante (protocolo 23546012345202611) o órgão indicou "
             "https://portaldatransparencia.gov.br/despesas/123456789.\n\n**Fontes**\n[1] 99999999")
    assert numeros_sem_lastro(texto, "{}") == []


# ------------------------------------------------------------------ especialistas
class LLMQueSempreChamaTool(BaseChatModel):
    """Nunca para sozinho: testa se o limite de chamadas é respeitado pelo código."""

    @property
    def _llm_type(self):
        return "falso"

    def bind_tools(self, tools, **kw):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        n = sum(1 for m in messages if getattr(m, "type", "") == "tool")
        call = {"id": f"c{n}", "name": "consultar_sancoes", "args": {"endpoint": "ceis", "parametros": {"nomeSancionado": "ACME"}}}
        return ChatResult(generations=[ChatGeneration(message=AIMessage("", tool_calls=[call]))])


class LLMQueFalha(BaseChatModel):
    @property
    def _llm_type(self):
        return "falso"

    def bind_tools(self, tools, **kw):
        return self

    def _generate(self, *a, **k):
        raise RuntimeError("429 RESOURCE_EXHAUSTED: quota")


@pytest.fixture
def api_falsa(monkeypatch):
    chamadas = []

    def handler(req):
        chamadas.append(str(req.url))
        return httpx.Response(200, json=[{"nome": "ACME"}] if req.url.params.get("pagina") == "1" else [])

    monkeypatch.setattr(portal_client, "_cliente", PortalClient("k", por_minuto=1000, transport=httpx.MockTransport(handler)))
    return chamadas


def test_especialista_respeita_limite_de_chamadas(monkeypatch, api_falsa):
    monkeypatch.setenv("ESPECIALISTA_MAX_CHAMADAS", "2")
    monkeypatch.setattr(especialistas, "get_llm", lambda *a, **k: LLMQueSempreChamaTool())
    no = especialistas.criar_no_especialista("sancoes")
    out = no({"instrucao": "ACME", "entidades": {}})
    assert len(out["resultados_api"]) == 2  # as bloqueadas não viram fonte
    assert all(r["url"] for r in out["resultados_api"])
    assert len(api_falsa) == 2  # a API só foi chamada 2 vezes


def test_especialista_com_llm_fora_do_ar_registra_falha_sem_quebrar(monkeypatch, api_falsa):
    monkeypatch.setattr(especialistas, "get_llm", lambda *a, **k: LLMQueFalha())
    out = especialistas.criar_no_especialista("compras")({"instrucao": "x", "entidades": {}})
    [falha] = out["resultados_api"]
    assert falha["especialista"] == "compras" and "RESOURCE_EXHAUSTED" in falha["erro"] and falha["url"] is None


def test_coletar_resultados_ignora_texto_que_nao_e_resposta_da_api():
    call = {"id": "a", "name": "consultar_sancoes", "args": {"endpoint": "ceis"}, "type": "tool_call"}
    msgs = [
        AIMessage("", tool_calls=[call, {**call, "id": "b"}, {**call, "id": "c", "name": "buscar_codigo_ibge"}]),
        ToolMessage('{"endpoint": "ceis", "url": "https://u", "erro": null, "dados": []}', tool_call_id="a", name="consultar_sancoes"),
        ToolMessage("Tool call limit exceeded. Do not call 'consultar_sancoes' again.", tool_call_id="b", name="consultar_sancoes"),
        ToolMessage('[{"codigo_ibge": "1"}]', tool_call_id="c", name="buscar_codigo_ibge"),
    ]
    out = especialistas.coletar_resultados("sancoes", msgs)
    assert [r["url"] for r in out] == ["https://u"]


# ------------------------------------------------------------------ cliente da API
def _cliente(handler, **kw):
    return PortalClient("k", por_minuto=1000, max_paginas=3, transport=httpx.MockTransport(handler), espera_base=0, **kw)


def test_pagina_invalida_vira_erro_e_nao_excecao():
    res = _cliente(lambda req: httpx.Response(200, json=[])).consultar("ceis", {"pagina": "abc"})
    assert "pagina" in res.erro


def test_pagina_inicial_e_respeitada():
    vistas = []

    def handler(req):
        vistas.append(req.url.params["pagina"])
        return httpx.Response(200, json=[{"a": 1}])

    _cliente(handler).consultar("ceis", {"pagina": 4}, max_paginas=2)
    assert vistas == ["4", "5"]


def test_endpoint_sem_paginacao_nao_recebe_pagina():
    urls = []

    def handler(req):
        urls.append(str(req.url))
        return httpx.Response(200, json={"cpf": "***"})

    res = _cliente(handler).consultar("pessoa-fisica", {"cpf": "1", "pagina": 1}, paginado=False)
    assert res.dados == {"cpf": "***"} and "pagina" not in urls[0]


def test_repete_em_503_e_depois_responde():
    respostas = iter([httpx.Response(503), httpx.Response(503), httpx.Response(200, json=[])])
    res = _cliente(lambda req: next(respostas)).consultar("ceis", {})
    assert res.ok and res.status == 200


def test_desiste_apos_3_falhas_de_rede():
    tentativas = []

    def handler(req):
        tentativas.append(1)
        raise httpx.ConnectTimeout("lento", request=req)

    res = _cliente(handler).consultar("ceis", {})
    assert len(tentativas) == 3 and res.erro.startswith("Falha de rede: ConnectTimeout")


def test_429_persistente_vira_erro_legivel():
    res = _cliente(lambda req: httpx.Response(429, text="Too Many")).consultar("ceis", {})
    assert res.status == 429 and "limite de requisições" in res.erro


def test_resposta_que_nao_e_json():
    res = _cliente(lambda req: httpx.Response(200, text="<html>manutenção</html>")).consultar("ceis", {})
    assert res.erro == "Resposta não é JSON"


def test_parametro_de_caminho_ausente_nao_chama_api():
    res = _cliente(lambda req: pytest.fail("não devia chamar")).consultar("ceis/{id}", {}, paginado=False)
    assert "caminho ausente" in res.erro


def test_tool_com_pagina_invalida_devolve_json_de_erro():
    from informa.tools import consultar

    saida = json.loads(consultar("sancoes", "ceis", {"pagina": "dois"}))
    assert "pagina" in saida["erro"]


# ------------------------------------------------------------------ catálogo, varredura e estado
def test_catalogo_sabe_quais_endpoints_paginam():
    assert catalogo.paginado("ceis") is True
    assert catalogo.paginado("pessoa-fisica") is False
    assert catalogo.paginado("endpoint-que-nao-existe") is True


def test_municipio_sem_nome_nao_devolve_qualquer_um():
    assert catalogo.buscar_municipio("") == [] and catalogo.buscar_municipio("   ", "PE") == []
    assert catalogo.buscar_municipio("recife", "pe")[0]["codigo_ibge"] == "2611606"
    assert len({m["uf"] for m in catalogo.buscar_municipio("Bonito")}) > 1  # mesmo nome em vários estados
    assert {"Petrolina", "Petrolina de Goiás"} <= {m["nome"] for m in catalogo.buscar_municipio("petrolin")}  # prefixo


def test_varredura_por_cpf_nao_manda_pagina_para_pessoa_fisica(api_falsa):
    from informa.agents.busca_nome import busca_nome

    out = busca_nome({"instrucao": "varredura", "entidades": {"cpf_cnpj": "123.456.789-09"}})
    pf = [u for u in api_falsa if "/pessoa-fisica" in u]
    assert pf and "pagina" not in pf[0]
    # O rastro mostra cada consulta na conversa: uma chamada e uma resposta por cadastro.
    assert len(out["messages"]) == 1 + out["varredura"]["consultados"]


def test_reducer_acumula_e_reset_zera():
    assert acumular_resultados([1], [2]) == [1, 2]
    assert acumular_resultados([1], RESET) == []
    assert acumular_resultados(None, None) == []


def test_entregar_marca_fonte_que_falhou_e_avisa_quando_nao_aprovado():
    from informa.agents.redator import entregar

    fontes = [{"endpoint": "ceis", "url": "https://u", "erro": None},
              {"endpoint": None, "tool": "consultar_compras", "url": None, "erro": "falhou"}]
    out = entregar({"rascunho": "Texto [1].", "resultados_api": fontes,
                    "avaliacao": {"aprovado": False, "problemas": ["valor sem fonte"]}})
    texto = out["messages"][0].content
    assert "`consultar_compras` (falhou) — consulta não enviada" in texto
    assert "Atenção" in texto and "valor sem fonte" in texto


# ------------------------------------------------------------------ relatório da bateria
def test_soma_de_tokens_por_consulta():
    import importlib.util
    from pathlib import Path

    caminho = Path(__file__).resolve().parents[1] / "scripts" / "rodar_consultas.py"
    spec = importlib.util.spec_from_file_location("rodar_consultas", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    uso = {"gemini-a": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
           "gemini-b": {"input_tokens": 5, "output_tokens": 5}}
    t = mod.somar_tokens(uso)
    assert (t["entrada"], t["saida"], t["total"]) == (105, 25, 130)
    assert mod.somar_tokens({}) == {"entrada": 0, "saida": 0, "total": 0, "por_modelo": {}}
    linha = mod.linha_relatorio({"id": 1, "tema_esperado": "x"}, {}, "Erro: x", 1.23, t, "gemini", "m")
    assert linha["erro_execucao"] == "Erro: x" and linha["chamadas_api"] == 0 and linha["segundos"] == 1.2
