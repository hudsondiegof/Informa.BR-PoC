import json

import httpx

from informa.portal_client import PortalClient
from informa.tools import consultar


def _cliente(handler):
    return PortalClient("chave-teste", por_minuto=1000, max_paginas=3, transport=httpx.MockTransport(handler))


def test_header_e_paginacao_ate_pagina_vazia():
    vistos = []

    def handler(req: httpx.Request):
        vistos.append(req)
        pag = int(req.url.params["pagina"])
        return httpx.Response(200, json=[{"p": pag}] if pag < 3 else [])

    res = _cliente(handler).consultar("ceis", {"nomeSancionado": "x"})
    assert res.ok and res.dados == [{"p": 1}, {"p": 2}]
    assert vistos[0].headers["chave-api-dados"] == "chave-teste"
    assert not res.pode_haver_mais


def test_limite_de_paginas_marca_pode_haver_mais():
    res = _cliente(lambda req: httpx.Response(200, json=[{"a": 1}] * 15)).consultar("ceis", {}, max_paginas=2)
    assert res.paginas_lidas == 2 and res.pode_haver_mais


def test_pagina_incompleta_nao_marca_pode_haver_mais():
    res = _cliente(lambda req: httpx.Response(200, json=[{"a": 1}])).consultar("ceis", {}, max_paginas=1)
    assert res.paginas_lidas == 1 and not res.pode_haver_mais


def test_403_vira_erro_legivel():
    res = _cliente(lambda req: httpx.Response(403, text="Forbidden")).consultar("ceis", {})
    assert res.status == 403 and "acesso negado" in res.erro


def test_parametro_de_caminho():
    urls = []

    def handler(req):
        urls.append(str(req.url))
        return httpx.Response(200, json={"id": 7})

    res = _cliente(handler).consultar("ceis/{id}", {"id": 7}, paginado=False)
    assert res.dados == {"id": 7}
    assert urls[0].endswith("/api-de-dados/ceis/7")


def test_resultado_grande_continua_json_valido():
    from informa.portal_client import Resultado
    from informa.tools import MAX_CHARS, resultado_para_json

    res = Resultado("acordos-leniencia", {}, url="https://x/acordos-leniencia?pagina=1", status=200,
                    dados=[{"texto": "a" * 2000} for _ in range(20)])
    texto = resultado_para_json(res)
    corpo = json.loads(texto)  # não pode quebrar
    assert corpo["url"].startswith("https://x/") and corpo["itens_omitidos_por_tamanho"] > 0
    assert len(texto) <= MAX_CHARS


def test_tool_valida_parametros_sem_chamar_api():
    saida = json.loads(consultar("beneficios", "bpc-por-municipio", {"mesAno": 202401}))
    assert "codigoIbge" in saida["erro"]
    saida = json.loads(consultar("beneficios", "ceis", {}))
    assert "não pertence" in saida["erro"]
