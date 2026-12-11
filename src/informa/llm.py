"""Fábrica de LLM.

- gemini   → Google Gemini via langchain-google-genai (padrão)
- openai   → OpenAI via ChatOpenAI
- maritaca → Sabiá via ChatOpenAI com a base_url da Maritaca (API compatível com OpenAI)

O Gemini usa a integração nativa, não o endpoint compatível com OpenAI: o Gemini 3
exige que a `thought_signature` de cada chamada de tool volte na mensagem seguinte,
e o ChatOpenAI descarta esse campo (a API responde 400 na segunda volta do agente).
"""

from __future__ import annotations

import os

from langchain_core.language_models.chat_models import BaseChatModel

PROVIDERS = {
    # provider: (modelo padrão, variável da chave)
    "gemini": ("gemini-3.5-flash-lite", "GEMINI_API_KEY"),
    "openai": ("gpt-5-mini", "OPENAI_API_KEY"),
    "maritaca": ("sabia-3.1", "MARITACA_API_KEY"),
}
PROVIDER_PADRAO = "gemini"
MARITACA_BASE_URL = "https://chat.maritaca.ai/api"

# Modelos que devem ficar na temperatura padrão: os de raciocínio da OpenAI não aceitam outra,
# e o Google recomenda manter 1.0 no Gemini 3 (valores baixos podem causar loops).
_SEM_TEMPERATURA = ("gpt-5", "gpt-6", "o1", "o3", "o4", "gemini-3")


def provider_atual() -> str:
    p = os.getenv("LLM_PROVIDER", PROVIDER_PADRAO).strip().lower() or PROVIDER_PADRAO
    if p not in PROVIDERS:
        raise RuntimeError(f"LLM_PROVIDER desconhecido: {p!r} (use {', '.join(PROVIDERS)})")
    return p


def modelo_atual() -> str:
    return os.getenv("LLM_MODEL", "").strip() or PROVIDERS[provider_atual()][0]


def get_llm(temperature: float = 0.0, provider: str | None = None, model: str | None = None) -> BaseChatModel:
    """LLM do provider/modelo do .env, ou de outro informado (ex.: o juiz pode usar um modelo diferente)."""
    provider = (provider or provider_atual()).strip().lower()
    if provider not in PROVIDERS:
        raise RuntimeError(f"provider desconhecido: {provider!r} (use {', '.join(PROVIDERS)})")
    model = model or (modelo_atual() if provider == provider_atual() else PROVIDERS[provider][0])
    api_key = os.getenv(PROVIDERS[provider][1])
    kwargs: dict = {"model": model}
    if not model.startswith(_SEM_TEMPERATURA):
        kwargs["temperature"] = temperature

    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(**kwargs, google_api_key=api_key)

    from langchain_openai import ChatOpenAI

    if provider == "maritaca":
        kwargs["base_url"] = os.getenv("MARITACA_BASE_URL", MARITACA_BASE_URL)
        return _chat_maritaca()(**kwargs, api_key=api_key)
    return ChatOpenAI(**kwargs, api_key=api_key)


def _chat_maritaca():
    """ChatOpenAI sem `parallel_tool_calls`: a API da Maritaca responde 400 a esse campo,
    que o LangChain envia na saída estruturada por function calling."""
    from langchain_openai import ChatOpenAI

    class ChatMaritaca(ChatOpenAI):
        def _get_request_payload(self, input_, *, stop=None, **kwargs):
            payload = super()._get_request_payload(input_, stop=stop, **kwargs)
            payload.pop("parallel_tool_calls", None)
            return payload

    return ChatMaritaca


def estruturado(schema, temperature: float = 0.0, provider: str | None = None, model: str | None = None):
    """Saída estruturada via function calling: funciona nos três providers."""
    return get_llm(temperature, provider, model).with_structured_output(schema, method="function_calling")


class SaidaEstruturadaVazia(RuntimeError):
    """O modelo respondeu em texto em vez de chamar a função do schema."""


def invocar_estruturado(runnable, mensagens: list, tentativas: int = 2):
    """Invoca uma saída estruturada e repete se o modelo não preencher o schema.

    Com function calling, alguns modelos às vezes respondem em texto livre e o LangChain
    devolve None. Sem esta checagem o erro aparece adiante como AttributeError, longe da causa.
    """
    for _ in range(max(1, tentativas)):
        saida = runnable.invoke(mensagens)
        if saida is not None:
            return saida
    raise SaidaEstruturadaVazia(f"o modelo não preencheu a saída estruturada em {tentativas} tentativa(s)")
