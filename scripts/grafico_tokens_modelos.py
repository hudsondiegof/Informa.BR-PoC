"""Gráfico de barras: tokens por pedido, GPT (preto) x Maritaca (verde-claro).

Uso:
    python scripts/grafico_tokens_modelos.py <execucao_gpt.jsonl> <execucao_maritaca.jsonl> [mais.jsonl ...]
        [--nivel faceis|medias|dificeis] [--estilo E]

E = destaque das respostas erradas: hachura (padrão, versão oficial), contorno, rotulo, nota, faixa, vermelha ou todos.
Arquivos extras (de qualquer modelo) substituem consultas de mesmo id, como uma consulta repetida
depois de falhar; linhas com erro são ignoradas.

Os pedidos aparecem em ordem decrescente de consumo (soma dos dois modelos), com o(s)
especialista(s) entre parênteses. Barras com hachura vermelha = resposta errada.
Saída: figuras/tokens_gpt_vs_maritaca[_medias|_dificeis].png e .pdf
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
PRETO, VERDE_CLARO, VERMELHO = "#000000", "#90EE90", "#E00000"

# Respostas erradas, conferidas à mão contra a API (bateria de 07/12/2026):
# gpt-6-luna #3 disse "zero emendas" (havia 20) e #9 disse "nenhuma sanção" (havia 5).
ERRADAS = {"gpt-6-luna": {3, 9}, "S5": set()}

# Nome do especialista no eixo; pessoa_ou_empresa vai para o nó busca_nome.
ESPECIALISTAS = {
    "despesas": "Despesas", "compras": "Compras", "transferencias": "Transferências", "pessoal": "Pessoal",
    "beneficios": "Benefícios", "sancoes": "Sanções", "pessoa_ou_empresa": "busca_nome",
}

# Rótulos curtos para o eixo x (ids de tests/consultas_faceis_2026.jsonl).
ROTULOS = {
    1: "Despesas\nMS", 2: "Cartão\nPresidência", 3: "Emendas\nTabata", 4: "Contratos\nMS",
    5: "Convênios\nPE", 6: "Viagens\nUFPE", 7: "Bolsa Família\nRecife", 8: "BPC\nFortaleza",
    9: "Sanções\nCNPJ", 10: "Busca por\nnome",
}


def carregar(caminho: str) -> tuple[str, dict[int, int], dict[int, str]]:
    linhas = [json.loads(l) for l in Path(caminho).read_text(encoding="utf-8").splitlines() if l.strip()]
    linhas = [d for d in linhas if not d.get("erro_execucao")]  # consulta que falhou não conta
    modelo = linhas[0]["modelo"]
    tokens = {d["id"]: d["tokens"]["total"] for d in linhas}
    temas = {d["id"]: ESPECIALISTAS.get(d["tema_previsto"], d["tema_previsto"]) for d in linhas}
    return modelo, tokens, temas


LARGURA = 12  # polegadas
ESTILOS = ("hachura", "contorno", "rotulo", "nota", "faixa", "vermelha")

# Motivo de cada erro, para o estilo "nota".
MOTIVOS = {
    ("gpt-6-luna", 3): 'disse "0 emendas";\nhavia 20',
    ("gpt-6-luna", 9): 'disse "sem sanção";\nhavia 5',
}

# Consultas médias (tests/consultas_medias_2026.jsonl): 3 especialistas por consulta.
# Respostas incorretas, conferidas contra a API em 09/12/2026:
# S5 #3 disse "zero transações" de cartão (havia 45 ou mais) e #4 não achou a UFPE.
# (O contrato do MEC assinado em 21/04 que o S5 citou na #8 existe: vigência a partir de 11/05.)
# Falsos negativos de contratos (o filtro de data da API usa o início da vigência, não a
# assinatura) contam como resposta incompleta, não errada: GPT #1, #3, #4, #8 e S5 #1.
ABREV = {"despesas": "Desp", "compras": "Comp", "transferencias": "Transf", "pessoal": "Pess",
         "beneficios": "Benef", "sancoes": "Sanç"}
AMARELO = "#F5B800"
INCOMPLETAS: dict[str, set[int]] = {}  # contorno amarelo; só definido para as médias
MEDIAS = {
    "erradas": {"gpt-6-luna": set(), "S5": {3, 4}},
    # Incompletas: sem afirmação falsa, mas faltou um total, uma contagem ou uma parte do pedido.
    "incompletas": {"gpt-6-luna": {1, 3, 4, 6, 8, 10}, "S5": {1, 6, 9, 10}},
    "rotulos": {
        1: "Min. Saúde\n2026", 2: "CNPJ\nBENIT", 3: "Presidência\njan.", 4: "UFPE\n2026",
        5: "Recife\nmar.", 6: "Ceará\njun.", 7: "Petrobras\n", 8: "MEC\n2026",
        9: "Petrolina\nmai.", 10: "Min. Saúde\nfev.",
    },
    "motivos": {
        ("S5", 3): 'disse "zero\ntransações"',
        ("S5", 4): "não achou\na UFPE",
    },
}


# Consultas difíceis (tests/consultas_dificeis_2026.jsonl): 4 a 6 especialistas por consulta.
# Critério brando (amostra sinalizada vale em "quais"; "quanto" exige o total), tolerância de
# escopo pequena (GPT #1: R$ 152,3 bi da adm. direta x R$ 156,1 bi do MDS) e negativa afirmativa
# falsa = errada. Conferido contra a API em 09-10/12/2026:
# GPT #2 e #4 deram o pago só da adm. direta como total do ministério (Defesa R$ 557 mi x 106,4 bi;
# MDA R$ 828 mi x 5,49 bi); #3 negou viagens em março (usou o código 30801, não 30108);
# #7 negou a leniência da Localiza (filtrou por CNPJ + nome). S5 #2 negou contratos de abril
# (há 3: 00016, 00029 e 00020/2026) e #10 negou contratos da UFPE em março (há 4).
DIFICEIS = {
    "erradas": {"gpt-6-luna": {2, 3, 4, 7}, "S5": {2, 10}},
    "incompletas": {"gpt-6-luna": {5, 6, 10}, "S5": {3, 4, 5, 6}},
    "rotulos": {
        1: "MDS\n2026", 2: "Defesa\nabr.", 3: "Polícia\nFederal", 4: "MDA\nmai.",
        5: "Salvador\nabr.", 6: "Bragança\nmar.", 7: "Localiza\n", 8: "Gol\n",
        9: "MMA\n2026", 10: "UFPE\n2026",
    },
    "motivos": {
        ("gpt-6-luna", 2): "R$ 557 mi\n(eram 106 bi)",
        ("gpt-6-luna", 3): "negou\nviagens",
        ("gpt-6-luna", 4): "R$ 828 mi\n(eram 5,5 bi)",
        ("gpt-6-luna", 7): "negou a\nleniência",
        ("S5", 2): "negou\ncontratos",
        ("S5", 10): "negou\ncontratos",
    },
}


def especialistas(arquivo: str, por_linha: int = 3) -> dict[int, str]:
    """Abreviações dos especialistas esperados, quebrando a linha a cada `por_linha`."""
    caminho = RAIZ / "tests" / arquivo
    linhas = [json.loads(l) for l in caminho.read_text(encoding="utf-8").splitlines() if l.strip()]
    saida = {}
    for d in linhas:
        abrev = [ABREV[e] for e in d["especialistas_esperados"]]
        partes = ["+".join(abrev[k:k + por_linha]) for k in range(0, len(abrev), por_linha)]
        saida[d["id"]] = "+\n".join(partes)
    return saida


def desenhar(estilo, modelo_gpt, gpt, modelo_mar, mar, temas, ids):
    fig, ax = plt.subplots(figsize=(LARGURA, 5.8))
    x = list(range(len(ids)))
    larg = 0.38
    b1 = ax.bar([i - larg / 2 for i in x], [gpt[i] for i in ids], larg, color=PRETO, label=modelo_gpt)
    b2 = ax.bar([i + larg / 2 for i in x], [mar[i] for i in ids], larg, color=VERDE_CLARO,
                edgecolor=PRETO, linewidth=0.6, label=f"{modelo_mar} (Maritaca)")

    erradas = []  # (barra, posição no eixo, modelo, id)
    for barras, modelo in ((b1, modelo_gpt), (b2, modelo_mar)):
        for pos, (barra, i) in enumerate(zip(barras, ids)):
            if i in ERRADAS.get(modelo, set()):
                erradas.append((barra, pos, modelo, i))
    marcadas = {id(b) for b, *_ in erradas}

    # Valores acima das barras (o estilo "rotulo" acrescenta o aviso nas erradas).
    for barras in (b1, b2):
        rotulos = []
        for b in barras:
            v = f"{b.get_height() / 1000:.0f}"
            rotulos.append(f"{v}\n✗ errada" if estilo == "rotulo" and id(b) in marcadas else v)
        txts = ax.bar_label(barras, labels=rotulos, padding=2, fontsize=8)
        if estilo == "rotulo":
            for b, t in zip(barras, txts):
                if id(b) in marcadas:
                    t.set_color(VERMELHO)
                    t.set_fontweight("bold")
                    t.set_fontsize(9)

    legenda_extra = None
    if estilo == "contorno":
        for b, *_ in erradas:
            b.set_edgecolor(VERMELHO)
            b.set_linewidth(2.5)
        legenda_extra = Patch(facecolor="white", edgecolor=VERMELHO, linewidth=2.5, label="Resposta errada")
    elif estilo == "hachura":
        for b, *_ in erradas:
            b.set_hatch("///")
            b.set_edgecolor(VERMELHO)  # no matplotlib a hachura usa a cor do contorno
            b.set_linewidth(1.5)
        legenda_extra = Patch(facecolor=PRETO, edgecolor=VERMELHO, hatch="///", label="Resposta errada")
    elif estilo == "rotulo":
        legenda_extra = Patch(facecolor="white", edgecolor="white", label="✗ = resposta errada")
    elif estilo == "nota":
        topo = max(max(gpt.values()), max(mar.values()))
        for b, pos, modelo, i in erradas:
            cx, cy = b.get_x() + b.get_width() / 2, b.get_height()
            ax.annotate(
                MOTIVOS.get((modelo, i), "resposta errada"), xy=(cx, cy + topo * 0.04),
                # Texto deslocado à esquerda para não cobrir o valor da barra vizinha.
                xytext=(cx - 0.35, cy + topo * 0.30), ha="center", fontsize=8.5, color=VERMELHO,
                bbox={"boxstyle": "round,pad=0.3", "facecolor": "white", "edgecolor": VERMELHO, "linewidth": 0.8},
                arrowprops={"arrowstyle": "->", "color": VERMELHO, "lw": 1.2},
            )
            b.set_edgecolor(VERMELHO)
            b.set_linewidth(1.5)
        legenda_extra = Patch(facecolor="white", edgecolor=VERMELHO, linewidth=1.5, label="Resposta errada")
    elif estilo == "faixa":
        for pos in sorted({pos for _, pos, *_ in erradas}):
            ax.axvspan(pos - 0.5, pos + 0.5, color="#FBDADA", zorder=0)
        legenda_extra = Patch(facecolor="#FBDADA", label="Pedido com resposta errada")
    elif estilo == "vermelha":
        for b, *_ in erradas:
            b.set_facecolor(VERMELHO)
        legenda_extra = Patch(facecolor=VERMELHO, label="Resposta errada")

    legenda_incompleta = None
    if INCOMPLETAS:
        for barras, modelo in ((b1, modelo_gpt), (b2, modelo_mar)):
            for barra, i in zip(barras, ids):
                if i in INCOMPLETAS.get(modelo, set()):
                    barra.set_edgecolor(AMARELO)
                    barra.set_linewidth(2.5)
                    barra.set_zorder(3)  # contorno por cima da barra vizinha
        legenda_incompleta = Patch(facecolor="white", edgecolor=AMARELO, linewidth=2.5,
                                   label="Resposta incompleta")

    ax.set_xticks(x, [f"#{i}\n{ROTULOS.get(i, '')}\n({temas[i]})" for i in ids], fontsize=8.5)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v / 1000:.0f} mil"))
    ax.set_ylabel("Tokens por pedido (entrada + saída)")
    ax.set_title(
        f"Consumo de tokens por pedido — {modelo_gpt}: {sum(gpt.values()) / 1000:.0f} mil | "
        f"{modelo_mar}: {sum(mar.values()) / 1000:.0f} mil",
        fontsize=11,
    )
    # Na "faixa" a legenda ganha fundo branco para não ficar sobre o sombreado.
    extras = [h for h in (legenda_extra, legenda_incompleta) if h]
    # Amostras fixas: as barras podem ter ganhado contorno de destaque.
    modelos = [Patch(facecolor=PRETO, label=modelo_gpt),
               Patch(facecolor=VERDE_CLARO, edgecolor=PRETO, linewidth=0.6, label=f"{modelo_mar} (Maritaca)")]
    ax.legend(handles=modelos + extras,
              frameon=estilo == "faixa", facecolor="white", edgecolor="white", framealpha=1)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#e5e5e5", linewidth=0.8)
    ax.set_axisbelow(True)
    fig.tight_layout()
    return fig


def opcao(args: list[str], nome: str, padrao: str) -> str:
    if nome in args:
        i = args.index(nome)
        valor = args[i + 1]
        del args[i : i + 2]
        return valor
    return padrao


def main(args: list[str]) -> None:
    global ERRADAS, ROTULOS, MOTIVOS, LARGURA, INCOMPLETAS
    estilo = opcao(args, "--estilo", "hachura")
    nivel = opcao(args, "--nivel", "faceis")
    if len(args) < 2 or estilo not in ESTILOS + ("todos",) or nivel not in ("faceis", "medias", "dificeis"):
        sys.exit(__doc__)
    modelo_gpt, gpt, temas = carregar(args[0])
    modelo_mar, mar, _ = carregar(args[1])
    for extra in args[2:]:  # consultas repetidas substituem as de mesmo id
        modelo, tokens, _ = carregar(extra)
        (gpt if modelo == modelo_gpt else mar).update(tokens)
    if nivel in ("medias", "dificeis"):
        conf = MEDIAS if nivel == "medias" else DIFICEIS
        ERRADAS, ROTULOS, MOTIVOS = conf["erradas"], conf["rotulos"], conf["motivos"]
        INCOMPLETAS = conf["incompletas"]
        LARGURA = 15.5  # três ou mais especialistas por pedido pedem mais espaço no eixo
        # Nas difíceis (até 6 especialistas) quebra a cada 2 para os rótulos não se encostarem.
        temas = especialistas(f"consultas_{nivel}_2026.jsonl", 3 if nivel == "medias" else 2)
    ids = sorted(set(gpt) & set(mar), key=lambda i: -(gpt[i] + mar[i]))

    pasta = RAIZ / "figuras"
    pasta.mkdir(exist_ok=True)
    for e in ESTILOS if estilo == "todos" else (estilo,):
        fig = desenhar(e, modelo_gpt, gpt, modelo_mar, mar, temas, ids)
        nome = "tokens_gpt_vs_maritaca" + ("" if nivel == "faceis" else f"_{nivel}")
        nome += "" if e == "hachura" else f"_{e}"
        for ext in ("png", "pdf"):
            fig.savefig(pasta / f"{nome}.{ext}", dpi=200)
        plt.close(fig)
        print(f"Gravado em {pasta / (nome + '.png')} (e .pdf)")


if __name__ == "__main__":
    main(sys.argv[1:])
