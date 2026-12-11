"""Tools dos especialistas.

Cada especialista recebe UMA tool genérica `consultar_<grupo>` cujo argumento
`endpoint` é um enum com exatamente os endpoints do seu grupo (lidos de
catalogo.json). Isso cobre os 109 endpoints sem 109 funções escritas à mão, e o
schema impede que um especialista chame endpoint de outro grupo.

Além dela, todos recebem as tools compartilhadas de órgãos e municípios.
"""

from __future__ import annotations

import json
import os
from typing import Any, Literal

from langchain_core.tools import BaseTool, StructuredTool, tool
from pydantic import BaseModel, Field

from informa import catalogo
from informa.portal_client import Resultado, get_client

# Teto do JSON de cada resultado. Depois de enxugado (ver abaixo), 8 mil caracteres trazem mais
# itens do que 12 mil traziam do JSON bruto, com cerca de 1/3 a menos de tokens.
MAX_CHARS = int(os.getenv("PORTAL_MAX_CHARS_RESULTADO", "8000"))
_SEPARADORES = (",", ":")
_VAZIOS = (None, "", "Sem informação", "Sem Informação", [], {})


def _max_itens() -> int:
    return int(os.getenv("PORTAL_MAX_ITENS_POR_RESULTADO", "20"))


def _enxugar(v: Any) -> Any:
    """Remove campos vazios (null, "", "Sem informação", listas e objetos vazios). Zeros ficam: entram nas somas."""
    if isinstance(v, dict):
        limpo = {k: _enxugar(x) for k, x in v.items()}
        return {k: x for k, x in limpo.items() if not any(x == z and type(x) is type(z) for z in _VAZIOS)}
    if isinstance(v, list):
        return [_enxugar(x) for x in v]
    return v


def _sem_repeticao(item: Any) -> Any:
    """Dentro de um registro, um objeto idêntico a outro já visto vira "(igual a <campo>)".

    A API repete o mesmo órgão em `orgao`, `orgaoPagamento`, `orgaoMaximo` etc.; só os objetos
    aninhados são trocados, e os campos de valor do nível de cima (os que o juiz soma) ficam intactos.
    """
    if not isinstance(item, dict):
        return item
    vistos: dict[str, str] = {}

    def rec(v: Any, caminho: str) -> Any:
        if isinstance(v, dict):
            if caminho and len(v) >= 2:
                chave = json.dumps(v, ensure_ascii=False, sort_keys=True, default=str)
                if chave in vistos:
                    return f"(igual a {vistos[chave]})"
                vistos[chave] = caminho
            return {k: rec(x, f"{caminho}.{k}" if caminho else k) for k, x in v.items()}
        if isinstance(v, list):
            return [rec(x, f"{caminho}[{i}]") for i, x in enumerate(v)]
        return v

    return rec(item, "")


def comuns_a_todos(itens: list) -> dict:
    """Objetos aninhados idênticos em todos os itens (ex.: o mesmo órgão em cada viagem).

    Só objetos (dicts) saem dos itens: números e textos ficam, para as somas do juiz não mudarem.
    """
    if len(itens) < 2 or not all(isinstance(x, dict) for x in itens):
        return {}
    primeiro = itens[0]
    return {k: v for k, v in primeiro.items()
            if isinstance(v, dict) and all(k in x and x[k] == v for x in itens[1:])}


def _dumps(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, default=str, separators=_SEPARADORES)


def resultado_para_json(res: Resultado) -> str:
    """Serializa um Resultado de forma compacta para o LLM (e para o estado).

    Enxuga o JSON da API (campos vazios, objetos repetidos dentro de um item e objetos iguais em todos
    os itens, que vão uma vez só em `comum_a_todos_os_itens`) e corta itens inteiros até caber em MAX_CHARS.
    """
    dados = res.dados
    total = len(dados) if isinstance(dados, list) else (0 if dados is None else 1)
    comum: dict = {}
    if isinstance(dados, list):
        dados = [_enxugar(x) for x in dados[: _max_itens()]]
        comum = comuns_a_todos(dados)
        dados = [_sem_repeticao({k: v for k, v in x.items() if k not in comum} if isinstance(x, dict) else x)
                 for x in dados]
    else:
        dados = _sem_repeticao(_enxugar(dados))
    saida = {
        "endpoint": res.endpoint,
        "parametros": res.parametros,
        "url": res.url,
        "status": res.status,
        "erro": res.erro,
        "total_itens_lidos": total,
        "paginas_lidas": res.paginas_lidas,
        "pode_haver_mais": res.pode_haver_mais,
    }
    if comum:
        saida["comum_a_todos_os_itens"] = _sem_repeticao(comum)
    saida["dados"] = dados
    # Corta ITENS (não caracteres) para o JSON continuar válido: url/endpoint
    # precisam ser lidos depois para a lista de fontes do redator.
    texto = _dumps(saida)
    if len(texto) > MAX_CHARS and isinstance(dados, list) and len(dados) > 1:
        base = len(_dumps({**saida, "dados": [], "itens_omitidos_por_tamanho": total}))
        usados, cabem = base, 0
        for item in dados:
            usados += len(_dumps(item)) + 1
            if usados > MAX_CHARS:
                break
            cabem += 1
        saida["dados"] = dados[: max(1, cabem)]
        saida["itens_omitidos_por_tamanho"] = total - len(saida["dados"])
        texto = _dumps(saida)
    if len(texto) > MAX_CHARS:  # um único registro gigante
        saida["dados"] = json.dumps(saida["dados"], ensure_ascii=False, default=str, separators=_SEPARADORES)[:MAX_CHARS] + " [TRUNCADO]"
        texto = json.dumps(saida, ensure_ascii=False, default=str, separators=_SEPARADORES)
    return texto


