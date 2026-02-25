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

import re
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
    "especialista": ["especialista", "specialist"],
    "staff": ["staff", "principal", "distinguished"],
    "lead":  ["lead", "tech lead", "tech-lead"],
}

# Indicadores contextuais de senioridade — padrões que indicam nível sem mencionar o título
_KW_SENIORIDADE_SENIOR_CONTEXTUAL = [
    "liderou", "liderança técnica", "arquitetura de sistema", "decisão arquitetural",
    "mentoria", "mentorou", "onboarding", "squad", "tech lead", "staff engineer",
    "principal engineer", "código de referência", "referência técnica",
    "led team", "architected", "mentored", "owned the", "drove the",
    "responsável pela arquitetura", "definiu padrões",
]
_KW_SENIORIDADE_PLENO_CONTEXTUAL = [
    "autonomia", "sem supervisão direta", "entregou features", "responsável por",
    "owned", "delivered independently", "feature completa",
]

# Aliases de tecnologias — evita falsos negativos (JS ≠ match em "JavaScript" sem alias)
_ALIASES_TECNOLOGIAS: dict[str, list[str]] = {
    "javascript":   ["javascript", "js", "ecmascript", "es6", "es2020", "es2022"],
    "typescript":   ["typescript", "ts"],
    "node.js":      ["node.js", "nodejs", "node js", "node"],
    "react":        ["react", "react.js", "reactjs", "react js"],
    "vue":          ["vue", "vue.js", "vuejs"],
    "angular":      ["angular", "angularjs", "angular.js"],
    "python":       ["python", "python3", "python 3"],
    "java":         ["java"],  # intencionalmente sem aliases para evitar match em "javascript"
    "kotlin":       ["kotlin"],
    "golang":       ["golang", "go lang", "go"],
    "rust":         ["rust"],
    "c#":           ["c#", "csharp", "c sharp", ".net", "dotnet"],
    "postgresql":   ["postgresql", "postgres", "pg"],
    "mysql":        ["mysql", "mariadb"],
    "mongodb":      ["mongodb", "mongo"],
    "redis":        ["redis"],
    "elasticsearch":["elasticsearch", "elastic", "opensearch"],
    "kubernetes":   ["kubernetes", "k8s"],
    "docker":       ["docker", "containerização", "containerization", "containers"],
    "aws":          ["aws", "amazon web services"],
    "gcp":          ["gcp", "google cloud", "google cloud platform"],
    "azure":        ["azure", "microsoft azure"],
    "terraform":    ["terraform", "iac", "infrastructure as code"],
    "kafka":        ["kafka", "apache kafka"],
    "rabbitmq":     ["rabbitmq", "rabbit mq"],
    "graphql":      ["graphql", "graph ql"],
    "ci/cd":        ["ci/cd", "cicd", "github actions", "gitlab ci", "jenkins", "circleci", "pipeline de deploy"],
    "spring":       ["spring", "spring boot", "spring framework"],
    "django":       ["django"],
    "fastapi":      ["fastapi", "fast api"],
    "flask":        ["flask"],
}

# Palavras-chave por critério (usadas para heurística de detecção)
_KW_API = [
    "api", "rest", "restful", "graphql", "grpc", "webhook", "integração",
    "integration", "soap", "openapi", "swagger", "api rest", "api gateway",
    "microservices", "microsserviços",
]
_KW_SEGURANCA = [
    "segurança", "security", "compliance", "lgpd", "gdpr", "soc2", "soc 2",
    "iso 27001", "pci-dss", "pci dss", "oauth", "oauth2", "jwt", "mfa",
    "criptografia", "encryption", "pentest", "autenticação", "autorização",
    "zero trust", "vault", "secrets",
]
_KW_SAAS = [
    "saas", "b2b", "enterprise", "plataforma", "platform", "multi-tenant",
    "multitenant", "subscription", "assinatura", "produto digital",
]
_KW_DADOS = [
    "dados", "data", "analytics", "dashboard", "métricas", "metrics", "sql",
    "bi", "business intelligence", "etl", "pipeline", "dbt", "spark",
    "databricks", "bigquery", "redshift", "data lake", "data warehouse",
]

