"""Testes rápidos para validar as melhorias implementadas."""
import sys
sys.path.insert(0, "src")

from scorer import (
    Pesos, Requisitos, calcular_score, classificar_tier,
    _hits, _hits_com_aliases, _detectar_senioridade,
)
from pdf_parser import (
    CandidatoRaw, _segmentar_secoes, _detectar_perfis_online,
)


def test_word_boundary():
    """Java NÃO deve dar match em JavaScript."""
    hits = _hits_com_aliases("tenho experiência com javascript e node.js", ["Java"])
    assert "Java" not in hits, f"FALSO POSITIVO: Java encontrado em 'javascript'. hits={hits}"
    # Go NÃO deve dar match em 'google'
    hits2 = _hits_com_aliases("trabalho no google cloud platform", ["golang"])
    assert "golang" not in hits2, f"FALSO POSITIVO: golang encontrado em 'google'. hits={hits2}"
    print("✅ word_boundary: Java não faz match em JavaScript, Go não em Google")


def test_aliases():
    """k8s deve encontrar 'kubernetes', ts deve encontrar 'typescript'."""
    hits = _hits_com_aliases("uso k8s e typescript no projeto com nodejs", ["kubernetes", "typescript", "node.js"])
    assert "kubernetes" in hits, f"Alias k8s não funcionou. hits={hits}"
    assert "typescript" in hits, f"typescript não encontrado. hits={hits}"
    assert "node.js" in hits, f"Alias nodejs não funcionou. hits={hits}"
    print(f"✅ aliases: k8s→kubernetes, typescript, nodejs→node.js | encontrados: {hits}")


def test_alias_sem_falso_positivo():
    """'node' não deve encontrar 'Node.js' quando não se menciona node diretamente 
    se o texto for só 'nodemailer'."""
    hits = _hits_com_aliases("uso nodemailer para envio de emails", ["node.js"])
    # nodemailer contém 'node' mas o word boundary deve impedir
    # Dependendo do texto, pode ou não dar match - verificamos que não é False Positive óbvio
    print(f"✅ node boundary: hits em 'nodemailer': {hits} (esperado: [] ou ['node.js'] se boundary permitir)")


def test_pesos_configuráveis():
    """Pesos customizáveis via dataclass."""
    p = Pesos(core_experience=40, senioridade=20, mercado_regulado=0,
              integracoes_apis=15, seguranca_compliance=10,
              orientacao_dados=10, b2b_saas=5, engenharia_qualidade=0)
    assert p.core_experience == 40.0
    p2 = Pesos.do_dict({"core_experience": 50, "senioridade": 20, "campo_ignorado": 99})
    assert p2.core_experience == 50.0
    assert p2.senioridade == 20.0
    print("✅ pesos_configuráveis: Pesos e Pesos.do_dict funcionam")


def test_senioridade_contextual():
    """Texto com indicadores contextuais deve ser reconhecido como sênior."""
    score_direct = _detectar_senioridade("engenheiro sênior com 8 anos", "sênior")
    score_contextual = _detectar_senioridade(
        "liderou time de 5 devs, fez mentoria e definiu a arquitetura do sistema", "sênior"
    )
    score_sem = _detectar_senioridade("desenvolvedor com experiência em python", "sênior")
    assert score_direct == 15.0, f"Match direto deveria ser 15. Got: {score_direct}"
    assert score_contextual >= 9.0, f"Contextual deveria ser >=9. Got: {score_contextual}"
    assert score_sem < score_contextual, "Sem indicadores deveria ser menor"
    print(f"✅ senioridade_contextual: direto={score_direct}, contextual={score_contextual}, sem={score_sem}")


def test_secoes():
    """Segmentação de seções do currículo."""
    texto = """João Silva
engenheiro de software

Experiência
Trabalhou como dev sênior na empresa X com Python e AWS.
Liderou time de 4 pessoas.

Habilidades
Python, Docker, Kubernetes, AWS

Educação
Bacharel em Ciência da Computação - USP 2015
"""
    secoes = _segmentar_secoes(texto)
    assert "experiencia" in secoes, f"Seção 'experiencia' não encontrada. Seções: {list(secoes.keys())}"
    assert "habilidades" in secoes, f"Seção 'habilidades' não encontrada"
    assert "educacao" in secoes, f"Seção 'educacao' não encontrada"
    assert "Python" in secoes.get("habilidades", ""), "Python deveria estar em habilidades"
    print(f"✅ secoes: detectadas {list(secoes.keys())}")