def _validar(info: dict, params: dict[str, Any]) -> str | None:
    validos = {p["nome"] for p in info["parametros"]}
    desconhecidos = sorted(set(params) - validos)
    faltando = [
        p["nome"]
        for p in info["parametros"]
        if p["obrigatorio"] and p["nome"] != "pagina" and params.get(p["nome"]) in (None, "")
    ]
    erros = []
    if desconhecidos:
        erros.append(f"parâmetros inexistentes: {desconhecidos}")
    if faltando:
        erros.append(f"parâmetros obrigatórios ausentes: {faltando}")
    if erros:
        aceitos = ", ".join(f"{p['nome']}{'*' if p['obrigatorio'] else ''}" for p in info["parametros"])
        return f"Chamada não enviada para `{info['endpoint']}`: {'; '.join(erros)}. Aceitos (*=obrigatório): {aceitos}"
    return None


def consultar(grupo: str, endpoint: str, parametros: dict[str, Any] | None, max_paginas: int = 1) -> str:
    info = catalogo.info_endpoint(grupo, endpoint)
    if info is None:
        return json.dumps({"erro": f"Endpoint `{endpoint}` não pertence ao grupo {grupo}."}, ensure_ascii=False)
    params = {k: v for k, v in (parametros or {}).items() if v not in (None, "")}
    erro = _validar(info, params)
    if erro:
        return json.dumps({"endpoint": endpoint, "parametros": params, "erro": erro}, ensure_ascii=False)
    res = get_client().consultar(endpoint, params, paginado=info["paginado"], max_paginas=max_paginas)
    return resultado_para_json(res)


def criar_tool_grupo(grupo: str) -> BaseTool:
    nomes = tuple(e["endpoint"] for e in catalogo.endpoints(grupo))

    class Args(BaseModel):
        endpoint: Literal[nomes] = Field(description="Endpoint do Portal da Transparência (ver lista no prompt).")  # type: ignore[valid-type]
        parametros: dict[str, str | int] = Field(
            default_factory=dict,
            description="Parâmetros da consulta, com os nomes exatos do catálogo. Não informe `pagina`. "
            "Parâmetros de caminho como {id} ou {codigo} também vão aqui.",
        )
        max_paginas: int = Field(default=1, ge=1, le=5, description="Quantas páginas (15 itens cada) ler.")

    def _run(endpoint: str, parametros: dict[str, Any] | None = None, max_paginas: int = 1) -> str:
        return consultar(grupo, endpoint, parametros, max_paginas)

    return StructuredTool.from_function(
        func=_run,
        name=f"consultar_{grupo}",
        description=f"Consulta a API do Portal da Transparência — {catalogo.ESPECIALISTAS[grupo]}",
        args_schema=Args,
    )


@tool
def buscar_orgao(nome: str, cadastro: Literal["siafi", "siape"] = "siafi") -> str:
    """Busca o código de um órgão federal pelo nome (ou parte dele).
    Use `siafi` para despesas/contratos/licitações/viagens e `siape` para servidores."""
    return resolver_orgao(nome, cadastro)


def resolver_orgao(nome: str, cadastro: str = "siafi") -> str:
    res = get_client().consultar(f"orgaos-{cadastro}", {"descricao": nome}, max_paginas=1)
    return resultado_para_json(res)


@tool
def buscar_codigo_ibge(municipio: str, uf: str | None = None) -> str:
    """Converte nome de município (e UF opcional) no código IBGE de 7 dígitos, usando tabela local."""
    return json.dumps(catalogo.buscar_municipio(municipio, uf), ensure_ascii=False)


def tools_do_especialista(grupo: str) -> list[BaseTool]:
    return [criar_tool_grupo(grupo), buscar_orgao, buscar_codigo_ibge]
