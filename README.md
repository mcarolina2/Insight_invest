# Insight Invest

> Plataforma web de apoio à decisão em investimentos no mercado brasileiro.

O Insight Invest dá a cada ação da B3 um escore de 0 a 100. O escore vem do balanço da empresa, do comportamento do preço e do cenário econômico. Com ele, a plataforma monta carteiras teóricas adequadas ao perfil de risco do investidor, divide o dinheiro entre ações e renda fixa e explica cada etapa ao usuário.

- **Aplicação publicada:** https://insight-invest.onrender.com
- **Nota técnica (como o método funciona):** https://insight-invest.onrender.com/metodologia/
- **Desempenho do modelo (teste fora da amostra):** https://insight-invest.onrender.com/desempenho/

Projeto desenvolvido como Trabalho de Conclusão de Curso (TCC) em Ciência de Dados para Negócios na UFPB, por Maria Carolina de Fraga, com orientação do prof. Jorge Henrique Viana. O trabalho é apresentado na modalidade de artigo tecnológico.

> **Aviso:** as carteiras são teóricas, com fins acadêmicos e educacionais. Não constituem recomendação de investimento. Desempenho passado não garante resultado futuro.

---

## Sumário

- [Como funciona](#como-funciona)
- [Arquitetura](#arquitetura)
- [Stack tecnológica](#stack-tecnológica)
- [Estrutura do repositório](#estrutura-do-repositório)
- [Como rodar localmente](#como-rodar-localmente)
- [Comandos de gerenciamento](#comandos-de-gerenciamento)
- [Fontes de dados](#fontes-de-dados)
- [Indicadores do escore](#indicadores-do-escore)
- [Geração de carteiras](#geração-de-carteiras)
- [Validação (backtest)](#validação-backtest)
- [Reprodução dos resultados do TCC](#reprodução-dos-resultados-do-tcc)
- [Limitações conhecidas](#limitações-conhecidas)
- [Trabalhos futuros](#trabalhos-futuros)
- [Licença](#licença)

---

## Como funciona

1. **Coleta.** As demonstrações financeiras e o cadastro de tickers vêm da CVM, as séries macroeconômicas vêm do Banco Central, e os preços vêm do Yahoo Finance.
2. **Indicadores.** Para cada ação, a plataforma calcula indicadores em três camadas: fundamentalista, estatística e macroeconômica.
3. **Universo investível.** Só entram na comparação as ações com histórico e negociação suficientes. É preciso ter cotação em ao menos 90% dos pregões do último ano, negócios em ao menos 80% dos últimos 126 pregões e volume mediano de ao menos R$ 1 milhão por dia. A regra é aplicada antes dos percentis e vale para os rankings, as carteiras e o backtest.
4. **Escore.** Cada indicador é convertido em percentil dentro do universo. As camadas são combinadas com pesos definidos pelo método AHP, diferentes para cada perfil.
5. **Perfil do investidor.** Um questionário de 8 perguntas, alinhado à Resolução CVM nº 30/2021, classifica o usuário como conservador, intermediário ou arrojado.
6. **Carteira.** As melhores ações do perfil são otimizadas com covariância de Ledoit-Wolf. A parcela em ações fica limitada pela perda máxima aceita, e o restante vai para renda fixa.

## Arquitetura

```
[Fontes externas]
    |---> CVM: DFP (BP, DRE, DFC) e FCA (tickers de cada companhia)
    |---> Banco Central (SGS): Selic, IPCA, IBC-Br, PIB, câmbio, balança, desemprego
    |---> Yahoo Finance: preços ajustados, volume e Ibovespa
    v
[Extratores (services/extractors)] --> [Indicadores] --> [PostgreSQL]
    v
[Motor de scoring v2: universo investível -> percentis -> pesos AHP por perfil]
    v
[Otimização: paridade de risco / Markowitz / máximo Sharpe / alocação por escore]
    |---> Carteiras de referência por perfil (pré-calculadas, página inicial)
    |---> Carteira interativa (usuário cadastrado, calculada a cada filtro)
    v
[Interface web (Django templates)]
```

A aplicação segue o padrão Model-View-Template (MVT) do Django.

## Stack tecnológica

| Camada | Tecnologia |
|---|---|
| Linguagem e framework | Python 3.12+ e Django 6.0 |
| Banco de dados | PostgreSQL (produção no Render) |
| Coleta | `requests`, `yfinance` |
| Processamento | `pandas`, `numpy` |
| Otimização e estatística | `scipy`, `scikit-learn` (Ledoit-Wolf) |
| Interface | Django Templates, HTML, CSS e JavaScript |
| Deploy | Render (`gunicorn`, `whitenoise`, `build.sh`, `render.yaml`) |

As versões exatas estão fixadas em `requirements.txt` (aplicação) e `requirements-dev.txt` (ambiente completo de desenvolvimento).

## Estrutura do repositório

```
Insight_invest/
├── Insight_invest/      # Configurações do projeto (settings, urls, wsgi)
├── core/                # Página inicial, página do ativo, busca, nota técnica, desempenho
├── users/               # Cadastro, login, questionário de perfil (suitability)
├── scoring/             # Motor de escore, carteiras, renda fixa, backtest
├── market_data/         # Modelos de indicadores e comandos de carga e manutenção
├── portfolio/           # Ativos e carteiras recomendadas
├── services/            # Extratores (CVM, BCB, B3, Yahoo) e calculadoras de indicadores
├── analysis/, content/, interaction/, ml_engine/, billing/   # Módulos auxiliares
├── data/                # Arquivos gerados (relatórios de qualidade, resultados do backtest)
├── build.sh, render.yaml   # Deploy no Render
├── DEPLOY.md            # Passo a passo do deploy
├── EXPERIMENTOS.md      # Como reproduzir os experimentos do TCC
├── requirements.txt
└── manage.py
```

## Como rodar localmente

### Pré-requisitos

- Python 3.12 ou superior
- PostgreSQL 14 ou superior
- Git

### Passo a passo

```bash
# 1. Clone o repositório
git clone https://github.com/mcarolina2/Insight_invest.git
cd Insight_invest

# 2. Crie e ative o ambiente virtual
python -m venv venv
venv\Scripts\activate          # Windows (PowerShell)
source venv/bin/activate       # Linux/macOS

# 3. Instale as dependências
pip install -r requirements.txt

# 4. Configure as variáveis de ambiente
cp .env.example .env           # no Windows: copy .env.example .env
# edite o .env (veja a tabela abaixo)

# 5. Crie o banco e aplique as migrações
createdb insightdb
python manage.py migrate

# 6. Carregue os dados (leva de alguns minutos a cerca de uma hora)
python manage.py corrigir_tickers --aplicar    # companhias e tickers oficiais (FCA da CVM)
python manage.py load_cvm_data                 # demonstrações financeiras (DFP)
python manage.py load_macro_data               # séries do Banco Central
python manage.py load_estatistico --todos      # indicadores estatísticos e liquidez

# 7. Calcule escores e carteiras de referência
python manage.py calcular_scores
python manage.py atualizar_carteiras

# 8. Rode os testes e o servidor
python manage.py test
python manage.py runserver
```

Acesse em `http://localhost:8000`.

### Variáveis de ambiente

| Variável | Uso | Padrão local |
|---|---|---|
| `DATABASE_URL` | Banco principal | `postgres://postgres:root@localhost:5432/insightdb` |
| `SECRET_KEY` | Chave do Django (obrigatória em produção) | chave de desenvolvimento |
| `DEBUG` | Modo de depuração | `True` |
| `ALLOWED_HOSTS` | Domínios aceitos | `localhost,127.0.0.1` |
| `ADMIN_URL` | Endereço do painel administrativo | `admin/` |
| `DESTINO_DATABASE_URL` | Banco de destino do `copiar_dados` (ex.: Render) | não definido |
| `LIQUIDEZ_MINIMA_DIARIA` | Volume mediano mínimo (R$) | `1000000` |
| `PREGOES_COM_NEGOCIO_MIN` | Fração mínima de pregões com negócio | `0.8` |
| `DJANGO_SUPERUSER_*` | Superusuário criado no deploy | não definido |

Nunca envie o arquivo `.env` para o GitHub: ele contém senhas.

## Comandos de gerenciamento

Todos são executados com `python manage.py <comando>`.

**Carga de dados**

| Comando | Descrição |
|---|---|
| `corrigir_tickers --aplicar` | Cria e corrige companhias e tickers a partir do FCA da CVM |
| `load_cvm_data` | Baixa as DFPs e calcula os indicadores fundamentalistas |
| `load_macro_data` | Baixa as séries do Banco Central |
| `load_estatistico --todos` | Calcula volatilidade, beta, caudas e liquidez a partir dos preços |
| `load_price_data` | Baixa preços e indicadores técnicos (opcional) |
| `load_tickers_b3` | Carga antiga de tickers pela API da B3 (substituída pelo FCA) |

**Escore e carteiras**

| Comando | Descrição |
|---|---|
| `pesos_ahp` | Calcula os pesos dos perfis pelo método AHP |
| `calcular_scores` | Calcula os escores por camada e o escore final |
| `atualizar_carteiras` | Recalcula as carteiras de referência de cada perfil |

**Validação e qualidade**

| Comando | Descrição |
|---|---|
| `backtest` | Teste walk-forward fora da amostra, com custos (`--inicio`, `--fim`, `--perfis`) |
| `analise_sensibilidade` | Sensibilidade da seleção aos pesos do AHP e à regra de neutralidade |
| `relatorio_qualidade_dados` | Cobertura, completude, valores extremos, histórico e liquidez |
| `funil_dados` | Funil do cadastro até o universo investível e completude dos indicadores |
| `diagnosticar_ativo` | Explica por que um ativo entra ou não no escore (`--faltando` para as grandes empresas) |
| `auditar_indicadores` | Aponta valores implausíveis nos indicadores fundamentalistas |
| `conferir_precos` | Compara os retornos do Yahoo Finance com o COTAHIST oficial da B3 |

**Manutenção e deploy**

| Comando | Descrição |
|---|---|
| `copiar_dados` | Copia os dados do banco local para o banco de produção |
| `limpar_banco` | Mostra o tamanho do banco e apaga histórico não usado (simulação por padrão; `--aplicar` para executar) |
| `configurar_papeis` / `criar_analista` | Grupo Analista e suas permissões |
| `garantir_superusuario` | Cria o superusuário a partir das variáveis de ambiente |

## Fontes de dados

| Fonte | Dados | Acesso | Ligação |
|---|---|---|---|
| CVM (DFP) | Balanço patrimonial, DRE e DFC (depreciação e amortização) | Arquivos CSV anuais | CNPJ |
| CVM (FCA) | Tickers negociados de cada companhia | Arquivos CSV | CNPJ e ticker |
| Banco Central (SGS) | Selic (432), IPCA (433), IBC-Br (24364), PIB (7326), exportações (22708), importações (22709), desemprego (24369), câmbio (3698) | API JSON | código da série |
| Yahoo Finance | Preços ajustados por proventos, volume e Ibovespa | biblioteca `yfinance` | ticker |

Um balanço só é usado três meses depois do fim do exercício, para não usar informação que ainda não estava publicada.

## Indicadores do escore

- **Fundamentalistas** (DFP da CVM), em quatro dimensões:
  - liquidez: liquidez corrente, seca e imediata;
  - rentabilidade: ROE, ROA e margens bruta, EBITDA e líquida;
  - endividamento: dívida líquida/EBITDA e dívida/patrimônio;
  - crescimento: receita e lucro.

  O EBITDA é o resultado antes do resultado financeiro e dos tributos somado à depreciação e amortização da DFC. Indicadores sem interpretação econômica não são calculados, como o ROE com patrimônio negativo. Para bancos e seguradoras, os indicadores que não se aplicam ficam neutros.
- **Estatísticos** (preços de três anos): volatilidade, beta em relação ao Ibovespa, assimetria, curtose e coeficiente de variação.
- **Macroeconômico:** um escore que ajusta o nível de todas as ações conforme o cenário:

  `50 − 2·max(0, Selic − 4) − 3·max(0, IPCA12m − 3) + ajuste do IBC-Br − 1,5·max(0, desemprego − 8)`

Indicadores de preço (P/L, P/VP, dividend yield) não entram no escore. Eles aparecem só como informação na página do ativo.

## Geração de carteiras

Há dois fluxos:

1. **Carteiras de referência** (visitante sem cadastro). São calculadas uma vez por dia pelo comando `atualizar_carteiras`, com o modelo e os filtros de referência de cada perfil, e exibidas na página inicial.
2. **Carteira interativa** (usuário cadastrado). É recalculada a cada mudança nos filtros de risco, retorno, setores ou número de ações.

O modelo depende da combinação escolhida:

| Risco \ Retorno | Baixo | Médio | Alto |
|---|---|---|---|
| **Baixo** | Paridade de risco | Markowitz | Markowitz |
| **Médio** | Markowitz | Máximo Sharpe | Máximo Sharpe |
| **Alto** | Máximo Sharpe | Máximo Sharpe | Alocação por escore |

Os filtros de referência de cada perfil são:
- **conservador:** risco baixo e retorno baixo (paridade de risco);
- **intermediário:** risco médio e retorno médio (máximo Sharpe);
- **arrojado:** risco alto e retorno alto (alocação por escore).

**Divisão entre renda fixa e ações.** A parcela em ações é escolhida para que a perda provável em 12 meses não passe da perda máxima. Vale a mais restritiva entre a perda declarada pelo usuário e o teto do perfil: 5% no conservador, 15% no intermediário e sem limite no arrojado. A parcela em ações também é limitada pelo número de ações vezes o peso máximo por ação. O restante vai para renda fixa.

## Validação (backtest)

O teste é walk-forward. A cada trimestre (63 pregões), o motor é recalibrado com os 504 pregões anteriores, usando só a informação disponível naquela data. O teste cobre de 06/12/2021 a 17/11/2026, com 20 rebalanceamentos e custos de 0%, 0,10% e 0,30% por operação. A carteira combinada é comparada com:
- as carteiras de uma só camada (só fundamentalista e só estatística);
- a carteira 1/N, o Ibovespa e a Selic.

A diferença de Sharpe é testada pelo método de Ledoit e Wolf. Os resultados estão na página [Desempenho do modelo](https://insight-invest.onrender.com/desempenho/).

## Reprodução dos resultados do TCC

Os passos estão em [`EXPERIMENTOS.md`](EXPERIMENTOS.md). Resumo:

| Resultado | Comando |
|---|---|
| Carga dos dados | `load_cvm_data`, `load_macro_data`, `load_estatistico --todos` |
| Correção do cadastro | `corrigir_tickers --aplicar` |
| Qualidade dos dados | `relatorio_qualidade_dados` |
| Funil e completude | `funil_dados` |
| Cobertura das grandes empresas | `diagnosticar_ativo --faltando` |
| Pesos do AHP | `pesos_ahp` |
| Escores e carteiras | `calcular_scores`, `atualizar_carteiras` |
| Backtest principal | `backtest` |
| Backtest sem a pandemia | `backtest --inicio 2023-01-02` |
| Backtest até setembro de 2026 | `backtest --fim 2026-09-30` |
| Sensibilidade | `analise_sensibilidade` |

## Limitações conhecidas

- **Preços.** O `yfinance` é uma biblioteca não oficial e pode mudar entre versões. As versões estão fixadas, e o comando `conferir_precos` permite comparar os preços com o COTAHIST da B3.
- **Defasagem dos balanços.** A plataforma usa só as demonstrações anuais (DFP). Por isso, os indicadores fundamentalistas mudam uma vez por ano.
- **Volatilidade histórica.** A volatilidade é estimada pelo histórico, não por um modelo condicional como o GARCH.
- **Carteiras teóricas.** Não consideram impostos, lote mínimo nem o momento exato de execução das ordens.
- **Hospedagem gratuita.** No plano gratuito do Render, a aplicação "dorme" após inatividade. O primeiro acesso pode levar cerca de um minuto.

## Trabalhos futuros

- Previsão de volatilidade com modelos GARCH (por exemplo, GJR-GARCH).
- Uso das demonstrações trimestrais (ITR) para reduzir a defasagem.
- Análise de sentimento de notícias com modelos de linguagem para finanças (por exemplo, FinBERT).
- Limites por setor e otimização com reamostragem.

## Licença

Projeto acadêmico desenvolvido como Trabalho de Conclusão de Curso. Veja o arquivo [`LICENSE`](LICENSE).
