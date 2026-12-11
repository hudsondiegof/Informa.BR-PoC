"""Gráfico de barras empilhadas: corretas, incompletas e erradas por modelo (consultas médias ou difíceis).

Uso:
    python scripts/grafico_acertos_medias.py [--nivel medias|dificeis]

Mesmo código visual do gráfico de tokens: GPT em preto, Maritaca em verde-claro,
incompleta com contorno amarelo e errada com hachura vermelha.
Saídas:
    figuras/acertos_<nivel>_gpt_vs_maritaca.png e .pdf   (fundo branco, para o artigo)
    figuras/acertos_<nivel>_gpt_vs_maritaca_slide.png    (fundo da apresentação)
"""

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
PRETO, VERDE_CLARO, VERMELHO, AMARELO = "#000000", "#90EE90", "#E00000", "#F5B800"
FUNDO_SLIDE = "#F7F6F2"

# Avaliação manual (09/12/2026), critério em grafico_tokens_modelos.py:
# gpt-6-luna: corretas #2 #5 #7 #9; incompletas #1 #3 #4 #6 #8 #10.
# S5: corretas #2 #5 #7 #8; incompletas #1 #6 #9 #10; erradas #3 #4.
MODELOS = [  # (nome, cor, corretas, incompletas, erradas)
    ("gpt-6-luna", PRETO, 4, 6, 0),
    ("S5 (Maritaca)", VERDE_CLARO, 4, 4, 2),
]

# Difíceis (10/12/2026), critério brando descrito em grafico_tokens_modelos.py (bloco DIFICEIS):
# gpt-6-luna: corretas #1 #8 #9; incompletas #5 #6 #10; erradas #2 #3 #4 #7.
# S5: corretas #1 #7 #8 #9; incompletas #3 #4 #5 #6; erradas #2 #10.
NIVEIS = {
    "medias": ("médias", MODELOS),
    "dificeis": ("difíceis", [("gpt-6-luna", PRETO, 3, 3, 4), ("S5 (Maritaca)", VERDE_CLARO, 4, 4, 2)]),
}
TITULO = "médias"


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
    ax.set_title(f"Consultas {TITULO}: resultado por modelo", fontsize=13)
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


def main(args: list[str]) -> None:
    global TITULO, MODELOS
    nivel = args[args.index("--nivel") + 1] if "--nivel" in args else "medias"
    if nivel not in NIVEIS:
        sys.exit(__doc__)
    TITULO, MODELOS = NIVEIS[nivel]
    pasta = RAIZ / "figuras"
    pasta.mkdir(exist_ok=True)
    fig = desenhar("white")
    for ext in ("png", "pdf"):
        fig.savefig(pasta / f"acertos_{nivel}_gpt_vs_maritaca.{ext}", dpi=200)
    plt.close(fig)
    fig = desenhar(FUNDO_SLIDE)
    fig.savefig(pasta / f"acertos_{nivel}_gpt_vs_maritaca_slide.png", dpi=200, facecolor=FUNDO_SLIDE)
    plt.close(fig)
    print(f"Gravado em {pasta / f'acertos_{nivel}_gpt_vs_maritaca.png'} (e .pdf, _slide.png)")


if __name__ == "__main__":
    main(sys.argv[1:])
