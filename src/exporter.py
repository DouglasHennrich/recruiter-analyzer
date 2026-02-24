"""
exporter.py
-----------
Gera a planilha .xlsx final e imprime o ranking e justificativas no terminal.
"""

from __future__ import annotations

from pathlib import Path
from datetime import datetime

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import (
    PatternFill, Font, Alignment, Border, Side
)
from openpyxl.utils import get_column_letter

from scorer import ResultadoCandidato


# ---------------------------------------------------------------------------
# Cores dos tiers
# ---------------------------------------------------------------------------

_COR_TIER: dict[str, str] = {
    "Tier A": "C6EFCE",  # verde claro
    "Tier B": "FFEB9C",  # amarelo claro
    "Tier C": "FFCCCC",  # vermelho claro
    "Fora":   "EDEDED",  # cinza claro
}

_COR_HEADER = "1F4E79"   # azul escuro


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _resultados_para_dataframe(resultados: list[ResultadoCandidato]) -> pd.DataFrame:
    """Converte lista de ResultadoCandidato para DataFrame ranqueado."""
    linhas = []
    for rank, r in enumerate(resultados, start=1):
        s = r.score
        linhas.append({
            "Rank":                           rank,
            "Nome":                           r.candidato.nome,
            "Arquivo":                        r.candidato.arquivo,
            "Tier":                           r.tier,
            "Score Total":                    s.total,
            "Core Experience":                s.core_experience,
            "Mercado Regulado":               s.mercado_regulado,
            "Senioridade":                    s.senioridade,
            "Integrações/APIs":               s.integracoes_apis,
            "Segurança/Compliance":           s.seguranca_compliance,
            "B2B SaaS":                       s.b2b_saas,
            "Orientação a Dados":             s.orientacao_dados,
            "Engenharia/Qualidade":           s.engenharia_qualidade,
            "Tecnologias Encontradas":        ", ".join(s.tecnologias_encontradas),
            "Domínios Encontrados":           ", ".join(s.dominios_encontrados),
            "Nice to Have Encontrados":       ", ".join(s.nice_to_have_encontrados),
            "Boas Práticas Encontradas":      ", ".join(s.engenharia_encontrada),
            "Observabilidade Encontrada":     ", ".join(s.observabilidade_encontrada),
            "Gaps":                           ", ".join(s.gaps),
            "GitHub":                         getattr(r.candidato, "perfil_github", ""),
            "LinkedIn":                       getattr(r.candidato, "perfil_linkedin", ""),
            "Erro de Leitura":                r.candidato.erro or "",
        })

    df = pd.DataFrame(linhas)
    return df


def _aplicar_formatacao(caminho_xlsx: str) -> None:
    """Aplica formatação visual ao arquivo .xlsx já gerado."""
    wb = load_workbook(caminho_xlsx)
    ws = wb["Ranking"]

    thin = Side(style="thin", color="AAAAAA")
    borda = Border(left=thin, right=thin, top=thin, bottom=thin)

    # --- Cabeçalho ---
    header_fill = PatternFill("solid", fgColor=_COR_HEADER)
    header_font = Font(bold=True, color="FFFFFF", size=10)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = borda

    # --- Linhas de dados ---
    col_tier_idx = None
    for idx, cell in enumerate(ws[1], start=1):
        if cell.value == "Tier":
            col_tier_idx = idx
            break

    for row in ws.iter_rows(min_row=2):
        tier_value = row[col_tier_idx - 1].value if col_tier_idx else None
        cor = _COR_TIER.get(tier_value or "", "FFFFFF")
        row_fill = PatternFill("solid", fgColor=cor)

        for cell in row:
            cell.fill = row_fill
            cell.border = borda
            cell.alignment = Alignment(vertical="center", wrap_text=False)

    # --- Larguras automáticas (aproximadas) ---
    for col in ws.columns:
        max_len = max(
            (len(str(cell.value)) for cell in col if cell.value is not None),
            default=10,
        )
        ws.column_dimensions[get_column_letter(col[0].column)].width = min(max_len + 4, 45)

    # --- Altura do cabeçalho ---
    ws.row_dimensions[1].height = 30

    # --- Congelar primeira linha e primeiras 2 colunas ---
    ws.freeze_panes = "C2"

    wb.save(caminho_xlsx)


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------

def exportar_xlsx(
    resultados: list[ResultadoCandidato],
    caminho_saida: str | Path | None = None,
) -> str:
    """
    Exporta o ranking de candidatos para um arquivo .xlsx formatado.

    Args:
        resultados: Lista de ResultadoCandidato já ordenada por score.
        caminho_saida: Caminho do arquivo de saída. Se None, gera um nome
                       com timestamp no diretório atual.

    Returns:
        Caminho absoluto do arquivo gerado.
    """
    if caminho_saida is None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        caminho_saida = Path.cwd() / f"ranking_candidatos_{ts}.xlsx"

    caminho_saida = Path(caminho_saida)
    df = _resultados_para_dataframe(resultados)

    with pd.ExcelWriter(str(caminho_saida), engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="Ranking", index=False)

        # Aba de justificativas
        justificativas = [
            {"Nome": r.candidato.nome, "Tier": r.tier, "Justificativa": r.justificativa}
            for r in resultados
        ]
        pd.DataFrame(justificativas).to_excel(writer, sheet_name="Justificativas", index=False)

    _aplicar_formatacao(str(caminho_saida))
    return str(caminho_saida.resolve())


def imprimir_ranking(resultados: list[ResultadoCandidato]) -> None:
    """Imprime o ranking e as justificativas no terminal."""
    df = _resultados_para_dataframe(resultados)

    colunas_tabela = ["Rank", "Nome", "Tier", "Score Total", "Arquivo"]
    print("\n" + "=" * 70)
    print("RANKING DE CANDIDATOS")
    print("=" * 70)
    print(df[colunas_tabela].to_string(index=False))
    print("=" * 70)

    print("\nJUSTIFICATIVAS TÉCNICAS\n" + "-" * 70)
    for r in resultados:
        print()
        print(r.justificativa)
        if r.candidato.erro:
            print(f"  ⚠️  Erro de leitura do PDF: {r.candidato.erro}")
    print("-" * 70 + "\n")
