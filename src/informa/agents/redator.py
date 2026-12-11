"""Nó redator: escreve a resposta usando apenas os resultados brutos da API e conduz a conversa."""

from __future__ import annotations

import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from informa.agents.precedentes import formatar
from informa.agents.triagem import conversa_recente
from informa.llm import get_llm
from informa.state import InformaState

PROMPT = """Você é o Informa.BR, um assistente que ajuda cidadãos brasileiros a encontrar dados públicos
federais no Portal da Transparência. Converse como um atendente prestativo: direto, cordial e proativo.

Regras de conteúdo (obrigatórias):
- Fatos e números SOMENTE das fontes numeradas abaixo. Não complete com conhecimento próprio.
- Cite cada número ou fato com [n]. Só as fontes numeradas são citáveis: nunca cite o plano.
- Valores em R$ com separador brasileiro, datas DD/MM/AAAA, frases curtas.
- Totais: use os TOTAIS CALCULADOS PELO CÓDIGO quando existirem; não some valores por conta própria.
- Dados parciais ("pode_haver_mais": true) → diga que há mais registros e ofereça buscar mais.
- Não escreva a lista de fontes no final: ela é anexada automaticamente.

Como conduzir a conversa:
1. Comece pela resposta: o que foi encontrado, em 1 a 3 frases. Destaque o mais relevante em uma
   lista curta ou tabela (no máximo 8 linhas) em vez de despejar tudo.
2. Busca por nome (varredura): diga em quais cadastros o nome APARECE e em quais NÃO aparece.
   Avise que pode haver homônimos e mostre os dados que ajudam a distinguir (órgão, UF, CNPJ
   parcial, função). Se houver várias pessoas/empresas diferentes, liste-as numeradas e pergunte
   qual é a de interesse.
3. Nada encontrado ou consulta falhou: nunca responda só "não posso". Explique o que foi tentado,
   o motivo provável (grafia, período, filtro) e proponha 2 ou 3 alternativas concretas.
4. Faltou um dado para consultar: peça exatamente esse dado, com um exemplo do formato
   (ex.: "Qual o mês? Ex.: março de 2024"). Uma pergunta por vez.
5. Conversa (saudação, "o que você faz?"): apresente-se em 2 frases e dê 3 exemplos de perguntas.
6. Fora do escopo federal: explique em 1 frase e indique onde procurar (portal de transparência do
   estado/município ou Fala.BR, https://falabr.cgu.gov.br), mas ofereça o que a esfera federal tem
   sobre o assunto (ex.: repasses federais ao município).
7. Pedidos parecidos já respondidos (precedentes da CGU): se algum for realmente relacionado,
   acrescente uma linha "Em pedido semelhante (protocolo X), o órgão Y indicou: <link>". Use-os só
   para dizer ONDE a informação costuma estar; nunca tire deles números ou fatos atuais, e não os
   cite com [n]. Se nenhum for relacionado, ignore-os.
8. Termine SEMPRE com a seção "**Posso também:**" com 2 ou 3 próximos passos concretos, escritos
   como perguntas que o cidadão pode simplesmente responder ou copiar
   (ex.: "Ver os contratos dessa empresa com o governo federal?").
"""


def bloco_fontes(resultados: list[dict]) -> str:
    if not resultados:
        return "(nenhuma consulta foi feita)"
    partes = []
    for i, r in enumerate(resultados, 1):
        rotulo = f" ({r['rotulo']})" if r.get("rotulo") else ""
        partes.append(f"[{i}] {r.get('endpoint') or r.get('tool')}{rotulo} — {r.get('url') or 'sem URL'}\n{r['conteudo']}")
    return "\n\n".join(partes)


def _lista_fontes(resultados: list[dict]) -> str:
    if not resultados:
        return ""
    linhas = []
    for i, r in enumerate(resultados, 1):
        rotulo = r.get("endpoint") or r.get("tool")
        status = " (falhou)" if r.get("erro") else ""
        linhas.append(f"[{i}] `{rotulo}`{status} — {r.get('url') or 'consulta não enviada'}")
    return "\n\n**Fontes (API do Portal da Transparência)**\n" + "\n".join(linhas)


def redator(state: InformaState) -> dict:
    from informa.agents.juiz import bloco_totais, totais_das_fontes  # import tardio: juiz importa este módulo

    resultados = state.get("resultados_api", [])
    plano = state.get("plano", {})
    varredura = state.get("varredura") or {}
    extra = ""
    if varredura:
        extra = (
            f"Varredura por nome: {varredura.get('consultados', 0)} cadastros consultados. "
            f"Sem resultado em: {', '.join(varredura.get('sem_resultado', [])) or 'nenhum'}.\n\n"
        )
    contexto = (
        f"Tema: {state.get('entidades', {}).get('tema')}\n"
        f"Plano do supervisor: {json.dumps(plano, ensure_ascii=False)}\n\n{extra}"
        f"FONTES:\n{bloco_fontes(resultados)}\n\n"
        f"TOTAIS CALCULADOS PELO CÓDIGO (exatos; use estes em vez de somar):\n{bloco_totais(totais_das_fontes(resultados))}\n\n"
        f"PEDIDOS PARECIDOS JÁ RESPONDIDOS (não são fontes citáveis):\n{formatar(state.get('precedentes', []), 200)}\n\n"
        "Escreva agora a resposta ao último pedido do cidadão."
    )
    tentativa = state.get("tentativas_redacao", 0) + 1
    av = state.get("avaliacao") or {}
    if tentativa > 1 and not av.get("aprovado", True):
        # Revisão pedida pelo juiz: mostra o rascunho anterior e o que está errado nele.
        novos = av.get("decisao") in ("buscar_mais_dados", "replanejar")
        contexto += (
            "\n\nREVISÃO OBRIGATÓRIA. O verificador reprovou o rascunho anterior"
            + (" e mandou buscar novos dados (já incluídos nas FONTES acima)" if novos else "") + ".\n"
            f"Problemas: {json.dumps(av.get('problemas', []), ensure_ascii=False)}\n"
            f"Como corrigir: {av.get('correcao', '')}\n"
            f"Rascunho anterior:\n<<<\n{state.get('rascunho', '')}\n>>>\n"
            "Reescreva a resposta inteira corrigindo esses pontos. Se um número não puder ser "
            "confirmado nas fontes, remova-o em vez de arriscar."
        )
    resposta = get_llm(temperature=0.2).invoke(
        [SystemMessage(PROMPT), *conversa_recente(state["messages"]), HumanMessage(contexto)]
    )
    texto = resposta.text.strip()  # .text junta os blocos de texto (Gemini devolve lista de blocos)
    # Só rascunho: a mensagem ao cidadão sai do nó `entregar`, depois do juiz.
    return {"rascunho": texto, "tentativas_redacao": tentativa}


def entregar(state: InformaState) -> dict:
    """Publica a resposta: rascunho aprovado + lista de fontes (gerada pelo código)."""
    texto = state.get("rascunho", "")
    av = state.get("avaliacao") or {}
    if not av.get("aprovado", True):
        # Esgotou as revisões: entrega, mas avisa o cidadão em vez de esconder a dúvida.
        problemas = "; ".join(av.get("problemas", [])[:3]) or "inconsistências nos dados"
        texto += (
            f"\n\n> **Atenção:** a verificação automática não conseguiu confirmar todos os pontos desta "
            f"resposta ({problemas}). Confira os valores nas fontes abaixo."
        )
    texto += _lista_fontes(state.get("resultados_api", []))
    return {"messages": [AIMessage(texto, name="informa")]}