# Engenharia de qualidade — boas práticas relevantes para devs
_KW_ENGENHARIA = [
    "tdd", "test driven", "testes unitários", "unit tests", "cobertura de testes",
    "code review", "pull request", "pair programming",
    "solid", "clean code", "design patterns", "ddd", "domain driven",
    "event-driven", "event sourcing", "cqrs", "hexagonal", "clean architecture",
    "refactoring", "refatoração", "débito técnico", "technical debt",
    "documentação técnica", "adr", "architecture decision",
]

# Observabilidade e operações
_KW_OBSERVABILIDADE = [
    "observabilidade", "observability", "prometheus", "grafana", "datadog",
    "new relic", "opentelemetry", "tracing", "distributed tracing",
    "sre", "incident response", "on-call", "slo", "sla", "sli",
    "apm", "log aggregation", "elk", "fluentd",
]

# ---------------------------------------------------------------------------
# Detecção de papel profissional (desenvolvedor vs. não-desenvolvedor)
# A ferramenta é focada em recrutamento de devs/programadores. Candidatos sem
# nenhum indício de papel técnico recebem penalidade severa no score final.
# ---------------------------------------------------------------------------

# Títulos / cargos que indicam claramente um desenvolvedor / programador
_KW_PAPEL_DESENVOLVEDOR = [
    # PT
    "desenvolvedor", "desenvolvedora", "programador", "programadora",
    "engenheiro de software", "engenheira de software",
    "engenheiro de dados", "engenheira de dados",
    "arquiteto de software", "arquiteta de software",
    "arquiteto de soluções", "arquiteta de soluções",
    "analista desenvolvedor", "analista programador",
    "analista de sistemas", "analista de ti",
    "tech lead", "líder técnico", "lider técnico",
    # EN
    "software engineer", "software developer",
    "backend developer", "backend engineer",
    "frontend developer", "frontend engineer",
    "front-end developer", "front-end engineer",
    "full stack developer", "fullstack developer", "full-stack developer",
    "full stack engineer", "fullstack engineer", "full-stack engineer",
    "web developer", "mobile developer", "android developer", "ios developer",
    "data engineer", "ml engineer", "ai engineer",
    "machine learning engineer", "machine learning architect",
    "platform engineer", "infrastructure engineer", "cloud engineer",
    "devops engineer", "site reliability engineer",
    "staff engineer", "principal engineer", "engineering manager",
    "solutions architect", "software architect",
    "cto", "vp of engineering", "vp engineering",
]

# Títulos / cargos que indicam claramente papéis NÃO técnicos de desenvolvimento
_KW_PAPEL_NAO_DESENVOLVEDOR = [
    # Vendas
    "sales representative", "sales rep",
    "representante de vendas", "representante comercial",
    "account executive", "account manager", "gerente de contas",
    "sales manager", "gerente de vendas",
    "executivo de vendas", "executivo comercial",
    "business development representative", "bdr", "sdr",
    "inside sales", "field sales representative",
    "pre-sales", "pré-vendas",
    # Customer Success / Suporte
    "customer success manager", "customer success specialist",
    "customer service representative", "atendimento ao cliente",
    "suporte ao cliente", "support specialist",
    # Outros não-tech
    "recruiter", "recrutador", "recrutadora", "talent acquisition",
    "marketing manager", "marketing specialist",
    "financial analyst", "analista financeiro",
    "operations manager", "gerente operacional",
]


def _detectar_papel(texto_lower: str) -> tuple[bool, bool, float]:
    """
    Detecta se o candidato é desenvolvedor/programador com base nos títulos
    e cargos mencionados no currículo.

    Returns:
        (tem_papel_dev, tem_papel_nao_dev, multiplicador_score)

        Multiplicador aplicado ao score total:
          - 1.00 → tem papel de dev identificado (sem penalidade)
          - 0.60 → papel ambíguo (nenhum sinal claro de dev ou não-dev)
          - 0.20 → claramente não é desenvolvedor (apenas sinais de não-dev)
    """
    hits_dev = _hits(texto_lower, _KW_PAPEL_DESENVOLVEDOR)
    hits_nao_dev = _hits(texto_lower, _KW_PAPEL_NAO_DESENVOLVEDOR)

    tem_dev = len(hits_dev) > 0
    tem_nao_dev = len(hits_nao_dev) > 0

    if tem_dev:
        # Tem pelo menos um cargo de desenvolvedor — nenhuma penalidade
        return True, tem_nao_dev, 1.0
    elif tem_nao_dev:
        # Tem cargos claramente não-dev e NENHUM cargo de dev
        return False, True, 0.20
    else:
        # Perfil ambíguo: não identificou nenhum cargo claramente
        return False, False, 0.60


