"""Rastro dos acessos: fica no histórico para a UI, mas não chega ao LLM."""

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from informa.agents.especialistas import LIMITE_RASTRO, rastro_de_acessos
from informa.agents.triagem import conversa_recente


def test_rastro_copia_chamadas_trunca_e_some_do_contexto_do_llm():
    chamada = {"name": "consultar_despesas", "args": {"endpoint": "despesas/por-orgao"}, "id": "c1", "type": "tool_call"}
    internas = [
        HumanMessage("instrução do supervisor"),
        AIMessage("", tool_calls=[chamada]),
        ToolMessage("x" * (LIMITE_RASTRO + 50), tool_call_id="c1", name="consultar_despesas"),
        AIMessage("resumo interno do especialista"),
    ]
    rastro = rastro_de_acessos("despesas", internas)

    assert [type(m).__name__ for m in rastro] == ["AIMessage", "ToolMessage"]  # sem pedido nem resumo interno
    assert rastro[0].tool_calls[0]["id"] == "c1" and rastro[0].name == "despesas"
    assert rastro[1].content.endswith("(+50 caracteres)")

    historico = [HumanMessage("Quanto a Saúde pagou?"), *rastro, AIMessage("Resposta final")]
    assert [m.content for m in conversa_recente(historico)] == ["Quanto a Saúde pagou?", "Resposta final"]
