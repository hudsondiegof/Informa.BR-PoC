"""Gráfico da ablação 3 da QP1: o que o juiz pediu, por dificuldade, nas duas rodadas (GPT-6 Luna, multiagente, RAG).

Uso:
    python scripts/grafico_ablacao_juiz.py

Contagem das decisões do juiz antes da entrega (`decisoes_juiz` dos relatórios rag-on = rodada 1 e
juiz-on-r2 = rodada 2): "reescrever" volta ao redator; "buscar_mais_dados" volta ao supervisor.
Números em relatorios/ablacao_juiz_gpt.md.
Saídas:
    figuras/ablacao_juiz_gpt.png e .pdf   (fundo branco, para o artigo)
    figuras/ablacao_juiz_gpt_slide.png    (fundo da apresentação)
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
FUNDO_SLIDE = "#FFFFFF"
REESCREVER, BUSCAR = ("Reescrever (volta ao redator)", "#015159"), ("Refazer a busca (volta ao supervisor)", "#7FB3B8")
# nível: ((reescrever, buscar) na rodada 1, (reescrever, buscar) na rodada 2)
NIVEIS = {
    "Fáceis": ((6, 4), (4, 5)),
    "Médias": ((9, 8), (6, 8)),
    "Difíceis": ((9, 8), (6, 10)),
}


def desenhar(fundo: str):
    fig, ax = plt.subplots(figsize=(6.4, 5.6), facecolor=fundo)
    ax.set_facecolor(fundo)
    larg = 0.36
    for i, (nivel, rodadas) in enumerate(NIVEIS.items()):
        for k, (re, bu) in enumerate(rodadas):
            x = i + (k - 0.5) * (larg + 0.06)
            ax.bar(x, re, larg, color=REESCREVER[1], label=REESCREVER[0] if i == k == 0 else None)
            ax.bar(x, bu, larg, bottom=re, color=BUSCAR[1], label=BUSCAR[0] if i == k == 0 else None)
            ax.text(x, re / 2, str(re), ha="center", va="center", color="white", fontsize=11, fontweight="bold")
            ax.text(x, re + bu / 2, str(bu), ha="center", va="center", color="#0b3b40", fontsize=11, fontweight="bold")
            ax.text(x, re + bu + 0.3, str(re + bu), ha="center", va="bottom", fontsize=12, fontweight="bold", color="#333333")
            ax.text(x, -0.5, f"R{k + 1}", ha="center", va="top", fontsize=10, color="#555555")
    ax.set_xticks(range(len(NIVEIS)), list(NIVEIS), fontsize=12)
    ax.tick_params(axis="x", pad=18, length=0)
    ax.set_xlim(-0.6, len(NIVEIS) - 0.4)
    ax.set_ylim(0, 23)
    ax.set_ylabel("Pedidos do juiz (10 consultas por nível)", fontsize=11)
    ax.set_title("O que o juiz pediu antes de entregar", fontsize=13)
    ax.legend(frameon=False, loc="upper left", fontsize=10)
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
        fig.savefig(pasta / f"ablacao_juiz_gpt.{ext}", dpi=200)
    desenhar(FUNDO_SLIDE).savefig(pasta / "ablacao_juiz_gpt_slide.png", dpi=200)
    print("ok", pasta)


if __name__ == "__main__":
    main()
