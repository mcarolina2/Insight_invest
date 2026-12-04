import json
import logging

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from users.models import perfil_do_usuario
from users.views import perfil_obrigatorio

logger = logging.getLogger(__name__)

OPCOES = {"baixo", "medio", "alto"}


def _setores_disponiveis(df_scores, perfil):
    """Todos os setores com ativo elegível, em ordem alfabética, com a contagem.
    Como dá para escolher vários setores juntos, setor com 1 ativo também entra."""
    from scoring.services.motor_scoring_v2 import config_perfil
    if df_scores.empty:
        return []
    elegiveis = df_scores[(df_scores["score_final"] >= config_perfil(perfil)["score_min"])
                          & (df_scores["setor"] != "")]
    if "empresa" in elegiveis.columns:          # conta empresas, não tickers
        elegiveis = elegiveis.drop_duplicates("empresa")
    contagem = elegiveis["setor"].value_counts()
    return [{"nome": n, "qtd": int(q)} for n, q in sorted(contagem.items(), key=lambda x: x[0].lower())]


@perfil_obrigatorio
def carteira_view(request):
    """Página da carteira interativa. A composição é carregada via otimizar_ajax."""
    from market_data.models import KpiMacro
    from scoring.services.motor_scoring_v2 import calcular_scores_v2, config_perfil

    perfil = perfil_do_usuario(request.user)
    df = calcular_scores_v2(perfil)
    cfg = config_perfil(perfil)
    from scoring.services.carteira import FILTROS_POR_PERFIL
    risco_padrao, retorno_padrao = FILTROS_POR_PERFIL.get(perfil, ("medio", "medio"))
    return render(request, "scoring/carteira.html", {
        "perfil": perfil,
        "risco_padrao": risco_padrao, "retorno_padrao": retorno_padrao,
        "perfil_nome": {"conservador": "Conservador", "intermediario": "Intermediário",
                        "arrojado": "Arrojado"}.get(perfil, perfil),
        "setores": _setores_disponiveis(df, perfil),
        "qtd_ativos": cfg["qtd_ativos"],
        "max_pct": int(cfg["max_pct_ativo"] * 100),
        "qtd_opcoes": list(range(QTD_MIN, QTD_MAX + 1)),
        "horizontes": HORIZONTES,
        "horizonte_padrao": HORIZONTE_PADRAO,
        "macro": __import__("scoring.services.macro", fromlist=["x"]).macro_consolidado(),
        "opcoes_perda": _opcoes_perda_contexto(request.user, perfil),
        "acoes_disponiveis": _acoes_para_simulador(df),
    })


def _acoes_para_simulador(df):
    """Ações que podem ser incluídas no simulador: as que têm escore no perfil
    (universo investível), do maior para o menor escore."""
    if df is None or df.empty:
        return []
    df = df.sort_values("score_final", ascending=False)
    return [{"ticker": r.ticker, "setor": r.setor or "", "score": round(float(r.score_final))}
            for r in df.itertuples()]


def _opcoes_perda_contexto(user, perfil):
    """Botões do ajuste "Perda aceita": a resposta do questionário (já limitada ao
    teto do perfil) e os limites permitidos no perfil."""
    from scoring.services.renda_fixa import (OPCOES_PERDA, opcoes_de_perda,
                                             perda_maxima_do_usuario)
    from users.models import PerfilRisco
    rotulo = lambda v: "sem limite" if v is None else ("nenhuma" if v == 0 else f"até {v * 100:.0f}%")
    atual = perda_maxima_do_usuario(PerfilRisco.objects.filter(user=user).first(), perfil)
    opcoes = [{"val": "questionario", "rotulo": f"Minha resposta ({rotulo(atual)})"}]
    opcoes += [{"val": k, "rotulo": rotulo(OPCOES_PERDA[k])} for k in opcoes_de_perda(perfil)
               if OPCOES_PERDA[k] != atual]
    return opcoes


QTD_MIN, QTD_MAX = 3, 20
HORIZONTES = (1, 2, 3, 5)
HORIZONTE_PADRAO = 3


