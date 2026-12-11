"""Gráfico de barras verticais: resultado das 30 consultas (fáceis + médias + difíceis) por modelo.

Uso:
    python scripts/grafico_resultado_total.py

Para cada modelo, três barras em % das 30 consultas: corretas (verde),
incompletas (amarelo-escuro) e erradas (vermelho), com a contagem dentro da barra.
Saídas:
    figuras/resultado_total_gpt_vs_maritaca.png e .pdf   (fundo branco, para o artigo)
    figuras/resultado_total_gpt_vs_maritaca_slide.png    (fundo da apresentação)
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
FUNDO_SLIDE = "#F7F6F2"
CATEGORIAS = [  # (nome, cor)
    ("Corretas", "#2E9E4F"),
    ("Incompletas", "#C99700"),
    ("Erradas", "#D62828"),
]

# (corretas, incompletas, erradas) por bateria: fáceis, médias, difíceis.
# Fáceis e médias no critério estrito; difíceis no critério brando (bloco DIFICEIS de
# grafico_tokens_modelos.py).
BATERIAS = {
    "GPT-6 Luna": [(4, 4, 2), (4, 6, 0), (3, 3, 4)],
    "Sabiá S5 (Maritaca)": [(6, 4, 0), (4, 4, 2), (4, 4, 2)],
}


def desenhar(fundo: str):
    fig, ax = plt.subplots(figsize=(6.4, 5.6), facecolor=fundo)
    ax.set_facecolor(fundo)
    larg = 0.26
    modelos = list(BATERIAS)
    for m, nome in enumerate(modelos):
        totais = [sum(b[k] for b in BATERIAS[nome]) for k in range(3)]
        n = sum(totais)
        for k, ((cat, cor), v) in enumerate(zip(CATEGORIAS, totais)):
            x = m + (k - 1) * (larg + 0.03)
            p = 100 * v / n
            ax.bar(x, p, larg, color=cor, label=cat if m == 0 else None)
            ax.text(x, p + 1.2, f"{p:.0f}%", ha="center", va="bottom", fontsize=13, fontweight="bold",
                    color=cor)
            ax.text(x, p - 1.5, f"{v} de {n}", ha="center", va="top", fontsize=10, color="white", fontweight="bold")

    ax.set_xticks(range(len(modelos)), modelos, fontsize=12.5)
    ax.set_xlim(-0.55, len(modelos) - 0.45)
    ax.set_ylim(0, 58)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_ylabel("% das 30 consultas", fontsize=11)
    ax.set_title("Resultado das 30 consultas por modelo", fontsize=13)
    ax.legend(frameon=False, loc="upper center", ncol=3, fontsize=10.5)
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
        fig.savefig(pasta / f"resultado_total_gpt_vs_maritaca.{ext}", dpi=200)
    plt.close(fig)
    fig = desenhar(FUNDO_SLIDE)
    fig.savefig(pasta / "resultado_total_gpt_vs_maritaca_slide.png", dpi=200, facecolor=FUNDO_SLIDE)
    plt.close(fig)
    print(f"Gravado em {pasta / 'resultado_total_gpt_vs_maritaca.png'} (e .pdf, _slide.png)")


if __name__ == "__main__":
    main()
