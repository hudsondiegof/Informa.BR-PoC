"""Estado compartilhado do grafo e schemas de saída estruturada."""

from __future__ import annotations

from typing import Annotated, Any, Literal, Optional

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field
from typing_extensions import NotRequired, TypedDict

Especialista = Literal["despesas", "compras", "transferencias", "pessoal", "beneficios", "sancoes"]
RESET = {"__reset__": True}


def acumular_resultados(atual: list[dict] | None, novo: list[dict] | dict | None) -> list[dict]:
    """Reducer de listas acumuladas (`resultados_api`, `historico_juiz`): concatena; RESET zera."""
    if novo == RESET:
        return []
    return (atual or []) + (novo or [])


class Entidades(BaseModel):
    """Saída estruturada da triagem."""

    tema: Literal[
        "despesas", "compras", "transferencias", "pessoal", "beneficios", "sancoes", "varios",
        "pessoa_ou_empresa", "conversa", "fora_do_escopo",
    ] = Field(description="Tema principal do pedido. 'varios' se envolver mais de um grupo; "
              "'pessoa_ou_empresa' se o cidadão só deu um nome, CPF ou CNPJ sem dizer o que quer saber; "
              "'conversa' para saudação, agradecimento ou pergunta sobre o que o sistema faz; "
              "'fora_do_escopo' só se for claramente algo que o Portal federal não tem.")
    resumo_pedido: str = Field(description="O que o cidadão quer saber, em uma frase objetiva.")
    orgao: Optional[str] = Field(None, description="Nome do órgão federal citado (ex.: 'Ministério da Saúde').")
    cpf_cnpj: Optional[str] = Field(None, description="CPF ou CNPJ citado, só dígitos.")
    nis: Optional[str] = Field(None, description="NIS citado, só dígitos.")
    nome_pessoa_ou_empresa: Optional[str] = Field(None, description="Nome de pessoa, empresa ou favorecido citado.")
    data_inicio: Optional[str] = Field(None, description="Início do período, formato DD/MM/AAAA.")
    data_fim: Optional[str] = Field(None, description="Fim do período, formato DD/MM/AAAA.")
    ano: Optional[int] = Field(None, description="Ano de referência, se houver.")
    municipio: Optional[str] = Field(None, description="Nome do município citado.")
    uf: Optional[str] = Field(None, description="Sigla da UF (ex.: 'PE').")
    programa: Optional[str] = Field(None, description="Programa social ou de governo citado (ex.: 'Bolsa Família', 'BPC').")
    outros: Optional[str] = Field(None, description="Outros identificadores: número de contrato, processo, convênio, emenda etc.")


class Tarefa(BaseModel):
    especialista: Especialista
    instrucao: str = Field(description="O que este especialista deve buscar, com os parâmetros já conhecidos (códigos, datas no formato da API).")


class Plano(BaseModel):
    """Saída estruturada do supervisor."""

    tarefas: list[Tarefa] = Field(default_factory=list, description="Uma tarefa por especialista necessário. Vazia se nada puder ser consultado.")
    justificativa: str = Field(description="Por que estes especialistas (ou nenhum).")


class InformaState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    entidades: dict[str, Any]
    plano: dict[str, Any]
    resultados_api: Annotated[list[dict], acumular_resultados]
    rascunho: str
    varredura: dict[str, Any]
    precedentes: list[dict]
    avaliacao: dict[str, Any]
    tentativas_redacao: int
    # Juiz no comando do ciclo: contadores, ordem pendente ao supervisor e trilha de decisões.
    ciclos_juiz: int
    buscas_juiz: int
    ordem_juiz: dict[str, Any]
    historico_juiz: Annotated[list[dict], acumular_resultados]


class TarefaEspecialista(TypedDict):
    """Payload enviado via Send() para cada especialista."""

    instrucao: str
    entidades: dict[str, Any]
    precedentes: NotRequired[list[dict]]
