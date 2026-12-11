"""Gráfico da ablação 3 da QP1 com o Sabiá S5: juiz ligado x desligado (multiagente, RAG ligado).

Uso:
    python scripts/grafico_ablacao_juiz_s5.py

Barras empilhadas de corretas, incompletas e erradas por nível (10 consultas cada) e no total (30).
Números em relatorios/ablacao_juiz_s5.md.
Saídas:
    figuras/ablacao_juiz_s5.png e .pdf   (artigo)
    figuras/ablacao_juiz_s5_slide.png    (apresentação)
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
CLASSES = (("Corretas", "#015159"), ("Incompletas", "#C9CDD2"), ("Erradas", "#B3261E"))
# nível: {lado: (corretas, incompletas, erradas)}
NIVEIS = {
    "Fáceis": {"Com juiz": (5, 5, 0), "Sem juiz": (5, 4, 1)},
    "Médias": {"Com juiz": (3, 6, 1), "Sem juiz": (3, 6, 1)},
    "Difíceis": {"Com juiz": (3, 5, 2), "Sem juiz": (3, 4, 3)},
    "Total": {"Com juiz": (11, 16, 3), "Sem juiz": (11, 14, 5)},
}


def desenhar():
    fig, ax = plt.subplots(figsize=(6.4, 5.6), facecolor="white")
    larg = 0.36
    for i, (nivel, lados) in enumerate(NIVEIS.items()):
        for k, (lado, valores) in enumerate(lados.items()):
            x = i + (k - 0.5) * (larg + 0.06)
            n = sum(valores)
            base = 0.0
            for (rot, cor), v in zip(CLASSES, valores):
                p = 100 * v / n
                ax.bar(x, p, larg, bottom=base, color=cor, label=rot if (i, k) == (0, 0) else None)
                if v:
                    txt = "#333333" if rot == "Incompletas" else "white"
                    ax.text(x, base + p / 2, str(v), ha="center", va="center", fontsize=10, color=txt, fontweight="bold")
                base += p
            ax.text(x, -2.5, "com" if k == 0 else "sem", ha="center", va="top", fontsize=9.5, color="#555555")
    ax.axvline(2.5, color="#cccccc", linewidth=0.8)
    ax.set_xticks(range(len(NIVEIS)), list(NIVEIS), fontsize=12)
    ax.tick_params(axis="x", pad=24, length=0)
    ax.set_xlim(-0.6, len(NIVEIS) - 0.4)
    ax.set_ylim(0, 112)
    ax.set_yticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
    ax.set_title("Sabiá S5: juiz ligado (com) x desligado (sem)", fontsize=13)
    ax.legend(frameon=False, loc="upper center", ncol=3, fontsize=10.5, bbox_to_anchor=(0.5, 1.0))
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    return fig


def main() -> None:
    pasta = RAIZ / "figuras"
    pasta.mkdir(exist_ok=True)
    fig = desenhar()
    for ext in ("png", "pdf"):
        fig.savefig(pasta / f"ablacao_juiz_s5.{ext}", dpi=200)
    fig.savefig(pasta / "ablacao_juiz_s5_slide.png", dpi=200)
    plt.close(fig)
    print(f"Gravado em {pasta / 'ablacao_juiz_s5.png'} (e .pdf, _slide.png)")


if __name__ == "__main__":
    main()
