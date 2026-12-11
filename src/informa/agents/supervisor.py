"""Nó supervisor: decide quais especialistas acionar e com que instruções."""

from __future__ import annotations

import json
import os
from datetime import date

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import Send

from informa import catalogo
from informa.agents.precedentes import formatar
from informa.llm import estruturado, invocar_estruturado
from informa.state import InformaState, Plano

PROMPT = """Você coordena especialistas que consultam a API do Portal da Transparência. Hoje é {hoje}.
Especialistas disponíveis:
{especialistas}

Monte o plano de chamadas para o pedido abaixo:
- Acione SOMENTE os especialistas necessários (normalmente 1; no máximo {limite}). Se o pedido tiver várias partes de
  temas diferentes, acione um especialista para cada tema, até esse limite.
- Na instrução de cada um, diga exatamente o que buscar e repasse os códigos já resolvidos
  (código SIAFI/SIAPE do órgão, código IBGE do município, CPF/CNPJ, datas, ano, mesAno AAAAMM).
- Se houver vários candidatos para o órgão ou município, indique o mais provável e cite os demais.
- Seja proativo: se faltar um dado não essencial, assuma um valor razoável e diga qual na instrução
  (ex.: sem período → ano corrente ou último mês com dados, que costuma ser 2 a 3 meses atrás;
  sem órgão em compras → busque pelo nome/CNPJ do fornecedor). É melhor trazer algo útil e
  oferecer refinamento do que não consultar nada.
- Use os PEDIDOS PARECIDOS JÁ RESPONDIDOS (quando houver) como pista de onde o dado está publicado:
  o link do Portal indicado pelo órgão e o "especialista sugerido" mostram o caminho que funcionou.
  Eles não substituem a consulta: o dado sempre vem da API. Ignore os que não tiverem relação.
- Devolva lista vazia só se for impossível chamar qualquer endpoint (ex.: o pedido exige um CPF que
  não foi dado). Nesse caso diga na justificativa exatamente qual dado pedir ao cidadão.
"""


ORDEM = """

ORDEM DO VERIFICADOR (tem prioridade sobre a classificação da triagem):
Decisão: {decisao}
O que fazer: {instrucao}
Problemas apontados: {problemas}
{complemento}"""


def _bloco_ordem(state: InformaState) -> str:
    ordem = state.get("ordem_juiz") or {}
    if not ordem:
        return ""
    plano_anterior = state.get("plano", {})
    if ordem.get("decisao") == "buscar_mais_dados":
        complemento = (
            "Os dados abaixo JÁ foram coletados e serão mantidos. Planeje SÓ as consultas que faltam; "
            f"não repita as anteriores.\nPlano já executado: {json.dumps(plano_anterior, ensure_ascii=False)}"
        )
    else:
        complemento = (
            "O plano anterior foi descartado (dados apagados). Monte um plano novo pelo caminho indicado.\n"
            f"Plano descartado: {json.dumps(plano_anterior, ensure_ascii=False)}"
        )
    return ORDEM.format(decisao=ordem.get("decisao"), instrucao=ordem.get("instrucao") or "(não detalhado)",
                        problemas=json.dumps(ordem.get("problemas", [])[:5], ensure_ascii=False), complemento=complemento)


def max_especialistas() -> int:
    return max(1, int(os.getenv("SUPERVISOR_MAX_ESPECIALISTAS", "3")))


def supervisor(state: InformaState) -> dict:
    ent = state.get("entidades", {})
    tema = ent.get("tema")
    ordem = _bloco_ordem(state)
    if ordem:
        # Voltou por ordem do juiz: sem atalhos (o juiz pode discordar de "fora do escopo", por exemplo).
        return _planejar(state, ent, ordem)
    if tema == "fora_do_escopo":
        return {"plano": {"tarefas": [], "justificativa": "Pedido fora do escopo da API do Portal da Transparência."}}
    if tema == "conversa":
        return {"plano": {"tarefas": [], "justificativa": "Conversa: apresentar o que o sistema consulta."}}
    if tema == "pessoa_ou_empresa" and (ent.get("nome_pessoa_ou_empresa") or ent.get("cpf_cnpj")):
        # Só um nome/documento: varre todos os cadastros que aceitam esse filtro, sem LLM.
        return {"plano": {"tarefas": [], "varredura": True,
                          "justificativa": "Só foi informado um nome ou documento: procurar em todos os cadastros."}}
    return _planejar(state, ent, "")


def _planejar(state: InformaState, ent: dict, ordem: str) -> dict:
    especialistas = "\n".join(f"- {k}: {v}" for k, v in catalogo.ESPECIALISTAS.items())
    plano: Plano = invocar_estruturado(
        estruturado(Plano),
        [
            SystemMessage(PROMPT.format(hoje=date.today().strftime("%d/%m/%Y"), especialistas=especialistas,
                                        limite=max_especialistas())),
            HumanMessage(
                "Entidades extraídas pela triagem:\n" + json.dumps(ent, ensure_ascii=False, indent=1)
                + "\n\nPEDIDOS PARECIDOS JÁ RESPONDIDOS (base da CGU):\n" + formatar(state.get("precedentes", []))
                + ordem
            ),
        ],
    )
    # Um especialista por grupo: se o LLM repetir, junta as instruções.
    por_grupo: dict[str, str] = {}
    for t in plano.tarefas:
        por_grupo[t.especialista] = (por_grupo.get(t.especialista, "") + "\n" + t.instrucao).strip()
    tarefas = [{"especialista": g, "instrucao": i} for g, i in por_grupo.items()]
    # O prompt pede no máximo SUPERVISOR_MAX_ESPECIALISTAS; o código garante, porque cada especialista custa várias chamadas de LLM e de API.
    justificativa = plano.justificativa
    limite = max_especialistas()
    if len(tarefas) > limite:
        cortados = ", ".join(t["especialista"] for t in tarefas[limite:])
        tarefas = tarefas[:limite]
        justificativa += f" (limite de {limite} especialistas; ficaram de fora: {cortados})"
    novo = {"tarefas": tarefas, "justificativa": justificativa}
    if ordem:
        novo["ordem_do_juiz"] = (state.get("ordem_juiz") or {}).get("decisao")
        if state["ordem_juiz"].get("decisao") == "buscar_mais_dados":
            # Guarda o que já rodou: o redator e o juiz precisam ver o plano inteiro.
            novo["tarefas_anteriores"] = state.get("plano", {}).get("tarefas_anteriores", []) + state.get("plano", {}).get("tarefas", [])
    # A ordem foi cumprida: zera para não ser reaplicada.
    return {"plano": novo, "ordem_juiz": {}}


def rotear(state: InformaState):
    """Fan-out paralelo: um Send por especialista; sem tarefas, vai direto ao redator."""
    plano = state.get("plano", {})
    ent = state.get("entidades", {})
    precs = state.get("precedentes", [])
    envios = [
        Send(t["especialista"], {"instrucao": t["instrucao"], "entidades": ent, "precedentes": precs})
        for t in plano.get("tarefas", [])
    ]
    if plano.get("varredura"):
        envios.append(Send("busca_nome", {"instrucao": "varredura", "entidades": ent}))
    return envios or "redator"
