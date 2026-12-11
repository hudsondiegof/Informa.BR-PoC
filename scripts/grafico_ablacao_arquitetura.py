"""Gráfico da ablação 1 da QP1 (arquitetura): multiagente x agente único, GPT-6 Luna, RAG e juiz ligados.

Uso:
    python scripts/grafico_ablacao_arquitetura.py

Respostas corretas por nível de dificuldade (10 consultas cada) e no total (30).
Números em relatorios/ablacao_arquitetura_gpt.md.
Saídas:
    figuras/ablacao_arquitetura_gpt.png e .pdf   (fundo branco, para o artigo)
    figuras/ablacao_arquitetura_gpt_slide.png    (fundo da apresentação)
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
FUNDO_SLIDE = "#FFFFFF"
MULTI, UNICO = ("Multiagente", "#9AA0A6"), ("Agente único", "#015159")
# nível: (consultas, corretas multiagente, corretas agente único)
NIVEIS = {
    "Fáceis": (10, 5, 5),
    "Médias": (10, 2, 3),
    "Difíceis": (10, 3, 4),
    "Total": (30, 10, 12),
}


def desenhar(fundo: str):
    fig, ax = plt.subplots(figsize=(6.4, 5.6), facecolor=fundo)
    ax.set_facecolor(fundo)
    larg = 0.36
    for i, (nivel, (n, a, b)) in enumerate(NIVEIS.items()):
        for k, ((rot, cor), v) in enumerate(((MULTI, a), (UNICO, b))):
            x = i + (k - 0.5) * (larg + 0.04)
            p = 100 * v / n
            ax.bar(x, p, larg, color=cor, label=rot if i == 0 else None)
            ax.text(x, p + 1.2, f"{p:.0f}%", ha="center", va="bottom", fontsize=12, fontweight="bold", color=cor)
            ax.text(x, p - 1.5, f"{v}/{n}", ha="center", va="top", fontsize=9.5, color="white", fontweight="bold")
    ax.axvline(2.5, color="#cccccc", linewidth=0.8)
    ax.set_xticks(range(len(NIVEIS)), list(NIVEIS), fontsize=12)
    ax.set_xlim(-0.6, len(NIVEIS) - 0.4)
    ax.set_ylim(0, 65)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_ylabel("Respostas corretas", fontsize=11)
    ax.set_title("GPT-6 Luna: respostas corretas por dificuldade", fontsize=13)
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
        fig.savefig(pasta / f"ablacao_arquitetura_gpt.{ext}", dpi=200)
    plt.close(fig)
    fig = desenhar(FUNDO_SLIDE)
    fig.savefig(pasta / "ablacao_arquitetura_gpt_slide.png", dpi=200, facecolor=FUNDO_SLIDE)
    plt.close(fig)
    print(f"Gravado em {pasta / 'ablacao_arquitetura_gpt.png'} (e .pdf, _slide.png)")


if __name__ == "__main__":
    main()
