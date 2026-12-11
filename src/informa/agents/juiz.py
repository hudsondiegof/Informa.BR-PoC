"""Nó juiz: verifica o rascunho e COMANDA o ciclo até a entrega.

O juiz não só aprova/reprova: ele decide para onde o pedido volta.
  - entregar           → resposta vai ao cidadão;
  - reescrever         → redator refaz o texto com os mesmos dados (erro de redação, soma, citação);
  - buscar_mais_dados  → supervisor planeja consultas ADICIONAIS (faltou mês, órgão, endpoint),
                         mantendo o que já foi coletado;
  - replanejar         → supervisor refaz o plano do zero, descartando os dados (endpoint errado,
                         tema mal classificado, "fora do escopo" que na verdade está no Portal).

Camadas da verificação:
1. Determinística (sem LLM, não erra por opinião): citações [n] válidas; valores sem lastro nas
   fontes; totais recalculados pelo código a partir das fontes (soma errada = reprovação).
2. LLM com rubrica + decisão de rota.

O código tem a última palavra onde há certeza: citação inválida ou soma errada nunca são
entregues como aprovadas. Orçamento: JUIZ_MAX_CICLOS voltas no total e JUIZ_MAX_BUSCAS idas ao
supervisor; esgotado, entrega com aviso ao cidadão.
"""

from __future__ import annotations

import json
import os
import re
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from informa.agents.precedentes import formatar
from informa.agents.redator import bloco_fontes
from informa.agents.triagem import conversa_recente
from informa.llm import estruturado, invocar_estruturado
from informa.state import RESET, InformaState

Decisao = Literal["entregar", "reescrever", "buscar_mais_dados", "replanejar"]


class Avaliacao(BaseModel):
    """Saída estruturada do juiz."""

    fidelidade: int = Field(ge=1, le=5, description="5 = todo número e fato está nas fontes (somas corretas valem); 1 = há dado inventado.")
    cobertura: int = Field(ge=1, le=5, description="5 = responde exatamente o que o cidadão pediu, ou explica bem por que não dá.")
    clareza: int = Field(ge=1, le=5, description="5 = linguagem simples, direta, bem organizada.")
    problemas: list[str] = Field(default_factory=list, description="Problemas concretos e verificáveis. Vazio se não houver.")
    aprovado: bool = Field(description="true se pode ser enviado ao cidadão como está.")
    decisao: Decisao = Field("entregar", description="Próximo passo do ciclo (ver regras).")
    correcao: str = Field("", description="Ordem objetiva para quem vai agir: o redator (reescrever) ou o "
                          "supervisor (buscar_mais_dados/replanejar: qual dado, endpoint, período ou órgão).")


