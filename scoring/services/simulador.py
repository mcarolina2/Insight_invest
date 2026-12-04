"""
Simulador de carteira teórica.

O usuário parte da carteira sugerida (ou do zero), muda os percentuais, tira
e inclui ações, e vê como ficariam o retorno esperado, o risco e a perda
provável. As métricas usam exatamente os mesmos estimadores da carteira
sugerida (retorno histórico composto e covariância de Ledoit-Wolf com três
anos de preços), para que as duas possam ser comparadas.

O simulador não impede nenhuma escolha: ele avisa quando a carteira montada
sai do que é adequado ao perfil (perda provável acima do limite, peso por
ação acima do teto, ação com escore abaixo do mínimo ou com pouca negociação).
"""
from __future__ import annotations

import numpy as np
from django.conf import settings

from scoring.services.renda_fixa import (DESCRICAO_RENDA_FIXA, NOME_RENDA_FIXA,
                                         metricas_totais)

MAX_ACOES = 30
TOLERANCIA = 0.01          # ponto percentual


class SimulacaoInvalida(ValueError):
    """Entrada que o usuário precisa corrigir (mensagem exibida na tela)."""


def _fmt_pct(v: float, casas: int = 1) -> str:
    return f"{v * 100:.{casas}f}%".replace(".", ",")


def validar_itens(itens, tickers_validos: set[str]) -> dict[str, float]:
    """Converte [{ticker, pct}] em {ticker: fração}, somando tickers repetidos."""
    if not isinstance(itens, list):
        raise SimulacaoInvalida("Lista de ativos inválida.")
    pesos: dict[str, float] = {}
    for it in itens:
        if not isinstance(it, dict):
            raise SimulacaoInvalida("Lista de ativos inválida.")
        t = str(it.get("ticker", "")).strip().upper()
        try:
            p = float(it.get("pct", 0))
        except (TypeError, ValueError):
            raise SimulacaoInvalida(f"Percentual inválido para {t or 'um ativo'}.")
        if not np.isfinite(p) or p < 0 or p > 100:
            raise SimulacaoInvalida(f"O percentual de {t} deve ficar entre 0% e 100%.")
        if p == 0:
            continue
        if t not in tickers_validos:
            raise SimulacaoInvalida(
                f"{t} não está entre as ações com escore e negociação suficiente; "
                "escolha uma ação da lista.")
        pesos[t] = pesos.get(t, 0.0) + p / 100
    if len(pesos) > MAX_ACOES:
        raise SimulacaoInvalida(f"Use no máximo {MAX_ACOES} ações.")
    soma = sum(pesos.values())
    if soma > 1 + TOLERANCIA / 100:
        raise SimulacaoInvalida(
            f"As ações somam {_fmt_pct(soma)}; o total não pode passar de 100%. "
            "O que faltar para 100% fica em renda fixa.")
    return pesos


