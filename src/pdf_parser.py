"""
pdf_parser.py
-------------
Utilidades para extração de texto de arquivos PDF e DOCX de perfis de candidatos.
Suporta pdfplumber como extrator principal e PyMuPDF (fitz) como fallback para PDF.
Suporta python-docx para arquivos .docx.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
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

try:
    from docx import Document as DocxDocument  # type: ignore
    _DOCX_AVAILABLE = True
except ImportError:
    _DOCX_AVAILABLE = False

# Regex para detectar perfis online no texto
_RE_GITHUB = re.compile(r'github\.com/[\w\-]+', re.IGNORECASE)
_RE_LINKEDIN = re.compile(r'linkedin\.com/in/[\w\-]+', re.IGNORECASE)

# Slug válido: apenas letras, números e hifens
_RE_SLUG_VALIDO = re.compile(r'^[\w\-]+$')

# Padrão alternativo: token imediatamente antes de "(LinkedIn)" em qualquer linha
# Cobre o layout: 'claudiomoraesjunior (LinkedIn) ...'
_RE_SLUG_ANTES_MARCADOR = re.compile(r'([\w][\w\-]*)\s+\(LinkedIn\)', re.IGNORECASE)

# Mapa de seções do currículo para segmentação contextual
_SECTION_HEADERS: dict[str, list[str]] = {
    "experiencia": [
        "experiência", "experience", "histórico profissional", "work history",
        "atuação profissional", "emprego", "employment",
    ],
    "habilidades": [
        "habilidades", "skills", "competências", "tecnologias",
        "conhecimentos técnicos", "technical skills", "stack",
    ],
    "educacao": [
        "educação", "education", "formação", "academic", "graduação",
        "curso superior", "ensino",
    ],
    "projetos": [
        "projetos", "projects", "portfolio", "portfólio", "trabalhos",
    ],
    "certificacoes": [
        "certificações", "certifications", "cursos", "certificados",
        "treinamentos", "trainings",
    ],
    "idiomas": ["idiomas", "languages", "línguas"],
}


# ---------------------------------------------------------------------------
# Estrutura de dados
# ---------------------------------------------------------------------------

@dataclass
class CandidatoRaw:
    """Dados brutos extraídos de um PDF/DOCX de candidato."""
    arquivo: str
    nome: str
    texto_completo: str
    paginas: int
    erro: str | None = None
    metadados: dict = field(default_factory=dict)
    secoes: dict[str, str] = field(default_factory=dict)       # NOVO: texto por seção detectada
    perfil_github: str = ""                                     # NOVO: URL do GitHub
    perfil_linkedin: str = ""                                   # NOVO: URL do LinkedIn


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


def _extrair_com_docx(caminho: Path) -> tuple[str, int, dict]:
    """Extrai texto de arquivo .docx usando python-docx."""
    if not _DOCX_AVAILABLE:
        raise ImportError(
            "python-docx não encontrado. Instale com: pip install python-docx"
        )
    doc = DocxDocument(str(caminho))
    paragrafos = [p.text for p in doc.paragraphs if p.text.strip()]
    # Extrai texto de tabelas também
    for tabela in doc.tables:
        for linha in tabela.rows:
            for celula in linha.cells:
                if celula.text.strip():
                    paragrafos.append(celula.text.strip())
    texto = "\n".join(paragrafos)
    return texto.strip(), 1, {}


def extrair_texto(caminho: str | Path) -> tuple[str, int, dict]:
    """
    Extrai o texto de um PDF ou DOCX.

    Returns:
        (texto, número_de_páginas, metadados)
    """
    caminho = Path(caminho)
    ext = caminho.suffix.lower()

    if ext == ".docx":
        return _extrair_com_docx(caminho)
    # PDF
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

    # 2. Primeira linha com aparência de nome próprio (2-5 palavras, sem dígitos,
    #    não parece ser um cabeçalho de seção como "Experiencia Profissional")
    todos_headers = {h for aliases in _SECTION_HEADERS.values() for h in aliases}
    for linha in texto.split("\n"):
        linha = linha.strip()
        if not linha:
            continue
        palavras = linha.split()
        if 2 <= len(palavras) <= 5 and not re.search(r"\d", linha):
            if linha.lower() not in todos_headers:
                return linha

    return "Desconhecido"


def _segmentar_secoes(texto: str) -> dict[str, str]:
    """
    Segmenta o texto do currículo em seções (experiência, habilidades, educação...)
    Retorna um dict {nome_secao: texto_da_secao}.
    """
    secoes: dict[str, str] = {}
    linhas = texto.split("\n")
    secao_atual = "header"  # texto antes da primeira seção reconhecida
    buffer: list[str] = []

    for linha in linhas:
        linha_lower = linha.lower().strip()
        encontrou_secao = False
        for nome_secao, aliases in _SECTION_HEADERS.items():
            if any(linha_lower == alias or linha_lower.startswith(alias + " ") for alias in aliases):
                # Fecha seção anterior
                secoes[secao_atual] = "\n".join(buffer).strip()
                secao_atual = nome_secao
                buffer = []
                encontrou_secao = True
                break
        if not encontrou_secao:
            buffer.append(linha)

    # Fecha última seção
    secoes[secao_atual] = "\n".join(buffer).strip()
    return secoes


def _reconstruir_slug_linkedin(texto: str) -> str:
    """
    Reconstrói a URL do LinkedIn mesmo quando fragmentada por quebras de linha,
    problema frequente em PDFs exportados do LinkedIn com layout de 2 colunas.

    Exemplo de fragmentação real:
        'www.linkedin.com/in/marcelo- MSc Eng'   <- col1 + col2 intercalados
        'franceschi-bianchi-msc-eng-'
        'aa183612 (LinkedIn) ...'

    Estratégia:
        A partir de 'linkedin.com/in/', percorre as linhas e coleta o primeiro
        token de cada linha que seja um slug válido. Continua para a próxima
        linha somente se o slug acumulado já tem caracteres E termina em '-'
        (indica truncamento explícito do LinkedIn). Tokens em linhas subsequentes
        só são aceitos se forem inteiramente minúsculos/numéricos (exclui palavras
        comuns do texto como 'Data', 'Machine', 'Gerente' etc.).
    """
    idx = texto.lower().find('linkedin.com/in/')
    if idx == -1:
        return ""

    # Tudo a partir do slug (após 'linkedin.com/in/')
    resto = texto[idx + len('linkedin.com/in/'):]
    linhas = resto.split('\n')

    slug_acumulado = ""
    for linha_idx, linha in enumerate(linhas):
        linha = linha.strip()
        if not linha:
            continue

        # Primeiro token da linha (antes do primeiro espaço)
        primeiro_token = linha.split()[0] if linha.split() else ""
        if not primeiro_token or not _RE_SLUG_VALIDO.match(primeiro_token):
            if slug_acumulado:
                break
            continue

        # Tokens de linhas SUBSEQUENTES (linha_idx > 0) só são aceitos se:
        # 1. O slug já acumulado termina com '-' (foi explicitamente truncado)
        # 2. O token é todo minúsculo/numérico (não é palavra do corpo do texto)
        if linha_idx > 0:
            if not slug_acumulado.endswith('-'):
                break
            if not primeiro_token.islower() and not primeiro_token.isdigit():
                # Token começa ou contém maiúscula — é texto do currículo, não slug
                break

        # Slugs do LinkedIn são sempre minúsculos. Se o token inicia com maiúscula
        # (ex: 'Data', 'Machine', 'PhD') é texto do currículo, não parte do slug.
        if primeiro_token[0].isupper():
            if slug_acumulado:
                break
            continue

        slug_acumulado += primeiro_token

        # Slug completo (não termina com '-'): não precisa de mais linhas
        if not slug_acumulado.endswith('-'):
            break

    # Remove hífen residual no final
    slug = slug_acumulado.rstrip('-')
    if not slug:
        return ""
    return f"linkedin.com/in/{slug}"


def _detectar_perfis_online(texto: str) -> tuple[str, str]:
    """
    Detecta URLs de GitHub e LinkedIn no texto do currículo.

    Para o LinkedIn, usa duas estratégias em ordem:
    1. Reconstrução de slug a partir de 'linkedin.com/in/' — cobre PDFs onde o
       slug vem logo depois (possivelmente fragmentado em múltiplas linhas).
    2. Padrão '<slug> (LinkedIn)' — cobre PDFs onde o slug fica na linha
       seguinte ao 'linkedin.com/in/' (interceptado pelo texto da coluna direita),
       ex: 'claudiomoraesjunior (LinkedIn) ...'

    Retorna (url_github, url_linkedin).
    """
    github_match = _RE_GITHUB.search(texto)
    github = github_match.group() if github_match else ""

    # Estratégia 1: reconstrução a partir de 'linkedin.com/in/'
    linkedin = _reconstruir_slug_linkedin(texto)

    # Estratégia 2: fallback — token antes de '(LinkedIn)'
    if not linkedin:
        marcador_match = _RE_SLUG_ANTES_MARCADOR.search(texto)
        if marcador_match:
            slug = marcador_match.group(1).rstrip('-')
            if slug:
                linkedin = f"linkedin.com/in/{slug}"

    return github, linkedin


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------

def processar_pdf(caminho: str | Path) -> CandidatoRaw:
    """
    Processa um único arquivo PDF ou DOCX e retorna um CandidatoRaw.
    Em caso de erro, retorna um objeto com o campo `erro` preenchido.
    """
    caminho = Path(caminho)
    try:
        texto, npaginas, metadados = extrair_texto(caminho)
        nome = _inferir_nome(texto, metadados)
        secoes = _segmentar_secoes(texto)
        github, linkedin = _detectar_perfis_online(texto)
        return CandidatoRaw(
            arquivo=caminho.name,
            nome=nome,
            texto_completo=texto,
            paginas=npaginas,
            metadados=metadados,
            secoes=secoes,
            perfil_github=github,
            perfil_linkedin=linkedin,
        )
    except Exception as exc:  # noqa: BLE001
        return CandidatoRaw(
            arquivo=caminho.name,
            nome="Desconhecido",
            texto_completo="",
            paginas=0,
            erro=str(exc),
        )


def processar_pasta(
    pasta: str | Path,
    extensoes: tuple[str, ...] = ("*.pdf", "*.docx"),
    workers: int = 4,
) -> list[CandidatoRaw]:
    """
    Processa todos os PDFs e DOCXs encontrados em *pasta* em paralelo.
    Arquivos com erro de leitura são incluídos na lista com o campo `erro` preenchido.
    """
    pasta = Path(pasta)
    if not pasta.is_dir():
        raise NotADirectoryError(f"Pasta não encontrada: {pasta}")

    arquivos: list[Path] = []
    for ext in extensoes:
        if ext == "*.docx" and not _DOCX_AVAILABLE:
            continue
        arquivos.extend(sorted(pasta.glob(ext)))

    # Remove duplicatas mantendo a ordem
    vistos: set[str] = set()
    unicos: list[Path] = []
    for a in arquivos:
        if a.name not in vistos:
            vistos.add(a.name)
            unicos.append(a)
    arquivos = sorted(unicos, key=lambda p: p.name)

    if not arquivos:
        raise FileNotFoundError(f"Nenhum arquivo encontrado em: {pasta}")

    resultados_map: dict[str, CandidatoRaw] = {}

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futuros = {executor.submit(processar_pdf, arq): arq for arq in arquivos}
        for futuro in as_completed(futuros):
            candidato = futuro.result()
            status = f"ERRO: {candidato.erro}" if candidato.erro else "OK"
            print(f"  [{status}] {candidato.arquivo}")
            resultados_map[candidato.arquivo] = candidato

    # Retorna na ordem alfabética do nome do arquivo
    return [resultados_map[a.name] for a in arquivos if a.name in resultados_map]
