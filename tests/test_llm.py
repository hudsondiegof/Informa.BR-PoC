from informa.llm import get_llm


def _limpa(monkeypatch, provider=None):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    if provider:
        monkeypatch.setenv("LLM_PROVIDER", provider)
    else:
        monkeypatch.delenv("LLM_PROVIDER", raising=False)


def test_padrao_gemini_nativo_sem_temperatura(monkeypatch):
    _limpa(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "teste")
    llm = get_llm(0.0)
    assert type(llm).__name__ == "ChatGoogleGenerativeAI"
    assert llm.model.endswith("gemini-3.5-flash-lite")
    assert llm.temperature in (None, 1.0)  # padrão do Gemini 3, não 0.0


def test_openai_gpt5_mini_sem_temperatura(monkeypatch):
    _limpa(monkeypatch, "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-teste")
    llm = get_llm(0.0)
    assert llm.model_name == "gpt-5-mini" and llm.temperature is None


def test_maritaca_usa_base_url_e_temperatura(monkeypatch):
    _limpa(monkeypatch, "maritaca")
    monkeypatch.setenv("MARITACA_API_KEY", "teste")
    llm = get_llm(0.2)
    assert llm.model_name == "sabia-3.1"
    assert "maritaca" in llm.openai_api_base
    assert llm.temperature == 0.2
