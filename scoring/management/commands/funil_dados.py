"""
Números do funil de dados e da completude (Tabela 10 e parágrafo "Completude" do TCC).

    python manage.py funil_dados
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Imprime o funil de ativos (cadastro -> universo investível) e a completude dos indicadores."

    def handle(self, *args, **o):
        from market_data.models import KpiEstatistico, KpiMicro
        from portfolio.models import Ativo
        from scoring.services.motor_scoring_v2 import _ultimo_por_ativo, universo_investivel

        w = self.stdout.write
        total = Ativo.objects.count()
        ativos = set(Ativo.objects.filter(ativo=True).values_list("id", flat=True))
        com_dfp = set(KpiMicro.objects.filter(ativo_id__in=ativos).values_list("ativo_id", flat=True))

        est = list(KpiEstatistico.objects.filter(ativo_id__in=ativos)
                   .order_by("ativo_id", "-data_calculo", "-n_observacoes")
                   .values("ativo_id", "data_calculo", "n_observacoes", "janela_dias"))
        est = _ultimo_por_ativo(est, "data_calculo")
        # mesma regra do universo investível (sem contagem gravada = aceito)
        com_hist = {e["ativo_id"] for e in est
                    if e["n_observacoes"] is None or e["n_observacoes"] >= 0.9 * (e["janela_dias"] or 252)}
        universo = universo_investivel() or set()
        ids_universo = set(Ativo.objects.filter(ticker__in=universo).values_list("id", flat=True))

        w("Funil (Tabela 10)")
        w(f"  Ativos no cadastro                                   : {total}")
        w(f"  Com ação negociada em bolsa (ativos, segundo o FCA)  : {len(ativos)}")
        w(f"  Com indicadores fundamentalistas (DFP disponível)    : {len(com_dfp)}")
        w(f"  Com DFP e histórico de preços (>= 90% de 252 pregões): {len(com_dfp & com_hist)}")
        w(f"  Com DFP, histórico e liquidez mínima (universo)      : {len(com_dfp & ids_universo)}")

        campos = ["liquidez_corrente", "liquidez_seca", "roe", "roa", "margem_liquida", "margem_ebitda",
                  "giro_ativo", "divida_ebitda", "crescimento_receita", "crescimento_lucro"]
        ultimos = _ultimo_por_ativo(list(KpiMicro.objects.filter(ativo_id__in=com_dfp)
                                         .order_by("ativo_id", "-data_ref").values("ativo_id", "data_ref", *campos)),
                                    "data_ref")
        n = len(ultimos) or 1
        w(f"\nCompletude dos indicadores fundamentalistas (DFP mais recente de {len(ultimos)} ativos)")
        for c in campos:
            pct = 100 * sum(1 for u in ultimos if u.get(c) is not None) / n
            w(f"  {c:22s}: {pct:5.1f}%".replace(".", ","))
