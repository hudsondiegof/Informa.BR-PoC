"""Mede os tokens de ENTRADA de cada chamada ao LLM sem gastar créditos de geração.

Roda o grafo de verdade (triagem → RAG → supervisor → especialistas → redator → juiz),
com a API real do Portal da Transparência, mas troca o LLM por respostas roteirizadas
(as decisões que o modelo tomaria em cada cenário). Cada prompt que o LLM receberia é
capturado e contado pelo endpoint `countTokens` do Gemini, que é gratuito e usa o
tokenizador oficial do modelo configurado.

O que fica de fora: tokens de saída e de raciocínio ("thinking"), que dependem do modelo
de verdade. As respostas roteirizadas do redator não têm números, para não disparar
reescritas artificiais nas checagens do juiz.

Uso:  python scripts/medir_tokens.py [facil|medio|dificil ...]
"""

from __future__ import annotations

import json
import os
import sys
import threading
from collections import defaultdict
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

import httpx  # noqa: E402
from dotenv import load_dotenv  # noqa: E402
from langchain_core.language_models.chat_models import BaseChatModel  # noqa: E402
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage  # noqa: E402
from langchain_core.outputs import ChatGeneration, ChatResult  # noqa: E402
from langchain_core.runnables import RunnableLambda  # noqa: E402
from langchain_core.utils.function_calling import convert_to_openai_tool  # noqa: E402

load_dotenv(RAIZ / ".env")

from informa.agents import especialistas, juiz, redator, supervisor, triagem  # noqa: E402
from informa.agents.juiz import Avaliacao  # noqa: E402
from informa.llm import modelo_atual  # noqa: E402
from informa.state import Entidades, Plano, Tarefa  # noqa: E402

# ---------------------------------------------------------------- cenários


def _chamada(nome: str, **args) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": nome, "args": args, "id": f"c{abs(hash((nome, json.dumps(args, sort_keys=True))))}"}])


def _fim(texto: str) -> AIMessage:
    return AIMessage(content=texto)


RASCUNHO = (
    "Consultei os dados públicos do Portal da Transparência sobre o seu pedido [1].\n\n"
    "**O que os dados mostram**\n"
    "- Os registros encontrados estão listados na fonte indicada, com valores, datas e órgãos [1].\n"
    "- Onde a consulta trouxe apenas parte do período, isso está dito como parcial, e não como total.\n"
    "- Não encontrei registros nos cadastros em que a busca voltou vazia.\n\n"
    "**Limites desta resposta**\n"
    "A API devolve os dados em páginas; li só as primeiras páginas de cada consulta. Se precisar do "
    "conjunto completo, faça a consulta direto no Portal pelo link da fonte, ou registre um pedido no "
    "Fala.BR indicando o órgão responsável.\n\n"
    "**Fontes**\n[1] Portal da Transparência — API de dados.\n\n"
    "Quer que eu detalhe algum desses registros?"
)
APROVA = Avaliacao(fidelidade=5, cobertura=5, clareza=5, problemas=[], aprovado=True, decisao="entregar")

CNPJ = "33000167000101"
IBGE_PETROLINA = "2611101"

