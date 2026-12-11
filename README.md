# Informa.BR PoC

Sistema multiagente (LangGraph) que recebe um pedido de acesso à informação (LAI) em texto livre,
consulta a API do Portal da Transparência e devolve uma resposta em linguagem simples, citando as fontes.

A proposta de pesquisa (motivação, questões, trabalhos relacionados, ambiente, tipos de agentes, medidas
de desempenho, PEAS, dados, raciocínio, modelagem Tropos, arquitetura e ferramenta) está em [Proposta de pesquisa e modelagem](#proposta-de-pesquisa-e-modelagem).

```
triagem → precedentes (RAG) → supervisor → especialistas e/ou busca_nome (em paralelo via Send) → redator → juiz → (redator | supervisor | entregar) → END
```

| Nó | O que faz |
|---|---|
| `triagem` | Saída estruturada (`Entidades`): tema, órgão, CPF/CNPJ, NIS, período, município, programa. Resolve órgão → código SIAFI/SIAPE pela API e município → código IBGE pela tabela local. Zera os resultados do turno anterior. |
| `precedentes` | RAG sem LLM: busca por BM25 os 4 pedidos LAI mais parecidos já respondidos pela administração federal (base da CGU, só os respondidos com orientação para transparência ativa ou que citam o Portal). O supervisor e os especialistas usam como pista de onde o dado está; o redator mostra o protocolo e o link indicado. Nunca é fonte de números. `RAG_ATIVO=0` desliga. |
| `supervisor` | Saída estruturada (`Plano`): quais especialistas acionar e com que instrução. Pedido fora do escopo → plano vazio. |
| `despesas`, `compras`, `transferencias`, `pessoal`, `beneficios`, `sancoes` | Agentes ReAct (`langchain.agents.create_agent`). Cada um tem a tool `consultar_<grupo>` com `endpoint` como enum dos endpoints do seu grupo, mais `buscar_orgao` e `buscar_codigo_ibge`. |
| `busca_nome` | Sem LLM. Quando o cidadão digita só um nome, CPF ou CNPJ (tema `pessoa_ou_empresa`), procura em paralelo em todos os cadastros que aceitam esse filtro (CEIS, CNEP, CEPIM, CEAF, leniência, PEP, emendas, renúncias, recursos recebidos; por documento: pessoa física/jurídica, contratos, viagens, servidores). Só os cadastros com resultado viram fonte; os outros vão para `varredura.sem_resultado`. |
| `redator` | Conduz a conversa: responde primeiro, aponta homônimos, pergunta o dado que falta e termina com "Posso também:" (próximos passos). Escreve usando **apenas** `resultados_api`, cita com `[n]`; a lista de fontes (URL de cada chamada) é anexada pelo código, não pelo LLM. |
| `juiz` | Verifica o rascunho e **comanda o ciclo**. Checagens sem LLM: citações `[n]` válidas, valores sem lastro e **totais recalculados pelo código** (soma que difere menos de 0,5% de um total exato = reprovação automática). Rubrica por LLM (fidelidade, cobertura, clareza) + decisão de rota: `entregar`; `reescrever` (redator); `buscar_mais_dados` (supervisor planeja só o que falta, mantendo os dados); `replanejar` (supervisor recomeça, sem os atalhos da triagem, ex.: um falso "fora do escopo"). O código prevalece sobre o LLM onde há certeza. Orçamento: `JUIZ_MAX_CICLOS` (2) e `JUIZ_MAX_BUSCAS` (1); esgotado, entrega com aviso. Trilha em `historico_juiz`. `JUIZ_PROVIDER`/`JUIZ_MODEL` trocam o modelo; `JUIZ_ATIVO=0` desliga. |
| `entregar` | Publica a mensagem: rascunho aprovado + lista de fontes. Se as revisões se esgotarem, entrega com um aviso visível ao cidadão. |

Estado: `messages`, `entidades`, `plano`, `resultados_api`, `rascunho`, `precedentes`, `varredura`, `avaliacao`, `tentativas_redacao`, `ciclos_juiz`, `buscas_juiz`, `ordem_juiz`, `historico_juiz`.

## Estrutura

```
langgraph.json                 grafo "informa"
scripts/gerar_catalogo.py      OpenAPI oficial → src/informa/catalogo.json (109 endpoints)
scripts/testar_endpoints.py    sonda os 109 endpoints com sua chave (detecta 403)
scripts/rodar_consultas.py     roda tests/consultas.jsonl e salva relatório para o artigo
scripts/construir_precedentes.py  CSV de Pedidos da CGU → src/informa/data/precedentes_lai.jsonl.gz
src/informa/
  graph.py  state.py  llm.py  portal_client.py  tools.py  catalogo.py
  agents/   triagem.py  supervisor.py  especialistas.py  redator.py
  catalogo.json                gerado do /v3/api-docs (17/11/2026)
  data/municipios_ibge.csv     5.571 municípios (API de localidades do IBGE)
tests/                         pytest (LLM e API falsos) + consultas.jsonl (50 pedidos)
```

### Decisões de implementação
- **Uma tool por especialista, não 109.** O catálogo é gerado do OpenAPI, então parâmetros obrigatórios,
  descrições e formatos vêm da fonte oficial. A tool valida nomes e obrigatórios **antes** de chamar a API
  e devolve o erro ao agente para ele se corrigir.
- **Paginação interna**: o agente escolhe `max_paginas` (1–5), limitado por `PORTAL_MAX_PAGINAS`.
  A resposta informa `pode_haver_mais` e o redator avisa quando o dado é parcial.
- **Rate limit compartilhado** entre threads (`PORTAL_RATE_LIMIT_POR_MIN`, padrão 90), com retentativa em 429/5xx.
- **Erros não quebram o grafo**: 401/403/400, timeout, página inválida e resposta que não é JSON viram
  um resultado com `erro` legível. Se o LLM de um especialista falhar (cota esgotada, rede), ele registra a
  falha como fonte "(falhou)" e os outros seguem. Se o LLM do juiz falhar, valem só as checagens do código
  e a resposta sai com aviso.
- **Limites do prompt garantidos pelo código**: no máximo `SUPERVISOR_MAX_ESPECIALISTAS` (3) especialistas
  por plano e `ESPECIALISTA_MAX_CHAMADAS` (6) chamadas de tool por especialista (`ToolCallLimitMiddleware`).
  O juiz reprova quando a fidelidade é menor que 4, mesmo que o LLM tenha aprovado.
- **Arredondamento aceito**: valor sem centavos que é o arredondamento de um valor das fontes
  ("R$ 1.234.568" para 1.234.567,89) não conta como número sem lastro; com centavos, tem de ser exato.
- **Economia de tokens, medida** (`scripts/medir_tokens.py`): o catálogo vai no prompt do especialista sem o
  texto repetido do OpenAPI, e os 29 endpoints de benefícios viram 5 linhas com uma legenda; o JSON da API
  perde campos vazios, e objetos repetidos (o mesmo órgão em cada item) aparecem uma vez só
  (`comum_a_todos_os_itens`), com teto de `PORTAL_MAX_CHARS_RESULTADO` (8 mil caracteres); o LLM do juiz lê
  um trecho de cada fonte (`JUIZ_MAX_CHARS_FONTE`), enquanto as checagens do código usam os dados completos.
  Nos três pedidos de exemplo, a entrada caiu de 24,7/49,6/115,8 mil para 23,6/35,4/89,3 mil tokens.
- **Saída estruturada vazia** (o modelo respondeu em texto) é repetida uma vez e depois vira erro claro.
- **Saída estruturada por function calling**, que funciona nos três providers.
- **LLM padrão: Google `gemini-3.5-flash-lite`** (`LLM_PROVIDER=gemini`). Também há `openai` (`gpt-5-mini`)
  e `maritaca` (Sabiá); troque só o `.env` para comparar (a QP2 compara Sabiá e GPT).
- **Gemini usa `langchain-google-genai`, não o endpoint compatível com OpenAI.** O Gemini 3 exige que a
  `thought_signature` de cada chamada de tool volte na mensagem seguinte; o `ChatOpenAI` descarta esse
  campo e a API responde 400 na segunda volta do agente.
- **Temperatura**: modelos `gpt-5*`, `o*` e `gemini-3*` ficam na temperatura padrão (os da OpenAI não
  aceitam outra; o Google recomenda 1.0 no Gemini 3). Os demais usam 0.

## Como rodar

```bash
cp .env.example .env    # preencha PORTAL_API_KEY e a chave do LLM (GEMINI_API_KEY por padrão)
python -m venv .venv
.venv/Scripts/activate  # Windows (Linux/macOS: source .venv/bin/activate)
pip install -e ".[dev]"
```

1. Testes offline: `pytest`
2. Sondar endpoints (precisa só da `PORTAL_API_KEY`): `python scripts/testar_endpoints.py`
3. Studio: `langgraph dev` → abre o LangSmith Studio apontando para `http://localhost:2024`
4. Chat do cidadão: `npx create-agent-chat-app` (ou clone `langchain-ai/agent-chat-ui`), URL
   `http://localhost:2024`, graph id `informa`
5. Bateria de testes: `python scripts/rodar_consultas.py`. Grava os tokens de cada consulta (custo) e para
   sozinha após `PARAR_APOS_ERROS` (3) exceções seguidas, o que costuma indicar cota do LLM esgotada.
   Resumo para o artigo: `python scripts/resumir_execucao.py`
6. Tokens sem gastar créditos: `python scripts/medir_tokens.py`. Roda o grafo com a API real e o LLM
   roteirizado e conta a entrada de cada chamada pelo `countTokens` do Gemini (gratuito). Não mede saída
   nem raciocínio.

> No Windows, se o projeto ficar num caminho muito longo, a instalação pode falhar ao carregar DLLs
> ("nome do arquivo muito grande"). Use uma pasta curta ou crie o venv fora dela.

## Pendências
- ~~Sondar endpoints~~ (17/11/2026): **nenhum 403**; 93 responderam 200 e 16 deram 400 só por causa dos
  valores de exemplo ou de "filtros mínimos" que o OpenAPI não marca como obrigatórios (ex.: `licitacoes`
  e `convenios` exigem período de até 1 mês; `despesas/por-orgao` exige ano + mais um filtro).
- Confirmar o rate limit real da API.
- ~~RAG de pedidos LAI~~ (23/11/2026; ampliado em 06/12/2026): 26.803 precedentes de 2024 a 2026
  (2024: 8.269; 2025: 10.528; 2026: 8.006), dos quais 2.859 citam o Portal. Cada ano de idade tira 5% da
  pontuação (`RAG_PESO_RECENCIA`), porque telas e programas do Portal mudam. Nas 50 consultas de teste, a
  ampliação levou as consultas com precedente de 49 para 50 e as que recebem precedente do especialista
  esperado de 19 para 24; nenhuma consulta de teste tem cópia na base (maior Jaccard: 0,36). Para atualizar,
  baixe o arquivo "Pedidos" em https://buscalai.cgu.gov.br/DownloadDados/DownloadDados e rode
  `python scripts/construir_precedentes.py --acrescentar <Pedidos.csv>` (sem `--acrescentar`, a base é
  refeita só com os CSVs informados).
- ~~Verificador (LLM-as-a-judge)~~ (23/11/2026): nó `juiz`. O relatório de `rodar_consultas.py` grava as notas e o nº de revisões.

---

## Proposta de pesquisa e modelagem

Esta seção segue a apresentação *SMA_LAI_LLM* (slides).

### 1. Título

**Sistema Multiagente para Atendimento Automatizado de Pedidos da Lei de Acesso à Informação: Uma Abordagem com RAG e LLM-as-a-Judge**

Autores: Hudson Diego Ferreira de Oliveira, Gabriel Martins Silva e Louis Brommelstroet.

### 2. Motivação e problema

**Motivação**
- Ampliar e facilitar o acesso dos cidadãos às informações públicas.
- Explorar o potencial de sistemas multiagentes baseados em LLMs na automação de serviços públicos.

**Problema**
- O Portal da Transparência disponibiliza diversas informações por meio da transparência ativa
  (Lei nº 12.527/2011, art. 8º), inclusive por uma API com 109 endpoints.
- O Informa BR indica onde essas informações podem ser encontradas, mas não realiza diretamente as
  consultas.
- Pedidos de acesso à informação demandam atendimento humano mesmo quando os dados solicitados já
  estão disponíveis publicamente.

**Desafio:** automatizar o atendimento de pedidos da LAI referentes a informações já disponibilizadas
por meio da transparência ativa, minimizando a necessidade de intervenção humana.

### 3. Questões de pesquisa

- **QP1. Eficácia da arquitetura multiagente.** Em que medida um sistema multiagente, utilizando RAG e
  LLM-as-a-Judge, é capaz de automatizar o atendimento de pedidos da Lei de Acesso à Informação (LAI)
  com base em dados de transparência ativa, reduzindo a necessidade de intervenção humana?
- **QP2. Desempenho de LLMs nacionais.** Como o desempenho do Sabiá (Maritaca AI), LLM nacional com
  treinamento em dados e contextos brasileiros, se compara ao do GPT (OpenAI), LLM internacional de
  propósito geral, no atendimento automatizado de pedidos da LAI por meio de uma arquitetura
  multiagente?

### 4. Contribuição científica esperada

1. Proposição e avaliação experimental de uma arquitetura multiagente que integra RAG, consultas a APIs
   governamentais e LLM-as-a-Judge para o atendimento automatizado de pedidos da LAI.
2. Produção de evidências empíricas sobre a viabilidade da automação de pedidos relacionados à
   transparência ativa.
3. Avaliação da confiabilidade do LLM-as-a-Judge mediante comparação com avaliações realizadas por
   especialistas humanos.
4. Análise comparativa entre um LLM nacional especializado no contexto brasileiro (Sabiá S5) e um LLM
   de propósito geral (GPT), aplicado à transparência pública.

### 5. Artigos publicados relacionados

| Trabalho | Contribuição |
|---|---|
| **Baron e Kejriwal (2026)**, *An AI-Orchestrated Architecture for Responding to FOIA Requests* | Proposição de uma arquitetura orquestrada por IA para processamento de pedidos da FOIA, com cinco etapas e supervisão humana. |
| **Vieira e Ferreira (2026)**, *ChatMPU: Desenvolvimento e avaliação de um chatbot agêntico multimodelo baseado em RAG* | Sistema multiagente com RAG, ferramentas de busca externa e modelos Sabiá para atendimento ao cidadão no MPU. |
| **Papageorgiou et al. (2025)**, *Evaluating Faithfulness in Agentic RAG Systems for e-Governance Applications Using LLM-Based Judging Frameworks* | Avaliação de alucinações, redundância e fidelidade às fontes em arquiteturas de RAG agêntico utilizando LLMs como juízes. |

Base teórica dos componentes: ReAct (Yao et al., 2023), RAG (Lewis et al., 2020), LLM-as-a-Judge
(Zheng et al., 2023), Sabiá (Pires et al., 2023).

### 6. Impacto na sociedade

- **Democratização do acesso à informação:** facilitar o acesso aos dados públicos por meio de
  consultas em linguagem natural, sem exigir conhecimentos técnicos do cidadão.
- **Agilidade no atendimento:** reduzir o tempo de resposta às solicitações de acesso à informação.
- **Eficiência administrativa:** reduzir a carga de trabalho dos servidores públicos, permitindo sua
  dedicação a demandas de maior complexidade.
- **Soberania tecnológica:** investigar a viabilidade da utilização de modelos de linguagem nacionais
  em serviços públicos, com potencial para reduzir a dependência de tecnologias estrangeiras.

Salvaguardas implementadas: toda resposta cita a URL de cada consulta; o juiz bloqueia somas
divergentes e citações inexistentes; respostas não confirmadas são entregues com aviso explícito;
CPF, e-mail e telefone são mascarados na base de precedentes. O sistema não substitui o pedido formal
via Fala.BR quando o dado não está em transparência ativa.

### 7. Pré-projeto de agentes

#### 7.1 Tipo de ambiente

| Propriedade | Classificação | Justificativa |
|---|---|---|
| Observabilidade | **Parcialmente observável** | O sistema vê apenas o texto do pedido e as páginas que a API devolve. Não vê a base inteira nem a intenção real do cidadão. |
| Determinismo | **Não determinístico** | A mesma consulta pode gerar planos e textos diferentes. A API às vezes falha e os dados mudam. |
| Episódico ou sequencial | **Sequencial** | Dentro de um pedido, cada etapa depende da anterior: triagem, plano, consultas, redação, juiz e um possível novo ciclo. |
| Estático ou dinâmico | **Estático durante a resposta e dinâmico entre pedidos** | Os dados não mudam enquanto o sistema delibera, mas o Portal é atualizado com frequência. A mesma pergunta pode ter outra resposta no mês seguinte. |
| Discreto ou contínuo | **Discreto** | Percepções em texto e JSON, ações finitas e execução em passos. |

#### 7.2 Tipos de agentes

| Tipo | Componentes | Justificativa |
|---|---|---|
| **Reflexivo simples** (Russell e Norvig) | Precedentes (RAG), `busca_nome`, checagens do juiz, Entregar | Funcionam por regra fixa: cada entrada gera sempre a mesma saída, sem memória (consulta BM25, varredura nos cadastros, regex de citações e somas, anexar as fontes). |
| **Reflexivo com estado** (Russell e Norvig) | Triagem, Redator | Uma única chamada ao LLM, que leva em conta o histórico da conversa e o estado compartilhado (entidades já extraídas, resultados das consultas, rascunho anterior). Não planejam. |
| **Orientado a objetivo** (Wooldridge) | Supervisor, 6 especialistas ReAct | Têm um objetivo, que é obter os dados do pedido, e escolhem as ações para chegar lá: o supervisor monta o plano de chamadas e cada especialista decide quais tools chamar e em que ordem. |
| **Orientado a utilidade** (Wooldridge) | Juiz orquestrador | Dá notas de fidelidade, cobertura e clareza e escolhe a ação que mais melhora a resposta dentro do orçamento: entregar, reescrever, buscar mais dados ou replanejar. |

#### 7.3 Medidas de desempenho

- **Compreensão:** acerto do tema na triagem.
- **Recuperação:** taxa de sucesso da API e adequação do endpoint escolhido.
- **Fidelidade:** números e citações com lastro nas fontes.
- **Qualidade segundo o juiz LLM:** notas de fidelidade, cobertura e clareza.
- **Qualidade segundo especialistas humanos:** rubrica de 1 a 5 com avaliação cega e concordância
  entre avaliadores e entre juiz e humanos.
- **Eficiência:** latência e custo por consulta.

**Resultados preliminares** (não fazem parte da apresentação). Duas rodadas das 50 consultas de
teste com `gemini-3.5-flash-lite`, em 23/11/2026, antes do juiz orquestrador e do recálculo de totais:

| Métrica | 1ª rodada | 2ª rodada |
|---|---|---|
| Execuções sem exceção | 50/50 | 50/50 |
| Acerto do tema (triagem) | 49/50 (98%) | 48/50 (96%) |
| Chamadas à API com erro | 8/126 (6%) | 3/105 (3%) |
| Consultas com ao menos um precedente | 49/50 | 50/50 |
| Aprovação de primeira pelo juiz | 48/50 | 46/50 |
| Latência por consulta (mediana / máximo) | 11 s / 49 s | 10 s / 68 s |

As notas médias do juiz foram 5,00 em todos os critérios, o que indica leniência do juiz LLM: o
total pago do Ministério da Saúde em 2024, recalculado pela API, divergiu da resposta em R$ 0,40 a
R$ 1,00, e a resposta foi aprovada mesmo assim. Isso motivou as checagens determinísticas do juiz e
reforça a necessidade da avaliação por especialistas humanos.

#### 7.4 Tabela PEAS

| Agente | Medida de desempenho | Ambiente | Atuadores | Sensores |
|---|---|---|---|---|
| **Triagem** | Acerto do tema; entidades extraídas corretamente (órgão, CPF/CNPJ, período, município, programa); códigos SIAFI/SIAPE e IBGE resolvidos | Texto livre do cidadão, histórico da conversa, cadastro de órgãos da API e tabela local de municípios do IBGE | Entidades estruturadas no estado (tema, órgão e códigos, documento, período, município, programa); limpeza dos resultados do turno anterior | Mensagens da conversa e respostas das buscas de órgão e de município |
| **Precedentes (RAG)** | Precedente recuperado parecido com o pedido; protocolo e link úteis para localizar o dado; nenhum número usado como fonte | Base de 26.803 pedidos LAI respondidos (CGU, 2024 a 2026), indexada por BM25 | Lista dos 4 precedentes mais parecidos no estado, com protocolo, órgão e link indicado | Texto do pedido e entidades da triagem |
| **Supervisor** | Plano que cobre o pedido com o menor número de chamadas; adequação dos endpoints escolhidos | Estado compartilhado: entidades da triagem, precedentes, ordem do juiz | Plano de chamadas: quais especialistas acionar e com quais parâmetros | Entidades extraídas, precedentes recuperados, plano anterior e ordem do juiz |
| **Especialistas ReAct** (6: despesas, compras, transferências, pessoal, benefícios, sanções) | Taxa de sucesso das chamadas; dados relevantes recuperados; poucas chamadas inúteis | API do Portal (endpoints do seu grupo), limite de requisições, paginação | Chamadas às tools, com escolha de endpoint, parâmetros e página | Tarefa recebida do supervisor e respostas da API (JSON e erros) |
| **Redator** | Fidelidade às fontes; cobertura de todas as partes do pedido; ressalva quando o dado é parcial; linguagem simples | Estado compartilhado: pedido, resultados da API, precedentes, ordem de reescrita do juiz | Rascunho da resposta com citações `[n]`, ressalvas, homônimos apontados e sugestões de próximos passos ("Posso também:") | Mensagens do cidadão, resultados numerados da API, precedentes e problemas apontados pelo juiz |
| **Juiz orquestrador** | Concordância com o especialista humano; erros pegos antes da entrega; poucos ciclos | Rascunho, fontes, totais calculados, plano executado, orçamento restante | Decisão entre entregar, reescrever, buscar mais dados e replanejar, mais a ordem de correção | Rascunho do redator, resultados da API, checagens do código (citações e somas) |
| **Entregar** | Resposta publicada com todas as fontes; aviso visível quando o juiz não aprovou dentro do orçamento | Estado final: rascunho aprovado, resultados da API, avaliação do juiz | Mensagem final ao cidadão com a lista de fontes (URL de cada chamada) anexada pelo código | Rascunho, resultados da API e decisão do juiz |

#### 7.5 Tipos de dados

| Tipo | Fonte | Uso no sistema |
|---|---|---|
| Real, de base pública | API do Portal da Transparência (CGU), com 109 endpoints e dados federais atualizados periodicamente | Fonte de todos os fatos e números das respostas |
| Real, de base pública | Pedidos de acesso à informação já respondidos, publicados pela CGU (26.803 precedentes, 2024 a 2026) | RAG: indica onde a informação costuma estar; nunca é citado como fonte de números |
| Real, de base pública | Tabela de municípios do IBGE (nome → código IBGE) | Triagem: converte o município do pedido no código que a API exige |
| Real, de base pública | Especificação OpenAPI do Portal (`/v3/api-docs`) | Catálogo de endpoints e parâmetros usado pelos especialistas |

Os testes usam dados sintéticos: as 50 consultas de `tests/consultas.jsonl`, elaboradas pelos autores
a partir de pedidos reais, e LLM e API simulados nos testes automatizados.

#### 7.6 Raciocínio dos agentes

A arquitetura utiliza uma abordagem **híbrida**, combinando raciocínio baseado em LLMs, planejamento
de ações e regras determinísticas de controle.

| Tipo de raciocínio | Aplicação no projeto |
|---|---|
| **Subsimbólico** (baseado em LLMs) | Interpretação de pedidos, geração e avaliação de respostas por LLMs. |
| **Reativo** | Regras de encaminhamento, tratamento de erros e controle do fluxo de execução. |
| **Simbólico** | Regras explícitas de validação, restrições e condições de execução. |
| **Planejamento** (*planning*) | Decomposição de tarefas, seleção de ferramentas e execução sequencial de consultas. |

### 8. Modelagem com Tropos

A modelagem é orientada a metas, segundo i*/Tropos (Bresciani et al., 2004). Os diagramas abaixo
estão em Mermaid, como aproximação textual. A versão oficial deve reproduzir os mesmos atores, metas
e dependências no piStar (v2.1.0).

#### 8.1 Requisitos iniciais (sem o sistema)

| Ator | Metas | Metas flexíveis (softgoals) |
|---|---|---|
| Cidadão | Obter informação pública | Resposta rápida; linguagem compreensível; informação confiável |
| Órgão público (SIC) | Responder pedidos no prazo legal (20 dias, prorrogáveis por 10) | Reduzir a carga de pedidos repetitivos |
| CGU | Garantir o cumprimento da LAI | Transparência ativa efetiva |
| Portal da Transparência | Publicar dados federais | Dados atualizados |

Dependências:
- Cidadão → Órgão: *pedido respondido*.
- Órgão → Portal: *dado publicado*, quando a resposta é uma orientação.
- CGU → Órgão: *cumprimento da LAI*.

```mermaid
flowchart LR
  C((Cidadão)) -- "pedido respondido" --> O((Órgão / SIC))
  O -- "dado publicado" --> P((Portal da Transparência))
  G((CGU)) -- "cumprimento da LAI" --> O
```

#### 8.2 Requisitos finais (com o sistema)

O ator **Informa.BR** é introduzido e assume parte das dependências:
- Cidadão → Informa.BR: *resposta com fontes* (meta); *confiável* e *rápida* (softgoals).
- Informa.BR → API do Portal: *dados consultados*.
- Informa.BR → Base CGU (Fala.BR): *precedentes*.
- Informa.BR → Provedor de LLM: *inferência*.
- Cidadão → Órgão: *pedido formal*, apenas quando o dado não está em transparência ativa. Nesse caso,
  o sistema orienta o cidadão a usar o Fala.BR.

```mermaid
flowchart LR
  C((Cidadão)) -- "resposta com fontes" --> I((Informa.BR))
  I -- "dados consultados" --> P((API do Portal))
  I -- "precedentes" --> G((Base CGU / Fala.BR))
  I -- "inferência" --> L((Provedor de LLM))
  C -. "pedido formal (fora da API)" .-> O((Órgão / SIC))
```

#### 8.3 Design arquitetural

O ator Informa.BR é decomposto em subatores (agentes), cada um responsável por uma submeta:

| Subator | Meta delegada | Depende de |
|---|---|---|
| Triagem | Pedido interpretado | Cidadão (mensagem) |
| Precedentes | Casos semelhantes recuperados | Base CGU |
| Supervisor | Plano de consultas | Triagem (entidades), Precedentes, Juiz (ordens) |
| Especialistas (×6) e `busca_nome` | Dados obtidos | Supervisor (tarefa), API do Portal |
| Redator | Rascunho fiel e claro | Especialistas (fontes), Juiz (críticas) |
| Juiz | Rascunho verificado e próximo passo decidido | Redator (rascunho), checagens determinísticas |
| Entregar | Resposta publicada com fontes | Juiz (aprovação) |

```mermaid
flowchart TB
  T[Triagem] --> R[Precedentes]
  R --> S[Supervisor]
  S --> E[Especialistas x6 / busca_nome]
  E --> W[Redator]
  W --> J[Juiz]
  J -- reescrever --> W
  J -- "buscar mais dados / replanejar" --> S
  J -- entregar --> D[Entregar]
```

#### 8.4 Design detalhado: ciclo do juiz (diagrama de sequência AUML)

Na fase de design detalhado, o Tropos descreve a interação entre os agentes com diagramas de
sequência AUML. O diagrama abaixo mostra o protocolo do ciclo do juiz como está implementado em
`graph.py` e `agents/juiz.py`.

Orçamento do juiz:
- `JUIZ_MAX_CICLOS=2`: até 2 voltas além da primeira redação, ou seja, até 3 verificações;
- `JUIZ_MAX_BUSCAS=1`: no máximo 1 ida ao supervisor.

O código tem a última palavra sobre a rota:
- se o LLM pede uma busca e o limite de buscas já foi atingido, a decisão vira *reescrever*;
- se o limite de ciclos já foi atingido, a decisão vira *entregar*, e a resposta sai com aviso
  ao cidadão.

```mermaid
sequenceDiagram
  autonumber
  actor C as Cidadão
  participant T as Triagem
  participant P as Precedentes (RAG)
  participant S as Supervisor
  participant E as Especialistas ReAct
  participant API as API do Portal
  participant R as Redator
  participant J as Juiz orquestrador
  participant D as Entregar

  C->>T: pedido (mensagem)
  T->>P: entidades (tema, órgão, município, período)
  P->>S: precedentes recuperados (BM25)
  loop até JUIZ_MAX_CICLOS voltas
    par para cada especialista escolhido
      S->>E: tarefa de consulta
      E->>API: chamadas aos endpoints (ReAct, paginação)
      API-->>E: dados
    end
    E->>R: resultados numerados [n]
    R->>J: rascunho com citações
    J->>J: checagem por código (citações, valores sem lastro, somas)
    J->>J: avaliação por rubrica com LLM (fidelidade, cobertura, clareza)
    alt aprovado ou limite de ciclos atingido
      J->>D: rascunho aprovado (ou com aviso)
    else erro de texto, soma ou citação, ou limite de buscas atingido
      J->>R: reescrever + críticas
      R->>J: novo rascunho
    else faltam dados (buscar_mais_dados)
      J->>S: ordem: consulta adicional, mantendo os dados
    else caminho errado (replanejar)
      J->>S: ordem: novo plano, descartando os dados
    end
  end
  D-->>C: resposta com lista de fontes
```

### 9. Arquitetura

- **Híbrida:** combina deliberação baseada em LLMs (supervisor, especialistas, redator, juiz) com
  regras reativas e determinísticas (atalhos do supervisor, varredura por nome, checagens do juiz,
  entrega das fontes).
- **Centralizada:** orquestração do fluxo por meio de um grafo de estados no LangGraph. Todos os
  agentes rodam no mesmo processo; o supervisor e o juiz concentram as decisões de controle.
- **Blackboard-like:** compartilhamento de informações entre agentes por meio de um estado comum
  (`entidades`, `plano`, `resultados_api`, `rascunho`, `avaliacao`). Os agentes não trocam mensagens
  diretamente. Diferentemente do blackboard clássico (Nii, 1986), a ordem de ativação é dada pelas
  arestas do grafo, e não por um controle oportunista.
- **Cooperativa:** agentes especializados colaboram para alcançar um objetivo comum, uma resposta
  fiel ao cidadão; não há competição.

### 10. Implementação

A ferramenta escolhida é o **LangGraph** (LangChain), em Python.

Justificativa:
- **Controle do fluxo:** grafo com ciclos e regras explícitas, necessário para o juiz.
- **Estado compartilhado:** é o blackboard da arquitetura.
- **Paralelismo:** os especialistas rodam ao mesmo tempo (`Send`).
- **LLM trocável:** Gemini, GPT e Sabiá, para a comparação do artigo.
- **Observabilidade:** Studio e registro das chamadas à API.
- **Ecossistema ativo:** documentação, integrações (Gemini, OpenAI) e interface pronta (Agent Chat UI).
- **Mercado e escala:** ferramenta usada na indústria, com licença MIT; o mesmo código roda em Docker
  ou em nuvem gerenciada, com API, persistência e monitoramento prontos.

Alternativas consideradas:

| Ferramenta | Modelo de agente | Adequação a este projeto |
|---|---|---|
| MASPY | BDI em Python (crenças, metas, planos) | Adequada a BDI explícito, mas sem integração nativa com LLMs, *tool calling* e saída estruturada |
| JADE | FIPA, Java, troca de mensagens ACL | Robusta para SMA distribuído, mas o ecossistema de LLMs é predominantemente Python |
| JADEX | BDI sobre JADE (Java) | Mesma limitação de linguagem e de integração com LLMs |
| SPADE | Python, mensagens XMPP, comportamentos | Exige servidor XMPP; comunicação por mensagens desnecessária num processo único |
| PADE | Python, FIPA | Mesma observação feita ao JADE, com comunidade menor |
| CrewAI | Papéis e tarefas com LLM | Pouco controle explícito de fluxo e de ciclos, necessário para o juiz decidir rotas |
| MetaGPT | Procedimentos operacionais padronizados com LLM | Orientado a desenvolvimento de software |

A interface do cidadão é o Agent Chat UI, e a depuração é feita no LangGraph Studio (ver
[Como rodar](#como-rodar)).

### Referências

- Baron; Kejriwal (2026). An AI-Orchestrated Architecture for Responding to FOIA Requests.
- BRASIL. Lei nº 12.527, de 18 de novembro de 2011 (Lei de Acesso à Informação).
- Bresciani, P. et al. (2004). Tropos: An Agent-Oriented Software Development Methodology. *Autonomous Agents and Multi-Agent Systems*, 8(3).
- Lewis, P. et al. (2020). Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks. *NeurIPS*.
- Nii, H. P. (1986). Blackboard Systems. *AI Magazine*, 7(2).
- Papageorgiou et al. (2025). Evaluating Faithfulness in Agentic RAG Systems for e-Governance Applications Using LLM-Based Judging Frameworks.
- Pires, R. et al. (2023). Sabiá: Portuguese Large Language Models. *BRACIS*.
- Russell, S.; Norvig, P. (2021). *Artificial Intelligence: A Modern Approach*. 4. ed. Pearson.
- Vieira; Ferreira (2026). ChatMPU: Desenvolvimento e avaliação de um chatbot agêntico multimodelo baseado em RAG.
- Wooldridge, M. (2009). *An Introduction to MultiAgent Systems*. 2. ed. Wiley.
- Yao, S. et al. (2023). ReAct: Synergizing Reasoning and Acting in Language Models. *ICLR*.
- Zheng, L. et al. (2023). Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena. *NeurIPS Datasets and Benchmarks*.
- Zhuge, M. et al. (2025). Agent-as-a-Judge: Evaluate Agents with Agents. *Proceedings of the 42nd International Conference on Machine Learning (ICML)*, PMLR 267, p. 80569–80611. https://proceedings.mlr.press/v267/zhuge25a.html
