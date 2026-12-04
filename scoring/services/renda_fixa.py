"""
Divisão entre renda fixa e ações (separação em dois fundos de Tobin, 1958).

Todos os investidores recebem a MESMA carteira de ações otimizada para o perfil;
o que muda de um investidor para outro é quanto fica em renda fixa pós-fixada
(Tesouro Selic / CDB 100% do CDI), o ativo livre de risco.

A parcela em ações é a maior que mantém a perda provável em 12 meses, com 95% de
confiança, dentro do limite que o próprio usuário declarou no questionário:

    w_acoes = min(1, perda_max / (1,645 x volatilidade anual das ações))

Ex.: ações com volatilidade de 20% a.a. e perda máxima de 5%  -> 15% em ações.
     A mesma carteira com perda máxima de 15%               -> 46% em ações.
O retorno esperado das ações não entra na regra (seria otimista demais confiar
nele para proteger o investidor); só a volatilidade.
"""
from math import sqrt

Z_95 = 1.645
DIAS_UTEIS = 252
VOLATILIDADE_PADRAO = 0.25   # usada se não houver preços para estimar (≈ Ibovespa)

# Pergunta "perda_max" do questionário: alternativa -> perda máxima aceita (fração)
PERDA_MAX_POR_RESPOSTA = {0: 0.0, 1: 0.05, 2: 0.15, 3: None}   # None = sem limite

# Para quem ainda não respondeu (ex.: carteiras de exemplo da página inicial)
PERDA_MAX_POR_PERFIL = {"conservador": 0.05, "intermediario": 0.15, "arrojado": None}

NOME_RENDA_FIXA = "Renda fixa"
DESCRICAO_RENDA_FIXA = "Tesouro Selic / CDB 100% do CDI"


def _mais_restritiva(a, b):
    """Menor das duas perdas máximas (None = sem limite)."""
    if a is None:
        return b
    if b is None:
        return a
    return min(a, b)


# Opções do ajuste "Perda aceita" na página da carteira (chave enviada pela página)
OPCOES_PERDA = {"0": 0.0, "5": 0.05, "15": 0.15, "livre": None}


def perda_declarada(perfil_obj=None):
    """Perda que o usuário marcou no questionário (fração; None = sem limite;
    "ausente" se ainda não respondeu)."""
    if perfil_obj is not None and "perda_max" in (perfil_obj.respostas or {}):
        return PERDA_MAX_POR_RESPOSTA.get(int(perfil_obj.respostas["perda_max"]))
    return "ausente"


def opcoes_de_perda(perfil: str) -> list[str]:
    """Chaves de OPCOES_PERDA permitidas no perfil: nunca acima do teto."""
    teto = PERDA_MAX_POR_PERFIL.get(perfil, 0.15)
    return [k for k, v in OPCOES_PERDA.items()
            if teto is None or (v is not None and v <= teto)]


def perda_maxima_do_usuario(perfil_obj=None, perfil: str | None = None):
    """
    Perda máxima usada na divisão ações/renda fixa: a MAIS RESTRITIVA entre a
    resposta do quiz e o teto do perfil. Assim um investidor classificado como
    conservador que marcou "mais de 15%" continua com no máximo 5% de perda
    estimada (adequação: Resolução CVM 30/2021, art. 2º), e um arrojado que
    marcou "até 5%" tem a própria declaração respeitada.
    """
    perfil = perfil or getattr(perfil_obj, "tipo", None)
    teto_perfil = PERDA_MAX_POR_PERFIL.get(perfil, 0.15)
    if perfil_obj is not None and "perda_max" in (perfil_obj.respostas or {}):
        declarada = PERDA_MAX_POR_RESPOSTA.get(int(perfil_obj.respostas["perda_max"]))
        return _mais_restritiva(declarada, teto_perfil)
    return teto_perfil


def parcela_em_acoes(volatilidade_acoes: float | None, perda_max: float | None) -> float:
    if perda_max is None:
        return 1.0
    if perda_max <= 0:
        return 0.0
    vol = volatilidade_acoes or VOLATILIDADE_PADRAO
    return round(min(1.0, perda_max / (Z_95 * vol)), 4)


def metricas_totais(metricas_acoes: dict, w_acoes: float, rf: float) -> dict:
    """Métricas da carteira completa (ações + renda fixa)."""
    ret_a = metricas_acoes.get("retorno")
    vol_a = metricas_acoes.get("volatilidade")
    if ret_a is None or vol_a is None:
        ret_a, vol_a = rf, VOLATILIDADE_PADRAO
    ret = w_acoes * ret_a + (1 - w_acoes) * rf
    vol = w_acoes * vol_a
    var95_dia = ret / DIAS_UTEIS - Z_95 * vol / sqrt(DIAS_UTEIS)
    return {
        "retorno": round(ret, 4),
        "volatilidade": round(vol, 4),
        # na separação de Tobin o Sharpe da carteira completa é o das ações
        "sharpe": round((ret - rf) / vol, 3) if vol > 0 else None,
        "var95": round(var95_dia, 4),
        "perda_provavel_12m": round(Z_95 * vol, 4),
    }


def montar_carteira_completa(res_acoes: dict, perda_max, rf: float) -> dict:
    """
    Recebe o resultado de montar_carteira_otimizada (só ações) e devolve a
    carteira completa, com a renda fixa como primeiro item.
    """
    w = parcela_em_acoes(res_acoes.get("metricas", {}).get("volatilidade"), perda_max)
    w = min(w, float(res_acoes.get("teto_acoes", 1.0)))   # poucas ações: resto em renda fixa
    itens = []
    if w < 1:
        itens.append({"ticker": NOME_RENDA_FIXA, "tipo": "renda_fixa",
                      "descricao": DESCRICAO_RENDA_FIXA, "pct": round((1 - w) * 100, 2)})
    # As ações aparecem mesmo com w = 0 (quem não aceita perdas): o usuário vê
    # a carteira de ações do perfil, com 0% na carteira total, e pode aumentar
    # o limite de perda (até o teto do perfil) para incluí-las.
    for t, pct in res_acoes["alocacao"].items():
        itens.append({"ticker": t, "tipo": "acao", "pct": round(pct * w, 2),
                      "pct_nas_acoes": pct})
    return {
        "itens": itens,
        "pct_acoes": round(w * 100, 2),
        "pct_renda_fixa": round((1 - w) * 100, 2),
        "perda_max": perda_max,
        "metricas_totais": metricas_totais(res_acoes.get("metricas", {}), w, rf),
        "metricas_acoes": res_acoes.get("metricas", {}),
    }
