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
            "É Desenvolvedor":                "Sim" if getattr(s, "is_desenvolvedor", True) else "Não",
            "Mult. Papel":                    getattr(s, "multiplicador_papel", 1.0),
            "GitHub":                         getattr(r.candidato, "perfil_github", ""),
            "LinkedIn":                       getattr(r.candidato, "perfil_linkedin", ""),
            "Erro de Leitura":                r.candidato.erro or "",
        })

    df = pd.DataFrame(linhas)
    return df


def _aplicar_formatacao(caminho_xlsx: str) -> None:
    """Aplica formatação visual ao arquivo .xlsx já gerado."""

    # Larguras fixas por nome de coluna (em unidades de caractere do Excel)
    # Colunas com wrap_text=True recebem largura fixa; as demais são auto-ajustadas.
    _COL_CONFIG: dict[str, dict] = {
        # Identificação
        "Rank":                      {"width":  6,  "wrap": False, "align": "center"},
        "Nome":                      {"width": 30,  "wrap": False, "align": "left"},
        "Arquivo":                   {"width": 52,  "wrap": True,  "align": "left"},
        "Tier":                      {"width": 10,  "wrap": False, "align": "center"},
        "Score Total":               {"width": 12,  "wrap": False, "align": "center"},
        # Scores por critério
        "Core Experience":           {"width": 16,  "wrap": False, "align": "center"},
        "Mercado Regulado":          {"width": 16,  "wrap": False, "align": "center"},
        "Senioridade":               {"width": 13,  "wrap": False, "align": "center"},
        "Integrações/APIs":          {"width": 15,  "wrap": False, "align": "center"},
        "Segurança/Compliance":      {"width": 18,  "wrap": False, "align": "center"},
        "B2B SaaS":                  {"width": 10,  "wrap": False, "align": "center"},
        "Orientação a Dados":        {"width": 17,  "wrap": False, "align": "center"},
        "Engenharia/Qualidade":      {"width": 18,  "wrap": False, "align": "center"},
        # Campos longos com wrap
        "Tecnologias Encontradas":   {"width": 38,  "wrap": True,  "align": "left"},
        "Domínios Encontrados":      {"width": 28,  "wrap": True,  "align": "left"},
        "Nice to Have Encontrados":  {"width": 40,  "wrap": True,  "align": "left"},
        "Boas Práticas Encontradas": {"width": 40,  "wrap": True,  "align": "left"},
        "Observabilidade Encontrada":{"width": 30,  "wrap": True,  "align": "left"},
        "Gaps":                      {"width": 32,  "wrap": True,  "align": "left"},
        # Perfil
        "É Desenvolvedor":           {"width": 15,  "wrap": False, "align": "center"},
        "Mult. Papel":               {"width": 11,  "wrap": False, "align": "center"},
        "GitHub":                    {"width": 34,  "wrap": False, "align": "left"},
        "LinkedIn":                  {"width": 46,  "wrap": False, "align": "left"},
        "Erro de Leitura":           {"width": 32,  "wrap": True,  "align": "left"},
    }

    wb = load_workbook(caminho_xlsx)

    # -----------------------------------------------------------------------
    # Aba Ranking
    # -----------------------------------------------------------------------
    ws = wb["Ranking"]

    thin = Side(style="thin", color="AAAAAA")
    borda = Border(left=thin, right=thin, top=thin, bottom=thin)

    # Mapeia índice de coluna → configuração
    header_map: dict[int, dict] = {}
    for idx, cell in enumerate(ws[1], start=1):
        cfg = _COL_CONFIG.get(cell.value or "", {"width": None, "wrap": False, "align": "left"})
        header_map[idx] = cfg

    # --- Cabeçalho ---
    header_fill = PatternFill("solid", fgColor=_COR_HEADER)
    header_font = Font(bold=True, color="FFFFFF", size=10)
    for idx, cell in enumerate(ws[1], start=1):
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = borda

    # --- Índice da coluna Tier para cor por linha ---
    col_tier_idx = next(
        (idx for idx, cell in enumerate(ws[1], start=1) if cell.value == "Tier"),
        None,
    )

    # --- Linhas de dados ---
    for row in ws.iter_rows(min_row=2):
        tier_value = row[col_tier_idx - 1].value if col_tier_idx else None
        cor = _COR_TIER.get(tier_value or "", "FFFFFF")
        row_fill = PatternFill("solid", fgColor=cor)

        max_lines = 1  # para calcular altura da linha
        for cell in row:
            cfg = header_map.get(cell.column, {"wrap": False, "align": "left"})
            wrap = cfg["wrap"]
            halign = cfg["align"]
            cell.fill = row_fill
            cell.border = borda
            cell.alignment = Alignment(horizontal=halign, vertical="center", wrap_text=wrap)

            # Estima quantidade de linhas necessárias para wrap
            if wrap and cell.value:
                col_width = _COL_CONFIG.get(
                    ws.cell(row=1, column=cell.column).value or "", {}
                ).get("width", 30)
                texto = str(cell.value)
                linhas_estimadas = max(1, -(-len(texto) // max(col_width, 1)))  # ceil division
                max_lines = max(max_lines, min(linhas_estimadas, 8))  # limite de 8 linhas

        # Altura proporcional ao conteúdo (15pt por linha, mínimo 18)
        ws.row_dimensions[row[0].row].height = max(18, max_lines * 15)

    # --- Larguras das colunas ---
    for idx, cell in enumerate(ws[1], start=1):
        col_name = cell.value or ""
        cfg = _COL_CONFIG.get(col_name, {})
        fixed_width = cfg.get("width")
        col_letter = get_column_letter(idx)
        if fixed_width:
            ws.column_dimensions[col_letter].width = fixed_width
        else:
            # Auto-largura para colunas não mapeadas
            max_len = max(
                (len(str(c.value)) for c in ws[col_letter] if c.value is not None),
                default=10,
            )
            ws.column_dimensions[col_letter].width = min(max_len + 4, 40)

    # --- Cabeçalho: altura fixa ---
    ws.row_dimensions[1].height = 36

    # --- Congelar linha de cabeçalho + colunas Rank e Nome ---
    ws.freeze_panes = "C2"

    # -----------------------------------------------------------------------
    # Aba Justificativas
    # -----------------------------------------------------------------------
    ws_just = wb["Justificativas"]

    for cell in ws_just[1]:
        cell.fill = PatternFill("solid", fgColor=_COR_HEADER)
        cell.font = Font(bold=True, color="FFFFFF", size=10)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = borda

    ws_just.column_dimensions["A"].width = 32   # Nome
    ws_just.column_dimensions["B"].width = 10   # Tier
    ws_just.column_dimensions["C"].width = 90   # Justificativa
    ws_just.row_dimensions[1].height = 30

    for row in ws_just.iter_rows(min_row=2):
        tier_value = row[1].value if len(row) > 1 else None
        cor = _COR_TIER.get(tier_value or "", "FFFFFF")
        row_fill = PatternFill("solid", fgColor=cor)

        just_text = str(row[2].value) if len(row) > 2 and row[2].value else ""
        n_linhas = just_text.count("\n") + 1
        # Cada linha da justificativa pode ter ~90 chars de largura; estima quebras extras
        for linha in just_text.split("\n"):
            n_linhas += max(0, len(linha) // 90)

        for cell in row:
            cell.fill = row_fill
            cell.border = borda
            is_justificativa = cell.column == 3
            cell.alignment = Alignment(
                horizontal="left",
                vertical="top" if is_justificativa else "center",
                wrap_text=is_justificativa,
            )
        ws_just.row_dimensions[row[0].row].height = max(30, n_linhas * 18)

    ws_just.freeze_panes = "A2"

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