@perfil_obrigatorio
@require_POST
def otimizar_ajax(request):
    """
    POST JSON: {"risco": "baixo|medio|alto", "retorno": "baixo|medio|alto",
                "setores": [<setor>, ...] (vazio = todos; aceita também "setor": "<setor>"),
                "qtd_ativos": 3-20 (opcional), "horizonte": 1|2|3|5 anos de simulação}

    Resposta: {
      "alocacao": [{"ticker", "pct", "score", "score_micro", "score_estat", "setor"}, ...],
      "metricas": {"retorno", "volatilidade", "sharpe", "var95"},
      "modelo": "risk_parity|markowitz|sharpe|score",
      "aviso": str | null,
      "fronteira": [{"vol", "ret"}, ...]
    }
    """
    from scoring.services.carteira import (CarteiraVazia, montar_carteira_otimizada,
                                           parametros_dos_filtros)
    from scoring.services.motor_scoring_v2 import calcular_scores_v2

    try:
        body = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"erro": "JSON inválido."}, status=400)

    risco = body.get("risco", "medio")
    retorno = body.get("retorno", "medio")
    if risco not in OPCOES or retorno not in OPCOES:
        return JsonResponse({"erro": "Filtro de risco/retorno inválido."}, status=400)

    # Setores: lista (vários) ou o campo antigo "setor" (um só); vazio/"todos" = todos.
    setores = body.get("setores")
    if setores is None:
        setores = [body.get("setor")] if body.get("setor") not in (None, "", "todos") else []
    if not isinstance(setores, list) or not all(isinstance(x, str) for x in setores):
        return JsonResponse({"erro": "Filtro de setor inválido."}, status=400)
    setores = [x for x in setores if x and x != "todos"][:30]

    # Número máximo de ações (padrão do perfil) e período da simulação (anos).
    try:
        qtd_ativos = int(body["qtd_ativos"]) if body.get("qtd_ativos") not in (None, "") else None
    except (TypeError, ValueError):
        return JsonResponse({"erro": "Número de ações inválido."}, status=400)
    if qtd_ativos is not None and not QTD_MIN <= qtd_ativos <= QTD_MAX:
        return JsonResponse({"erro": f"Escolha entre {QTD_MIN} e {QTD_MAX} ações."}, status=400)
    try:
        horizonte = int(body.get("horizonte") or HORIZONTE_PADRAO)
    except (TypeError, ValueError):
        horizonte = 0
    if horizonte not in HORIZONTES:
        return JsonResponse({"erro": "Período inválido."}, status=400)

    # Perda aceita: "questionario" (padrão) ou uma das opções até o teto do perfil.
    from scoring.services.renda_fixa import OPCOES_PERDA, opcoes_de_perda
    perfil = perfil_do_usuario(request.user)
    perda_opcao = str(body.get("perda") or "questionario")
    if perda_opcao != "questionario" and perda_opcao not in opcoes_de_perda(perfil):
        return JsonResponse({"erro": "Esse limite de perda está acima do teto do seu perfil."}, status=400)
    params = parametros_dos_filtros(risco, retorno)

    try:
        df = calcular_scores_v2(perfil)
        res = montar_carteira_otimizada(
            df, perfil, setor_filtro=setores or None, qtd_ativos=qtd_ativos, **params)
    except CarteiraVazia as e:
        return JsonResponse({"erro": str(e)}, status=422)
    except Exception:
        logger.exception("Erro ao otimizar carteira")
        return JsonResponse({"erro": "Erro ao calcular a carteira. Tente novamente."}, status=500)

    from scoring.services.carteira import taxa_livre_risco
    from scoring.services.renda_fixa import montar_carteira_completa, perda_maxima_do_usuario
    from users.models import PerfilRisco

    rf = taxa_livre_risco()
    if perda_opcao == "questionario":
        perda_max = perda_maxima_do_usuario(PerfilRisco.objects.filter(user=request.user).first(), perfil)
    else:
        perda_max = OPCOES_PERDA[perda_opcao]
    completa = montar_carteira_completa(res, perda_max, rf)

    sp = res["scores_por_ativo"]
    alocacao = []
    for item in completa["itens"]:
        if item["tipo"] == "renda_fixa":
            alocacao.append({"ticker": item["ticker"], "tipo": "renda_fixa", "pct": item["pct"],
                             "setor": item["descricao"], "score": None,
                             "score_micro": None, "score_estat": None})
        else:
            t = item["ticker"]
            alocacao.append({"ticker": t, "tipo": "acao", "pct": item["pct"],
                             "pct_nas_acoes": item["pct_nas_acoes"],
                             "score": sp[t]["score_final"], "score_micro": sp[t]["score_micro"],
                             "score_estat": sp[t]["score_estat"], "setor": sp[t]["setor"]})

    from scoring.services.analise_carteira import analisar_carteira
    try:
        pesos_acoes = {a["ticker"]: a["pct"] / 100 for a in alocacao
                       if a["tipo"] == "acao" and a["pct"] > 0}
        precos_an, ibov = _precos_para_analise(res.get("precos"), list(pesos_acoes), horizonte)
        analise = analisar_carteira(precos_an, pesos_acoes, completa["pct_renda_fixa"], rf, sp,
                                    ibovespa=ibov, horizonte_anos=horizonte)
    except Exception:
        logger.exception("Erro na análise estatística/macro da carteira")
        msg = "Não foi possível gerar esta análise agora."
        analise = {"estatistica": {"disponivel": False, "motivo": msg},
                   "macro": {"disponivel": False, "motivo": msg}}

    return JsonResponse({
        "perfil": perfil,
        "analise": analise,
        "alocacao": alocacao,
        "metricas": completa["metricas_totais"],
        "metricas_acoes": completa["metricas_acoes"],
        "pct_acoes": completa["pct_acoes"],
        "pct_renda_fixa": completa["pct_renda_fixa"],
        "perda_max": perda_max,
        "perda_opcao": perda_opcao,
        "taxa_livre_risco": rf,
        "modelo": res["modelo_usado"],
        "aviso": res["aviso"],
        "fronteira": res["fronteira"],
        "qtd_ativos": res.get("qtd_ativos"),
        # teto por ação na carteira completa: com poucas ações o excesso vai para a renda fixa
        "max_pct": min(res.get("max_pct") or 100,
                       round(res.get("max_pct", 100) * res.get("teto_acoes", 1.0), 1)),
        "horizonte": horizonte,
    })


