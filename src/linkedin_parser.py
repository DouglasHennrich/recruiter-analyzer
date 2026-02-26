"""
linkedin_parser.py
------------------
Parser especializado para perfis de candidatos exportados do LinkedIn como
arquivos de texto (.txt).

O texto de entrada é obtido copiando o conteúdo da página de perfil do LinkedIn
(ou do LinkedIn Recruiter) e colando em um arquivo .txt salvo em UTF-8.

Responsabilidades:
  - Remover ruído da interface do LinkedIn (reações, botões, contadores etc.)
  - Detectar e normalizar cabeçalhos de seção duplicados ("SobreSobre" → "sobre")
  - Segmentar o perfil nas seções canônicas do sistema (experiencia, habilidades…)
  - Inferir o nome do candidato (primeira linha significativa do perfil)
  - Detectar URLs de LinkedIn e GitHub presentes no texto
  - Retornar um objeto CandidatoRaw compatível com o restante do pipeline

Uso programático:
    from linkedin_parser import processar_arquivo_linkedin, processar_pasta_linkedin

    candidato = processar_arquivo_linkedin("perfis/joao_silva.txt")
    candidatos = processar_pasta_linkedin("perfis/")

Integração com analyzer.py:
    Passe --pasta-linkedin <diretório> para processar arquivos .txt do LinkedIn
    em conjunto com os PDFs da --pasta principal.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# Reutiliza a estrutura de dados compartilhada com o resto do pipeline
from pdf_parser import CandidatoRaw


# ---------------------------------------------------------------------------
# Mapeamento de seções do LinkedIn (PT-BR) → chave canônica interna
# O mesmo conjunto de chaves é usado pelo scorer.py e exporter.py
# ---------------------------------------------------------------------------

_LINKEDIN_SECTIONS: dict[str, str] = {
    "sobre": "sobre",
    "em destaque": "destaque",
    "atividades": "atividades",
    "publicações": "atividades",
    "experiência": "experiencia",
    "formação acadêmica": "educacao",
    "formação": "educacao",
    "licenças e certificados": "certificacoes",
    "certificados": "certificacoes",
    "competências": "habilidades",
    "habilidades": "habilidades",
    "recomendações": "recomendacoes",
    "reconhecimentos": "reconhecimentos",
    "projetos": "projetos",
    "idiomas": "idiomas",
    "voluntariado": "voluntariado",
}

# Chaves ordenadas do mais longo ao mais curto para evitar matches parciais
# ("formação acadêmica" deve ser testado antes de "formação")
_SECOES_ORDENADAS = sorted(_LINKEDIN_SECTIONS.keys(), key=len, reverse=True)


# ---------------------------------------------------------------------------
# Padrões de ruído da interface do LinkedIn
# Cada regex é testada linha a linha; linhas que caem num padrão são descartadas.
# ---------------------------------------------------------------------------

_NOISE_PATTERNS: list[re.Pattern[str]] = [
    # Grau de conexão: "Conexão de 2º grau2º", "2º"
    re.compile(r'^Conexão de \d[ºª°].*$', re.IGNORECASE),
    re.compile(r'^\d[ºª°]\+?\s*grau.*$', re.IGNORECASE),
    re.compile(r'^\d[ºª°]\+?\s*$'),

    # Contadores sociais
    re.compile(r'^\+?\s*de\s+[\d.,]+\s+conexões?$', re.IGNORECASE),
    re.compile(r'^\d[\d.,]*\s+seguidores?$', re.IGNORECASE),
    re.compile(r'^\d+\s*comentário(s)?$', re.IGNORECASE),
    re.compile(r'^\d+\s*compartilhamento(s)?$', re.IGNORECASE),

    # Botões / ações da interface
    re.compile(r'^Seguir$', re.IGNORECASE),
    re.compile(r'^Seguindo$', re.IGNORECASE),
    re.compile(r'^Mensagem$', re.IGNORECASE),
    re.compile(r'^Mais$', re.IGNORECASE),
    re.compile(r'^Visualizar no Recruiter$', re.IGNORECASE),
    re.compile(r'^Exibir credencial$', re.IGNORECASE),
    re.compile(r'^Exibir todas as \d+.*$', re.IGNORECASE),
    re.compile(r'^Exibir todas as experiências?$', re.IGNORECASE),
    re.compile(r'^Exibir todas as \d+ licenças.*$', re.IGNORECASE),

    # Reações de post (like, celebrate, love…)
    re.compile(
        r'^(like|celebrate|love|support|insightful|funny|curious)+'
        r'(\s*\d+)?$',
        re.IGNORECASE,
    ),

    # Marcadores de imagem / mídia
    re.compile(r'^Não foi fornecido texto alternativo.*$', re.IGNORECASE),
    re.compile(r'^Ative para ver a imagem maior\.$', re.IGNORECASE),
    re.compile(r'^Foto do perfil de .+$', re.IGNORECASE),
    re.compile(r'^Ver link do gráfico de .+$', re.IGNORECASE),

    # Carimbo de tempo de publicação no feed
    re.compile(r'^\d+\s*d\s*•.*$', re.IGNORECASE),   # "6 d • Há 6 dias"
    re.compile(r'^\d+\s*sem\b.*$', re.IGNORECASE),    # "2 sem • Há 2 semanas"
    re.compile(r'^Há \d+ \w+.*editado.*$', re.IGNORECASE),
    re.compile(r'^Editado\s*•.*$', re.IGNORECASE),
    re.compile(r'^Visível a todos.*$', re.IGNORECASE),

    # Duplicações de rótulo de seção nos posts ("Publicação\nPublicação")
    re.compile(r'^(Publicação|Publicações)(Publicação|Publicações)?$', re.IGNORECASE),

    # Metadados de emprego redundantes
    re.compile(r'^(Tempo integral|Part.time|Freelance|Autônomo)\s*·.*$', re.IGNORECASE),
    re.compile(r'^(Remota?|Híbrida?|Presencial)(Remota?|Híbrida?|Presencial)?$', re.IGNORECASE),
    re.compile(r'^O LinkedIn me ajudou a conseguir esse .*$', re.IGNORECASE),

    # Certificados/credenciais
    re.compile(r'^Certificado(Certificado)?$', re.IGNORECASE),
    re.compile(r'^Código da credencial\s+\w+$', re.IGNORECASE),
    re.compile(r'^Emitido em .+(?:·.*)?$', re.IGNORECASE),

    # Recomendações de competência
    re.compile(r'^\d+ (recomendações?|recomendação) de competências?$', re.IGNORECASE),
    re.compile(r'^Competência recomendada por \d+.*$', re.IGNORECASE),
    re.compile(r'^Recomendada por \d+ colegas.*$', re.IGNORECASE),

    # Logos / empresa na listagem de competências
    re.compile(r'^Logo da empresa .*$', re.IGNORECASE),
    re.compile(r'^\d+ experiências? n.+$', re.IGNORECASE),

    # Contador de posts carregados
    re.compile(r'^\d+\s+[Pp]ubli(cações?|cação)\s+publi.*carregadas?$', re.IGNORECASE),

    # Badge usuário verificado dentro de posts compartilhados
    re.compile(r'^Usuário verificado\s*·.*$', re.IGNORECASE),

    # "Gabriel Oliveira, Bruno Bilheri Monteiro, e mais 20 conexões em comum…"
    re.compile(r'^[\w\s,]+e mais \d+ conexões? em comum.*$', re.IGNORECASE),

    # Abas de atividade: "Publicações  Comentários  Imagens"
    re.compile(r'^(Publicações\s+Comentários\s+Imagens)$', re.IGNORECASE),

    # Link interno do Medium / blog no cabeçalho
    re.compile(r'^Confira meu\s+\w+\s*$', re.IGNORECASE),
]

# Regex para período de emprego:
# "jan de 2023 - mar de 2024 · 1 ano 3 meses"
# "set de 2024 - o momento · 1 ano 6 meses"
# "De set de 2024 até o momento · 1 ano 6 meses"
_RE_EMPLOYMENT_PERIOD = re.compile(
    r'^(?:De\s+)?'
    r'(?:(?:jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)\s+de\s+\d{4}|\d{4}|o momento)'
    r'\s*[-–até]+\s*'
    r'(?:(?:jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)\s+de\s+\d{4}|o momento)'
    r'(?:\s*·.*)?$',
    re.IGNORECASE,
)

# Regex para período condensado numa linha duplicada:
# "De jan de 2023 até mar de 2024De jan de 2023 até mar de 2024"
_RE_DUPLICATED_PERIOD = re.compile(
    r'^(De\s+.+?até\s+.+?)\1$',
    re.IGNORECASE,
)

# Detecção de perfis online
_RE_LINKEDIN_URL = re.compile(r'linkedin\.com/in/[\w\-]+', re.IGNORECASE)
_RE_GITHUB_URL   = re.compile(r'github\.com/[\w\-]+',     re.IGNORECASE)


# ---------------------------------------------------------------------------
# Detecção de cabeçalho de seção
# ---------------------------------------------------------------------------

def _detectar_secao(linha: str) -> str | None:
    """
    Retorna a chave canônica da seção se a linha for um cabeçalho do LinkedIn.
    Lida com duplicações concatenadas comuns no copy-paste do LinkedIn:
      "SobreSobre"                         → "sobre"
      "Formação acadêmicaFormação acadêmica" → "educacao"
      "Licenças e certificadosLicenças e certificados" → "certificacoes"

    Retorna None se a linha não for um cabeçalho reconhecido.
    """
    texto = linha.strip()
    texto_lower = texto.lower()

    for secao_pt in _SECOES_ORDENADAS:
        comprimento = len(secao_pt)

        # Match exato
        if texto_lower == secao_pt:
            return _LINKEDIN_SECTIONS[secao_pt]

        # Duplicação concatenada (sem espaço): "sobreSobre" → len == 2×comprimento
        if len(texto_lower) == comprimento * 2:
            if texto_lower[:comprimento] == secao_pt:
                return _LINKEDIN_SECTIONS[secao_pt]

        # Duplicação com espaço entre: "sobre sobre"
        candidato_duplo = secao_pt + " " + secao_pt
        if texto_lower == candidato_duplo:
            return _LINKEDIN_SECTIONS[secao_pt]

    return None


# ---------------------------------------------------------------------------
# Limpeza de ruído
# ---------------------------------------------------------------------------

def _linha_e_ruido(linha: str) -> bool:
    """Retorna True se a linha deve ser descartada por ser ruído da interface."""
    linha_strip = linha.strip()
    if not linha_strip:
        return False  # linhas em branco são preservadas (servem como separadores)

    # Período de emprego (duplicado ou não) — preservado apenas para contexto,
    # mas pode ser removido pois não agrega ao conteúdo semântico
    if _RE_EMPLOYMENT_PERIOD.match(linha_strip):
        return True
    if _RE_DUPLICATED_PERIOD.match(linha_strip):
        return True

    # Verifica cada padrão de ruído
    for padrao in _NOISE_PATTERNS:
        if padrao.match(linha_strip):
            return True

    return False


def _limpar_texto(texto: str) -> str:
    """
    Remove ruído linha a linha e colapsa múltiplas linhas em branco consecutivas.
    """
    linhas_limpas: list[str] = []
    linhas_em_branco_consecutivas = 0

    for linha in texto.splitlines():
        if _linha_e_ruido(linha):
            continue

        if not linha.strip():
            linhas_em_branco_consecutivas += 1
            if linhas_em_branco_consecutivas <= 1:
                linhas_limpas.append("")
        else:
            linhas_em_branco_consecutivas = 0
            linhas_limpas.append(linha)

    return "\n".join(linhas_limpas).strip()


# ---------------------------------------------------------------------------
# Extração de nome
# ---------------------------------------------------------------------------

def _inferir_nome(linhas: list[str]) -> str:
    """
    Infere o nome do candidato a partir das primeiras linhas do perfil.

    O perfil do LinkedIn começa com o nome completo na primeira linha não vazia,
    antes de qualquer outra informação (grau de conexão, cargo, empresa etc.).
    """
    for linha in linhas[:10]:  # limita a busca às primeiras 10 linhas
        linha = linha.strip()
        if not linha:
            continue
        if _linha_e_ruido(linha):
            continue
        palavras = linha.split()
        # Nome típico: 2–6 palavras, sem dígitos, sem dois-pontos
        if 2 <= len(palavras) <= 6 and not re.search(r'[\d:|]', linha):
            return linha
    return "Desconhecido"


# ---------------------------------------------------------------------------
# Segmentação em seções
# ---------------------------------------------------------------------------

def _segmentar_secoes(texto_limpo: str) -> dict[str, str]:
    """
    Divide o texto do perfil nas seções canônicas do pipeline.

    Retorna dict {chave_canônica: texto_da_seção}.
    A seção "header" contém tudo antes do primeiro cabeçalho reconhecido
    (nome, cargo atual, localização, sobre-resumido no topo).
    """
    secoes: dict[str, str] = {}
    secao_atual = "header"
    buffer: list[str] = []

    for linha in texto_limpo.splitlines():
        chave = _detectar_secao(linha)
        if chave is not None:
            # Fecha seção anterior
            secoes[secao_atual] = "\n".join(buffer).strip()
            secao_atual = chave
            buffer = []
        else:
            buffer.append(linha)

    # Fecha última seção
    secoes[secao_atual] = "\n".join(buffer).strip()
    return secoes


# ---------------------------------------------------------------------------
# Detecção de perfis online
# ---------------------------------------------------------------------------

def _detectar_perfis(texto: str) -> tuple[str, str]:
    """
    Detecta URLs de LinkedIn e GitHub no texto.
    Retorna (url_linkedin, url_github).
    """
    linkedin_match = _RE_LINKEDIN_URL.search(texto)
    github_match   = _RE_GITHUB_URL.search(texto)
    return (
        linkedin_match.group() if linkedin_match else "",
        github_match.group()   if github_match   else "",
    )


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------

def processar_arquivo_linkedin(caminho: str | Path) -> CandidatoRaw:
    """
    Processa um único arquivo .txt exportado do LinkedIn.

    Retorna um CandidatoRaw pronto para o pipeline de scoring.
    Em caso de erro, retorna um objeto com o campo `erro` preenchido.
    """
    caminho = Path(caminho)
    try:
        texto_bruto = caminho.read_text(encoding="utf-8", errors="replace")

        # Remove ruído da interface do LinkedIn
        texto_limpo = _limpar_texto(texto_bruto)

        # Infere nome a partir das primeiras linhas do texto bruto
        # (antes da limpeza, para ter contexto da posição do nome)
        linhas_brutas = texto_bruto.splitlines()
        nome = _inferir_nome(linhas_brutas)

        # Segmenta em seções
        secoes = _segmentar_secoes(texto_limpo)

        # Detecta perfis online
        linkedin, github = _detectar_perfis(texto_bruto)

        # Estimativa de "páginas": ~50 linhas por página (convenção interna)
        npaginas = max(1, len(texto_limpo.splitlines()) // 50)

        return CandidatoRaw(
            arquivo=caminho.name,
            nome=nome,
            texto_completo=texto_limpo,
            paginas=npaginas,
            metadados={"fonte": "linkedin_txt"},
            secoes=secoes,
            perfil_linkedin=linkedin,
            perfil_github=github,
        )

    except Exception as exc:  # noqa: BLE001
        return CandidatoRaw(
            arquivo=caminho.name,
            nome="Desconhecido",
            texto_completo="",
            paginas=0,
            erro=str(exc),
        )


def processar_pasta_linkedin(
    pasta: str | Path,
    workers: int = 4,
) -> list[CandidatoRaw]:
    """
    Processa todos os arquivos .txt encontrados em *pasta* em paralelo,
    tratando cada um como um perfil do LinkedIn.

    Arquivos com erro de leitura são incluídos na lista com `erro` preenchido.

    Args:
        pasta:   Caminho para a pasta com os arquivos .txt dos candidatos.
        workers: Número de threads paralelas para leitura. Padrão: 4.

    Returns:
        Lista de CandidatoRaw ordenada alfabeticamente pelo nome do arquivo.

    Raises:
        NotADirectoryError: Se *pasta* não existir ou não for um diretório.
        FileNotFoundError:  Se nenhum arquivo .txt for encontrado em *pasta*.
    """
    pasta = Path(pasta)
    if not pasta.is_dir():
        raise NotADirectoryError(f"Pasta não encontrada: {pasta}")

    arquivos = sorted(pasta.glob("*.txt"))
    if not arquivos:
        raise FileNotFoundError(f"Nenhum arquivo .txt encontrado em: {pasta}")

    resultados_map: dict[str, CandidatoRaw] = {}

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futuros = {
            executor.submit(processar_arquivo_linkedin, arq): arq
            for arq in arquivos
        }
        for futuro in as_completed(futuros):
            candidato = futuro.result()
            status = f"ERRO: {candidato.erro}" if candidato.erro else "OK"
            print(f"  [{status}] {candidato.arquivo}")
            resultados_map[candidato.arquivo] = candidato

    return [
        resultados_map[a.name]
        for a in arquivos
        if a.name in resultados_map
    ]