CENARIOS = {
    "facil": {
        "pergunta": "A empresa de CNPJ 33.000.167/0001-01 tem alguma sanção registrada no governo federal, "
                    "como inidoneidade, impedimento ou acordo de leniência?",
        "triagem": [Entidades(tema="sancoes", resumo_pedido="Verificar sanções federais da empresa de CNPJ 33.000.167/0001-01.",
                              cpf_cnpj=CNPJ)],
        "supervisor": [Plano(tarefas=[Tarefa(especialista="sancoes", instrucao=f"Verifique CEIS, CNEP, CEPIM e acordos de leniência para o CNPJ {CNPJ}.")],
                             justificativa="Pedido sobre sanções de uma empresa identificada por CNPJ.")],
        "especialistas": {
            "sancoes": [
                _chamada("consultar_sancoes", endpoint="ceis", parametros={"codigoSancionado": CNPJ}),
                _chamada("consultar_sancoes", endpoint="cnep", parametros={"codigoSancionado": CNPJ}),
                _chamada("consultar_sancoes", endpoint="cepim", parametros={"cnpjSancionado": CNPJ}),
                _chamada("consultar_sancoes", endpoint="acordos-leniencia", parametros={"cnpjSancionado": CNPJ}),
                _fim("Consultei CEIS, CNEP, CEPIM e acordos de leniência para o CNPJ."),
            ],
        },
        "redator": [_fim(RASCUNHO)],
        "juiz": [APROVA],
    },
    "medio": {
        "pergunta": "Quanto o Ministério da Educação gastou com diárias e passagens de viagens a serviço em março "
                    "de 2024? Quais foram os destinos mais frequentes?",
        "triagem": [Entidades(tema="pessoal", resumo_pedido="Gastos do Ministério da Educação com viagens a serviço em março de 2024 e destinos mais frequentes.",
                              orgao="Ministério da Educação", data_inicio="01/03/2024", data_fim="31/03/2024", ano=2024)],
        "supervisor": [Plano(tarefas=[Tarefa(especialista="pessoal", instrucao="Liste as viagens do órgão SIAFI 26000 com ida entre 01/03/2024 e 31/03/2024.")],
                             justificativa="Viagens a serviço ficam no grupo de pessoal.")],
        "especialistas": {
            "pessoal": [
                _chamada("consultar_pessoal", endpoint="viagens",
                         parametros={"dataIdaDe": "01/03/2024", "dataIdaAte": "31/03/2024", "dataRetornoDe": "01/03/2024",
                                     "dataRetornoAte": "31/03/2024", "codigoOrgao": "26000"}, max_paginas=1),
                _chamada("consultar_pessoal", endpoint="viagens",
                         parametros={"dataIdaDe": "01/03/2024", "dataIdaAte": "31/03/2024", "dataRetornoDe": "01/03/2024",
                                     "dataRetornoAte": "31/03/2024", "codigoOrgao": "26000"}, max_paginas=3),
                _fim("Listei as viagens do órgão no período."),
            ],
        },
        "redator": [_fim(RASCUNHO)],
        "juiz": [APROVA],
    },
    "dificil": {
        "pergunta": "Quanto o município de Petrolina (PE) recebeu do governo federal em 2024 em Bolsa Família, convênios "
                    "e emendas parlamentares? Alguma empresa que firmou contrato com recursos federais na cidade está no CEIS?",
        "triagem": [Entidades(tema="varios", resumo_pedido="Recursos federais recebidos por Petrolina (PE) em 2024 e se empresas contratadas estão no CEIS.",
                              municipio="Petrolina", uf="PE", ano=2024, programa="Novo Bolsa Família")],
        "supervisor": [
            Plano(tarefas=[
                Tarefa(especialista="beneficios", instrucao=f"Novo Bolsa Família em Petrolina (IBGE {IBGE_PETROLINA}), meses de 2024."),
                Tarefa(especialista="transferencias", instrucao=f"Convênios com Petrolina (IBGE {IBGE_PETROLINA}) em 2024."),
                Tarefa(especialista="despesas", instrucao="Emendas parlamentares de 2024 destinadas a Petrolina."),
            ], justificativa="O pedido junta benefícios, transferências e emendas."),
            Plano(tarefas=[Tarefa(especialista="sancoes", instrucao="Verifique no CEIS os convenentes encontrados.")],
                  justificativa="O juiz pediu o cruzamento com o CEIS."),
        ],
        "especialistas": {
            "beneficios": [
                _chamada("buscar_codigo_ibge", municipio="Petrolina", uf="PE"),
                *[_chamada("consultar_beneficios", endpoint="novo-bolsa-familia-por-municipio",
                           parametros={"mesAno": f"2024{m:02d}", "codigoIbge": IBGE_PETROLINA}) for m in range(1, 6)],
                _fim("Consultei o Novo Bolsa Família de janeiro a maio de 2024."),
            ],
            "transferencias": [
                _chamada("consultar_transferencias", endpoint="convenios",
                         parametros={"codigoIBGE": IBGE_PETROLINA, "dataInicial": "01/01/2024", "dataFinal": "31/12/2024"}, max_paginas=2),
                _fim("Listei os convênios de Petrolina em 2024."),
            ],
            "despesas": [
                _chamada("consultar_despesas", endpoint="emendas", parametros={"ano": 2024, "nomeAutor": "PETROLINA"}),
                _chamada("consultar_despesas", endpoint="emendas", parametros={"ano": 2024}, max_paginas=2),
                _fim("Consultei as emendas de 2024."),
            ],
            "sancoes": [
                _chamada("consultar_sancoes", endpoint="ceis", parametros={"nomeSancionado": "PETROLINA"}),
                _fim("Consultei o CEIS."),
            ],
        },
        "redator": [_fim(RASCUNHO), _fim(RASCUNHO)],
        "juiz": [
            Avaliacao(fidelidade=5, cobertura=2, clareza=4, problemas=["Falta o cruzamento com o CEIS."],
                      aprovado=False, decisao="buscar_mais_dados", correcao="Consultar o CEIS para os convenentes encontrados."),
            APROVA,
        ],
    },
}

