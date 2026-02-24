"""
analyzer.py
-----------
Ponto de entrada principal para análise de candidatos via linha de comando.

Uso básico:
    python analyzer.py --pasta ./pdfs \\
        --cargo "Engenheiro de Software" \\
        --senioridade "Sênior" \\
        --modelo "Remoto" \\
        --tecnicos "Python,AWS,Kafka" \\
        --dominio "fintech,pagamentos" \\
        --nice "Go,Rust" \\
        --espelho ./espelho.pdf \\
        --saida ranking.xlsx

Uso com arquivo de requisitos JSON:
    python analyzer.py --pasta ./pdfs --requisitos requisitos.json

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
from scorer import Pesos, Requisitos, avaliar_candidatos
from exporter import exportar_xlsx, imprimir_ranking


# ---------------------------------------------------------------------------
# Parsing de argumentos
# ---------------------------------------------------------------------------

def _construir_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="analyzer",
        description="Analisa candidatos a partir de PDFs e gera ranking com score.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    p.add_argument(
        "--pasta", "-p",
        default="pdfs",
        help="Pasta contendo os PDFs dos candidatos. Padrão: ./pdfs",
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

    # 2. Carregar perfil espelho (se fornecido)
    if args.espelho:
        print(f"\n[INFO] Carregando perfil espelho: {args.espelho}")
        espelho = processar_pdf(args.espelho)
        if espelho.erro:
            print(f"[AVISO] Não foi possível ler o perfil espelho: {espelho.erro}", file=sys.stderr)
        else:
            requisitos.perfil_espelho_texto = espelho.texto_completo
            print(f"[INFO] Perfil espelho carregado: {espelho.nome}")

    # 3. Processar PDFs dos candidatos
    print(f"\n[INFO] Lendo PDFs em: {args.pasta}")
    try:
        candidatos = processar_pasta(args.pasta)
    except (NotADirectoryError, FileNotFoundError) as exc:
        print(f"[ERRO] {exc}", file=sys.stderr)
        return 1

    total = len(candidatos)
    erros = sum(1 for c in candidatos if c.erro)
    print(f"[INFO] {total} arquivo(s) processado(s) — {erros} erro(s) de leitura.\n")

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
