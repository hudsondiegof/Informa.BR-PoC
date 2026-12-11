"""Os 6 especialistas: agentes ReAct, cada um restrito aos endpoints do seu grupo."""

from __future__ import annotations

import json
import os
from datetime import date

from langchain.agents import create_agent
from langchain.agents.middleware import ToolCallLimitMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError

from informa import catalogo
from informa.agents.precedentes import formatar
from informa.llm import get_llm
from informa.state import TarefaEspecialista
from informa.tools import tools_do_especialista

PROMPT = """Você é o especialista em "{grupo}" da API do Portal da Transparência. Hoje é {hoje}.
Área: {area}

Endpoints disponíveis na tool `consultar_{grupo}` (* = obrigatório; `pagina` é automática):
{endpoints}

Como trabalhar:
- Faça as chamadas necessárias para responder à instrução; nada além disso.
- Endpoints de detalhe (`.../{{id}}`, itens, termo aditivo, documentos relacionados) exigem um id que vem
  de uma busca anterior: liste primeiro, depois detalhe só o que for relevante.
- Use `buscar_orgao` se faltar o código do órgão e `buscar_codigo_ibge` se faltar o código do município.
- Respeite formatos: datas DD/MM/AAAA, mesAno AAAAMM, CPF/CNPJ só dígitos.
- Se a API devolver erro, corrija os parâmetros uma vez; se persistir (ex.: HTTP 403), pare e relate.
- No máximo {max_chamadas} chamadas. Ao terminar, escreva um resumo curto do que encontrou.
"""


def max_chamadas() -> int:
    return max(1, int(os.getenv("ESPECIALISTA_MAX_CHAMADAS", "6")))


def _prompt(grupo: str) -> str:
    return PROMPT.format(
        grupo=grupo,
        hoje=date.today().strftime("%d/%m/%Y"),
        area=catalogo.ESPECIALISTAS[grupo],
        endpoints=catalogo.descrever_grupo(grupo),
        max_chamadas=max_chamadas(),
    )


def coletar_resultados(grupo: str, messages: list) -> list[dict]:
    """Extrai, das mensagens do agente, o resultado bruto de cada chamada à API."""
    args_por_id = {
        tc["id"]: (tc["name"], tc["args"])
        for m in messages
        if isinstance(m, AIMessage)
        for tc in m.tool_calls
    }
    saida = []
    for m in messages:
        if not isinstance(m, ToolMessage) or m.name == "buscar_codigo_ibge":
            continue  # a tabela IBGE é local, não é fonte do Portal
        nome, args = args_por_id.get(m.tool_call_id, (m.name, {}))
        try:
            corpo = json.loads(m.content)
        except (TypeError, ValueError):
            corpo = None
        if not isinstance(corpo, dict):
            # Texto livre não é resposta da API: aviso de limite de chamadas, exceção da tool etc.
            # Se entrasse, viraria uma "fonte" numerada sem URL.
            continue
        saida.append(
            {
                "especialista": grupo,
                "tool": nome,
                "args": args,
                "endpoint": corpo.get("endpoint"),
                "url": corpo.get("url"),
                "erro": corpo.get("erro"),
                "conteudo": m.content if isinstance(m.content, str) else json.dumps(m.content, ensure_ascii=False),
            }
        )
    return saida


LIMITE_RASTRO = 2000  # caracteres de cada resposta da API mostrados na conversa


def rastro_de_acessos(grupo: str, messages: list) -> list:
    """Cópia das chamadas de tool (e respostas, truncadas) para o histórico `messages` do grafo.

    Assim o Agent Chat UI continua mostrando os acessos depois que o especialista termina.
    O LLM não as vê: `conversa_recente` descarta mensagens de tool.
    """
    saida = []
    for m in messages:
        if isinstance(m, AIMessage) and m.tool_calls:
            saida.append(AIMessage(content=m.text, tool_calls=m.tool_calls, name=grupo))
        elif isinstance(m, ToolMessage):
            texto = m.content if isinstance(m.content, str) else json.dumps(m.content, ensure_ascii=False)
            if len(texto) > LIMITE_RASTRO:
                texto = texto[:LIMITE_RASTRO] + f"\n… (+{len(texto) - LIMITE_RASTRO} caracteres)"
            saida.append(ToolMessage(content=texto, tool_call_id=m.tool_call_id, name=m.name))
    return saida


def falha_do_especialista(grupo: str, erro: Exception) -> dict:
    """Registro de que o especialista não terminou, para o redator explicar em vez de silenciar."""
    msg = f"o especialista '{grupo}' não concluiu a consulta ({erro.__class__.__name__}: {str(erro)[:200]})"
    return {
        "especialista": grupo,
        "tool": f"consultar_{grupo}",
        "args": {},
        "endpoint": None,
        "url": None,
        "erro": msg,
        "conteudo": json.dumps({"erro": msg}, ensure_ascii=False),
    }


def criar_no_especialista(grupo: str):
    def no(tarefa: TarefaEspecialista) -> dict:
        agente = create_agent(
            get_llm(), tools_do_especialista(grupo), system_prompt=_prompt(grupo), name=grupo,
            # O limite do prompt vira regra: passou dele, a tool é bloqueada e o agente só pode resumir.
            middleware=[ToolCallLimitMiddleware(run_limit=max_chamadas(), exit_behavior="continue")],
        )
        pedido = (
            f"Instrução do supervisor:\n{tarefa['instrucao']}\n\n"
            f"Entidades da triagem:\n{json.dumps(tarefa['entidades'], ensure_ascii=False)}"
        )
        if tarefa.get("precedentes"):
            pedido += (
                "\n\nPedidos parecidos já respondidos (pista de onde o dado está; o dado vem da API):\n"
                + formatar(tarefa["precedentes"], tamanho_resposta=150)
            )
        mensagens = [HumanMessage(pedido)]
        try:
            # stream_mode="values" guarda o último estado: se estourar o limite, não perde o que já veio
            for estado in agente.stream({"messages": mensagens}, {"recursion_limit": 20}, stream_mode="values"):
                mensagens = estado["messages"]
        except GraphRecursionError:
            pass
        except Exception as e:  # LLM sem cota, rede, resposta inválida: não derruba os outros especialistas
            resultados = coletar_resultados(grupo, mensagens)
            return {
                "resultados_api": resultados + [falha_do_especialista(grupo, e)],
                "messages": rastro_de_acessos(grupo, mensagens),
            }
        return {"resultados_api": coletar_resultados(grupo, mensagens), "messages": rastro_de_acessos(grupo, mensagens)}

    no.__name__ = f"especialista_{grupo}"
    return no