PROMPT = """Você é o verificador do Informa.BR e COMANDA o ciclo de resposta. Avalie o RASCUNHO de resposta
a um pedido de acesso à informação e decida o próximo passo. Seja rigoroso com fatos, tolerante com estilo.

Critérios:
1. Fidelidade (o mais importante): todo número, nome, data e fato precisa estar nas FONTES.
   Somas só valem se baterem com os TOTAIS CALCULADOS PELO CÓDIGO (que são exatos). Número tirado
   de PRECEDENTE é erro: precedentes só indicam onde o dado costuma estar.
   As fontes longas aparecem em TRECHO (campo `itens_fora_deste_trecho`). Os números do rascunho já
   foram conferidos pelo código contra os dados COMPLETOS (ver CHECAGENS AUTOMÁTICAS): não acuse de
   inventado um nome ou valor só porque ele não está no trecho; acuse quando contradiz o que está lá.
2. Citações: cada fato da API com [n] apontando para a fonte certa.
3. Cobertura: responde ao que foi pedido? Dados parciais (pode_haver_mais, só um mês de um ano)
   precisam ser ditos como parciais, nunca apresentados como total.
4. Nada de links, endpoints ou dados que não vieram das fontes ou dos precedentes.
5. Clareza: estilo só reprova se atrapalhar o entendimento.

Decisão (campo "decisao"):
- entregar: aprovado. Use também quando os dados já são o melhor possível e o rascunho diz isso com honestidade.
- reescrever: os DADOS bastam, o TEXTO está errado (número/soma divergente, citação, parcial como total,
  faltou mencionar algo que está nas fontes).
- buscar_mais_dados: o texto não tem como ficar certo com estas fontes, mas uma consulta ADICIONAL à API
  resolveria (outro mês, outro órgão, página seguinte, endpoint complementar, consulta que falhou por
  parâmetro corrigível). Em "correcao", diga ao supervisor exatamente o que consultar.
- replanejar: o caminho inteiro está errado (endpoint ou tema errado, pedido tratado como fora do escopo
  mas o Portal tem o dado, órgão/município trocado). Em "correcao", diga qual seria o caminho certo.
Não peça dados que a API não tem. Se uma ida ao supervisor já foi feita e não ajudou, prefira
reescrever pedindo que o texto explique a limitação.

aprovado=true só com decisao=entregar. Reprove se fidelidade < 4, cobertura < 3, citação inválida ou soma errada.
Em "problemas", aponte o trecho exato e o motivo.
"""

RE_CITACAO = re.compile(r"\[(\d+(?:\s*[,;–-]\s*\d+)*)\]")
# Números com pelo menos 4 dígitos ou com centavos: valores em R$, quantidades grandes.
RE_NUMERO_TEXTO = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+,\d{1,2}|\d{4,}")
RE_NUMERO_FONTE = re.compile(r"-?\d+(?:\.\d+)?")
RE_BR = re.compile(r"^-?\d{1,3}(?:\.\d{3})*(?:,\d+)?$|^-?\d+,\d+$")
# Campos que são identificadores, não grandezas: não faz sentido somá-los.
CAMPO_CODIGO = re.compile(r"codigo|cnpj|cpf|nis|^id$|Id$|ano|mes|numero|cep|ibge|siafi|siape|sequencial|data", re.I)
NOTA_MIN_FIDELIDADE = 4  # abaixo disso o código reprova, mesmo que o LLM tenha aprovado


def _env_int(nome: str, padrao: int) -> int:
    return int(os.getenv(nome, str(padrao)))


def max_ciclos() -> int:
    # JUIZ_MAX_REVISOES é o nome antigo; continua valendo se for o único definido.
    return _env_int("JUIZ_MAX_CICLOS", _env_int("JUIZ_MAX_REVISOES", 2))


def max_buscas() -> int:
    return _env_int("JUIZ_MAX_BUSCAS", 1)


def checar_citacoes(texto: str, n_fontes: int) -> list[str]:
    invalidas = set()
    for grupo in RE_CITACAO.findall(texto):
        for n in re.split(r"\s*[,;–-]\s*", grupo):
            if n.isdigit() and not (1 <= int(n) <= n_fontes):
                invalidas.add(int(n))
    if not invalidas:
        return []
    return [f"Citação inexistente: {sorted(invalidas)} (há {n_fontes} fonte(s))."]


def _decimal_br(s: str) -> Decimal | None:
    try:
        return Decimal(s.replace(".", "").replace(",", "."))
    except InvalidOperation:
        return None


def _valor_numerico(v) -> Decimal | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return Decimal(str(v))
    if isinstance(v, str) and RE_BR.match(v.strip()):
        return _decimal_br(v.strip())
    return None


def _br(d: Decimal) -> str:
    q = d.quantize(Decimal("0.01"))
    inteiro, _, cent = f"{abs(q):.2f}".partition(".")
    grupos = f"{int(inteiro):,}".replace(",", ".")
    return f"{'-' if q < 0 else ''}{grupos},{cent}"


