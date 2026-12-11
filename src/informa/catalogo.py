"""Catálogo de endpoints (gerado do OpenAPI) e tabela local de municípios do IBGE."""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

PASTA = Path(__file__).resolve().parent

ESPECIALISTAS = {
    "despesas": "Despesas e orçamento: execução da despesa, empenhos, funcional-programática, emendas parlamentares, cartões de pagamento, gastos com coronavírus.",
    "compras": "Compras públicas: contratos, licitações, notas fiscais.",
    "transferencias": "Transferências e renúncias: convênios e renúncias fiscais.",
    "pessoal": "Pessoal: servidores, remuneração, PEPs, viagens a serviço, imóveis funcionais.",
    "beneficios": "Benefícios sociais: Bolsa Família, Novo Bolsa Família, Auxílio Brasil, Auxílio Emergencial, BPC, Garantia-Safra, Seguro Defeso, PETI.",
    "sancoes": "Sanções e cadastros: CEIS, CNEP, CEPIM, CEAF, acordos de leniência, consulta de pessoa física/jurídica.",
}


@lru_cache
def carregar() -> dict[str, list[dict]]:
    return json.loads((PASTA / "catalogo.json").read_text(encoding="utf-8"))


def endpoints(grupo: str) -> list[dict]:
    return carregar()[grupo]


def info_endpoint(grupo: str, endpoint: str) -> dict | None:
    return next((e for e in endpoints(grupo) if e["endpoint"] == endpoint), None)


@lru_cache
def _por_endpoint() -> dict[str, dict]:
    return {e["endpoint"]: e for grupo in carregar().values() for e in grupo}


def paginado(endpoint: str) -> bool:
    """Se o endpoint aceita `pagina` (consulta em qualquer grupo; desconhecido = paginado)."""
    info = _por_endpoint().get(endpoint)
    return True if info is None else bool(info["paginado"])


# Limpeza do texto do OpenAPI para o prompt: o catálogo vai inteiro em CADA passo do agente ReAct,
# então cada frase repetida custa tokens várias vezes por pergunta (ver scripts/medir_tokens.py).
_RE_URL = re.compile(r"\s*\(?https?://[^\s)]+\)?")
_RE_PAGINA = re.compile(r"P[áa]gina \(padr[ãa]o = 1\);?\s*", re.I)
_RE_CONSULTA = re.compile(
    r"^Consulta (?:tod[oa]s )?(?:(?:os|as|o|a|um|uma|de) )?(?:tod[oa]s )?(?:registros? (?:de |d[oa]s? )?)?", re.I)
_RE_ID_REGISTRO = re.compile(r"^(?:ID|C[óo]digo) do registro$", re.I)
_RE_EXECUTIVO = re.compile(r" do Poder Executivo Federal", re.I)
_RE_SEM_MASCARA = re.compile(r"\s*\(sem máscara, somente números\)", re.I)
# Um "Filtros mínimos" só traz informação além da lista de parâmetros quando fala de limites ou alternativas.
_RE_RESTRICAO = re.compile(r"máximo|menos|até|\bou\b|período|somente|deve", re.I)


def _resumo_curto(resumo: str) -> str:
    r = _RE_EXECUTIVO.sub("", _RE_CONSULTA.sub("", resumo.strip())).strip()
    return r[:1].upper() + r[1:] if r else ""


def _descricao_util(descricao: str) -> str:
    d = _RE_URL.sub("", _RE_PAGINA.sub("", descricao or "")).strip().rstrip(";").strip()
    if d.lower().startswith("filtros mínimos"):
        resto = d.split(":", 1)[-1].strip()
        return f"Filtros mínimos: {resto}" if resto and _RE_RESTRICAO.search(resto) else ""
    return d


def _parametros(e: dict) -> str:
    params = []
    for p in e["parametros"]:
        if p["nome"] == "pagina":
            continue
        marca = "*" if p["obrigatorio"] else ""
        desc = _RE_URL.sub("", _RE_SEM_MASCARA.sub("", p["descricao"] or "")).strip()
        desc = "" if _RE_ID_REGISTRO.match(desc) else desc
        params.append(f"{p['nome']}{marca}" + (f" ({desc})" if desc and desc.lower() != p["nome"].lower() else ""))
    return "; ".join(params) or "nenhum"


LEGENDA_BENEFICIOS = (
    "Legenda dos nomes: `-por-municipio` = totais do município no mês; `-beneficiario-por-municipio` = lista de "
    "beneficiários do município no mês; `-por-cpf-ou-nis`/`-por-nis`/`-codigo` = parcelas de uma pessoa; "
    "`sacado` = valores sacados; `disponivel` = valores disponibilizados. Prefixos: novo-bolsa-familia (desde 03/2023), "
    "bolsa-familia (até 2021), auxilio-brasil (11/2021 a 02/2023), auxilio-emergencial (2020-2021), bpc, peti, "
    "safra (Garantia-Safra), seguro-defeso."
)


def descrever_grupo(grupo: str) -> str:
    """Texto compacto para o prompt do especialista: endpoint, resumo, restrições e parâmetros.

    Nos benefícios, o mesmo formato se repete para cada programa: endpoints com os mesmos parâmetros
    viram uma linha só, e uma legenda explica o que cada sufixo do nome significa.
    """
    linhas: list[str] = []
    grupos_iguais: dict[tuple, dict] = {}
    for e in endpoints(grupo):
        params = _parametros(e)
        if grupo == "beneficios":
            chave = tuple((p["nome"], p["obrigatorio"]) for p in e["parametros"] if p["nome"] != "pagina")
            g = grupos_iguais.setdefault(chave, {"params": params, "nomes": []})
            g["nomes"].append(e["endpoint"])
            if len(params) > len(g["params"]):  # fica a versão com as descrições dos parâmetros
                g["params"] = params
            continue
        resumo, desc = _resumo_curto(e["resumo"]), _descricao_util(e["descricao"])
        texto = " ".join(x for x in (f"{resumo}." if resumo else "", desc) if x)
        linhas.append(f"- `{e['endpoint']}`" + (f" — {texto}" if texto else "") + f"\n    parâmetros: {params}")
    if grupos_iguais:
        linhas.append(LEGENDA_BENEFICIOS)
    for g in grupos_iguais.values():
        nomes = ", ".join(f"`{n}`" for n in g["nomes"])
        linhas.append(f"- {nomes}\n    parâmetros: {g['params']}")
    return "\n".join(linhas)


# --------------------------------------------------------------- municípios
def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s)
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower().strip()


@lru_cache
def _municipios() -> list[dict]:
    with open(PASTA / "data" / "municipios_ibge.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def buscar_municipio(nome: str, uf: str | None = None) -> list[dict]:
    """Devolve candidatos {codigo_ibge, nome, uf}. Igualdade exata primeiro; depois prefixo."""
    alvo = _norm(nome or "")
    if not alvo:
        return []  # sem nome, o prefixo "" casaria com qualquer município
    uf = (uf or "").upper().strip() or None
    base = [m for m in _municipios() if uf is None or m["uf"] == uf]
    exatos = [m for m in base if _norm(m["nome"]) == alvo]
    if exatos:
        return exatos
    return [m for m in base if _norm(m["nome"]).startswith(alvo)][:5]
