"""Gráfico de barras empilhadas: corretas, incompletas e erradas por modelo nas 10 consultas difíceis (4 a 6 especialistas).

Uso:
    python scripts/grafico_acertos_dificeis.py

Mesmo código visual do gráfico de tokens: GPT em preto, Maritaca em verde-claro,
incompleta com contorno amarelo e errada com hachura vermelha.
Saídas:
    figuras/acertos_dificeis_gpt_vs_maritaca.png e .pdf   (fundo branco, para o artigo)
    figuras/acertos_dificeis_gpt_vs_maritaca_slide.png    (fundo da apresentação)
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
PRETO, VERDE_CLARO, VERMELHO, AMARELO = "#000000", "#90EE90", "#E00000", "#F5B800"
FUNDO_SLIDE = "#F7F6F2"

# Avaliação manual (10/12/2026), critério próprio das difíceis:
# - lista longa respondida com amostra sinalizada ("pode haver mais") conta como resposta;
#   pergunta de "quanto" exige o total;
# - diferença pequena de escopo no total (até ~5%) é tolerada (#1: R$ 152,3 bi da
#   administração direta do MDS contra R$ 156,1 bi do ministério);
# - afirmar que algo não existe quando existe é erro, mesmo se o vazio vier do filtro da API.
# gpt-6-luna: corretas #1 #8 #9; incompletas #5 #6 #10; erradas #2 #3 #4 #7
#   (#2 e #4: valor da administração direta como total do ministério; #3: código errado da PF,
#    "nenhuma viagem"; #7: nega o acordo de leniência da Localiza).
# S5: corretas #1 #7 #8 #9; incompletas #3 #4 #5 #6; erradas #2 #10
#   (#2: nega contratos da Defesa em abril, há 3; #10: nega contratos da UFPE em março, há 4).
MODELOS = [  # (nome, cor, corretas, incompletas, erradas)
    ("gpt-6-luna", PRETO, 3, 3, 4),
    ("S5 (Maritaca)", VERDE_CLARO, 4, 4, 2),
]


def desenhar(fundo: str):
    fig, ax = plt.subplots(figsize=(6.4, 5.6), facecolor=fundo)
    ax.set_facecolor(fundo)
    larg = 0.62
    for i, (nome, cor, certas, incompl, erradas) in enumerate(MODELOS):
        texto = "white" if cor == PRETO else "black"
        ax.bar(i, certas, larg, color=cor, edgecolor="black", linewidth=0.8)
        ax.text(i, certas / 2, f"{certas} corretas", ha="center", va="center",
                color=texto, fontsize=12, fontweight="bold")
        base = certas
        if incompl:
            # Contorno um pouco para dentro, para não invadir o segmento vizinho.
            ax.bar(i, incompl - 0.08, larg - 0.03, bottom=base + 0.04, color=cor,
                   edgecolor=AMARELO, linewidth=3)
            ax.text(i, base + incompl / 2, f"{incompl} incompletas", ha="center", va="center",
                    color=texto, fontsize=12, fontweight="bold")
            base += incompl
        if erradas:
            ax.bar(i, erradas, larg, bottom=base, color=cor, edgecolor=VERMELHO,
                   hatch="///", linewidth=1.5)
            ax.text(i, base + erradas / 2, f"{erradas} erradas", ha="center", va="center",
                    color="white", fontsize=12, fontweight="bold",
                    bbox={"boxstyle": "round,pad=0.2", "facecolor": VERMELHO, "edgecolor": "none"})
        ax.text(i, 10.2, f"{certas}/10 corretas", ha="center", va="bottom",
                fontsize=17, fontweight="bold")

    ax.set_xticks(range(len(MODELOS)), [m[0] for m in MODELOS], fontsize=13)
    ax.set_xlim(-0.6, len(MODELOS) - 0.4)
    ax.set_ylim(0, 12.6)
    ax.set_yticks(range(0, 11, 2))
    ax.set_ylabel("Consultas (de 10)", fontsize=11)
    ax.set_title("Consultas difíceis: resultado por modelo", fontsize=13)
    ax.legend(
        handles=[
            Patch(facecolor="white", edgecolor="black", linewidth=0.8, label="Correta"),
            Patch(facecolor="white", edgecolor=AMARELO, linewidth=2.5, label="Incompleta"),
            Patch(facecolor="white", edgecolor=VERMELHO, hatch="///", label="Errada"),
        ],
        frameon=False, loc="upper center", ncol=3, fontsize=10,
    )
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#e0e0e0", linewidth=0.8)
    ax.set_axisbelow(True)
    fig.tight_layout()
    return fig


def main() -> None:
    pasta = RAIZ / "figuras"
    pasta.mkdir(exist_ok=True)
    fig = desenhar("white")
    for ext in ("png", "pdf"):
        fig.savefig(pasta / f"acertos_dificeis_gpt_vs_maritaca.{ext}", dpi=200)
    plt.close(fig)
    fig = desenhar(FUNDO_SLIDE)
    fig.savefig(pasta / "acertos_dificeis_gpt_vs_maritaca_slide.png", dpi=200, facecolor=FUNDO_SLIDE)
    plt.close(fig)
    print(f"Gravado em {pasta / 'acertos_dificeis_gpt_vs_maritaca.png'} (e .pdf, _slide.png)")


if __name__ == "__main__":
    main()