# ---------------------------------------------------------------------------
# Estrutura de dados de saída
# ---------------------------------------------------------------------------

@dataclass
class Pesos:
    """Pesos percentuais de cada critério de avaliação. Devem somar 100."""
    core_experience: float = 30.0
    mercado_regulado: float = 20.0
    senioridade: float = 15.0
    integracoes_apis: float = 8.0
    seguranca_compliance: float = 8.0
    b2b_saas: float = 8.0
    orientacao_dados: float = 5.0
    engenharia_qualidade: float = 6.0

    @classmethod
    def do_dict(cls, d: dict) -> "Pesos":
        """Constrói Pesos a partir de um dict (ignora chaves desconhecidas)."""
        campos = {f for f in cls.__dataclass_fields__}
        return cls(**{k: float(v) for k, v in d.items() if k in campos})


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
    pesos: Pesos = field(default_factory=Pesos)  # pesos configuráveis por vaga


@dataclass
class ScoreDetalhado:
    core_experience: float       # 30% (ou 50% sem domínio)
    mercado_regulado: float      # 20% (0% sem domínio)
    senioridade: float           # 15%
    integracoes_apis: float      # 8%
    seguranca_compliance: float  # 8%
    b2b_saas: float              # 8%
    orientacao_dados: float      # 5%
    engenharia_qualidade: float  # 6%  ← NOVO: boas práticas, TDD, SOLID, CI/CD
    total: float                 # soma dos critérios

    # Evidências encontradas no texto (para justificativa)
    tecnologias_encontradas: list[str] = field(default_factory=list)
    dominios_encontrados: list[str] = field(default_factory=list)
    nice_to_have_encontrados: list[str] = field(default_factory=list)
    engenharia_encontrada: list[str] = field(default_factory=list)  # NOVO
    observabilidade_encontrada: list[str] = field(default_factory=list)  # NOVO
    gaps: list[str] = field(default_factory=list)

    # Flag: domínio foi ignorado?
    dominio_redistribuido: bool = False

    # Detecção de papel profissional
    is_desenvolvedor: bool = True          # False → candidato não parece ser dev
    multiplicador_papel: float = 1.0       # Multiplicador aplicado ao total (< 1 = penalidade)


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
    """
    Retorna as keywords que aparecem no texto com word boundary,
    evitando falsos positivos como 'Java' em 'JavaScript'.
    """
    encontrados = []
    for k in keywords:
        padrao = r'(?<![a-z0-9_/\-])' + re.escape(k.lower()) + r'(?![a-z0-9_/\-])'
        if re.search(padrao, texto_lower):
            encontrados.append(k)
    return encontrados


