"""
analyzer.py
-----------
Ponto de entrada principal para análise de candidatos via linha de comando.

As fontes de candidatos são detectadas automaticamente:
  - pdfs/           → PDFs e DOCXs processados pelo pdf_parser
  - linkedin-docs/  → Arquivos .txt exportados do LinkedIn, processados pelo linkedin_parser

Ambas as pastas podem existir ao mesmo tempo; os candidatos são mesclados antes
do ranking. Cada pasta é opcional — basta ter ao menos uma com arquivos.

Uso básico:
    python analyzer.py \\
        --cargo "Engenheiro de Software" \\
        --senioridade "Sênior" \\
        --modelo "Remoto" \\
        --tecnicos "Python,AWS,Kafka" \\
        --dominio "fintech,pagamentos" \\
        --nice "Go,Rust" \\
        --espelho ./espelho.pdf \\
        --saida ranking.xlsx

Uso com arquivo de requisitos JSON:
    python analyzer.py --requisitos requisitos.json

Formato do JSON de requisitos:
    {
        "cargo": "Engenheiro de Software",
        "senioridade": "Sênior",
        "modelo_trabalho": "Remoto",
        "must_haves_tecnicos": ["Python", "AWS", "Kafka"],
        "must_haves_dominio": ["fintech", "pagamentos"],
        "nice_to_have": ["Go", "Rust"]
    }
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Garante que o diretório src/ está no path quando executado diretamente
sys.path.insert(0, str(Path(__file__).parent))

from pdf_parser import processar_pasta, processar_pdf
from linkedin_parser import processar_pasta_linkedin, processar_arquivo_linkedin
from scorer import Pesos, Requisitos, avaliar_candidatos
from exporter import exportar_xlsx, imprimir_ranking


# ---------------------------------------------------------------------------
# Parsing de argumentos
# ---------------------------------------------------------------------------

def _construir_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="analyzer",
        description=(
            "Analisa candidatos e gera ranking com score.\n"
            "Fontes suportadas (detecção automática):\n"
            "  pdfs/          — arquivos .pdf e .docx (pdf_parser)\n"
            "  linkedin-docs/ — arquivos .txt exportados do LinkedIn (linkedin_parser)"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    p.add_argument(
        "--saida", "-o",
        default=None,
        help="Caminho do arquivo .xlsx de saída. Padrão: ranking_candidatos_<timestamp>.xlsx",
    )
    p.add_argument(
        "--requisitos", "-r",
        default=None,
        help="Arquivo JSON com os requisitos da vaga (substitui os argumentos individuais).",
    )

    # Argumentos individuais de requisitos (usados quando --requisitos não é fornecido)
    vaga = p.add_argument_group("Requisitos da vaga")
    vaga.add_argument("--cargo",       default="", help="Título do cargo.")
    vaga.add_argument("--senioridade", default="", help="Nível de senioridade esperado.")
    vaga.add_argument("--modelo",      default="", help="Modelo de trabalho (Remoto/Híbrido/Presencial).")
    vaga.add_argument(
        "--tecnicos",
        default="",
        help="Must haves técnicos separados por vírgula. Ex: Python,AWS,Kafka",
    )
    vaga.add_argument(
        "--dominio",
        default="",
        help="Must haves de domínio separados por vírgula. Ex: fintech,pagamentos",
    )
    vaga.add_argument(
        "--nice",
        default="",
        help="Nice to have separados por vírgula. Ex: Go,Rust",
    )
    vaga.add_argument(
        "--espelho",
        default=None,
        help="Caminho para o PDF do perfil espelho (candidato ideal de referência).",
    )
    return p


def _csv_para_lista(valor: str) -> list[str]:
    """Converte string CSV em lista, removendo espaços e entradas vazias."""
    return [v.strip() for v in valor.split(",") if v.strip()]


def _carregar_requisitos(args: argparse.Namespace) -> Requisitos:
    """Constrói o objeto Requisitos a partir dos argumentos da CLI ou de um JSON."""
    if args.requisitos:
        caminho_json = Path(args.requisitos)
        if not caminho_json.is_file():
            print(f"[ERRO] Arquivo de requisitos não encontrado: {caminho_json}", file=sys.stderr)
            sys.exit(1)
        with open(caminho_json, encoding="utf-8") as f:
            dados = json.load(f)

        pesos = Pesos.do_dict(dados.get("pesos", {})) if "pesos" in dados else Pesos()

        return Requisitos(
            cargo=dados.get("cargo", ""),
            senioridade=dados.get("senioridade", ""),
            modelo_trabalho=dados.get("modelo_trabalho", ""),
            must_haves_tecnicos=dados.get("must_haves_tecnicos", []),
            must_haves_dominio=dados.get("must_haves_dominio", []),
            nice_to_have=dados.get("nice_to_have", []),
            pesos=pesos,
        )

    return Requisitos(
        cargo=args.cargo,
        senioridade=args.senioridade,
        modelo_trabalho=args.modelo,
        must_haves_tecnicos=_csv_para_lista(args.tecnicos),
        must_haves_dominio=_csv_para_lista(args.dominio),
        nice_to_have=_csv_para_lista(args.nice),
    )


# ---------------------------------------------------------------------------
# Função principal
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = _construir_parser()
    args = parser.parse_args(argv)

    # 1. Carregar requisitos
    requisitos = _carregar_requisitos(args)

    # 2. Carregar perfil espelho
    # Prioridade: --espelho (PDF/DOCX explícito) → linkedin-docs/espelho.txt → sem espelho
    if args.espelho:
        print(f"\n[INFO] Carregando perfil espelho: {args.espelho}")
        espelho = processar_pdf(args.espelho)
        if espelho.erro:
            print(f"[AVISO] Não foi possível ler o perfil espelho: {espelho.erro}", file=sys.stderr)
        else:
            requisitos.perfil_espelho_texto = espelho.texto_completo
            print(f"[INFO] Perfil espelho carregado: {espelho.nome}")
    else:
        espelho_txt = Path(__file__).resolve().parent.parent / "linkedin-docs" / "espelho.txt"
        if espelho_txt.is_file():
            print(f"\n[INFO] Perfil espelho LinkedIn encontrado: {espelho_txt}")
            espelho = processar_arquivo_linkedin(espelho_txt)
            if espelho.erro:
                print(f"[AVISO] Não foi possível ler o espelho LinkedIn: {espelho.erro}", file=sys.stderr)
            else:
                requisitos.perfil_espelho_texto = espelho.texto_completo
                print(f"[INFO] Perfil espelho carregado: {espelho.nome}")

    # Raiz do projeto: dois níveis acima de src/analyzer.py — funciona
    # independente de onde o comando é executado (src/, raiz, etc.)
    base = Path(__file__).resolve().parent.parent
    candidatos: list = []

    # 3. PDFs/DOCXs — pasta fixa "pdfs/"
    pasta_pdfs = base / "pdfs"
    if pasta_pdfs.is_dir() and (any(pasta_pdfs.glob("*.pdf")) or any(pasta_pdfs.glob("*.docx"))):
        print(f"\n[INFO] PDFs/DOCXs encontrados em: {pasta_pdfs}")
        try:
            candidatos_pdf = processar_pasta(pasta_pdfs)
            candidatos.extend(candidatos_pdf)
            print(f"[INFO] {len(candidatos_pdf)} arquivo(s) PDF/DOCX carregado(s).")
        except Exception as exc:  # noqa: BLE001
            print(f"[AVISO] PDF parser: {exc}", file=sys.stderr)
    else:
        print(f"\n[INFO] Nenhum PDF/DOCX encontrado em '{pasta_pdfs}' — pdf_parser ignorado.")

    # 4. Perfis LinkedIn (.txt) — pasta fixa "linkedin-docs/"
    pasta_linkedin = base / "linkedin-docs"
    if pasta_linkedin.is_dir() and any(pasta_linkedin.glob("*.txt")):
        print(f"[INFO] Perfis LinkedIn encontrados em: {pasta_linkedin}")
        try:
            candidatos_linkedin = processar_pasta_linkedin(pasta_linkedin)
            # exclui espelho.txt — não é um candidato, é perfil de referência
            candidatos_linkedin = [c for c in candidatos_linkedin if c.arquivo != "espelho.txt"]
            candidatos.extend(candidatos_linkedin)
            print(f"[INFO] {len(candidatos_linkedin)} perfil(is) LinkedIn carregado(s).")
        except Exception as exc:  # noqa: BLE001
            print(f"[AVISO] LinkedIn parser: {exc}", file=sys.stderr)
    else:
        print(f"[INFO] Nenhum .txt encontrado em '{pasta_linkedin}' — linkedin_parser ignorado.")

    total = len(candidatos)
    erros = sum(1 for c in candidatos if c.erro)
    print(f"\n[INFO] {total} candidato(s) carregado(s) — {erros} erro(s) de leitura.\n")

    if total == 0:
        print(
            "[ERRO] Nenhum candidato encontrado.\n"
            "       Adicione PDFs/DOCXs em 'pdfs/' ou perfis LinkedIn (.txt) em 'linkedin-docs/'",
            file=sys.stderr,
        )
        return 1

    # 4. Avaliar e rankear
    resultados = avaliar_candidatos(candidatos, requisitos)

    # 5. Exibir no terminal
    imprimir_ranking(resultados)

    # 6. Exportar xlsx
    caminho_saida = exportar_xlsx(resultados, args.saida)
    print(f"[INFO] Planilha exportada: {caminho_saida}\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
