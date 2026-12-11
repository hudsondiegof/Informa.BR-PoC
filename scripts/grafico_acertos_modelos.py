"""Gráfico de barras: respostas certas por modelo nas 10 consultas de 2026 (8 x 10).

Uso:
    python scripts/grafico_acertos_modelos.py

Mesmo estilo de grafico_tokens_modelos.py: GPT em preto, Maritaca em verde-claro.
Respostas parciais contam como certas; os erros aparecem só como anotação em vermelho.
Saídas:
    figuras/acertos_gpt_vs_maritaca.png e .pdf   (fundo branco, para o artigo)
    figuras/acertos_gpt_vs_maritaca_slide.png    (fundo da apresentação)
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

RAIZ = Path(__file__).resolve().parent.parent
PRETO = "#000000"
VERDE_CLARO = "#90EE90"
VERMELHO = "#E00000"
FUNDO_SLIDE = "#F7F6F2"

# Avaliação manual das 10 respostas: certas (incluindo parciais) e erradas.
# gpt-6-luna: 4 certas + 4 parciais, erradas #3 e #9. S5: 6 certas + 4 parciais.
MODELOS = [
    ("gpt-6-luna", PRETO, 8, 2),
    ("S5 (Maritaca)", VERDE_CLARO, 10, 0),
]


def desenhar(fundo: str):
    fig, ax = plt.subplots(figsize=(6.4, 5.6), facecolor=fundo)
    ax.set_facecolor(fundo)
    for i, (nome, cor, certas, erradas) in enumerate(MODELOS):
        ax.bar(i, certas, 0.55, color=cor, edgecolor="black", linewidth=0.8)
        ax.text(i, certas + 0.15, f"{certas}/10", ha="center", va="bottom",
                fontsize=20, fontweight="bold")
        if erradas:
            ax.text(i, certas + 1.05, f"{erradas} erradas", ha="center", va="bottom",
                    fontsize=12, fontweight="bold", color=VERMELHO)

    ax.set_xticks(range(len(MODELOS)), [m[0] for m in MODELOS], fontsize=13)
    ax.set_xlim(-0.6, len(MODELOS) - 0.4)
    ax.set_ylim(0, 12)
    ax.set_yticks(range(0, 11, 2))
    ax.set_ylabel("Respostas certas (de 10)", fontsize=11)
    ax.set_title("Respostas certas por modelo", fontsize=13)
    ax.text(1.0, -0.13, "Respostas parciais contadas como certas.", transform=ax.transAxes,
            ha="right", fontsize=9, color="#555555")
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
        fig.savefig(pasta / f"acertos_gpt_vs_maritaca.{ext}", dpi=200)
    plt.close(fig)

    fig = desenhar(FUNDO_SLIDE)
    fig.savefig(pasta / "acertos_gpt_vs_maritaca_slide.png", dpi=200, facecolor=FUNDO_SLIDE)
    plt.close(fig)
    print(f"Gravado em {pasta / 'acertos_gpt_vs_maritaca.png'} (e .pdf, _slide.png)")


if __name__ == "__main__":
    main()
