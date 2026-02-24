"""
scorer.py
---------
Lógica de pontuação e classificação de candidatos com base nos requisitos da vaga.

Pesos dos critérios:
  - Core experience       : 30%
  - Mercado regulado      : 20%
  - Senioridade           : 15%
  - Integrações/APIs      : 10%
  - Segurança/compliance  : 10%
  - B2B SaaS              : 10%
  - Orientação a dados    :  5%

Quando `must_haves_dominio` estiver vazio, os 20% de "Mercado regulado"
são redistribuídos para "Core experience", totalizando 50%.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pdf_parser import CandidatoRaw


# ---------------------------------------------------------------------------
# Tipos
# ---------------------------------------------------------------------------

Tier = Literal["Tier A", "Tier B", "Tier C", "Fora"]

# Senioridade: mapeamento de aliases para a forma canônica
_ALIASES_SENIORIDADE: dict[str, list[str]] = {
    "júnior": ["junior", "júnior", "jr", "jr."],
    "pleno":  ["pleno", "mid", "mid-level", "pl"],
    "sênior": ["sênior", "senior", "sr", "sr.", "sênior"],
    "especialista": ["especialista", "specialist", "specialist"],
    "staff": ["staff", "principal", "distinguished"],
    "lead":  ["lead", "tech lead", "tech-lead"],
}

# Palavras-chave por critério (usadas para heurística de detecção)
_KW_API = [
    "api", "rest", "restful", "graphql", "grpc", "webhook", "integração",
    "integration", "soap", "openapi", "swagger",
]
_KW_SEGURANCA = [
    "segurança", "security", "compliance", "lgpd", "gdpr", "soc2", "soc 2",
    "iso 27001", "pci-dss", "pci dss", "oauth", "oauth2", "jwt", "mfa",
    "criptografia", "encryption", "pentest",
]
_KW_SAAS = [
    "saas", "b2b", "enterprise", "plataforma", "platform", "multi-tenant",
    "multitenant", "subscription", "assinatura",
]
_KW_DADOS = [
    "dados", "data", "analytics", "dashboard", "métricas", "metrics", "sql",
    "bi", "business intelligence", "etl", "pipeline", "dbt", "spark",
    "databricks", "bigquery", "redshift",
]


# ---------------------------------------------------------------------------
# Estrutura de dados de saída
# ---------------------------------------------------------------------------

@dataclass
class Requisitos:
    """Requisitos da vaga coletados na Etapa 1 do agente."""
    cargo: str
    senioridade: str
    modelo_trabalho: str
    must_haves_tecnicos: list[str]
    must_haves_dominio: list[str] = field(default_factory=list)
    nice_to_have: list[str] = field(default_factory=list)
    perfil_espelho_texto: str = ""  # texto extraído do PDF do perfil espelho, se enviado


@dataclass
class ScoreDetalhado:
    core_experience: float       # 30% (ou 50% sem domínio)
    mercado_regulado: float      # 20% (0% sem domínio)
    senioridade: float           # 15%
    integracoes_apis: float      # 10%
    seguranca_compliance: float  # 10%
    b2b_saas: float              # 10%
    orientacao_dados: float      # 5%
    total: float                 # soma dos critérios

    # Evidências encontradas no texto (para justificativa)
    tecnologias_encontradas: list[str] = field(default_factory=list)
    dominios_encontrados: list[str] = field(default_factory=list)
    nice_to_have_encontrados: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)

    # Flag: domínio foi ignorado?
    dominio_redistribuido: bool = False


@dataclass
class ResultadoCandidato:
    candidato: CandidatoRaw
    tier: Tier
    score: ScoreDetalhado
    justificativa: str


# ---------------------------------------------------------------------------
# Funções auxiliares
# ---------------------------------------------------------------------------

def _normalizar(texto: str) -> str:
    return texto.lower().strip()


def _hits(texto_lower: str, keywords: list[str]) -> list[str]:
    """Retorna as keywords que aparecem no texto."""
    return [k for k in keywords if k.lower() in texto_lower]


def _score_proporcional(hits: int, total: int, peso: float) -> float:
    """Calcula score proporcional ao número de hits em relação ao total esperado."""
    if total == 0:
        return 0.0
    return round(min((hits / total) * peso, peso), 2)


def _score_heuristico(hits: int, threshold: int, peso: float) -> float:
    """Calcula score heurístico (até `threshold` hits para pontuar 100% do peso)."""
    if threshold == 0:
        return 0.0
    return round(min((hits / threshold) * peso, peso), 2)


def _detectar_senioridade(texto_lower: str, senioridade_requerida: str) -> float:
    """
    Retorna 15.0 se evidências de senioridade batem, 5.0 caso contrário,
    ou 10.0 para match parcial (anos de experiência mencionados).
    """
    requerida = _normalizar(senioridade_requerida)
    aliases = _ALIASES_SENIORIDADE.get(requerida, [requerida])

    # Match direto
    if any(alias in texto_lower for alias in aliases):
        return 15.0

    # Heurística: verifica anos de experiência para sênior
    if requerida in ("sênior", "especialista", "staff", "lead"):
        import re
        anos = re.findall(r"(\d+)\s*(?:\+)?\s*anos?", texto_lower)
        if any(int(a) >= 5 for a in anos):
            return 12.0

    return 5.0


# ---------------------------------------------------------------------------
# Pontuação principal
# ---------------------------------------------------------------------------

def calcular_score(candidato: CandidatoRaw, requisitos: Requisitos) -> ScoreDetalhado:
    """Calcula o ScoreDetalhado de um candidato dado os requisitos da vaga."""
    texto_lower = _normalizar(candidato.texto_completo)
    redist = len(requisitos.must_haves_dominio) == 0

    # 1. Core experience
    tec_encontradas = _hits(texto_lower, requisitos.must_haves_tecnicos)
    peso_core = 50.0 if redist else 30.0
    core = _score_proporcional(len(tec_encontradas), len(requisitos.must_haves_tecnicos), peso_core)

    # 2. Mercado regulado
    dom_encontrados = _hits(texto_lower, requisitos.must_haves_dominio)
    mercado = _score_proporcional(len(dom_encontrados), len(requisitos.must_haves_dominio), 20.0) if not redist else 0.0

    # 3. Senioridade
    senioridade = _detectar_senioridade(texto_lower, requisitos.senioridade)

    # 4. Integrações/APIs
    api_hits = _hits(texto_lower, _KW_API)
    integracoes = _score_heuristico(len(api_hits), 3, 10.0)

    # 5. Segurança/compliance
    sec_hits = _hits(texto_lower, _KW_SEGURANCA)
    seguranca = _score_heuristico(len(sec_hits), 3, 10.0)

    # 6. B2B SaaS
    saas_hits = _hits(texto_lower, _KW_SAAS)
    b2b = _score_heuristico(len(saas_hits), 2, 10.0)

    # 7. Orientação a dados
    data_hits = _hits(texto_lower, _KW_DADOS)
    dados = _score_heuristico(len(data_hits), 3, 5.0)

    total = round(core + mercado + senioridade + integracoes + seguranca + b2b + dados, 2)

    # Gaps: must haves técnicos NÃO encontrados
    gaps_tec = [t for t in requisitos.must_haves_tecnicos if t.lower() not in texto_lower]
    gaps_dom = [d for d in requisitos.must_haves_dominio if d.lower() not in texto_lower]
    gaps = gaps_tec + gaps_dom

    # Nice to have encontrados
    nth_encontrados = _hits(texto_lower, requisitos.nice_to_have)

    return ScoreDetalhado(
        core_experience=core,
        mercado_regulado=mercado,
        senioridade=senioridade,
        integracoes_apis=integracoes,
        seguranca_compliance=seguranca,
        b2b_saas=b2b,
        orientacao_dados=dados,
        total=total,
        tecnologias_encontradas=tec_encontradas,
        dominios_encontrados=dom_encontrados,
        nice_to_have_encontrados=nth_encontrados,
        gaps=gaps,
        dominio_redistribuido=redist,
    )


def classificar_tier(score_total: float) -> Tier:
    """Classifica o candidato em Tier A, B, C ou Fora."""
    if score_total >= 75:
        return "Tier A"
    elif score_total >= 55:
        return "Tier B"
    elif score_total >= 35:
        return "Tier C"
    return "Fora"


def _gerar_justificativa(resultado: ResultadoCandidato) -> str:
    """Gera justificativa textual para o candidato."""
    s = resultado.score
    linhas = [
        f"**{resultado.candidato.nome} — {resultado.tier} (Score: {s.total})**",
    ]

    if s.tecnologias_encontradas:
        linhas.append(f"✅ Aderência técnica: {', '.join(s.tecnologias_encontradas)}")
    else:
        linhas.append("❌ Sem aderência evidente aos must haves técnicos")

    if s.dominios_encontrados:
        linhas.append(f"✅ Domínio de mercado: {', '.join(s.dominios_encontrados)}")
    elif resultado.score.dominio_redistribuido:
        linhas.append("ℹ️  Domínio de mercado: não exigido para esta vaga")
    else:
        linhas.append("❌ Sem evidências de experiência no domínio requerido")

    if s.integracoes_apis > 5:
        linhas.append("✅ Experiência com integrações/APIs")

    if s.seguranca_compliance > 5:
        linhas.append("✅ Evidências de segurança/compliance")

    if s.b2b_saas > 5:
        linhas.append("✅ Histórico com B2B/SaaS")

    if s.nice_to_have_encontrados:
        linhas.append(f"⭐ Nice to have: {', '.join(s.nice_to_have_encontrados)}")

    if s.gaps:
        linhas.append(f"⚠️  Gaps identificados: {', '.join(s.gaps)}")

    if s.dominio_redistribuido:
        linhas.append("ℹ️  Critério 'Mercado Regulado' não aplicável — peso redistribuído para Core Experience.")

    return "\n".join(linhas)


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------

def avaliar_candidatos(
    candidatos: list[CandidatoRaw],
    requisitos: Requisitos,
) -> list[ResultadoCandidato]:
    """
    Avalia todos os candidatos, calcula scores e classifica tiers.
    Retorna a lista ordenada por score (maior primeiro).
    Candidatos com erro de leitura são incluídos com score 0 e tier 'Fora'.
    """
    resultados: list[ResultadoCandidato] = []

    for c in candidatos:
        if c.erro:
            score = ScoreDetalhado(0, 0, 0, 0, 0, 0, 0, 0)
            tier: Tier = "Fora"
        else:
            score = calcular_score(c, requisitos)
            tier = classificar_tier(score.total)

        resultado = ResultadoCandidato(candidato=c, tier=tier, score=score, justificativa="")
        resultado.justificativa = _gerar_justificativa(resultado)
        resultados.append(resultado)

    resultados.sort(key=lambda r: r.score.total, reverse=True)
    return resultados