def simular(pesos: dict[str, float], precos, rf: float, perfil_cfg: dict,
            scores: dict, perda_max, liquidez_df=None) -> dict:
    """
    pesos: {ticker: fração da carteira TOTAL}; o restante vai para a renda fixa.
    precos: DataFrame de preços diários (colunas = tickers).
    perfil_cfg: config_perfil(perfil) (max_pct_ativo, score_min, qtd_ativos).
    scores: {ticker: {score_final, score_micro, score_estat, setor}}.
    perda_max: limite de perda em 12 meses do usuário (fração; None = sem limite).
    """
    from scoring.services.otimizador import (estimar_parametros, fronteira_eficiente,
                                             metricas_carteira, preparar_precos)

    alertas: list[dict] = []
    pesos = dict(pesos)

    # Ações sem histórico: saem da simulação e o peso volta para a renda fixa.
    precos_ok = preparar_precos(precos[[t for t in pesos if t in precos.columns]]) \
        if pesos and precos is not None and not precos.empty else None
    sem_hist = [t for t in pesos if precos_ok is None or precos_ok.empty or t not in precos_ok.columns]
    if sem_hist and pesos:
        for t in sem_hist:
            pesos.pop(t)
        alertas.append({"nivel": "info", "texto":
                        f"Sem histórico de preços suficiente para {', '.join(sorted(sem_hist))}; "
                        "o percentual dessas ações foi para a renda fixa."})

    w_acoes = sum(pesos.values())
    metricas_acoes, fronteira = {}, []
    if pesos:
        cols = list(pesos)
        mu, cov = estimar_parametros(precos_ok[cols])
        w_rel = np.array([pesos[t] / w_acoes for t in cols])
        metricas_acoes = metricas_carteira(w_rel, mu.values, cov.values, rf)
        if len(cols) >= 2:
            fronteira = fronteira_eficiente(mu.values, cov.values, 1.0, pontos=12)
    totais = metricas_totais(metricas_acoes, w_acoes, rf) if pesos else \
        {"retorno": round(rf, 4), "volatilidade": 0.0, "sharpe": None,
         "var95": round(rf / 252, 4), "perda_provavel_12m": 0.0}

    # ── Adequação ao perfil (avisos; nada é bloqueado) ─────────────────
    perda = totais["perda_provavel_12m"]
    if perda_max is not None and perda > perda_max + 1e-4:
        alertas.append({"nivel": "alerta", "texto":
                        f"Perda provável em 12 meses de {_fmt_pct(perda)}, acima do seu limite de "
                        f"{_fmt_pct(perda_max, 0)}. Esta carteira não é adequada ao seu perfil "
                        "(Resolução CVM nº 30/2021); reduza a parte em ações ou troque por ações menos voláteis."})
    w_max = float(perfil_cfg.get("max_pct_ativo", 1.0))
    acima = [t for t, p in pesos.items() if p > w_max + 1e-6]
    if acima:
        alertas.append({"nivel": "alerta", "texto":
                        f"{', '.join(sorted(acima))} passa(m) de {_fmt_pct(w_max, 0)} da carteira, "
                        "o teto por ação do seu perfil: a carteira fica concentrada."})
    minimo = float(perfil_cfg.get("score_min", 0))
    baixos = [t for t in pesos if (scores.get(t, {}).get("score_final") or 0) < minimo]
    if baixos:
        alertas.append({"nivel": "info", "texto":
                        f"{', '.join(sorted(baixos))} tem escore abaixo do mínimo do seu perfil "
                        f"({minimo:.0f}); a plataforma não a(s) escolheria."})
    if liquidez_df is not None and not liquidez_df.empty:
        iliq = [t for t in pesos if t in liquidez_df.index and (
            liquidez_df.loc[t, "volume_financeiro"] < settings.LIQUIDEZ_MINIMA_DIARIA
            or liquidez_df.loc[t, "pregoes_com_negocio"] < settings.PREGOES_COM_NEGOCIO_MIN)]
        if iliq:
            alertas.append({"nivel": "info", "texto":
                            f"{', '.join(sorted(iliq))} tem pouca negociação recente: o risco "
                            "calculado pode estar subestimado."})
    if len(pesos) > int(perfil_cfg.get("qtd_ativos", MAX_ACOES)):
        alertas.append({"nivel": "info", "texto":
                        f"{len(pesos)} ações; a carteira sugerida do seu perfil usa até "
                        f"{perfil_cfg['qtd_ativos']}."})

    itens = []
    if w_acoes < 1 - 1e-9:
        itens.append({"ticker": NOME_RENDA_FIXA, "tipo": "renda_fixa", "pct": round((1 - w_acoes) * 100, 2),
                      "setor": DESCRICAO_RENDA_FIXA, "score": None, "score_micro": None, "score_estat": None})
    for t, p in sorted(pesos.items(), key=lambda x: -x[1]):
        s = scores.get(t, {})
        itens.append({"ticker": t, "tipo": "acao", "pct": round(p * 100, 2),
                      "pct_nas_acoes": round(p / w_acoes * 100, 2),
                      "score": s.get("score_final"), "score_micro": s.get("score_micro"),
                      "score_estat": s.get("score_estat"), "setor": s.get("setor", "")})
    return {
        "alocacao": itens,
        "metricas": totais,
        "metricas_acoes": metricas_acoes,
        "pct_acoes": round(w_acoes * 100, 2),
        "pct_renda_fixa": round((1 - w_acoes) * 100, 2),
        "fronteira": fronteira,
        "alertas": alertas,
        "adequada": not any(a["nivel"] == "alerta" for a in alertas),
        "pesos": pesos,
    }