def _hits_com_aliases(texto_lower: str, keywords: list[str]) -> list[str]:
    """
    Retorna as keywords encontradas no texto, expandindo aliases de tecnologias.
    Exemplo: 'k8s' encontra para o requisito 'kubernetes'.
    """
    encontrados = []
    for k in keywords:
        k_lower = k.lower()
        # Busca a lista de aliases para esta keyword
        aliases_para_buscar = [k_lower]
        for canonica, aliases in _ALIASES_TECNOLOGIAS.items():
            if k_lower in aliases or k_lower == canonica:
                aliases_para_buscar = aliases
                break

        achou = False
        for alias in aliases_para_buscar:
            padrao = r'(?<![a-z0-9_/\-])' + re.escape(alias) + r'(?![a-z0-9_/\-])'
            if re.search(padrao, texto_lower):
                achou = True
                break
        if achou:
            encontrados.append(k)
    return encontrados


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
    Retorna pontuação de senioridade (0–15) combinando:
    1. Match direto de título/alias
    2. Indicadores contextuais (liderou, arquitetura, mentoria...)
    3. Heurística de anos de experiência
    """
    requerida = _normalizar(senioridade_requerida)
    aliases = _ALIASES_SENIORIDADE.get(requerida, [requerida])

    # Match direto de título
    if any(alias in texto_lower for alias in aliases):
        return 15.0

    # Indicadores contextuais de sênior
    if requerida in ("sênior", "especialista", "staff", "lead"):
        hits_senior = [kw for kw in _KW_SENIORIDADE_SENIOR_CONTEXTUAL if kw in texto_lower]
        if len(hits_senior) >= 2:
            return 12.0
        if len(hits_senior) == 1:
            return 9.0

    # Indicadores contextuais de pleno
    if requerida in ("pleno", "sênior"):
        hits_pleno = [kw for kw in _KW_SENIORIDADE_PLENO_CONTEXTUAL if kw in texto_lower]
        if hits_pleno:
            return 8.0

    # Heurística: verifica anos de experiência
    if requerida in ("sênior", "especialista", "staff", "lead"):
        anos = re.findall(r'(\d+)\s*(?:\+)?\s*anos?', texto_lower)
        if any(int(a) >= 5 for a in anos):
            return 10.0
        if any(int(a) >= 3 for a in anos):
            return 7.0

    if requerida == "pleno":
        anos = re.findall(r'(\d+)\s*(?:\+)?\s*anos?', texto_lower)
        if any(int(a) >= 2 for a in anos):
            return 8.0

    return 5.0


# ---------------------------------------------------------------------------
# Pontuação principal
# ---------------------------------------------------------------------------

def calcular_score(candidato: CandidatoRaw, requisitos: Requisitos) -> ScoreDetalhado:
    """Calcula o ScoreDetalhado de um candidato dado os requisitos da vaga."""
    texto_lower = _normalizar(candidato.texto_completo)
    redist = len(requisitos.must_haves_dominio) == 0
    p = requisitos.pesos  # atalho para os pesos configurados

    # Quando domínio é redistribuído, peso extra vai para core_experience
    peso_core_extra = p.mercado_regulado if redist else 0.0

    # 1. Core experience — usa aliases para evitar falsos negativos
    tec_encontradas = _hits_com_aliases(texto_lower, requisitos.must_haves_tecnicos)
    peso_core = p.core_experience + peso_core_extra
    core = _score_proporcional(len(tec_encontradas), len(requisitos.must_haves_tecnicos), peso_core)

    # 2. Mercado regulado — usa word boundary
    dom_encontrados = _hits(texto_lower, requisitos.must_haves_dominio)
    mercado = _score_proporcional(len(dom_encontrados), len(requisitos.must_haves_dominio), p.mercado_regulado) if not redist else 0.0

    # 3. Senioridade — múltiplos indicadores contextuais
    senioridade = _detectar_senioridade(texto_lower, requisitos.senioridade)
    # Normaliza para o peso configurado (base é 15.0)
    senioridade = round(senioridade * p.senioridade / 15.0, 2)

    # 4. Integrações/APIs
    api_hits = _hits(texto_lower, _KW_API)
    integracoes = _score_heuristico(len(api_hits), 3, p.integracoes_apis)

    # 5. Segurança/compliance
    sec_hits = _hits(texto_lower, _KW_SEGURANCA)
    seguranca = _score_heuristico(len(sec_hits), 3, p.seguranca_compliance)

    # 6. B2B SaaS
    saas_hits = _hits(texto_lower, _KW_SAAS)
    b2b = _score_heuristico(len(saas_hits), 2, p.b2b_saas)

    # 7. Orientação a dados
    data_hits = _hits(texto_lower, _KW_DADOS)
    dados = _score_heuristico(len(data_hits), 3, p.orientacao_dados)

    # 8. Engenharia de qualidade — NOVO: TDD, SOLID, CI/CD, Clean Architecture
    eng_hits = _hits(texto_lower, _KW_ENGENHARIA)
    engenharia = _score_heuristico(len(eng_hits), 3, p.engenharia_qualidade)

    # Observabilidade — detectada para geração de justificativa (bonus informativo)
    obs_hits = _hits(texto_lower, _KW_OBSERVABILIDADE)

    # 9. Detecção de papel profissional — aplica multiplicador se não é desenvolvedor
    is_dev, tem_nao_dev, mult_papel = _detectar_papel(texto_lower)
    total_bruto = round(core + mercado + senioridade + integracoes + seguranca + b2b + dados + engenharia, 2)
    total = round(total_bruto * mult_papel, 2)

    # Gaps: must haves que NÃO foram encontrados (mesmo com aliases)
    gaps_tec = [t for t in requisitos.must_haves_tecnicos
                if not _hits_com_aliases(texto_lower, [t])]
    gaps_dom = [d for d in requisitos.must_haves_dominio
                if not _hits(texto_lower, [d])]
    gaps = gaps_tec + gaps_dom

    # Nice to have encontrados — também usa aliases
    nth_encontrados = _hits_com_aliases(texto_lower, requisitos.nice_to_have)

    return ScoreDetalhado(
        core_experience=core,
        mercado_regulado=mercado,
        senioridade=senioridade,
        integracoes_apis=integracoes,
        seguranca_compliance=seguranca,
        b2b_saas=b2b,
        orientacao_dados=dados,
        engenharia_qualidade=engenharia,
        total=total,
        tecnologias_encontradas=tec_encontradas,
        dominios_encontrados=dom_encontrados,
        nice_to_have_encontrados=nth_encontrados,
        engenharia_encontrada=eng_hits,
        observabilidade_encontrada=obs_hits,
        gaps=gaps,
        dominio_redistribuido=redist,
        is_desenvolvedor=is_dev,
        multiplicador_papel=mult_papel,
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

    # Alerta de papel profissional — exibido com destaque no topo
    if not s.is_desenvolvedor:
        if s.multiplicador_papel <= 0.25:
            linhas.append(
                "🚫 PERFIL NÃO TÉCNICO: Nenhum cargo de desenvolvedor/programador identificado. "
                f"Score penalizado (×{s.multiplicador_papel}). Candidato provavelmente fora do "
                "escopo desta vaga de desenvolvimento."
            )
        else:
            linhas.append(
                "⚠️  PAPEL AMBÍGUO: Nenhum cargo técnico claramente identificado. "
                f"Score penalizado (×{s.multiplicador_papel})."
            )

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

    if s.integracoes_apis > 4:
        linhas.append("✅ Experiência com integrações/APIs")

    if s.seguranca_compliance > 4:
        linhas.append("✅ Evidências de segurança/compliance")

    if s.b2b_saas > 4:
        linhas.append("✅ Histórico com B2B/SaaS")

    if s.engenharia_qualidade > 3:
        linhas.append(f"✅ Boas práticas de engenharia: {', '.join(s.engenharia_encontrada[:4])}")

    if s.observabilidade_encontrada:
        linhas.append(f"✅ Observabilidade/SRE: {', '.join(s.observabilidade_encontrada[:3])}")

    if s.nice_to_have_encontrados:
        linhas.append(f"⭐ Nice to have: {', '.join(s.nice_to_have_encontrados)}")

    if s.gaps:
        linhas.append(f"⚠️  Gaps identificados: {', '.join(s.gaps)}")

    # Info sobre perfis online (se detectados pelo pdf_parser)
    github = getattr(resultado.candidato, "perfil_github", "")
    linkedin = getattr(resultado.candidato, "perfil_linkedin", "")
    if github:
        linhas.append(f"🔗 GitHub: {github}")
    if linkedin:
        linhas.append(f"🔗 LinkedIn: {linkedin}")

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
            score = ScoreDetalhado(0, 0, 0, 0, 0, 0, 0, 0, 0)
            tier: Tier = "Fora"
        else:
            score = calcular_score(c, requisitos)
            tier = classificar_tier(score.total)

        resultado = ResultadoCandidato(candidato=c, tier=tier, score=score, justificativa="")
        resultado.justificativa = _gerar_justificativa(resultado)
        resultados.append(resultado)

    resultados.sort(key=lambda r: r.score.total, reverse=True)
    return resultados