# ---------------------------------------------------------------- LLM roteirizado

REGISTRO: list[dict] = []
_FILAS: dict[str, list] = {}
_TRAVA = threading.Lock()


def _proxima(no: str):
    with _TRAVA:
        fila = _FILAS[no]
        return fila.pop(0) if len(fila) > 1 else fila[0]


def _registrar(no: str, mensagens: list, ferramentas: list[dict]):
    with _TRAVA:
        REGISTRO.append({"no": no, "mensagens": list(mensagens), "ferramentas": ferramentas})


class Roteirizado(BaseChatModel):
    no: str
    ferramentas: list = []

    @property
    def _llm_type(self) -> str:
        return "roteirizado"

    def bind_tools(self, tools, **kwargs):
        decl = [convert_to_openai_tool(t) for t in tools]
        nomes = [d["function"]["name"] for d in decl]
        grupo = next((n.removeprefix("consultar_") for n in nomes if n.startswith("consultar_")), self.no)
        return Roteirizado(no=grupo, ferramentas=decl)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        _registrar(self.no, messages, self.ferramentas)
        return ChatResult(generations=[ChatGeneration(message=_proxima(self.no))])

    def with_structured_output(self, schema, **kwargs):
        decl = [convert_to_openai_tool(schema)]

        def _rodar(mensagens):
            _registrar(self.no, mensagens, decl)
            return _proxima(self.no)

        return RunnableLambda(_rodar)


def instalar(cenario: dict):
    _FILAS.clear()
    for no in ("triagem", "supervisor", "redator", "juiz"):
        _FILAS[no] = list(cenario[no])
    for grupo, roteiro in cenario["especialistas"].items():
        _FILAS[grupo] = list(roteiro)
    triagem.estruturado = lambda schema, *a, **k: Roteirizado(no="triagem").with_structured_output(schema)
    supervisor.estruturado = lambda schema, *a, **k: Roteirizado(no="supervisor").with_structured_output(schema)
    juiz.estruturado = lambda schema, *a, **k: Roteirizado(no="juiz").with_structured_output(schema)
    especialistas.get_llm = lambda *a, **k: Roteirizado(no="especialista")
    redator.get_llm = lambda *a, **k: Roteirizado(no="redator")


# ---------------------------------------------------------------- contagem


def _texto(conteudo) -> str:
    return conteudo if isinstance(conteudo, str) else json.dumps(conteudo, ensure_ascii=False)


