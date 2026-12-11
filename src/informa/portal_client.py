"""Cliente HTTP da API do Portal da Transparência.

- Header obrigatório `chave-api-dados`.
- Rate limit compartilhado entre threads (os especialistas rodam em paralelo).
- Paginação interna até um limite fixo de páginas.
- Erros (403, 400, timeout...) viram um resultado com `erro`, nunca exceção:
  o agente precisa ver o erro para decidir o próximo passo.
"""

from __future__ import annotations

import os
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import httpx

BASE_URL = "https://api.portaldatransparencia.gov.br/api-de-dados"
TAMANHO_PAGINA = 15  # itens por página na API
TENTATIVAS = 3  # por requisição, em timeout, 429 ou 5xx


class RateLimiter:
    """Janela deslizante de 60 s, segura para várias threads."""

    def __init__(self, por_minuto: int):
        self.por_minuto = por_minuto
        self._chamadas: deque[float] = deque()
        self._lock = threading.Lock()

    def aguardar(self) -> None:
        while True:
            with self._lock:
                agora = time.monotonic()
                while self._chamadas and agora - self._chamadas[0] >= 60:
                    self._chamadas.popleft()
                if len(self._chamadas) < self.por_minuto:
                    self._chamadas.append(agora)
                    return
                espera = 60 - (agora - self._chamadas[0])
            time.sleep(max(espera, 0.05))


@dataclass
class Resultado:
    endpoint: str
    parametros: dict[str, Any]
    url: str
    status: int | None = None
    dados: Any = None
    paginas_lidas: int = 0
    pode_haver_mais: bool = False
    erro: str | None = None
    itens: list[Any] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.erro is None


class PortalClient:
    def __init__(
        self,
        api_key: str | None = None,
        *,
        por_minuto: int | None = None,
        max_paginas: int | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
        espera_base: float = 1.0,
    ):
        self.espera_base = espera_base  # segundos; os testes usam 0
        self.api_key = api_key if api_key is not None else os.getenv("PORTAL_API_KEY", "")
        self.max_paginas = max_paginas or int(os.getenv("PORTAL_MAX_PAGINAS", "3"))
        self.limiter = RateLimiter(por_minuto or int(os.getenv("PORTAL_RATE_LIMIT_POR_MIN", "90")))
        self._http = httpx.Client(
            base_url=BASE_URL,
            headers={"chave-api-dados": self.api_key, "Accept": "application/json"},
            timeout=timeout,
            transport=transport,
        )

    # ------------------------------------------------------------------ util
    @staticmethod
    def montar_caminho(endpoint: str, params: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """Substitui `{id}`/`{codigo}` pelo valor em params; o resto vira query string."""
        params = {k: v for k, v in params.items() if v is not None and v != ""}
        caminho = endpoint
        for nome in list(params):
            marcador = "{" + nome + "}"
            if marcador in caminho:
                caminho = caminho.replace(marcador, str(params.pop(nome)))
        if "{" in caminho:
            raise ValueError(f"Parâmetro de caminho ausente em '{endpoint}'")
        return caminho.lstrip("/"), params

    def url_publica(self, caminho: str, params: dict[str, Any]) -> str:
        q = urlencode(params)
        return f"{BASE_URL}/{caminho}" + (f"?{q}" if q else "")

    def _get(self, caminho: str, params: dict[str, Any]) -> httpx.Response:
        ultimo: Exception | None = None
        for tentativa in range(TENTATIVAS):
            if tentativa:
                # Espera só antes de tentar de novo: depois da última tentativa não há por que esperar.
                time.sleep(self.espera_base * 2 * tentativa)
            self.limiter.aguardar()
            try:
                r = self._http.get("/" + caminho, params=params)
            except httpx.HTTPError as e:  # timeout, conexão
                ultimo = e
                continue
            if r.status_code == 429 or r.status_code >= 500:
                ultimo = None
                continue
            return r
        if ultimo:
            raise ultimo
        return r  # última resposta 429/5xx

    # ------------------------------------------------------------------ API
    def consultar(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
        *,
        paginado: bool = True,
        max_paginas: int | None = None,
    ) -> Resultado:
        params = dict(params or {})
        try:
            caminho, query = self.montar_caminho(endpoint, params)
        except ValueError as e:
            return Resultado(endpoint, params, url="", erro=str(e))

        limite = min(max_paginas or self.max_paginas, self.max_paginas) if paginado else 1
        pagina_inicial = None
        if paginado:
            try:
                pagina_inicial = max(1, int(query.pop("pagina", 1)))
            except (TypeError, ValueError):
                return Resultado(endpoint, params, url="", erro="Parâmetro `pagina` inválido: use um número inteiro a partir de 1.")
        else:
            query.pop("pagina", None)  # endpoint sem paginação: o parâmetro só atrapalharia
        res = Resultado(endpoint, params, url="")

        for i in range(limite):
            q = dict(query)
            if paginado:
                q["pagina"] = pagina_inicial + i
            if i == 0:
                res.url = self.url_publica(caminho, q)
            try:
                r = self._get(caminho, q)
            except httpx.HTTPError as e:
                res.erro = f"Falha de rede: {e.__class__.__name__}: {e}"
                break
            res.status = r.status_code
            if r.status_code != 200:
                res.erro = _mensagem_erro(r)
                break
            try:
                corpo = r.json() if r.content else None
            except ValueError:
                res.erro = "Resposta não é JSON"
                break
            res.paginas_lidas += 1
            if not paginado or not isinstance(corpo, list):
                res.dados = corpo
                break
            res.itens.extend(corpo)
            if not corpo:
                break
            # página cheia (15 itens) na última leitura permitida => pode haver mais
            res.pode_haver_mais = i == limite - 1 and len(corpo) >= TAMANHO_PAGINA
        if paginado and res.dados is None and res.erro is None:
            res.dados = res.itens
        return res

    def close(self) -> None:
        self._http.close()


def _mensagem_erro(r: httpx.Response) -> str:
    texto = r.text[:300].strip()
    dicas = {
        401: "chave ausente ou inválida (PORTAL_API_KEY)",
        403: "acesso negado para este endpoint com esta chave",
        400: "parâmetros inválidos",
        404: "não encontrado",
        429: "limite de requisições excedido",
    }
    return f"HTTP {r.status_code} ({dicas.get(r.status_code, 'erro')}): {texto}"


_cliente: PortalClient | None = None
_cliente_lock = threading.Lock()


def get_client() -> PortalClient:
    """Instância única por processo, para o rate limit ser realmente compartilhado."""
    global _cliente
    with _cliente_lock:
        if _cliente is None:
            _cliente = PortalClient()
        return _cliente