def _precos_para_analise(precos, tickers: list, horizonte: int):
    """
    Preços e Ibovespa para a análise da carteira no período escolhido.
    A carteira é sempre estimada com 3 anos (metodologia); só a SIMULAÇÃO usa o
    período escolhido. Para 5 anos é preciso baixar um histórico mais longo.
    """
    from scoring.services.precos import obter_ibovespa, obter_precos
    anos = max(HORIZONTE_PADRAO, horizonte)
    if anos > HORIZONTE_PADRAO and tickers:
        longos = obter_precos(tickers, anos=anos)
        if longos is not None and not longos.empty:
            precos = longos
    try:
        ibov = obter_ibovespa(anos=anos)
    except Exception:
        logger.warning("Ibovespa indisponível para a comparação da carteira")
        ibov = None
    return precos, ibov


@perfil_obrigatorio
@require_POST
def simular_ajax(request):
    """
    Simulador de carteira teórica.
    POST JSON: {"itens": [{"ticker": "PETR4", "pct": 10}, ...], "horizonte": 1|2|3|5}
    Os percentuais são da carteira total; o que faltar para 100% fica em renda fixa.
    Resposta no mesmo formato de otimizar_ajax, com "modelo": "manual" e "alertas".
    """
    from scoring.services.carteira import taxa_livre_risco
    from scoring.services.motor_scoring_v2 import calcular_scores_v2, config_perfil
    from scoring.services.precos import liquidez, obter_precos, obter_volumes
    from scoring.services.renda_fixa import perda_maxima_do_usuario
    from scoring.services.simulador import SimulacaoInvalida, simular, validar_itens
    from users.models import PerfilRisco

    try:
        body = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"erro": "JSON inválido."}, status=400)
    try:
        horizonte = int(body.get("horizonte") or HORIZONTE_PADRAO)
    except (TypeError, ValueError):
        horizonte = 0
    if horizonte not in HORIZONTES:
        return JsonResponse({"erro": "Período inválido."}, status=400)

    perfil = perfil_do_usuario(request.user)
    df = calcular_scores_v2(perfil)
    scores = {} if df.empty else {
        r.ticker: {"score_final": round(float(r.score_final), 1),
                   "score_micro": round(float(r.score_micro), 1),
                   "score_estat": round(float(r.score_estat), 1),
                   "setor": r.setor or ""} for r in df.itertuples()}
    try:
        pesos = validar_itens(body.get("itens"), set(scores))
    except SimulacaoInvalida as e:
        return JsonResponse({"erro": str(e)}, status=400)

    rf = taxa_livre_risco()
    perda_max = perda_maxima_do_usuario(PerfilRisco.objects.filter(user=request.user).first(), perfil)
    try:
        precos = obter_precos(list(pesos), anos=HORIZONTE_PADRAO) if pesos else None
        liq = liquidez(precos, obter_volumes(list(pesos), anos=HORIZONTE_PADRAO)) if pesos else None
        res = simular(pesos, precos, rf, config_perfil(perfil), scores, perda_max, liq)
    except Exception:
        logger.exception("Erro no simulador de carteira")
        return JsonResponse({"erro": "Não foi possível simular esta carteira agora."}, status=500)

    from scoring.services.analise_carteira import analisar_carteira
    try:
        precos_an, ibov = _precos_para_analise(precos, list(res["pesos"]), horizonte)
        analise = analisar_carteira(precos_an, res["pesos"], res["pct_renda_fixa"], rf, scores,
                                    ibovespa=ibov, horizonte_anos=horizonte)
    except Exception:
        logger.exception("Erro na análise da carteira simulada")
        msg = "Não foi possível gerar esta análise agora."
        analise = {"estatistica": {"disponivel": False, "motivo": msg},
                   "macro": {"disponivel": False, "motivo": msg}}

    cfg = config_perfil(perfil)
    return JsonResponse({
        "perfil": perfil,
        "analise": analise,
        "alocacao": res["alocacao"],
        "metricas": res["metricas"],
        "metricas_acoes": res["metricas_acoes"],
        "pct_acoes": res["pct_acoes"],
        "pct_renda_fixa": res["pct_renda_fixa"],
        "perda_max": perda_max,
        "taxa_livre_risco": rf,
        "modelo": "manual",
        "aviso": None,
        "alertas": res["alertas"],
        "adequada": res["adequada"],
        "fronteira": res["fronteira"],
        "qtd_ativos": len(res["pesos"]),
        "max_pct": round(cfg["max_pct_ativo"] * 100, 1),
        "horizonte": horizonte,
    })