def totais_das_fontes(resultados: list[dict]) -> list[dict]:
    """Soma, por fonte, cada campo numérico dos itens (aritmética exata, feita pelo código)."""
    totais = []
    for i, r in enumerate(resultados, 1):
        try:
            dados = json.loads(r.get("conteudo") or "").get("dados")
        except (ValueError, AttributeError):
            continue
        if not isinstance(dados, list) or len(dados) < 2:
            continue
        somas: dict[str, Decimal] = {}
        for item in dados:
            if not isinstance(item, dict):
                continue
            for campo, v in item.items():
                if CAMPO_CODIGO.search(campo):
                    continue
                d = _valor_numerico(v)
                if d is not None:
                    somas[campo] = somas.get(campo, Decimal(0)) + d
        for campo, soma in somas.items():
            totais.append({"fonte": i, "campo": campo, "itens": len(dados), "soma": soma})
    return totais


def bloco_totais(totais: list[dict]) -> str:
    if not totais:
        return "(nenhuma fonte com vários itens numéricos)"
    return "\n".join(f"[{t['fonte']}] soma de '{t['campo']}' nos {t['itens']} itens = R$ {_br(t['soma'])}" for t in totais[:40])


def max_chars_fonte() -> int:
    return _env_int("JUIZ_MAX_CHARS_FONTE", 3000)


def trecho_da_fonte(conteudo: str, limite: int) -> str:
    """Versão curta de um resultado para o LLM do juiz: cabeçalho inteiro e só os primeiros itens.

    Os números do rascunho são conferidos pelo código contra o conteúdo COMPLETO; o LLM precisa
    das fontes para julgar cobertura, citação e coerência, e um trecho basta para isso. Sem este
    corte, o juiz pagava de novo por todos os dados que o redator já tinha recebido.
    """
    if len(conteudo) <= limite:
        return conteudo
    try:
        res = json.loads(conteudo)
    except ValueError:
        return conteudo[:limite] + " [trecho]"
    dados = res.get("dados") if isinstance(res, dict) else None
    if not isinstance(dados, list) or len(dados) < 2:
        return conteudo[:limite] + " [trecho]"
    base = {k: v for k, v in res.items() if k != "dados"}
    usados, itens = len(json.dumps(base, ensure_ascii=False, default=str)), []
    for item in dados:
        usados += len(json.dumps(item, ensure_ascii=False, default=str, separators=(",", ":"))) + 1
        if usados > limite and itens:
            break
        itens.append(item)
    base["dados"] = itens
    base["itens_fora_deste_trecho"] = len(dados) - len(itens)
    return json.dumps(base, ensure_ascii=False, default=str, separators=(",", ":"))


def fontes_para_juiz(resultados: list[dict]) -> str:
    limite = max_chars_fonte()
    return bloco_fontes([{**r, "conteudo": trecho_da_fonte(r.get("conteudo") or "", limite)} for r in resultados])


def numeros_sem_lastro(texto: str, fontes: str, extras: set[Decimal] | None = None) -> list[str]:
    """Valores do rascunho que não aparecem em nenhuma fonte (anos e datas são ignorados)."""
    corpo = RE_CITACAO.sub(" ", texto.split("**Fontes")[0])
    corpo = re.sub(r"\d{2}/\d{2}/\d{4}|\d{2}/\d{4}", " ", corpo)  # datas
    corpo = re.sub(r"\bprotocolo\s*\d+", " ", corpo, flags=re.I)
    corpo = re.sub(r"https?://\S+", " ", corpo)
    # A API do Portal mistura formatos: números JSON (150405463.42) e textos já formatados
    # no padrão brasileiro ("226.124.995.012,36"), além de códigos e CNPJs. Aceita os três.
    conhecidos = {e.normalize() for e in (extras or set())}
    for m in RE_NUMERO_FONTE.findall(fontes):
        try:
            conhecidos.add(Decimal(m).normalize())
        except InvalidOperation:
            pass
    for m in RE_NUMERO_TEXTO.findall(fontes):
        v = _decimal_br(m)
        if v is not None:
            conhecidos.add(v.normalize())
    # Valor escrito sem centavos ("R$ 1.234.568") pode ser o arredondamento de um valor das fontes:
    # é o que se espera num texto para o cidadão, não um erro. Com centavos, tem de ser exato.
    arredondados = {k.to_integral_value(rounding=r) for k in conhecidos for r in (ROUND_HALF_UP, ROUND_FLOOR)}
    faltando = []
    for bruto in RE_NUMERO_TEXTO.findall(corpo):
        valor = _decimal_br(bruto)
        if valor is None or (valor == valor.to_integral() and 1900 <= valor <= 2100):
            continue  # ano
        if bruto in fontes:
            continue  # aparece literalmente (código, CNPJ parcial, valor já formatado)
        if valor.normalize() in conhecidos or ("," not in bruto and valor in arredondados):
            continue
        if bruto not in faltando:
            faltando.append(bruto)
    return faltando


