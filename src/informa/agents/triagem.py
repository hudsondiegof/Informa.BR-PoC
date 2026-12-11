"""Nó de triagem: classifica o pedido, extrai entidades e resolve códigos."""

from __future__ import annotations

import json
from datetime import date

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from informa import catalogo
from informa.llm import estruturado, invocar_estruturado
from informa.state import RESET, Entidades, InformaState
from informa.tools import resolver_orgao

PROMPT = """Você faz a triagem de pedidos de acesso à informação (Lei 12.527/2011) dirigidos ao Governo Federal.
Hoje é {hoje}. Leia a conversa e extraia as entidades do ÚLTIMO pedido do cidadão.

Temas possíveis:
{temas}
- varios: o pedido envolve mais de um dos temas acima.
- fora_do_escopo: não é algo que a API do Portal da Transparência responda (ex.: estados/municípios, dados sigilosos, opinião).

- pessoa_ou_empresa: o cidadão digitou só um nome, CPF ou CNPJ (ex.: "Odebrecht", "João da Silva")
  sem dizer o que quer. Coloque o nome em nome_pessoa_ou_empresa. NÃO use fora_do_escopo nesse caso.
- conversa: saudação, agradecimento, "o que você faz?", "me ajuda".

Regras:
- Leia a conversa inteira. Se a última mensagem responde a uma pergunta do assistente
  (ex.: "o segundo", "quero ver os contratos", "2023", "sim"), combine-a com o pedido anterior:
  repita o nome, órgão, período etc. já citados e escolha o tema da nova pergunta.
- Use fora_do_escopo só quando for claramente algo que o Portal federal não tem
  (dados de estados/municípios como gestores, opinião, dados sigilosos). Na dúvida, escolha um tema.
- Não invente valores: deixe nulo o que não foi dito.
- Converta datas relativas ("ano passado", "janeiro") usando a data de hoje. Datas em DD/MM/AAAA.
- CPF, CNPJ e NIS apenas com dígitos.
"""


def conversa_recente(messages, limite: int = 6):
    """Só falas do cidadão e respostas finais, sem chamadas de tool."""
    uteis = [m for m in messages if isinstance(m, HumanMessage) or (isinstance(m, AIMessage) and not m.tool_calls)]
    return uteis[-limite:]


def _candidatos_orgao(nome: str, cadastro: str) -> dict:
    try:
        r = json.loads(resolver_orgao(nome, cadastro))
    except Exception as e:  # rede, chave ausente etc.
        return {"erro": str(e)}
    if r.get("erro"):
        return {"erro": r["erro"]}
    return {"candidatos": (r.get("dados") or [])[:5]}


def triagem(state: InformaState) -> dict:
    temas = "\n".join(f"- {k}: {v}" for k, v in catalogo.ESPECIALISTAS.items())
    sistema = SystemMessage(PROMPT.format(hoje=date.today().strftime("%d/%m/%Y"), temas=temas))
    ent: Entidades = invocar_estruturado(estruturado(Entidades), [sistema, *conversa_recente(state["messages"])])
    dados = ent.model_dump(exclude_none=True)

    # Órgão -> código (a API não aceita nome). SIAFI serve à maioria; SIAPE a servidores.
    if ent.orgao:
        dados["orgao_siafi"] = _candidatos_orgao(ent.orgao, "siafi")
        if ent.tema in ("pessoal", "varios"):
            dados["orgao_siape"] = _candidatos_orgao(ent.orgao, "siape")
    # Município -> código IBGE (tabela local; a API não oferece essa busca).
    if ent.municipio:
        dados["municipio_ibge"] = catalogo.buscar_municipio(ent.municipio, ent.uf)

    # Novo pedido: zera o que sobrou do turno anterior na mesma thread.
    return {"entidades": dados, "plano": {}, "resultados_api": RESET, "rascunho": "", "varredura": {}, "avaliacao": {}, "tentativas_redacao": 0,
            "ciclos_juiz": 0, "buscas_juiz": 0, "ordem_juiz": {}, "historico_juiz": RESET}
