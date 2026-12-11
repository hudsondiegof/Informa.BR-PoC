"""Gráfico simples da ablação 2 da QP1 (RAG): GPT-6 Luna com e sem RAG nas 30 consultas.

Uso:
    python scripts/grafico_ablacao_rag.py

Respostas corretas em % das 30 consultas, sem RAG (cinza) x com RAG (verde), com o ganho relativo. Números em relatorios/ablacao_rag_gpt.md.
Saídas:
    figuras/ablacao_rag_gpt.png e .pdf   (fundo branco, para o artigo)
    figuras/ablacao_rag_gpt_slide.png    (fundo da apresentação)
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
FUNDO_SLIDE = "#F7F6F2"
N = 30
SEM, COM = ("Sem RAG", "#9AA0A6"), ("Com RAG", "#2E9E4F")
# métrica: (sem RAG, com RAG), em número de consultas
METRICAS = {
    "Respostas corretas": (8, 10),
}


def desenhar(fundo: str):
    fig, ax = plt.subplots(figsize=(6.4, 5.6), facecolor=fundo)
    ax.set_facecolor(fundo)
    larg = 0.36
    for m, (nome, (a, b)) in enumerate(METRICAS.items()):
        for k, ((rot, cor), v) in enumerate(((SEM, a), (COM, b))):
            x = m + (k - 0.5) * (larg + 0.04)
            p = 100 * v / N
            ax.bar(x, p, larg, color=cor, label=rot if m == 0 else None)
            ax.text(x, p + 1.2, f"{p:.0f}%", ha="center", va="bottom", fontsize=14, fontweight="bold", color=cor)
            if v:
                ax.text(x, p - 1.5, f"{v} de {N}", ha="center", va="top", fontsize=10, color="white",
                        fontweight="bold")
    # ganho relativo de acertos
    a, b = METRICAS["Respostas corretas"]
    ax.annotate(f"+{100 * (b - a) / a:.0f}%", xy=(0, 100 * b / N + 5), ha="center", fontsize=15,
                fontweight="bold", color=COM[1])
    ax.set_xticks(range(len(METRICAS)), list(METRICAS), fontsize=12.5)
    ax.set_xlim(-0.75, 0.75)
    ax.set_ylim(0, 45)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_ylabel("% das 30 consultas", fontsize=11)
    ax.set_title("GPT-6 Luna: respostas corretas nas 30 consultas", fontsize=13)
    ax.legend(frameon=False, loc="upper center", ncol=2, fontsize=11)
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
        fig.savefig(pasta / f"ablacao_rag_gpt.{ext}", dpi=200)
    plt.close(fig)
    fig = desenhar(FUNDO_SLIDE)
    fig.savefig(pasta / "ablacao_rag_gpt_slide.png", dpi=200, facecolor=FUNDO_SLIDE)
    plt.close(fig)
    print(f"Gravado em {pasta / 'ablacao_rag_gpt.png'} (e .pdf, _slide.png)")


if __name__ == "__main__":
    main()