def somas_erradas(sem_lastro: list[str], totais: list[dict]) -> list[str]:
    """Valor do texto que fica a menos de 0,5% de um total exato, mas não é igual: soma errada."""
    erros = []
    for bruto in sem_lastro:
        v = _decimal_br(bruto)
        if v is None or v == 0:
            continue
        for t in totais:
            s = t["soma"]
            if s and abs(v - s) / abs(s) < Decimal("0.005"):
                erros.append(
                    f"Soma errada: o texto diz {bruto}, mas a soma de '{t['campo']}' na fonte [{t['fonte']}] "
                    f"é {_br(s)}. Use o valor exato."
                )
                break
    return erros


def juiz(state: InformaState) -> dict:
    rascunho = state.get("rascunho", "")
    resultados = state.get("resultados_api", [])
    tema = state.get("entidades", {}).get("tema")
    ciclo = state.get("ciclos_juiz", 0) + 1
    buscas = state.get("buscas_juiz", 0)

    if os.getenv("JUIZ_ATIVO", "1") == "0" or tema == "conversa":
        return {"avaliacao": {"aprovado": True, "pulado": True, "problemas": [], "decisao": "entregar"},
                "ciclos_juiz": ciclo}

    fontes = bloco_fontes(resultados)
    totais = totais_das_fontes(resultados)
    # Números que o próprio cidadão escreveu ou que a triagem resolveu (código IBGE, CPF) também têm lastro.
    pedido = " ".join(m.text for m in state["messages"] if isinstance(m, HumanMessage))
    lastro = f"{fontes}\n{pedido}\n{json.dumps(state.get('entidades', {}), ensure_ascii=False)}"
    sem_lastro = numeros_sem_lastro(rascunho, lastro, {t["soma"] for t in totais})
    problemas_fixos = checar_citacoes(rascunho, len(resultados)) + somas_erradas(sem_lastro, totais)

    automaticas = "\n".join(problemas_fixos) or "nenhum problema de citação ou soma"
    if sem_lastro:
        automaticas += (
            f"\nValores do rascunho que NÃO aparecem nas fontes nem nos totais: {', '.join(sem_lastro[:15])}. "
            "Podem ser médias/percentuais corretos ou dados inventados: confira."
        )
    orcamento = (
        f"Esta é a verificação nº {ciclo} de no máximo {max_ciclos() + 1}. "
        f"Idas ao supervisor já feitas: {buscas} de {max_buscas()}."
    )
    contexto = (
        f"PLANO EXECUTADO: {json.dumps(state.get('plano', {}), ensure_ascii=False)}\n\n"
        f"FONTES (resultados da API; nas longas, só os primeiros itens — ver `itens_fora_deste_trecho`):\n"
        f"{fontes_para_juiz(resultados)}\n\n"
        f"TOTAIS CALCULADOS PELO CÓDIGO (exatos):\n{bloco_totais(totais)}\n\n"
        f"PRECEDENTES (só podem indicar onde o dado está):\n{formatar(state.get('precedentes', []), 200)}\n\n"
        f"CHECAGENS AUTOMÁTICAS:\n{automaticas}\n\n{orcamento}\n\n"
        f"RASCUNHO A AVALIAR:\n<<<\n{rascunho}\n>>>"
    )
    erro_llm = ""
    try:
        llm = estruturado(Avaliacao, provider=os.getenv("JUIZ_PROVIDER") or None, model=os.getenv("JUIZ_MODEL") or None)
        av: Avaliacao = invocar_estruturado(
            llm, [SystemMessage(PROMPT), *conversa_recente(state["messages"]), HumanMessage(contexto)]
        )
    except Exception as e:  # cota esgotada, rede, saída vazia: não derruba o pedido
        # Sem o LLM, valem só as checagens do código; a resposta sai com aviso (aprovado=False).
        erro_llm = f"{e.__class__.__name__}: {str(e)[:200]}"
        av = Avaliacao(
            fidelidade=1, cobertura=1, clareza=1, aprovado=False,
            decisao="reescrever" if problemas_fixos else "entregar",
            problemas=["verificação por LLM indisponível nesta resposta"],
        )

    decisao = av.decisao
    # O código garante a regra do prompt "reprove se fidelidade < 4": o LLM às vezes aprova com nota baixa.
    if av.aprovado and av.fidelidade < NOTA_MIN_FIDELIDADE:
        problemas_fixos = problemas_fixos + [
            f"Aprovado com fidelidade {av.fidelidade} (mínimo {NOTA_MIN_FIDELIDADE}): confira os valores nas fontes."
        ]
    aprovado = av.aprovado and decisao == "entregar" and not problemas_fixos
    # Reprovou (ou o código achou erro), mas mandou entregar: corrige o texto. Sem LLM e sem erro do
    # código, entrega já com aviso em vez de gastar ciclos.
    if not aprovado and decisao == "entregar" and not erro_llm:
        decisao = "reescrever"
    if aprovado:
        decisao = "entregar"
    motivo_override = ""
    if decisao in ("buscar_mais_dados", "replanejar") and buscas >= max_buscas():
        decisao, motivo_override = "reescrever", "limite de buscas atingido"
    if decisao != "entregar" and ciclo > max_ciclos():
        decisao, motivo_override = "entregar", "limite de ciclos atingido"

    resultado = av.model_dump()
    resultado.update(
        problemas=problemas_fixos + av.problemas,
        aprovado=aprovado,
        decisao=decisao,
        decisao_llm=av.decisao,
        numeros_sem_lastro=sem_lastro,
        ciclo=ciclo,
        tentativa=state.get("tentativas_redacao", 1),
    )
    if motivo_override:
        resultado["override"] = motivo_override
    if erro_llm:
        # Notas não foram dadas: None em vez do 1 do objeto substituto, para não distorcer as médias do artigo.
        resultado.update(fidelidade=None, cobertura=None, clareza=None, erro_llm=erro_llm)

    saida: dict = {"avaliacao": resultado, "ciclos_juiz": ciclo,
                   "historico_juiz": [{"ciclo": ciclo, "decisao": decisao, "problemas": resultado["problemas"][:5]}]}
    if decisao in ("buscar_mais_dados", "replanejar"):
        saida["buscas_juiz"] = buscas + 1
        saida["ordem_juiz"] = {"decisao": decisao, "instrucao": av.correcao, "problemas": resultado["problemas"]}
        if decisao == "replanejar":
            saida["resultados_api"] = RESET
            saida["varredura"] = {}
    return saida


def apos_juiz(state: InformaState) -> str:
    decisao = (state.get("avaliacao") or {}).get("decisao", "entregar")
    return {"reescrever": "redator", "buscar_mais_dados": "supervisor", "replanejar": "supervisor"}.get(decisao, "entregar")