def para_gemini(mensagens: list, ferramentas: list[dict]) -> dict:
    sistema, contents = [], []
    for m in mensagens:
        if isinstance(m, SystemMessage):
            sistema.append(_texto(m.content))
        elif isinstance(m, HumanMessage):
            contents.append({"role": "user", "parts": [{"text": _texto(m.content) or " "}]})
        elif isinstance(m, AIMessage):
            partes = [{"text": _texto(m.content)}] if m.content else []
            partes += [{"functionCall": {"name": tc["name"], "args": tc["args"]}} for tc in m.tool_calls]
            contents.append({"role": "model", "parts": partes or [{"text": " "}]})
        elif isinstance(m, ToolMessage):
            contents.append({"role": "user", "parts": [{"functionResponse": {"name": m.name or "tool", "response": {"result": _texto(m.content)}}}]})
    req: dict = {"model": f"models/{modelo_atual()}", "contents": contents or [{"role": "user", "parts": [{"text": " "}]}]}
    if sistema:
        req["systemInstruction"] = {"parts": [{"text": "\n\n".join(sistema)}]}
    if ferramentas:
        req["tools"] = [{"functionDeclarations": [
            {"name": f["function"]["name"], "description": f["function"].get("description", ""),
             "parametersJsonSchema": f["function"].get("parameters", {"type": "object"})} for f in ferramentas]}]
    return req


def contar(req: dict) -> int:
    chave = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{modelo_atual()}:countTokens",
                   headers={"x-goog-api-key": chave}, json={"generateContentRequest": req}, timeout=60)
    r.raise_for_status()
    return r.json()["totalTokens"]


def composicao(req: dict) -> dict:
    """Separa a contagem em sistema, ferramentas e histórico (contando cada parte isolada)."""
    so_sistema = {"model": req["model"], "contents": [{"role": "user", "parts": [{"text": " "}]}]}
    partes = {}
    if "systemInstruction" in req:
        partes["sistema"] = contar({**so_sistema, "systemInstruction": req["systemInstruction"]}) - contar(so_sistema)
    if "tools" in req:
        partes["ferramentas"] = contar({**so_sistema, "tools": req["tools"]}) - contar(so_sistema)
    return partes


# ---------------------------------------------------------------- execução


def medir(nome: str) -> dict:
    from informa.graph import graph

    cenario = CENARIOS[nome]
    REGISTRO.clear()
    instalar(cenario)
    estado = graph.invoke({"messages": [HumanMessage(cenario["pergunta"])]}, {"recursion_limit": 60})
    chamadas, por_no = [], defaultdict(int)
    for i, reg in enumerate(REGISTRO, 1):
        req = para_gemini(reg["mensagens"], reg["ferramentas"])
        total = contar(req)
        partes = composicao(req)
        partes["historico"] = total - sum(partes.values())
        chamadas.append({"n": i, "no": reg["no"], "tokens": total, **partes})
        por_no[reg["no"]] += total
    return {
        "cenario": nome, "modelo": modelo_atual(), "pergunta": cenario["pergunta"],
        "chamadas_api": sum(1 for r in estado.get("resultados_api", []) if r.get("endpoint")),
        "decisoes_juiz": [h["decisao"] for h in estado.get("historico_juiz", [])],
        "total_entrada": sum(c["tokens"] for c in chamadas), "por_no": dict(por_no), "chamadas": chamadas,
    }


def imprimir(res: dict):
    print(f"\n=== {res['cenario'].upper()} — {res['pergunta'][:90]}...")
    print(f"chamadas à API do Portal: {res['chamadas_api']} | decisões do juiz: {res['decisoes_juiz']}")
    print(f"{'#':>3} {'nó':<15}{'entrada':>9}{'sistema':>9}{'ferram.':>9}{'histórico':>11}")
    for c in res["chamadas"]:
        print(f"{c['n']:>3} {c['no']:<15}{c['tokens']:>9,}{c.get('sistema', 0):>9,}{c.get('ferramentas', 0):>9,}{c['historico']:>11,}")
    print("por nó: " + ", ".join(f"{k} {v:,}" for k, v in sorted(res["por_no"].items(), key=lambda kv: -kv[1])))
    print(f"TOTAL DE ENTRADA: {res['total_entrada']:,} tokens em {len(res['chamadas'])} chamadas ao LLM")


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    nomes = sys.argv[1:] or list(CENARIOS)
    resultados = [medir(n) for n in nomes]
    for r in resultados:
        imprimir(r)
    saida = RAIZ / "relatorios" / f"tokens_{modelo_atual()}_{datetime.now():%Y%m%d-%H%M%S}.json"
    saida.parent.mkdir(exist_ok=True)
    saida.write_text(json.dumps(resultados, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nrelatório: {saida.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