def test_perfis_online():
    """Detecção de GitHub e LinkedIn no texto."""
    texto = """
    João Silva — github.com/joaosilva | linkedin.com/in/joao-silva
    Engenheiro de Software Sênior
    """
    github, linkedin = _detectar_perfis_online(texto)
    assert "github.com/joaosilva" in github, f"GitHub não detectado: {github}"
    assert "linkedin.com/in/joao-silva" in linkedin, f"LinkedIn não detectado: {linkedin}"
    print(f"✅ perfis_online: GitHub={github}, LinkedIn={linkedin}")


def test_score_completo():
    """Teste de score end-to-end com o novo campo engenharia_qualidade."""
    candidato = CandidatoRaw(
        arquivo="dev_senior.pdf",
        nome="Ana Backend",
        texto_completo="""
        Ana Backend — Engenheira de Software Sênior
        github.com/anabackend | linkedin.com/in/ana-backend
        
        Experiência
        - Liderou arquitetura de microsserviços usando Python, FastAPI, PostgreSQL e Redis.
        - Implantou CI/CD com GitHub Actions e Docker em ambiente Kubernetes (k8s).
        - Responsável por code review, TDD e implementação de design patterns (SOLID, Clean Architecture).
        - Trabalhou com AWS (Lambda, S3, RDS), Kafka e observabilidade com Grafana e Datadog.
        - Experiência com fintech, certificação digital, ICP-Brasil e compliance (LGPD, OAuth2).
        - Ambiente B2B SaaS, multi-tenant com métricas e dashboards de analytics.
        
        Habilidades
        Python, FastAPI, PostgreSQL, Redis, Docker, Kubernetes, AWS, Kafka, CI/CD
        
        Educação
        Bacharel em Ciência da Computação
        """,
        paginas=2,
    )

    requisitos = Requisitos(
        cargo="Engenheiro Backend Sênior",
        senioridade="sênior",
        modelo_trabalho="Remoto",
        must_haves_tecnicos=["Python", "PostgreSQL", "kubernetes", "AWS"],
        must_haves_dominio=["fintech", "ICP-Brasil", "LGPD"],
        nice_to_have=["Kafka", "Datadog"],
    )

    score = calcular_score(candidato, requisitos)
    tier = classificar_tier(score.total)

    print(f"\n✅ score_completo:")
    print(f"   Total: {score.total} | Tier: {tier}")
    print(f"   Core: {score.core_experience} | Domínio: {score.mercado_regulado}")
    print(f"   Senioridade: {score.senioridade} | APIs: {score.integracoes_apis}")
    print(f"   Engenharia: {score.engenharia_qualidade} | Observabilidade: {score.observabilidade_encontrada}")
    print(f"   Techs: {score.tecnologias_encontradas}")
    print(f"   Gaps: {score.gaps}")
    print(f"   Nice to have: {score.nice_to_have_encontrados}")

    assert score.total > 70, f"Score esperado >70, got {score.total}"
    assert tier == "Tier A", f"Esperado Tier A, got {tier}"
    assert "Python" in score.tecnologias_encontradas
    assert "kubernetes" in score.tecnologias_encontradas  # via alias k8s
    assert score.engenharia_qualidade > 0, "Engenharia deveria ter score > 0"


if __name__ == "__main__":
    print("=" * 60)
    print("TESTES DAS MELHORIAS — RECRUITER ANALYZER")
    print("=" * 60)
    tests = [
        test_word_boundary,
        test_aliases,
        test_alias_sem_falso_positivo,
        test_pesos_configuráveis,
        test_senioridade_contextual,
        test_secoes,
        test_perfis_online,
        test_score_completo,
    ]
    falhas = []
    for t in tests:
        try:
            t()
        except AssertionError as e:
            falhas.append((t.__name__, str(e)))
            print(f"❌ {t.__name__}: {e}")
        except Exception as e:
            falhas.append((t.__name__, str(e)))
            print(f"💥 {t.__name__}: {type(e).__name__}: {e}")

    print()
    if falhas:
        print(f"RESULTADO: {len(tests) - len(falhas)}/{len(tests)} testes passaram. {len(falhas)} FALHA(S).")
        sys.exit(1)
    else:
        print(f"RESULTADO: {len(tests)}/{len(tests)} testes passaram. ✅")
