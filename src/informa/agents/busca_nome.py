"""Nó de varredura por nome ou CPF/CNPJ.

Quando o cidadão digita só um nome ("Odebrecht", "Fulano de Tal") ou só um documento,
não há pergunta para planejar: o útil é procurar esse nome em todos os cadastros do Portal
que aceitam esse filtro e mostrar onde ele aparece. É o que o próprio site do Portal faz na
busca livre. As chamadas são determinísticas (sem LLM) e rodam em paralelo.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from langchain_core.messages import AIMessage, ToolMessage

from informa import catalogo
from informa.portal_client import get_client
from informa.state import TarefaEspecialista
from informa.tools import resultado_para_json

# (endpoint, parâmetro, rótulo para o cidadão). Testados em 17/11/2026 só com o nome.
POR_NOME = [
    ("ceis", "nomeSancionado", "Empresas inidôneas e suspensas (CEIS)"),
    ("cnep", "nomeSancionado", "Empresas punidas pela Lei Anticorrupção (CNEP)"),
    ("acordos-leniencia", "nomeSancionado", "Acordos de leniência"),
    ("cepim", "nomeSancionado", "Entidades sem fins lucrativos impedidas (CEPIM)"),
    ("ceaf", "nomeSancionado", "Servidores expulsos da administração federal (CEAF)"),
    ("peps", "nome", "Pessoas expostas politicamente (PEP)"),
    ("emendas", "nomeAutor", "Emendas parlamentares (como autor)"),
    ("renuncias-fiscais-empresas-habilitadas-beneficios-fiscais", "beneficiarioNomeFantasia", "Empresas com benefício fiscal"),
    ("renuncias-fiscais-empresas-imunes-isentas", "beneficiarioNomeFantasia", "Empresas imunes ou isentas"),
    ("despesas/recursos-recebidos", "nomeFavorecido", "Recursos federais recebidos (últimos 12 meses)"),
]

POR_CPF = [
    ("pessoa-fisica", "cpf", "Resumo da pessoa física no Portal"),
    ("ceis", "codigoSancionado", "CEIS"),
    ("cnep", "codigoSancionado", "CNEP"),
    ("ceaf", "cpfSancionado", "CEAF"),
    ("peps", "cpf", "Pessoas expostas politicamente (PEP)"),
    ("servidores", "cpf", "Servidores federais"),
    ("viagens-por-cpf", "cpf", "Viagens a serviço"),
    ("contratos/cpf-cnpj", "cpfCnpj", "Contratos com o governo federal"),
]

POR_CNPJ = [
    ("pessoa-juridica", "cnpj", "Resumo da empresa no Portal"),
    ("ceis", "codigoSancionado", "CEIS"),
    ("cnep", "codigoSancionado", "CNEP"),
    ("cepim", "cnpjSancionado", "CEPIM"),
    ("acordos-leniencia", "cnpjSancionado", "Acordos de leniência"),
    ("contratos/cpf-cnpj", "cpfCnpj", "Contratos com o governo federal"),
    ("renuncias-valor", "cnpj", "Renúncias fiscais"),
]


def _periodo_12_meses() -> dict:
    hoje = date.today()
    ini = date(hoje.year - 1, hoje.month, 1)
    return {"mesAnoInicio": ini.strftime("%m/%Y"), "mesAnoFim": hoje.strftime("%m/%Y")}


def montar_consultas(ent: dict) -> list[tuple[str, dict, str]]:
    doc = "".join(c for c in str(ent.get("cpf_cnpj") or "") if c.isdigit())
    if len(doc) == 14:
        return [(ep, {p: doc}, r) for ep, p, r in POR_CNPJ]
    if len(doc) == 11:
        return [(ep, {p: doc}, r) for ep, p, r in POR_CPF]
    nome = (ent.get("nome_pessoa_ou_empresa") or "").strip()
    if not nome:
        return []
    consultas = []
    for ep, p, r in POR_NOME:
        params = {p: nome}
        if ep == "despesas/recursos-recebidos":
            params |= _periodo_12_meses()
        consultas.append((ep, params, r))
    return consultas


def _quantos(conteudo: str) -> int:
    try:
        d = json.loads(conteudo)
    except ValueError:
        return 0
    if d.get("erro"):
        return 0
    dados = d.get("dados")
    if isinstance(dados, list):
        return len(dados)
    return 1 if dados else 0


def busca_nome(tarefa: TarefaEspecialista) -> dict:
    consultas = montar_consultas(tarefa["entidades"])
    cliente = get_client()

    def rodar(item):
        ep, params, rotulo = item
        res = cliente.consultar(ep, params, paginado=catalogo.paginado(ep), max_paginas=1)
        return ep, params, rotulo, res, resultado_para_json(res)

    with ThreadPoolExecutor(max_workers=5) as pool:
        brutos = list(pool.map(rodar, consultas))

    resultados, sem_resultado = [], []
    for ep, params, rotulo, res, conteudo in brutos:
        if res.erro or _quantos(conteudo) == 0:
            # Não vira fonte citável, mas o redator precisa saber que foi verificado.
            sem_resultado.append(rotulo + (" (falhou)" if res.erro else ""))
            continue
        resultados.append(
            {
                "especialista": "busca_nome",
                "tool": "busca_nome",
                "args": params,
                "endpoint": ep,
                "url": res.url,
                "erro": None,
                "rotulo": rotulo,
                "conteudo": conteudo,
            }
        )
    # Rastro dos acessos no histórico, para o Agent Chat UI mostrar depois que a varredura termina.
    chamadas = [
        {"name": ep, "args": params, "id": f"busca_nome_{i}_{ep}", "type": "tool_call"}
        for i, (ep, params, _rotulo, _res, _c) in enumerate(brutos)
    ]
    rastro = [AIMessage(content="", tool_calls=chamadas, name="busca_nome")] if chamadas else []
    for chamada, (_ep, _params, rotulo, res, conteudo) in zip(chamadas, brutos):
        status = f"erro: {res.erro}" if res.erro else f"{_quantos(conteudo)} registro(s)"
        rastro.append(ToolMessage(content=f"{rotulo}: {status}\n{res.url or ''}", tool_call_id=chamada["id"], name=chamada["name"]))
    return {
        "resultados_api": resultados,
        "varredura": {"consultados": len(consultas), "sem_resultado": sem_resultado},
        "messages": rastro,
    }
