"""
pdf_parser.py
-------------
Utilitários para extração de texto de arquivos PDF de perfis de candidatos.
Suporta pdfplumber como extrator principal e PyMuPDF (fitz) como fallback.
"""

from __future__ import annotations

import re
from pathlib import Path
from dataclasses import dataclass, field


# ---------------------------------------------------------------------------
# Dependências opcionais — tenta importar na ordem de preferência
# ---------------------------------------------------------------------------
try:
    import pdfplumber  # type: ignore
    _PDFPLUMBER_AVAILABLE = True
except ImportError:
    _PDFPLUMBER_AVAILABLE = False

try:
    import fitz  # PyMuPDF  # type: ignore
    _PYMUPDF_AVAILABLE = True
except ImportError:
    _PYMUPDF_AVAILABLE = False

if not _PDFPLUMBER_AVAILABLE and not _PYMUPDF_AVAILABLE:
    raise ImportError(
        "Nenhuma biblioteca de leitura de PDF encontrada. "
        "Instale com: pip install pdfplumber  (ou: pip install pymupdf)"
    )


# ---------------------------------------------------------------------------
# Estrutura de dados
# ---------------------------------------------------------------------------

@dataclass
class CandidatoRaw:
    """Dados brutos extraídos de um PDF de candidato."""
    arquivo: str
    nome: str
    texto_completo: str
    paginas: int
    erro: str | None = None
    metadados: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Funções de extração
# ---------------------------------------------------------------------------

def _extrair_com_pdfplumber(caminho: Path) -> tuple[str, int, dict]:
    """Extrai texto usando pdfplumber."""
    import pdfplumber  # noqa: F811

    texto = ""
    metadados: dict = {}
    with pdfplumber.open(str(caminho)) as pdf:
        metadados = pdf.metadata or {}
        for pagina in pdf.pages:
            conteudo = pagina.extract_text()
            if conteudo:
                texto += conteudo + "\n"
        npaginas = len(pdf.pages)
    return texto.strip(), npaginas, metadados


def _extrair_com_pymupdf(caminho: Path) -> tuple[str, int, dict]:
    """Extrai texto usando PyMuPDF como fallback."""
    import fitz  # noqa: F811

    texto = ""
    metadados: dict = {}
    with fitz.open(str(caminho)) as doc:
        metadados = doc.metadata or {}
        for pagina in doc:
            texto += pagina.get_text() + "\n"
        npaginas = doc.page_count
    return texto.strip(), npaginas, metadados


def extrair_texto(caminho: str | Path) -> tuple[str, int, dict]:
    """
    Extrai o texto de um PDF, usando pdfplumber ou PyMuPDF como fallback.

    Returns:
        (texto, número_de_páginas, metadados)
    """
    caminho = Path(caminho)
    if _PDFPLUMBER_AVAILABLE:
        return _extrair_com_pdfplumber(caminho)
    return _extrair_com_pymupdf(caminho)


def _inferir_nome(texto: str, metadados: dict) -> str:
    """
    Tenta inferir o nome do candidato a partir do texto ou metadados do PDF.

    Estratégias (em ordem de prioridade):
    1. Campo 'Author' nos metadados do PDF
    2. Primeira linha não vazia do texto que pareça um nome próprio
    """
    # 1. Metadados
    autor = metadados.get("Author") or metadados.get("author") or ""
    if autor and len(autor.split()) >= 2:
        return autor.strip()

    # 2. Primeira linha com aparência de nome próprio (2-5 palavras, sem dígitos)
    for linha in texto.split("\n"):
        linha = linha.strip()
        if not linha:
            continue
        palavras = linha.split()
        if 2 <= len(palavras) <= 5 and not re.search(r"\d", linha):
            return linha

    return "Desconhecido"


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------

def processar_pdf(caminho: str | Path) -> CandidatoRaw:
    """
    Processa um único arquivo PDF e retorna um CandidatoRaw.
    Em caso de erro, retorna um objeto com o campo `erro` preenchido.
    """
    caminho = Path(caminho)
    try:
        texto, npaginas, metadados = extrair_texto(caminho)
        nome = _inferir_nome(texto, metadados)
        return CandidatoRaw(
            arquivo=caminho.name,
            nome=nome,
            texto_completo=texto,
            paginas=npaginas,
            metadados=metadados,
        )
    except Exception as exc:  # noqa: BLE001
        return CandidatoRaw(
            arquivo=caminho.name,
            nome="Desconhecido",
            texto_completo="",
            paginas=0,
            erro=str(exc),
        )


def processar_pasta(pasta: str | Path, extensao: str = "*.pdf") -> list[CandidatoRaw]:
    """
    Processa todos os PDFs encontrados em *pasta* e retorna uma lista de CandidatoRaw.
    Arquivos com erro de leitura são incluídos na lista com o campo `erro` preenchido.
    """
    pasta = Path(pasta)
    if not pasta.is_dir():
        raise NotADirectoryError(f"Pasta não encontrada: {pasta}")

    pdfs = sorted(pasta.glob(extensao))
    if not pdfs:
        raise FileNotFoundError(f"Nenhum PDF encontrado em: {pasta}")

    resultados = []
    for pdf in pdfs:
        candidato = processar_pdf(pdf)
        resultados.append(candidato)
        status = f"ERRO: {candidato.erro}" if candidato.erro else "OK"
        print(f"  [{status}] {pdf.name}")

    return resultados
