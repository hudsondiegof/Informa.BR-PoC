"""Reduções de tokens: catálogo enxuto, JSON compacto e trechos para o juiz, sem perder informação útil.

Tudo offline.
"""

import json

from informa import catalogo
from informa.agents.juiz import fontes_para_juiz, numeros_sem_lastro, totais_das_fontes, trecho_da_fonte
from informa.portal_client import Resultado
from informa.tools import MAX_CHARS, comuns_a_todos, resultado_para_json

ORGAO = {"nome": "Ministério da Educação", "codigoSIAFI": "26000", "sigla": "MEC",
         "orgaoMaximo": {"codigo": "26000", "sigla": "MEC", "nome": "Ministério da Educação"}}


def _viagem(i: int, valor: float) -> dict:
    return {"id": i, "situacao": "Realizada", "justificativaUrgente": "Sem informação", "nis": "", "obs": None,
            "funcao": {"codigoSIAPE": "-1", "descricao": "Sem informação"}, "valorMulta": 0.0,
            "orgao": ORGAO, "orgaoPagamento": ORGAO, "beneficiario": {"nome": f"PESSOA {i}"},
            "unidade": {"codigo": str(150000 + i), "orgaoMaximo": ORGAO["orgaoMaximo"]},
            "valorTotalViagem": valor}


# ------------------------------------------------------------------ catálogo

def test_catalogo_sem_boilerplate_do_openapi():
    for grupo in catalogo.ESPECIALISTAS:
        texto = catalogo.descrever_grupo(grupo)
        assert "Página (padrão = 1)" not in texto
        assert "http" not in texto
        assert "Poder Executivo Federal" not in texto


def test_catalogo_mantem_todos_os_endpoints_e_obrigatorios():
    for grupo in catalogo.ESPECIALISTAS:
        texto = catalogo.descrever_grupo(grupo)
        for e in catalogo.endpoints(grupo):
            assert f"`{e['endpoint']}`" in texto, (grupo, e["endpoint"])
            for p in e["parametros"]:
                if p["obrigatorio"] and p["nome"] != "pagina":
                    assert f"{p['nome']}*" in texto, (grupo, e["endpoint"], p["nome"])


def test_catalogo_mantem_restricoes_uteis():
    compras = catalogo.descrever_grupo("compras")
    assert "Período de no máximo 1 mês" in compras  # licitações
    assert "22020" in compras  # exemplo do número da licitação
    assert "no máximo 1 dia" in catalogo.descrever_grupo("despesas")  # despesas/documentos


def test_beneficios_agrupados_com_legenda():
    texto = catalogo.descrever_grupo("beneficios")
    assert "Legenda" in texto
    linha = next(li for li in texto.splitlines() if "`novo-bolsa-familia-por-municipio`" in li)
    assert "`bpc-por-municipio`" in linha  # mesmo formato, mesma linha
    assert len(texto) < 3000


# ------------------------------------------------------------------ JSON das ferramentas

def test_json_sem_vazios_e_sem_objetos_repetidos():
    res = Resultado("viagens", {}, url="https://x/viagens?pagina=1", status=200,
                    dados=[_viagem(1, 100.0), _viagem(2, 250.5)])
    corpo = json.loads(resultado_para_json(res))
    item = corpo["dados"][0]
    for vazio in ("justificativaUrgente", "nis", "obs"):
        assert vazio not in item
    assert corpo["comum_a_todos_os_itens"]["funcao"] == {"codigoSIAPE": "-1"}
    assert item["valorMulta"] == 0.0  # zero é dado, não vazio
    # o órgão igual em todos os itens vai uma vez só
    assert corpo["comum_a_todos_os_itens"]["orgao"]["sigla"] == "MEC"
    assert "orgao" not in item and "orgaoPagamento" not in item
    assert corpo["comum_a_todos_os_itens"]["orgaoPagamento"] == "(igual a orgao)"


def test_compactacao_preserva_somas_do_juiz():
    dados = [_viagem(i, 100.0 + i) for i in range(1, 6)]
    res = Resultado("viagens", {}, url="u", status=200, dados=dados)
    totais = totais_das_fontes([{"conteudo": resultado_para_json(res)}])
    soma = next(t for t in totais if t["campo"] == "valorTotalViagem")
    assert float(soma["soma"]) == sum(d["valorTotalViagem"] for d in dados)


def test_comuns_nao_tira_numeros_nem_textos():
    itens = [{"valor": 10, "uf": "PE", "orgao": {"a": 1, "b": 2}}, {"valor": 10, "uf": "PE", "orgao": {"a": 1, "b": 2}}]
    assert set(comuns_a_todos(itens)) == {"orgao"}


def test_corte_aproveita_o_espaco():
    dados = [{"id": i, "texto": "x" * 900} for i in range(20)]
    corpo = json.loads(resultado_para_json(Resultado("ceis", {}, url="u", status=200, dados=dados)))
    texto = resultado_para_json(Resultado("ceis", {}, url="u", status=200, dados=dados))
    assert len(texto) <= MAX_CHARS
    assert len(texto) > MAX_CHARS - 1000  # sobra menos de um item
    assert corpo["itens_omitidos_por_tamanho"] == 20 - len(corpo["dados"])


# ------------------------------------------------------------------ juiz

def test_trecho_do_juiz_curto_e_valido():
    dados = [{"id": i, "valor": 1000.0 + i, "nome": "x" * 200} for i in range(30)]
    conteudo = resultado_para_json(Resultado("ceis", {}, url="https://x/ceis", status=200, dados=dados))
    trecho = trecho_da_fonte(conteudo, 2000)
    corpo = json.loads(trecho)
    assert len(trecho) <= 2300
    assert corpo["url"] == "https://x/ceis" and corpo["itens_fora_deste_trecho"] > 0
    assert trecho_da_fonte('{"dados": []}', 2000) == '{"dados": []}'  # curto: intacto


def test_juiz_confere_numeros_contra_dados_completos(monkeypatch):
    """Valor do último item (fora do trecho do LLM) continua tendo lastro nas checagens do código."""
    monkeypatch.setenv("JUIZ_MAX_CHARS_FONTE", "800")
    dados = [{"id": i, "valor": 1000.0 + i, "nome": "x" * 200} for i in range(30)]
    resultados = [{"endpoint": "ceis", "url": "u",
                   "conteudo": resultado_para_json(Resultado("ceis", {}, url="u", status=200, dados=dados))}]
    from informa.agents.redator import bloco_fontes
    ultimo = f"{1000 + len(json.loads(resultados[0]['conteudo'])['dados']) - 1},00"
    assert ultimo not in fontes_para_juiz(resultados).replace(".", ",")
    assert numeros_sem_lastro(f"O último valor é R$ {ultimo} [1].", bloco_fontes(resultados)) == []
