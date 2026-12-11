"""Gera a base de precedentes do RAG a partir do CSV de pedidos LAI da CGU (Fala.BR).

Uso:
    python scripts/construir_precedentes.py caminho/para/AAAAMMDD_Pedidos_csv_AAAA.csv [mais.csv ...]
    python scripts/construir_precedentes.py --acrescentar Pedidos_csv_2024.csv ...   (mantém a base atual)

Fonte: https://buscalai.cgu.gov.br/DownloadDados/DownloadDados (arquivo "Pedidos", UTF-16, separador ";").

Fica só o que interessa a um sistema de TRANSPARÊNCIA ATIVA: pedidos federais cuja resposta
(a) foi "Orientação sobre como encontrar a informação ... na Internet", ou
(b) aponta para o Portal da Transparência.
Saída: src/informa/data/precedentes_lai.jsonl.gz (um pedido por linha).
"""

from __future__ import annotations

import csv
import gzip
import json
import re
import sys
from collections import Counter
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SAIDA = RAIZ / "src" / "informa" / "data" / "precedentes_lai.jsonl.gz"

# Caminho da URL do Portal → especialista do grafo.
GRUPOS_POR_CAMINHO = {
    "despesas": "despesas", "orcamento": "despesas", "emendas": "despesas", "cartoes": "despesas",
    "funcional-programatica": "despesas", "coronavirus": "despesas", "receitas": "despesas",
    "contratos": "compras", "licitacoes": "compras", "notas-fiscais": "compras", "compras": "compras",
    "convenios": "transferencias", "transferencias": "transferencias", "renuncias": "transferencias",
    "servidores": "pessoal", "viagens": "pessoal", "peps": "pessoal", "imoveis-funcionais": "pessoal",
    "beneficios": "beneficios", "bolsa-familia": "beneficios", "novo-bolsa-familia": "beneficios",
    "auxilio-brasil": "beneficios", "auxilio-emergencial": "beneficios", "bpc": "beneficios",
    "garantia-safra": "beneficios", "seguro-defeso": "beneficios", "peti": "beneficios",
    "sancoes": "sancoes", "ceis": "sancoes", "cnep": "sancoes", "cepim": "sancoes", "ceaf": "sancoes",
    "acordos-leniencia": "sancoes", "pessoa-fisica": "sancoes", "pessoa-juridica": "sancoes",
}

RE_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
RE_CPF = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
RE_FONE = re.compile(r"\(?\b\d{2}\)?\s?9?\d{4}-?\d{4}\b")


def limpar(texto: str, limite: int) -> str:
    """Normaliza espaços e mascara CPF, e-mail e telefone (dado pessoal não ajuda a recuperar)."""
    t = (texto or "").replace("\x00", " ")
    t = RE_EMAIL.sub("[email]", t)
    t = RE_CPF.sub("[cpf]", t)
    t = RE_FONE.sub("[telefone]", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= limite else t[:limite].rsplit(" ", 1)[0] + "…"


def grupos_dos_links(links: list[str]) -> list[str]:
    grupos = []
    for url in links:
        m = re.search(r"portaldatransparencia\.gov\.br/([^/?#]+)", url, re.I)
        if m:
            g = GRUPOS_POR_CAMINHO.get(m.group(1).lower())
            if g and g not in grupos:
                grupos.append(g)
    return grupos


def processar(caminho: Path):
    csv.field_size_limit(10**9)
    with open(caminho, encoding="utf-16", newline="") as f:
        for d in csv.DictReader(f, delimiter=";"):
            if d.get("Esfera", "").strip() != "Federal":
                continue
            resposta = d.get("Resposta") or ""
            especificacao = (d.get("EspecificacaoDecisao") or "").strip()
            orientacao = especificacao.lower().startswith("orienta")
            baixo = resposta.lower()
            cita_portal = "portaldatransparencia" in baixo or "portal da transpar" in baixo
            if not (orientacao or cita_portal):
                continue
            links = list(dict.fromkeys(u.rstrip(".,;:") for u in RE_URL.findall(resposta)))[:6]
            pergunta = limpar(f"{d.get('ResumoSolicitacao', '')}. {d.get('DetalhamentoSolicitacao', '')}", 1200)
            yield {
                "id": d["IdPedido"].strip(),
                "protocolo": d["ProtocoloPedido"].strip(),
                "orgao": re.sub(r"\s+", " ", d["OrgaoDestinatario"]).strip(),
                "data": d["DataRegistro"].strip(),
                "assunto": (d.get("AssuntoPedido") or "").strip(),
                "decisao": (d.get("Decisao") or "").strip(),
                "especificacao": especificacao,
                "pergunta": pergunta,
                "resposta": limpar(resposta, 1500),
                "links": links,
                "grupos": grupos_dos_links(links),
                "cita_portal": cita_portal,
            }


def ano(reg: dict) -> str:
    return reg["data"][6:10]  # DataRegistro vem como dd/mm/aaaa


def main(args: list[str]) -> None:
    # Console do Windows em cp1252 quebra ao imprimir "→" e outros símbolos: força UTF-8.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    acrescentar = "--acrescentar" in args
    caminhos = [a for a in args if a != "--acrescentar"]
    if not caminhos:
        sys.exit(__doc__)
    SAIDA.parent.mkdir(parents=True, exist_ok=True)
    registros: list[dict] = []
    if acrescentar and SAIDA.exists():
        # Mantém os precedentes já publicados: os resultados anteriores continuam reproduzíveis.
        with gzip.open(SAIDA, "rt", encoding="utf-8") as f:
            registros = [json.loads(linha) for linha in f]
    vistos = {r["id"] for r in registros}
    for c in caminhos:
        for reg in processar(Path(c)):
            if reg["id"] not in vistos:
                vistos.add(reg["id"])
                registros.append(reg)
    # Grava num temporário: se algo falhar no meio, a base antiga continua intacta.
    temporario = SAIDA.with_suffix(".tmp")
    with gzip.open(temporario, "wt", encoding="utf-8") as out:
        for reg in registros:
            out.write(json.dumps(reg, ensure_ascii=False) + "\n")
    temporario.replace(SAIDA)
    por_ano = Counter(ano(r) for r in registros)
    portal = Counter(ano(r) for r in registros if r["cita_portal"])
    for a in sorted(por_ano):
        print(f"  {a}: {por_ano[a]} precedentes ({portal[a]} citam o Portal)")
    print(f"{len(registros)} precedentes ({sum(portal.values())} citam o Portal da Transparência) → {SAIDA.relative_to(RAIZ)}")


if __name__ == "__main__":
    main(sys.argv[1:])
