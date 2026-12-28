import base64
from datetime import datetime
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo
import pandas as pd
import requests
import streamlit as st

try:
    from pypdf import PdfReader
except Exception:
    PdfReader = None

FUSO_BRT = ZoneInfo("America/Sao_Paulo")

st.set_page_config(
    page_title="Agenda Econômica B3 • BR e US (Ordem Original)",
    page_icon="📅",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
<style>
    .stApp { background-color: #090C10; color: #E2E8F0; }
    label[data-testid="stWidgetLabel"] p { color: #E2E8F0 !important; font-weight: 600 !important; }
    div[role="radiogroup"] label p { color: #FFFFFF !important; font-weight: 700 !important; }
    div[data-testid="stExpander"] summary,
    div[data-testid="stExpander"] summary p,
    div[data-testid="stExpander"] summary span,
    div[data-testid="stExpander"] summary svg {
        background-color: #FFFFFF !important;
        color: #0F172A !important;
        fill: #0F172A !important;
        font-size: 0.95rem !important;
        font-weight: 700 !important;
        border-radius: 6px !important;
    }
    .stButton > button[kind="secondary"],
    .stButton > button[kind="secondary"] p,
    .stDownloadButton > button,
    .stDownloadButton > button p {
        background-color: #FFFFFF !important;
        color: #0F172A !important;
        font-weight: 700 !important;
    }
    .stButton > button[kind="primary"],
    .stButton > button[kind="primary"] p {
        color: #FFFFFF !important;
        font-weight: 800 !important;
    }
    textarea,
    input,
    div[data-baseweb="textarea"] textarea,
    div[data-baseweb="input"] input {
        color: #0F172A !important;
        -webkit-text-fill-color: #0F172A !important;
        caret-color: #0F172A !important;
        font-weight: 600 !important;
    }
    .card-bloco {
        background-color: #11161D;
        border: 1px solid #30363D;
        border-radius: 10px;
        padding: 16px 18px;
        margin-top: 12px;
        margin-bottom: 8px;
        font-size: 0.96rem;
        line-height: 1.65;
        color: #F1F5F9;
    }
    .card-dado {
        background-color: #0D1117;
        border: 1px solid #2A323D;
        border-radius: 8px;
        padding: 14px 16px;
        margin-bottom: 10px;
        font-size: 0.93rem;
        line-height: 1.6;
        color: #E2E8F0;
    }
    .titulo-hora {
        display: block;
        color: #FFFFFF;
        font-size: 1.08rem;
        font-weight: 800;
        padding-bottom: 8px;
        margin-bottom: 8px;
        border-bottom: 1px solid #232A34;
    }
    .rot-verde {
        color: #00E676;
        font-weight: 800;
        background-color: rgba(0, 230, 118, 0.12);
        padding: 1px 6px;
        border-radius: 4px;
    }
    .rot-amarelo {
        color: #FFD600;
        font-weight: 800;
        background-color: rgba(255, 214, 0, 0.12);
        padding: 1px 6px;
        border-radius: 4px;
    }
    .titulo-evento {
        color: #FFD600;
        font-size: 1.0rem;
        font-weight: 800;
    }
    .rot-vermelho {
        color: #FF5252;
        font-weight: 800;
        background-color: rgba(255, 82, 82, 0.14);
        padding: 1px 6px;
        border-radius: 4px;
    }
    .rot-acima {
        color: #58A6FF;
        font-weight: 800;
    }
    .linha-card { margin-top: 5px; }
    .badge-alta { color: #00E676; font-weight: 800; }
    .badge-baixa { color: #FF5252; font-weight: 800; }
    .badge-neutro { color: #FFD600; font-weight: 800; }
</style>
""",
    unsafe_allow_html=True,
)
MOEDAS_PERMITIDAS = {"BR", "US"}

CHAVES_PESO_3 = (
    "IPCA", "PCE", "CPI", "PPI", "PAYROLL", "NFP",
    "PIB", "GDP", "CAGED", "RESULTADO PRIMÁRIO", "RESULTADO PRIMARIO",
    "DÍVIDA", "DIVIDA", "SELIC", "FOMC",
)

CHAVES_PESO_2 = (
    "SEGURO-DESEMPREGO", "JOBLESS", "CLAIMS", "VAREJO", "RETAIL",
    "PMI", "ISM", "IBC-BR", "BENS DUR", "DURAV", "DURABLE",
    "ESTOQUES DE PETRÓLEO", "ESTOQUES DE PETROLEO",
)

# sinal_acima (base WIN): -1 = pressiona WIN para baixo / apoia WDO para cima (hawkish)
#                         +1 = apoia WIN para cima / cede WDO para baixo (dovish)
REGRAS_B3 = [
    (
        ("DÍVIDA", "DIVIDA", "RESULTADO PRIMÁRIO", "RESULTADO PRIMARIO", "FISCAL"),
        "fiscal",
        -1,
        "Risco fiscal: acima da projeção aumenta o prêmio exigido na curva de juros (DI1), pressionando WIN e apoiando WDO.",
        "WIN: pressão de BAIXA | WDO: apoio de ALTA (prêmio fiscal sobe)",
        "WIN: apoio de ALTA | WDO: alívio de BAIXA (alívio fiscal)",
        "DI1FUT cedendo + IFNC subindo (compra no WIN / venda no WDO)",
        "DI1FUT subindo + IFNC caindo (venda no WIN / compra no WDO)",
        "Se DI1FUT fizer o oposto do dado fiscal, descarte a entrada a favor da notícia.",
    ),
    (
        ("CAGED",),
        "emprego_formal",
        -1,
        "Emprego formal no Brasil: criação acima da projeção aponta atividade aquecida, mantendo DI1 e WDO firmes.",
        "WIN: limitado por DI1 firme | WDO: apoio de ALTA",
        "WIN: apoio de ALTA (alívio no DI1) | WDO: viés de BAIXA",
        "DI1FUT cedendo + IFNC acompanhando (compra no WIN / venda no WDO)",
        "DI1FUT firme + WDO rompendo máxima (compra no WDO / venda no WIN)",
        "Se DI1FUT e IFNC não acompanharem a direção do dado, não force operação a favor dele.",
    ),
    (
        ("IPCA", "PCE", "CPI", "PPI", "IGP", "IPC-", "INFLA", "PRICE", "PREÇOS", "PRECOS", "TIPS"),
        "inflacao",
        -1,
        "Pressão de preços/juros reais: acima da projeção tende a puxar juros (DI1 / Treasuries) para cima.",
        "WIN: pressão de BAIXA | WDO: apoio de ALTA (juros sobem)",
        "WIN: apoio de ALTA | WDO: alívio de BAIXA (juros cedem)",
        "DI1FUT e DXY cedendo + IFNC subindo (compra no WIN / venda no WDO)",
        "DI1FUT e DXY subindo + IFNC caindo (venda no WIN / compra no WDO)",
        "Se inflação vier alta mas DI1FUT/DXY recuarem e IFNC segurar fundo (Plot5), o mercado absorveu o dado.",
    ),
    (
        ("SEGURO-DESEMPREGO", "JOBLESS", "CLAIMS", "UNEMPLOYMENT", "DESEMPREGO"),
        "desemprego",
        +1,
        "Lógica invertida: número maior indica emprego esfriando (alívio de juros); número menor indica emprego apertado.",
        "WIN: apoio de ALTA | WDO: alívio de BAIXA (emprego esfriando)",
        "WIN: pressão de BAIXA | WDO: apoio de ALTA (emprego apertado)",
        "DI1FUT e DXY cedendo + IFNC subindo (compra no WIN / venda no WDO)",
        "DI1FUT e DXY firmes + IFNC caindo (venda no WIN / compra no WDO)",
        "Se DXY e DI1FUT contradisserem o número de pedidos, descarte a entrada na direção do dado.",
    ),
    (
        ("PETRÓLEO", "PETROLEO", "CUSHING", "BAKER HUGHES", "GASOLINA", "DESTILADOS", "GÁS NATURAL"),
        "energia",
        -1,
        "Energia/commodities: estoques acima da projeção indicam mais oferta (pressionam petróleo e PETR4); estoques menores sustentam PETR4.",
        "WIN: pressão de BAIXA se PETR4 ceder junto | WDO: neutro a firme",
        "WIN: apoio de ALTA se PETR4 subir junto | WDO: alívio de BAIXA",
        "PETR4 subindo + IFNC sustentando (compra no WIN / venda no WDO)",
        "PETR4 caindo + WDO firme (venda no WIN / compra no WDO)",
        "Se PETR4 andar contra o dado de estoque após 5Min, ignore o viés do relatório.",
    ),
    (
        ("PIB", "GDP", "BENS DUR", "DURAV", "DURABLE", "GASTOS", "CONSUMO", "RENDA", "LICEN", "CASAS", "RETAIL", "VAREJO", "PAYROLL", "NFP", "PMI", "ISM", "IBC-BR", "SERVIÇOS", "INDUSTRIAL"),
        "atividade",
        -1,
        "Força de atividade e consumo: número forte sustenta juros/dólar firme; número fraco traz alívio de juros, salvo medo de recessão.",
        "WIN: limitado por juros/dólar firme | WDO: apoio de ALTA",
        "WIN: apoio de ALTA se não indicar recessão | WDO: viés de BAIXA",
        "DI1FUT cedendo + IFNC e VALE3 subindo (compra no WIN / venda no WDO)",
        "DXY e DI1FUT subindo + IFNC caindo (venda no WIN / compra no WDO)",
        "Se IFNC e VALE3 divergirem da direção do dado, descarte entrada a favor da notícia.",
    ),
]

REGRA_PADRAO = (
    "atividade",
    0,
    "Dado secundário: confirme a correlação olhando VALE3, PETR4, IFNC e DI1FUT após fechar 5Min.",
    "WIN/WDO: impacto moderado — validar no fechamento de 5Min",
    "WIN/WDO: impacto moderado — validar no fechamento de 5Min",
    "VALE3 + IFNC subindo e WDO cedendo",
    "VALE3 + IFNC caindo e WDO subindo",
    "Sem confirmação conjunta de IFNC e DI1FUT, trate apenas como ruído.",
)

def peso_evento_b3(nome_evento):
    up = str(nome_evento or "").upper()
    if any(k in up for k in CHAVES_PESO_3):
        return 3
    if any(k in up for k in CHAVES_PESO_2):
        return 2
    return 1

def classificar_evento_b3(nome_evento):
    up = str(nome_evento).upper()
    peso = peso_evento_b3(up)
    for chaves, tipo, sinal_acima, resumo, txt_acima, txt_abaixo, c_alta, c_baixa, desc in REGRAS_B3:
        if any(k in up for k in chaves):
            return {
                "tipo": tipo,
                "sinal_acima": sinal_acima,
                "peso": peso,
                "resumo": resumo,
                "acima": txt_acima,
                "abaixo": txt_abaixo,
                "conf_alta_win": c_alta,
                "conf_baixa_win": c_baixa,
                "descarte": desc,
            }
    return {
        "tipo": REGRA_PADRAO[0],
        "sinal_acima": REGRA_PADRAO[1],
        "peso": peso,
        "resumo": REGRA_PADRAO[2],
        "acima": REGRA_PADRAO[3],
        "abaixo": REGRA_PADRAO[4],
        "conf_alta_win": REGRA_PADRAO[5],
        "conf_baixa_win": REGRA_PADRAO[6],
        "descarte": REGRA_PADRAO[7],
    }

def converter_numero(texto):
    s = str(texto or "").strip().upper()
    if not s or s in ("-", "N/A", "NAN"):
        return None
    mult = 1.0
    if s.endswith("K"):
        mult = 1e3
        s = s[:-1]
    elif s.endswith("M"):
        mult = 1e6
        s = s[:-1]
    elif s.endswith("B"):
        mult = 1e9
        s = s[:-1]
    s = s.replace("%", "").replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    m = re.search(r"[-+]?\d*\.?\d+", s)
    if not m:
        return None
    try:
        return float(m.group(0)) * mult
    except Exception:
        return None

def hora_para_hhmm(hora_str):
    try:
        partes = str(hora_str).strip().split(":")
        return int(partes[0]) * 100 + int(partes[1])
    except Exception:
        return None

def nota_janela_horario(hora_str):
    hhmm = hora_para_hhmm(hora_str)
    if hhmm is None:
        return "Confirme a reação no fechamento do primeiro candle de 5Min."
    if hhmm < 1000:
        return (
            "Janela pré-abertura das ações (antes das 10h00 BRT): WIN e WDO já operam, "
            "mas VALE3, PETR4, ITUB4 e o IFNC ainda estão fechados — o primeiro choque costuma exagerar pavios. "
            "Use o DI1FUT para validar se o susto foi real."
        )
    return (
        "Janela com ações à vista abertas (>= 10h00 BRT): leia o conjunto inteiro que saiu neste minuto "
        "(não um dado isolado) e aguarde o fechamento do primeiro candle de 5Min antes de clicar."
    )
DIAS_SEMANA = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta"]
COLUNAS_AGENDA = ["Hora", "Moeda", "Evento", "Atual", "Projeção", "Anterior"]
COLUNAS_SEMANA = ["Dia"] + COLUNAS_AGENDA
ARQ_SEMANAL = Path("agenda_semanal.csv")
ARQ_RESUMO_BC = "resumo_bc.json"

def dia_padrao_brt():
    wd = datetime.now(FUSO_BRT).weekday()
    mapa_wd = {
        0: "Segunda",
        1: "Terça",
        2: "Quarta",
        3: "Quinta",
        4: "Sexta",
        5: "Segunda",
        6: "Segunda",
    }
    return mapa_wd.get(wd, "Segunda")

def carimbo_brt():
    return datetime.now(FUSO_BRT).strftime("%d/%m/%Y %H:%M BRT")

TERMOS_HAWKISH = (
    "desancorad", "piora", "acima da meta", "serviços",
    "pressão inflacionária", "pressões inflacionárias", "risco fiscal",
    "cautela", "aperto", "mais contracionista", "assimetria altista",
    "restrição monetária maior", "por mais tempo", "choques de oferta", "6x1",
)

TERMOS_DOVISH = (
    "ancorad", "melhora", "desinflação", "arrefecimento",
    "convergência", "moderação", "flexibilização", "corte",
    "alívio", "menos contracionista", "queda das expectativas",
)

MAPA_DIAS_TEXTO = {
    "DOMINGO": "Segunda",
    "DOM": "Segunda",
    "SEGUNDA": "Segunda",
    "SEGUNDA-FEIRA": "Segunda",
    "SEG": "Segunda",
    "TERÇA": "Terça",
    "TERCA": "Terça",
    "TERÇA-FEIRA": "Terça",
    "TERCA-FEIRA": "Terça",
    "TER": "Terça",
    "QUARTA": "Quarta",
    "QUARTA-FEIRA": "Quarta",
    "QUA": "Quarta",
    "QUINTA": "Quinta",
    "QUINTA-FEIRA": "Quinta",
    "QUI": "Quinta",
    "SEXTA": "Sexta",
    "SEXTA-FEIRA": "Sexta",
    "SEX": "Sexta",
}

AGENDA_INICIAL_SEMANA = {
    "Segunda": [
        {"Hora": "08:25", "Moeda": "BR", "Evento": "Boletim Focus", "Atual": "", "Projeção": "", "Anterior": ""},
        {"Hora": "08:30", "Moeda": "BR", "Evento": "Empréstimos Bancários (Mensal) (Nov)", "Atual": "", "Projeção": "", "Anterior": "0,4%"},
        {"Hora": "10:30", "Moeda": "US", "Evento": "Nível de Estoques do Varejo excluindo Automóveis (Nov)", "Atual": "", "Projeção": "", "Anterior": "0,6%"},
        {"Hora": "10:30", "Moeda": "US", "Evento": "Balança Comercial de Bens (Nov)", "Atual": "", "Projeção": "-145,70B", "Anterior": "-149,68B"},
        {"Hora": "10:30", "Moeda": "US", "Evento": "Estoques no Atacado (Mensal) (Nov)", "Atual": "", "Projeção": "0,5%", "Anterior": "1,0%"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "Índice de Atividade das Empresas Fed Dallas (Dez)", "Atual": "", "Projeção": "", "Anterior": "6,8"},
        {"Hora": "13:30", "Moeda": "US", "Evento": "Leilão Americano Bill a 3 meses", "Atual": "", "Projeção": "4,311%", "Anterior": "4,345%"},
        {"Hora": "13:30", "Moeda": "US", "Evento": "Leilão Americano Bill a 6 meses", "Atual": "", "Projeção": "", "Anterior": "4,500%"},
        {"Hora": "17:30", "Moeda": "US", "Evento": "S&P 500 - Posições líquidas de especuladores no relatório da CFTC", "Atual": "", "Projeção": "", "Anterior": "-46,2K"},
        {"Hora": "17:30", "Moeda": "US", "Evento": "Nasdaq 100 - Posições líquidas de especuladores no relatório da CFTC", "Atual": "", "Projeção": "", "Anterior": "22,3K"},
        {"Hora": "17:30", "Moeda": "US", "Evento": "Ouro - Posições líquidas de especuladores no relatório da CFTC", "Atual": "", "Projeção": "", "Anterior": "168,6K"},
        {"Hora": "17:30", "Moeda": "US", "Evento": "Petróleo - Posições líquidas de especuladores no relatório da CFTC", "Atual": "", "Projeção": "", "Anterior": "28,8K"},
        {"Hora": "17:30", "Moeda": "US", "Evento": "Alumínio: Posições líquidas de especuladores no relatório da CFTC", "Atual": "", "Projeção": "", "Anterior": "-2,7K"},
        {"Hora": "17:30", "Moeda": "US", "Evento": "Cobre - Posições líquidas de especuladores no relatório da CFTC", "Atual": "", "Projeção": "", "Anterior": "13,7K"},
        {"Hora": "17:30", "Moeda": "US", "Evento": "Prata - Posições líquidas de especuladores no relatório da CFTC", "Atual": "", "Projeção": "", "Anterior": "13,5K"},
        {"Hora": "17:30", "Moeda": "US", "Evento": "Gás Natural: Posições líquidas de especuladores no relatório da CFTC", "Atual": "", "Projeção": "", "Anterior": "-245,7K"},
        {"Hora": "17:30", "Moeda": "US", "Evento": "Trigo: Posições líquidas de especuladores no relatório da CFTC", "Atual": "", "Projeção": "", "Anterior": "-61,2K"},
        {"Hora": "17:30", "Moeda": "US", "Evento": "Milho: Posições líquidas de especuladores no relatório da CFTC", "Atual": "", "Projeção": "", "Anterior": "-79,6K"},
        {"Hora": "17:30", "Moeda": "US", "Evento": "Soja: Posições líquidas de especuladores no relatório da CFTC", "Atual": "", "Projeção": "", "Anterior": "140,3K"},
        {"Hora": "17:30", "Moeda": "BR", "Evento": "BRL – Posições líquidas de especuladores no relatório da CFTC", "Atual": "", "Projeção": "", "Anterior": "18,2K"},
        {"Hora": "18:30", "Moeda": "US", "Evento": "Balanço Patrimonial do Federal Reserve", "Atual": "", "Projeção": "", "Anterior": "6.750B"},
        {"Hora": "18:30", "Moeda": "US", "Evento": "Saldos de reservas com bancos do Federal Reserve", "Atual": "", "Projeção": "", "Anterior": "2,919T"},
    ],
    "Terça": [
        {"Hora": "08:00", "Moeda": "BR", "Evento": "IGP-M (Mensal) (Dez)", "Atual": "", "Projeção": "", "Anterior": "1,24%"},
        {"Hora": "09:00", "Moeda": "BR", "Evento": "Taxa de Desemprego no Brasil (Nov)", "Atual": "", "Projeção": "", "Anterior": "5,1%"},
        {"Hora": "10:55", "Moeda": "US", "Evento": "Índice Redbook (Anual)", "Atual": "", "Projeção": "", "Anterior": "11,6%"},
        {"Hora": "11:00", "Moeda": "US", "Evento": "Preços de Imóveis S&P/CS Composto-20 (s.a.s.) (Anual) (Out)", "Atual": "", "Projeção": "2,4%", "Anterior": "2,6%"},
        {"Hora": "11:00", "Moeda": "US", "Evento": "Preços de Imóveis S&P/CS Composto-20 (s.a.s.) (Mensal) (Out)", "Atual": "", "Projeção": "", "Anterior": "-0,5%"},
        {"Hora": "11:00", "Moeda": "US", "Evento": "Preços de Imóveis S&P/CS Composto-20 (a.s.) (Mensal) (Out)", "Atual": "", "Projeção": "", "Anterior": "0,1%"},
        {"Hora": "11:00", "Moeda": "US", "Evento": "Índice de Preços de Imóveis (Out)", "Atual": "", "Projeção": "", "Anterior": "444,4"},
        {"Hora": "11:00", "Moeda": "US", "Evento": "Índice de Preços de Imóveis (Anual) (Out)", "Atual": "", "Projeção": "", "Anterior": "2,5%"},
        {"Hora": "11:00", "Moeda": "US", "Evento": "Índice de Preços de Imóveis (Mensal) (Out)", "Atual": "", "Projeção": "0,1%", "Anterior": "0,0%"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "Subíndice de Receita com Serviços Fed Dallas (Dez)", "Atual": "", "Projeção": "", "Anterior": "4,5"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "Perspectiva do Setor de Serviços de Texas (Dez)", "Atual": "", "Projeção": "", "Anterior": "-2,1"},
        {"Hora": "15:00", "Moeda": "US", "Evento": "Leilão Americano Note a 7 anos", "Atual": "", "Projeção": "", "Anterior": "4,708%"},
        {"Hora": "18:30", "Moeda": "US", "Evento": "Estoques de Petróleo Bruto Semanal API", "Atual": "", "Projeção": "", "Anterior": "2,484M"},
    ],
    "Quarta": [
        {"Hora": "08:30", "Moeda": "BR", "Evento": "Superávit Orçamentário (Nov)", "Atual": "", "Projeção": "", "Anterior": "49,100B"},
        {"Hora": "08:30", "Moeda": "BR", "Evento": "Dívida Bruta/PIB (Mensal) (Nov)", "Atual": "", "Projeção": "", "Anterior": "83,7%"},
        {"Hora": "08:30", "Moeda": "BR", "Evento": "Balanço Orçamentário (Nov)", "Atual": "", "Projeção": "", "Anterior": "-75,900B"},
        {"Hora": "08:30", "Moeda": "BR", "Evento": "Dívida Líquida/PIB (Nov)", "Atual": "", "Projeção": "", "Anterior": "69,7%"},
        {"Hora": "09:00", "Moeda": "US", "Evento": "Pedidos de Hipotecas MBA (Semanal)", "Atual": "", "Projeção": "", "Anterior": "-6,0%"},
        {"Hora": "09:00", "Moeda": "US", "Evento": "Índice do Mercado Hipotecário", "Atual": "", "Projeção": "", "Anterior": "188,9"},
        {"Hora": "09:00", "Moeda": "US", "Evento": "Índice de Compras MBA", "Atual": "", "Projeção": "", "Anterior": "139,9"},
        {"Hora": "09:00", "Moeda": "US", "Evento": "Pedidos de Refinanciamento Hipotecário", "Atual": "", "Projeção": "", "Anterior": "477,6"},
        {"Hora": "09:00", "Moeda": "US", "Evento": "Juros de Hipotecas de 30 anos MBA", "Atual": "", "Projeção": "", "Anterior": "7,30%"},
        {"Hora": "11:45", "Moeda": "US", "Evento": "PMI de Chicago (Dez)", "Atual": "", "Projeção": "56,1", "Anterior": "57,4"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "Estoques de Petróleo Bruto", "Atual": "", "Projeção": "", "Anterior": "0,828M"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "Estoques de Petróleo em Cushing", "Atual": "", "Projeção": "", "Anterior": "1,218M"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "Estoques de Gasolina", "Atual": "", "Projeção": "", "Anterior": "0,877M"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "Estoques de Óleo para Aquecimento", "Atual": "", "Projeção": "", "Anterior": "0,438M"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "Relatório Semanal EIA de Estoques de Destilados", "Atual": "", "Projeção": "", "Anterior": "1,661M"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "Importações de Petróleo Bruto", "Atual": "", "Projeção": "", "Anterior": "1,276M"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "Atividade das refinarias de Petróleo pela EIA (Semanal)", "Atual": "", "Projeção": "", "Anterior": "0,313M"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "EIA - Taxas semanais de utilização de refinarias (Semanal)", "Atual": "", "Projeção": "", "Anterior": "1,3%"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "Produção de Combustível Destilado", "Atual": "", "Projeção": "", "Anterior": "0,027M"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "Produção de Gasolina", "Atual": "", "Projeção": "", "Anterior": "0,039M"},
        {"Hora": "14:30", "Moeda": "BR", "Evento": "Índice de Evolução de Emprego do CAGED (Nov)", "Atual": "", "Projeção": "", "Anterior": "3,27K"},
        {"Hora": "14:30", "Moeda": "BR", "Evento": "Fluxo Cambial Estrangeiro", "Atual": "", "Projeção": "", "Anterior": "-2,843B"},
        {"Hora": "15:00", "Moeda": "US", "Evento": "Contagem de Sondas Baker Hughes", "Atual": "", "Projeção": "", "Anterior": "477"},
        {"Hora": "15:00", "Moeda": "US", "Evento": "Contagem Total de Sondas dos EUA por Baker Hughes", "Atual": "", "Projeção": "", "Anterior": "614"},
        {"Hora": "16:00", "Moeda": "US", "Evento": "Atas da Reunião do FOMC", "Atual": "", "Projeção": "", "Anterior": ""},
    ],
    "Quinta": [
        {"Hora": "09:00", "Moeda": "BR", "Evento": "Taxa de Longo Prazo TLP (Q1)", "Atual": "", "Projeção": "", "Anterior": "9,29%"},
        {"Hora": "10:30", "Moeda": "US", "Evento": "Pedidos Iniciais por Seguro-Desemprego", "Atual": "", "Projeção": "189K", "Anterior": "181K"},
        {"Hora": "10:30", "Moeda": "US", "Evento": "Pedidos Contínuos por Seguro-Desemprego", "Atual": "", "Projeção": "", "Anterior": "1.652K"},
        {"Hora": "10:30", "Moeda": "US", "Evento": "Média de Pedidos de Seguro-Desemprego (4 Semanas)", "Atual": "", "Projeção": "", "Anterior": "184,50K"},
        {"Hora": "12:30", "Moeda": "US", "Evento": "Estoque de Gás Natural", "Atual": "", "Projeção": "", "Anterior": "-101B"},
        {"Hora": "13:30", "Moeda": "US", "Evento": "Leilão Americano Bill a 4 semanas", "Atual": "", "Projeção": "", "Anterior": "4,165%"},
               {"Hora": "13:30", "Moeda": "US", "Evento": "Leilão Americano Bill a 8 semanas", "Atual": "", "Projeção": "", "Anterior": "4,295%"},
    ],
    "Sexta": [],
}
Na função `carregar_semana_salva()` (Parte 5), garanta também os colchetes `[]` no `.get(d, [])`:

``    for d in DIAS_SEMANA:
        mapa[d] = filtrar_br_us(pd.DataFrame(AGENDA_INICIAL_SEMANA.get(d, list()), columns=COLUNAS_AGENDA))
    return mapa


### Bloco 2 — Na Parte 5 (no lugar de `def carregar_semana_salva():`)
```python
def carregar_semana_salva():
    mapa = {d: pd.DataFrame(columns=COLUNAS_AGENDA) for d in DIAS_SEMANA}
    texto_remoto = _ler_arquivo_github(ARQ_SEMANAL.name)
    if texto_remoto:
        ARQ_SEMANAL.write_text(texto_remoto, encoding="utf-8")
    if ARQ_SEMANAL.exists():
        try:
            df_s = pd.read_csv(ARQ_SEMANAL, dtype=str).fillna("")
            for c in COLUNAS_SEMANA:
                if c not in df_s.columns:
                    df_s[c] = ""
            for d in DIAS_SEMANA:
                mapa[d] = filtrar_br_us(df_s[df_s["Dia"] == d])
            outros_dias_qtd = sum(len(mapa[d]) for d in DIAS_SEMANA if d != "Segunda")
            if outros_dias_qtd > 0:
                return mapa
        except Exception:
            pass
    for d in DIAS_SEMANA:
        mapa[d] = filtrar_br_us(pd.DataFrame(AGENDA_INICIAL_SEMANA.get(d, []), columns=COLUNAS_AGENDA))
    return mapa

def filtrar_br_us(df):
    if df is None or df.empty:
        return pd.DataFrame(columns=COLUNAS_AGENDA)
    tmp = df[COLUNAS_AGENDA].fillna("").copy()
    tmp["Moeda"] = tmp["Moeda"].astype(str).str.strip().str.upper()
    return tmp[tmp["Moeda"].isin(MOEDAS_PERMITIDAS)].reset_index(drop=True)

def detectar_dia_cabecalho(linha):
    limpa = re.sub(r"[^A-ZÇÃÉÍÓÚ\- ]", " ", str(linha or "").upper())
    limpa = re.sub(r"\s+", " ", limpa).strip()
    if limpa in MAPA_DIAS_TEXTO:
        return MAPA_DIAS_TEXTO[limpa]
    primeiro_token = limpa.split(" ")[0] if limpa else ""
    if primeiro_token in MAPA_DIAS_TEXTO:
        return MAPA_DIAS_TEXTO[primeiro_token]
    return None

def _limpar_celula(txt):
    s = str(txt or "").replace("\xa0", " ").strip()
    return "" if s in ("-", "—", "–") else s

def interpretar_texto_por_dia(texto_bruto, dia_padrao):
    padrao_hora = re.compile(r"^\d{2}:\d{2}$")
    linhas = [ln.rstrip("\r") for ln in str(texto_bruto or "").splitlines()]
    linhas = [ln for ln in linhas if ln.replace("\xa0", " ").strip() != ""]
    por_dia = {}
    dia_corrente = dia_padrao
    i = 0
    while i < len(linhas):
        ln_strip = linhas[i].replace("\xa0", " ").strip()
        dia_det = detectar_dia_cabecalho(ln_strip)
        if dia_det is not None:
            dia_corrente = dia_det
            i += 1
            continue
        if not padrao_hora.match(ln_strip):
            i += 1
            continue
        hora = ln_strip
        if i + 2 >= len(linhas):
            break
        moeda = linhas[i + 1].replace("\xa0", " ").strip().upper()
        evento = re.sub(r"\s+", " ", linhas[i + 2].replace("\xa0", " ").strip())
        i += 3

        linhas_vals = []
        while i < len(linhas):
            prox = linhas[i].replace("\xa0", " ").strip()
            if padrao_hora.match(prox) or detectar_dia_cabecalho(prox) is not None:
                break
            linhas_vals.append(linhas[i])
            i += 1

        if moeda not in MOEDAS_PERMITIDAS:
            continue

        if len(linhas_vals) == 1 and "\t" in linhas_vals[0]:
            cols = [_limpar_celula(p) for p in linhas_vals[0].split("\t")]
            while cols and cols[-1] == "":
                cols.pop()
            if len(cols) >= 3:
                atual, proj, ant = cols[0], cols[1], cols[2]
            elif len(cols) == 2:
                atual, proj, ant = "", cols[0], cols[1]
            elif len(cols) == 1:
                atual, proj, ant = "", "", cols[0]
            else:
                atual, proj, ant = "", "", ""
        else:
            brutos_vals = []
            for lv in linhas_vals:
                for p in lv.split("\t"):
                    val = _limpar_celula(p)
                    if val != "":
                        brutos_vals.append(val)
            if len(brutos_vals) >= 3:
                atual, proj, ant = brutos_vals[0], brutos_vals[1], brutos_vals[2]
            elif len(brutos_vals) == 2:
                atual, proj, ant = "", brutos_vals[0], brutos_vals[1]
            elif len(brutos_vals) == 1:
                atual, proj, ant = "", "", brutos_vals[0]
            else:
                atual, proj, ant = "", "", ""

        por_dia.setdefault(dia_corrente, []).append({
            "Hora": hora,
            "Moeda": moeda,
            "Evento": evento,
            "Atual": atual,
            "Projeção": proj,
            "Anterior": ant,
        })

    return {
        d: pd.DataFrame(lst, columns=COLUNAS_AGENDA)
        for d, lst in por_dia.items()
    }

def _cfg_github():
    token = st.secrets.get("GITHUB_TOKEN", "").strip()
    repo = st.secrets.get("GITHUB_REPO", "").strip()
    branch = st.secrets.get("GITHUB_BRANCH", "main").strip()
    return token, repo, branch

def _url_api_arquivo_gh(nome_arquivo, repo):
    host_api = ".".join(["api", "github", "com"])
    return f"https://{host_api}/repos/{repo}/contents/{nome_arquivo}"

def _ler_arquivo_github(nome_arquivo):
    token, repo, branch = _cfg_github()
    if not token or not repo:
        return None
    url = f"{_url_api_arquivo_gh(nome_arquivo, repo)}?ref={branch}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    try:
        r = requests.get(url, headers=headers, timeout=10)
        if r.status_code == 200:
            conteudo_b64 = r.json().get("content", "")
            return base64.b64decode(conteudo_b64).decode("utf-8")
    except Exception:
        pass
    return None

def _gravar_arquivo_github(nome_arquivo, texto_conteudo, msg_commit):
    token, repo, branch = _cfg_github()
    if not token or not repo:
        return False
    url = _url_api_arquivo_gh(nome_arquivo, repo)
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    sha_atual = None
    try:
        r_get = requests.get(f"{url}?ref={branch}", headers=headers, timeout=10)
        if r_get.status_code == 200:
            sha_atual = r_get.json().get("sha")
        payload = {
            "message": msg_commit,
            "content": base64.b64encode(texto_conteudo.encode("utf-8")).decode("ascii"),
            "branch": branch,
        }
        if sha_atual:
            payload["sha"] = sha_atual
        r_put = requests.put(url, headers=headers, json=payload, timeout=12)
        return r_put.status_code in (200, 201)
    except Exception:
        return False

def carregar_semana_salva():
    mapa = {d: pd.DataFrame(columns=COLUNAS_AGENDA) for d in DIAS_SEMANA}
    texto_remoto = _ler_arquivo_github(ARQ_SEMANAL.name)
    if texto_remoto:
        ARQ_SEMANAL.write_text(texto_remoto, encoding="utf-8")
    if ARQ_SEMANAL.exists():
        try:
            df_s = pd.read_csv(ARQ_SEMANAL, dtype=str).fillna("")
            for c in COLUNAS_SEMANA:
                if c not in df_s.columns:
                    df_s[c] = ""
            for d in DIAS_SEMANA:
                mapa[d] = filtrar_br_us(df_s[df_s["Dia"] == d])
            return mapa
        except Exception:
            pass
    mapa["Segunda"] = pd.DataFrame(AGENDA_INICIAL, columns=COLUNAS_AGENDA)
    return mapa

def exportar_dataframe_semanal(mapa_dias):
    partes = []
    for d in DIAS_SEMANA:
        df_d = filtrar_br_us(mapa_dias.get(d, pd.DataFrame(columns=COLUNAS_AGENDA)))
        if not df_d.empty:
            tmp = df_d.copy()
            tmp.insert(0, "Dia", d)
            partes.append(tmp)
    if not partes:
        return pd.DataFrame(columns=COLUNAS_SEMANA)
    return pd.concat(partes, ignore_index=True)

def salvar_semana_disco(mapa_dias):
    df_all = exportar_dataframe_semanal(mapa_dias)
    texto_csv = df_all.to_csv(index=False)
    ARQ_SEMANAL.write_text(texto_csv, encoding="utf-8")
    return _gravar_arquivo_github(ARQ_SEMANAL.name, texto_csv, "Atualiza agenda_semanal.csv pelo painel")

def carregar_resumos_bc():
    padrao = {"ata": None, "focus": None}
    texto_remoto = _ler_arquivo_github(ARQ_RESUMO_BC)
    if texto_remoto:
        Path(ARQ_RESUMO_BC).write_text(texto_remoto, encoding="utf-8")
    p_local = Path(ARQ_RESUMO_BC)
    if p_local.exists():
        try:
            dados = json.loads(p_local.read_text(encoding="utf-8"))
            return {"ata": dados.get("ata"), "focus": dados.get("focus")}
        except Exception:
            pass
    return padrao

def salvar_resumos_bc(dados_bc):
    texto_json = json.dumps(dados_bc, ensure_ascii=False, indent=2)
    Path(ARQ_RESUMO_BC).write_text(texto_json, encoding="utf-8")
    return _gravar_arquivo_github(ARQ_RESUMO_BC, texto_json, "Atualiza resumo_bc.json pelo painel")
def _texto_legivel(texto):
    amostra = str(texto or "")
    if not amostra.strip():
        return False
    imprimiveis = sum(1 for ch in amostra if ch.isprintable() or ch in "\n\r\t")
    return (imprimiveis / max(len(amostra), 1)) >= 0.92

def extrair_texto_documento(arquivo, texto_colado):
    partes = []
    if arquivo is not None:
        if arquivo.name.upper().endswith(".PDF"):
            if PdfReader is None:
                st.error("Pacote pypdf não está instalado no ambiente. Adicione 'pypdf' ao requirements.txt ou cole o texto.")
                return ""
            leitor = PdfReader(arquivo)
            for pagina in leitor.pages:
                partes.append(pagina.extract_text() or "")
        else:
            partes.append(arquivo.read().decode("utf-8", errors="ignore"))
    if texto_colado.strip():
        partes.append(texto_colado.strip())
    return "\n".join(partes)

def resumir_ata_copom(texto):
    if not _texto_legivel(texto):
        return 0, 0, []
    low = texto.lower()
    if not any(k in low for k in ("copom", "selic", "política monetária", "meta")):
        return 0, 0, []
    pts_hawk = sum(low.count(t) for t in TERMOS_HAWKISH)
    pts_dove = sum(low.count(t) for t in TERMOS_DOVISH)
    destaques = []

    m_selic = re.search(r"Selic em\s*(\d+,\d+%\s*a\.a\.)", texto, flags=re.IGNORECASE)
    if m_selic:
        destaques.append(f"Decisão: Selic mantida em {m_selic.group(1)}.")

    m_ref = re.search(
        r"2026,\s*2027.*?são,\s*respectivamente,\s*(\d+,\d+%),\s*(\d+,\d+%),\s*e\s*(\d+,\d+%)",
        re.sub(r"\s+", " ", texto),
        flags=re.IGNORECASE,
    )
    if m_ref:
        destaques.append(
            f"Projeção IPCA (cenário de referência): 2026 = {m_ref.group(1)} | "
            f"2027 = {m_ref.group(2)} | 2º tri 2028 = {m_ref.group(3)}."
        )

    frases = [
        re.sub(r"\s+", " ", f).strip()
        for f in re.split(r"(?<=[.!?])\s+|\n+", texto)
        if 45 <= len(f.strip()) <= 340
    ]
    chaves_frase = ("por mais tempo", "assimetria altista", "6x1", "el niño", "oriente médio", "cautela")
    for f in frases:
        if any(k in f.lower() for k in chaves_frase) and f not in destaques:
            destaques.append(f)
        if len(destaques) >= 6:
            break
    return pts_hawk, pts_dove, destaques

def _seta_focus(v_ant, v_hj):
    if v_hj > v_ant:
        return "subiu"
    if v_hj < v_ant:
        return "caiu"
    return "parado"

def _frase_trade_focus(rotulo, s27):
    if rotulo == "IPCA":
        if s27 == "subiu":
            return "Inflação esperada para 2027 piorou: segura juros (DI1FUT) altos e dá suporte ao WDO."
        if s27 == "caiu":
            return "Inflação esperada para 2027 cedeu: alivia DI1FUT e ajuda o WIN."
        return "Sem mudança na inflação esperada para 2027: observe DI1FUT às 09h00."
    if rotulo == "PIB Total":
        if s27 == "caiu":
            return "Economia esfriando em 2027: pesa em ações ligadas ao consumo no WIN."
        if s27 == "subiu":
            return "Atividade mais firme em 2027: ajuda cíclicos no WIN, mas vigie DI1FUT."
        return "Sem revisão relevante no PIB de 2027."
    if rotulo == "Câmbio":
        if s27 == "subiu":
            return "Mercado revisou o dólar para cima: favorece viés comprador no WDO."
        if s27 == "caiu":
            return "Mercado revisou o dólar para baixo: alivia WDO e ajuda o WIN."
        return "Câmbio projetado estável na semana."
    if rotulo == "Selic":
        if s27 == "caiu":
            return "Mercado ainda vê corte leve em 2027, mas o juro segue bem alto."
        if s27 == "subiu":
            return "Mercado precifica juro mais alto em 2027: pressiona WIN e apoia WDO."
        return "Expectativa de Selic estável: acompanhe a curva DI1FUT."
    if rotulo == "IGP-M":
        if s27 == "subiu":
            return "Pressão de preços no atacado continua subindo em 2027."
        if s27 == "caiu":
            return "Alívio de preços no atacado em 2027."
        return "IGP-M projetado estável na semana."
    if s27 == "subiu":
        return "Preços controlados pelo governo subiram na semana para 2027."
    if s27 == "caiu":
        return "Preços controlados pelo governo recuaram na semana para 2027."
    return "Preços administrados estáveis na semana."

def resumir_boletim_focus(texto):
    if not _texto_legivel(texto):
        return []
    chaves_focus = ("IPCA", "PIB", "CÂMBIO", "CAMBIO", "SELIC", "IGP-M")
    linhas_tab = []
    for ln in str(texto or "").splitlines():
        partes = [p.strip() for p in ln.split("\t") if p.strip() != ""]
        if len(partes) >= 4 and "INDICADOR" not in partes[0].upper():
            if any(k in partes[0].upper() for k in chaves_focus):
                linhas_tab.append({
                    "Indicador": partes[0],
                    "2026 (semana passada → hoje)": partes[1],
                    "2027 (semana passada → hoje)": partes[2],
                    "O que significa no seu trade": partes[3],
                })
    if linhas_tab:
        return linhas_tab

    alvos = (
        ("IPCA", "IPCA (inflação oficial)", "%", r"IPCA\s*\(variação\s*%\)"),
        ("PIB Total", "PIB Total (crescimento)", "%", r"PIB Total\s*\([^)]+\)"),
        ("Câmbio", "Câmbio (dólar)", "", r"Câmbio\s*\([^)]+\)"),
        ("Selic", "Selic (juro básico)", "%", r"Selic\s*\([^)]+\)"),
        ("IGP-M", "IGP-M (atacado / aluguel)", "%", r"IGP-M\s*\([^)]+\)"),
        ("IPCA Administrados", "IPCA Administrados (energia, gasolina, tarifas)", "%", r"IPCA Administrados\s*\([^)]+\)"),
    )
    saida = []
    for chave, nome_exib, suf, padrao in alvos:
        m = re.search(rf"{padrao}[^\n]{{0,180}}", texto, flags=re.IGNORECASE)
        if not m:
            continue
        nums = re.findall(r"-?\d+,\d+", m.group(0))
        if chave == "Selic" and len(nums) >= 4:
            s27 = _seta_focus(converter_numero(nums[2]) or 0.0, converter_numero(nums[3]) or 0.0)
            saida.append({
                "Indicador": nome_exib,
                "2026 (semana passada → hoje)": f"{nums[0]}{suf} (atual)",
                "2027 (semana passada → hoje)": f"{nums[2]}{suf} → {nums[3]}{suf} ({s27})",
                "O que significa no seu trade": _frase_trade_focus(chave, s27),
            })
        elif len(nums) >= 8:
            s26 = _seta_focus(converter_numero(nums[1]) or 0.0, converter_numero(nums[2]) or 0.0)
            s27 = _seta_focus(converter_numero(nums[6]) or 0.0, converter_numero(nums[7]) or 0.0)
            saida.append({
                "Indicador": nome_exib,
                "2026 (semana passada → hoje)": f"{nums[1]}{suf} → {nums[2]}{suf} ({s26})",
                "2027 (semana passada → hoje)": f"{nums[6]}{suf} → {nums[7]}{suf} ({s27})",
                "O que significa no seu trade": _frase_trade_focus(chave, s27),
            })
    return saida
col_tit, col_sync = st.columns([4, 1])
with col_tit:
    st.title("📅 Agenda Econômica B3 • Somente BR e US (Ordem Exata Colada)")
    st.caption(f"Leitura exclusiva de Brasil (BR) e Estados Unidos (US) • Agora: {carimbo_brt()}")
with col_sync:
    st.write("")
    if st.button("🔄 Recarregar do GitHub", use_container_width=True, key="btn_reload_gh"):
        st.session_state["agenda_semana"] = carregar_semana_salva()
        st.session_state["resumos_bc"] = carregar_resumos_bc()
        st.rerun()

if "agenda_semana" not in st.session_state:
    st.session_state["agenda_semana"] = carregar_semana_salva()
for _d_init in DIAS_SEMANA:
    st.session_state["agenda_semana"][_d_init] = filtrar_br_us(
        st.session_state["agenda_semana"].get(_d_init, pd.DataFrame(columns=COLUNAS_AGENDA))
    )
if "dia_ativo" not in st.session_state or st.session_state["dia_ativo"] not in DIAS_SEMANA:
    st.session_state["dia_ativo"] = dia_padrao_brt()
if "resumos_bc" not in st.session_state:
    st.session_state["resumos_bc"] = carregar_resumos_bc()

cols_dias = st.columns(len(DIAS_SEMANA))
for idx_d, nome_dia in enumerate(DIAS_SEMANA):
    qtd_d = len(st.session_state["agenda_semana"][nome_dia])
    tipo_btn = "primary" if st.session_state["dia_ativo"] == nome_dia else "secondary"
    with cols_dias[idx_d]:
        if st.button(f"{nome_dia} ({qtd_d})", key=f"btn_dia_{nome_dia}", type=tipo_btn, use_container_width=True):
            st.session_state["dia_ativo"] = nome_dia
            st.rerun()

dia_atual = st.session_state["dia_ativo"]

col_opt1, col_opt2 = st.columns([2, 2])
with col_opt1:
    ativo_cor = st.radio(
        "Ativo de referência das cores (Verde = alta do ativo | Vermelho = baixa do ativo):",
        ["WIN", "WDO"],
        horizontal=True,
        key="ativo_ref_cores",
    )
with col_opt2:
    st.write("")
    so_proximos = st.toggle(
        "Mostrar só próximos horários (BRT)",
        value=False,
        key="toggle_so_proximos",
    )
fator_ativo = 1 if ativo_cor == "WIN" else -1

with st.expander("📋 Gerar arquivo da semana / Importar documento semanal (.csv ou .txt)", expanded=False):
    texto_colado = st.text_area(
        f"1. Cole a agenda bruta (para {dia_atual} ou Segunda a Sexta) apenas para gerar o arquivo .csv (não altera o painel):",
        height=200,
        key="caixa_cola_agenda",
    )
    mapa_gerado = interpretar_texto_por_dia(texto_colado, dia_atual)
    df_gerado = exportar_dataframe_semanal(mapa_gerado)
    if not df_gerado.empty:
        resumo_ger = ", ".join(f"{d} ({len(df_k)})" for d, df_k in mapa_gerado.items())
        st.caption(f"Pronto para baixar (BR e US): {resumo_ger}")
        st.download_button(
            "📥 Baixar arquivo gerado (.csv) para importar abaixo",
            df_gerado.to_csv(index=False).encode("utf-8"),
            ARQ_SEMANAL.name,
            "text/csv",
            key="dl_arquivo_gerado",
        )
    elif texto_colado.strip():
        st.warning("Nenhum evento BR ou US iniciado por horário HH:MM foi reconhecido no texto colado.")

    st.markdown("---")
    df_backup_semana = exportar_dataframe_semanal(st.session_state["agenda_semana"])
    st.download_button(
        f"📥 Baixar semana atual salva no painel (.csv) ({ARQ_SEMANAL.name})",
        df_backup_semana.to_csv(index=False).encode("utf-8"),
        ARQ_SEMANAL.name,
        "text/csv",
        key="dl_backup_semana",
    )
    arq_backup = st.file_uploader(
        "2. Subir arquivo semanal (.csv ou .txt) — substitui todos os dias antigos ao clicar abaixo:",
        type=["csv", "txt"],
        key="up_backup_semana",
    )
    if arq_backup is not None and st.button("Importar e salvar semana", key="btn_importar_semana"):
        novo_mapa = {d: pd.DataFrame(columns=COLUNAS_AGENDA) for d in DIAS_SEMANA}
        if arq_backup.name.upper().endswith(".TXT"):
            conteudo_txt = arq_backup.read().decode("utf-8", errors="ignore")
            novos_txt = interpretar_texto_por_dia(conteudo_txt, dia_atual)
            if not novos_txt:
                st.warning("Nenhum evento BR ou US iniciado por horário HH:MM foi reconhecido no arquivo .txt. Dados atuais mantidos.")
            else:
                for d_k, df_k in novos_txt.items():
                    if d_k in novo_mapa:
                        novo_mapa[d_k] = filtrar_br_us(df_k)
                st.session_state["agenda_semana"] = novo_mapa
                ok_gh = salvar_semana_disco(novo_mapa)
                sufixo_gh = " e gravado no GitHub." if ok_gh else " localmente."
                st.success(f"Dados antigos apagados e nova semana .txt carregada{sufixo_gh}")
                st.rerun()
        else:
            df_rest = pd.read_csv(arq_backup, dtype=str).fillna("")
            for c in COLUNAS_SEMANA:
                if c not in df_rest.columns:
                    df_rest[c] = ""
            for d in DIAS_SEMANA:
                novo_mapa[d] = filtrar_br_us(df_rest[df_rest["Dia"] == d])
            total_novo = sum(len(novo_mapa[d]) for d in DIAS_SEMANA)
            if total_novo == 0:
                st.warning("Nenhum evento BR ou US encontrado no arquivo .csv. Dados atuais mantidos.")
            else:
                st.session_state["agenda_semana"] = novo_mapa
                ok_gh = salvar_semana_disco(novo_mapa)
                sufixo_gh = " e gravado no GitHub." if ok_gh else " localmente."
                st.success(f"Dados antigos apagados e nova semana .csv carregada ({total_novo} linha(s)){sufixo_gh}")
                st.rerun()
with st.expander("📄 Ata do Copom e Boletim Focus (resumo salvo até o próximo)", expanded=False):
    tipo_doc = st.radio("Documento para atualizar:", ["Ata do Copom", "Boletim Focus"], horizontal=True, key="tipo_doc_bc")
    arq_doc = st.file_uploader("Enviar arquivo (.pdf ou .txt):", type=["pdf", "txt"], key="up_doc_bc")
    txt_doc = st.text_area("Ou cole trechos do documento:", height=130, key="txt_doc_bc")

    if st.button("Gerar e salvar resumo no GitHub", key="btn_resumo_bc"):
        conteudo = extrair_texto_documento(arq_doc, txt_doc)
        if not conteudo.strip():
            st.warning("Envie um arquivo (.pdf/.txt) ou cole um trecho antes de salvar.")
        elif tipo_doc == "Ata do Copom":
            hawk, dove, destaques = resumir_ata_copom(conteudo)
            if not destaques:
                st.warning("Texto não reconhecido como Ata do Copom legível. O resumo anterior foi mantido.")
            else:
                st.session_state["resumos_bc"]["ata"] = {
                    "hawk": hawk,
                    "dove": dove,
                    "destaques": destaques,
                    "atualizado_em": carimbo_brt(),
                }
                ok_bc = salvar_resumos_bc(st.session_state["resumos_bc"])
                st.success("Resumo da Ata do Copom salvo no GitHub." if ok_bc else "Resumo da Ata salvo localmente.")
        else:
            linhas_focus = resumir_boletim_focus(conteudo)
            if not linhas_focus:
                st.warning("Nenhuma linha válida de IPCA, PIB, Câmbio, Selic ou IGP-M foi reconhecida. O resumo anterior foi mantido.")
            else:
                st.session_state["resumos_bc"]["focus"] = {
                    "linhas": linhas_focus,
                    "atualizado_em": carimbo_brt(),
                }
                ok_bc = salvar_resumos_bc(st.session_state["resumos_bc"])
                st.success("Resumo do Boletim Focus salvo no GitHub." if ok_bc else "Resumo do Focus salvo localmente.")

    ata_salva = st.session_state["resumos_bc"].get("ata")
    if ata_salva:
        hawk = int(ata_salva.get("hawk", 0))
        dove = int(ata_salva.get("dove", 0))
        destaques = ata_salva.get("destaques", [])
        data_ata = ata_salva.get("atualizado_em", "")
        tag_ata = f" • salvo em {data_ata}" if data_ata else ""
        if hawk > dove:
            cor_bc = "#FF5252" if ativo_cor == "WIN" else "#00E676"
            veredito_bc = f"TOM MAIS DURO / HAWKISH (duro: {hawk} × brando: {dove}) — pressão no WIN / suporte no WDO"
        elif dove > hawk:
            cor_bc = "#00E676" if ativo_cor == "WIN" else "#FF5252"
            veredito_bc = f"TOM MAIS BRANDO / DOVISH (brando: {dove} × duro: {hawk}) — alívio no WIN / pressão no WDO"
        else:
            cor_bc = "#FFD600"
            veredito_bc = f"TOM EQUILIBRADO (duro: {hawk} × brando: {dove}) — validar no DI1FUT às 09h00"
        lista_html = "<br>".join(f"• {d}" for d in destaques) or "• Nenhuma frase-chave encontrada no trecho."
        st.markdown(
            f'<div class="card-bloco" style="border-left: 5px solid {cor_bc};">'
            f'<div class="titulo-hora" style="color: {cor_bc};">Ata do Copom (vigente{tag_ata}) — {veredito_bc}</div>'
            f'<div class="linha-card">{lista_html}</div>'
            f'<div class="linha-card"><b>Confirmação na tela:</b> valide DI1FUT na abertura das 09h00 e IFNC após 10h00 (Plot5/Plot6).</div>'
            f'</div>',
            unsafe_allow_html=True,
        )

    focus_salvo = st.session_state["resumos_bc"].get("focus")
    if focus_salvo:
        linhas_f = focus_salvo.get("linhas", [])
        data_fc = focus_salvo.get("atualizado_em", "")
        tag_fc = f" • salvo em {data_fc}" if data_fc else ""
        if linhas_f and isinstance(linhas_f[0], dict):
            pts_pressao = 0
            pts_alivio = 0
            for item_f in linhas_f:
                ind_f = str(item_f.get("Indicador", "")).upper()
                col27 = str(item_f.get("2027 (semana passada → hoje)", "")).lower()
                if "PIB" in ind_f:
                    if "(caiu)" in col27:
                        pts_pressao += 1
                    elif "(subiu)" in col27:
                        pts_alivio += 1
                else:
                    if "(subiu)" in col27:
                        pts_pressao += 1
                    elif "(caiu)" in col27:
                        pts_alivio += 1

            if pts_pressao > pts_alivio:
                cor_fc = "#FF5252" if ativo_cor == "WIN" else "#00E676"
                veredito_fc = (
                    f"SENTIMENTO MAIS DEFENSIVO / PRESSÃO (pressão: {pts_pressao} × alívio: {pts_alivio}) "
                    f"— pressão no WIN / suporte no WDO"
                )
            elif pts_alivio > pts_pressao:
                cor_fc = "#00E676" if ativo_cor == "WIN" else "#FF5252"
                veredito_fc = (
                    f"SENTIMENTO DE ALÍVIO (alívio: {pts_alivio} × pressão: {pts_pressao}) "
                    f"— apoio no WIN / alívio no WDO"
                )
            else:
                cor_fc = "#FFD600"
                veredito_fc = (
                    f"SENTIMENTO MISTO / EQUILIBRADO (pressão: {pts_pressao} × alívio: {pts_alivio}) "
                    f"— validar no DI1FUT às 09h00"
                )

            st.markdown(
                f'<div class="card-bloco" style="border-left: 5px solid {cor_fc};">'
                f'<div class="titulo-hora" style="color: {cor_fc};">Boletim Focus (vigente{tag_fc}) — {veredito_fc}</div>'
                f'<div class="linha-card"><b>Confirmação na tela:</b> valide DI1FUT na abertura das 09h00 e IFNC após 10h00 (Plot5/Plot6).</div>'
                f'</div>',
                unsafe_allow_html=True,
            )
            st.dataframe(pd.DataFrame(linhas_f), use_container_width=True, hide_index=True)
        else:
            corpo = "<br>".join(f"• {ln}" for ln in linhas_f) or "• Nenhuma linha salva."
            st.markdown(
                f'<div class="card-bloco" style="border-left: 5px solid #FFD600;">'
                f'<div class="linha-card">{corpo}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )

st.markdown(f"### 1. {dia_atual} — Tabela BR e US na ordem exata colada")
df_base_tab = st.session_state["agenda_semana"][dia_atual][COLUNAS_AGENDA].fillna("").reset_index(drop=True)

df_edit = st.data_editor(
    df_base_tab,
    use_container_width=True,
    hide_index=True,
    num_rows="dynamic",
    column_config={"_index": None},
    key=f"editor_ordem_exata_{dia_atual}",
)

df_edit_limpo = df_edit[COLUNAS_AGENDA].fillna("").reset_index(drop=True)
if not df_edit_limpo.equals(df_base_tab):
    st.session_state["agenda_semana"][dia_atual] = df_edit_limpo
    ARQ_SEMANAL.write_text(exportar_dataframe_semanal(st.session_state["agenda_semana"]).to_csv(index=False), encoding="utf-8")

if st.button(f"💾 Salvar alterações de {dia_atual} no GitHub"):
    st.session_state["agenda_semana"][dia_atual] = df_edit_limpo
    ok_gh = salvar_semana_disco(st.session_state["agenda_semana"])
    if ok_gh:
        st.success(f"{dia_atual} gravado permanentemente em {ARQ_SEMANAL.name} no GitHub ({len(df_edit_limpo)} linha(s)).")
    else:
        st.info(f"{dia_atual} salvo localmente ({len(df_edit_limpo)} linha(s)). Configure GITHUB_TOKEN e GITHUB_REPO nos Secrets para gravar no GitHub.")
with st.expander(f"🧭 Checklist rápido de absorção no 5Min (base: {ativo_cor})", expanded=False):
    outro_chk = "WDO" if ativo_cor == "WIN" else "WIN"
    st.markdown(
        f'<div class="card-bloco" style="border-left: 5px solid #58A6FF;">'
        f'<div class="titulo-hora" style="color: #58A6FF;">Como confirmar absorção e virada contra a notícia ({ativo_cor} • 5Min)</div>'
        f'<div class="linha-card"><b>1. Primeiro candle de 5Min:</b> não clique no primeiro minuto; marque a máxima e a mínima do candle da notícia.</div>'
        f'<div class="linha-card"><b>2. Pavio sem continuação:</b> preço espeta a favor da notícia, fecha longe do extremo deixando pavio e o candle seguinte não renova.</div>'
        f'<div class="linha-card"><b>3. Correlacionados:</b> em juros/inflação/fiscal, valide se DI1FUT e DXY perderam força e IFNC segurou extremo (Plot5/Plot6); em petróleo (12:30), olhe PETR4.</div>'
        f'<div class="linha-card"><span class="rot-verde">Notícia de BAIXA no {ativo_cor} absorvida:</span> varre mínima, deixa pavio inferior e fecha de volta acima da máxima do candle de impacto (stop abaixo da mínima).</div>'
        f'<div class="linha-card"><span class="rot-vermelho">Notícia de ALTA no {ativo_cor} absorvida:</span> varre máxima, deixa pavio superior e fecha de volta abaixo da mínima do candle de impacto (stop acima da máxima).</div>'
        f'<div class="linha-card"><span class="rot-amarelo">Descartar virada se:</span> candle de 5Min fechar cheio no extremo sem pavio e WIN + IFNC romperem juntos contra {outro_chk}.</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

st.markdown(f"### 2. {dia_atual} — Leitura por horário BR e US (cores base: {ativo_cor})")
df_valid = filtrar_br_us(df_edit_limpo[df_edit_limpo["Evento"].astype(str).str.strip() != ""])

agora_brt = datetime.now(FUSO_BRT)
hhmm_agora = agora_brt.hour * 100 + agora_brt.minute
if so_proximos and dia_atual == dia_padrao_brt() and not df_valid.empty:
    hhmm_col = df_valid["Hora"].apply(hora_para_hhmm)
    df_valid = df_valid[hhmm_col.isna() | (hhmm_col >= hhmm_agora)].copy()

if df_valid.empty:
    st.info(f"Nenhum evento BR ou US pendente para exibir em {dia_atual}. Desative 'Mostrar só próximos horários (BRT)' ou adicione linhas na tabela.")

for hora, grupo in df_valid.groupby("Hora", sort=False):
    moedas_bloco = ", ".join(dict.fromkeys(grupo["Moeda"].astype(str).tolist()))
    peso_alta_ref = 0
    peso_baixa_ref = 0
    em_linha_qtd = 0
    aguardando_qtd = 0
    itens_render = []

    for _, row in grupo.iterrows():
        ev = str(row.get("Evento", "")).strip()
        moeda = str(row.get("Moeda", "")).strip()
        atual_s = str(row.get("Atual", "") or "").strip()
        proj_s = str(row.get("Projeção", "") or "").strip()
        ant_s = str(row.get("Anterior", "") or "").strip()

        regra = classificar_evento_b3(ev)
        peso_ev = int(regra["peso"])
        tag_peso = f" • peso {peso_ev}"
        v_at = converter_numero(atual_s)
        v_pr = converter_numero(proj_s)
        v_an = converter_numero(ant_s)

        if v_pr is not None:
            v_ref = v_pr
            ref_s = proj_s
            tag_ref = ""
        else:
            v_ref = v_an
            ref_s = ant_s
            tag_ref = " ant."
        if v_at is None or v_ref is None:
            aguardando_qtd += 1
            cls_item = "rot-amarelo"
            cor_ev = "#FFD600"
            badge = f'<span class="badge-neutro">Aguardando divulgação{tag_peso}</span>'
            legenda_item = "Preencha Atual (e Projeção ou Anterior) para calcular a leitura."
            texto_conf = f"Alta WIN: {regra['conf_alta_win']} | Baixa WIN: {regra['conf_baixa_win']}"
        elif abs(v_at - v_ref) < 1e-9:
            em_linha_qtd += 1
            cls_item = "rot-amarelo"
            cor_ev = "#FFD600"
            badge = f'<span class="badge-neutro">Em linha ({atual_s} ={tag_ref} {ref_s}){tag_peso}</span>'
            legenda_item = "Veio igual à referência: sem surpresa isolada; observe os demais dados do mesmo minuto."
            texto_conf = f"Alta WIN: {regra['conf_alta_win']} | Baixa WIN: {regra['conf_baixa_win']}"
        elif v_at > v_ref:
            lado_win = regra["sinal_acima"]
            direcao_ref = lado_win * fator_ativo
            texto_conf = regra["conf_alta_win"] if lado_win >= 0 else regra["conf_baixa_win"]
            if direcao_ref > 0:
                peso_alta_ref += peso_ev
                cls_item = "rot-verde"
                cor_ev = "#00E676"
                badge = f'<span class="badge-alta">Acima ({atual_s} vs{tag_ref} {ref_s}) • Viés ALTA {ativo_cor}{tag_peso}</span>'
            elif direcao_ref < 0:
                peso_baixa_ref += peso_ev
                cls_item = "rot-vermelho"
                cor_ev = "#FF5252"
                badge = f'<span class="badge-baixa">Acima ({atual_s} vs{tag_ref} {ref_s}) • Viés BAIXA {ativo_cor}{tag_peso}</span>'
            else:
                cls_item = "rot-amarelo"
                cor_ev = "#FFD600"
                badge = f'<span class="badge-neutro">Acima ({atual_s} vs{tag_ref} {ref_s}) • Neutro{tag_peso}</span>'
            legenda_item = f"Leitura imediata: {regra['acima']}."
        else:
            lado_win = -regra["sinal_acima"]
            direcao_ref = lado_win * fator_ativo
            texto_conf = regra["conf_alta_win"] if lado_win >= 0 else regra["conf_baixa_win"]
            if direcao_ref > 0:
                peso_alta_ref += peso_ev
                cls_item = "rot-verde"
                cor_ev = "#00E676"
                badge = f'<span class="badge-alta">Abaixo ({atual_s} vs{tag_ref} {ref_s}) • Viés ALTA {ativo_cor}{tag_peso}</span>'
            elif direcao_ref < 0:
                peso_baixa_ref += peso_ev
                cls_item = "rot-vermelho"
                cor_ev = "#FF5252"
                badge = f'<span class="badge-baixa">Abaixo ({atual_s} vs{tag_ref} {ref_s}) • Viés BAIXA {ativo_cor}{tag_peso}</span>'
            else:
                cls_item = "rot-amarelo"
                cor_ev = "#FFD600"
                badge = f'<span class="badge-neutro">Abaixo ({atual_s} vs{tag_ref} {ref_s}) • Neutro{tag_peso}</span>'
            legenda_item = f"Leitura imediata: {regra['abaixo']}."

        itens_render.append((moeda, ev, badge, regra, legenda_item, cls_item, cor_ev, texto_conf))
    saldo_peso = abs(peso_alta_ref - peso_baixa_ref)
    maior_peso = max(peso_alta_ref, peso_baixa_ref)
    menor_peso = min(peso_alta_ref, peso_baixa_ref)
    tem_dominancia = (menor_peso == 0 and maior_peso > 0) or (
        saldo_peso >= 3 and maior_peso >= menor_peso * 2
    )

    if aguardando_qtd == len(itens_render):
        cor_borda = "#FFD600"
        cls_bloco = "rot-amarelo"
        veredito = "PACOTE AGUARDANDO DIVULGAÇÃO"
        interpretacao = "Prepare os níveis do Cockpit-B3 / painel-posicoes-b3 e evite clicar no primeiro segundo."
        confluencia_fazer = (
            "Valide se VALE3, PETR4, IFNC, DI1FUT e DXY acompanham a direção assim que sair o dado; "
            "se houver falso rompimento contra o dado (Plot5/Plot6), o mercado absorveu a notícia."
        )
        confluencia_evitar = (
            "Se o pacote sair alinhado e tanto WIN quanto IFNC romperem o próprio extremo juntos "
            "(com o WDO rompendo para o lado oposto), evite operar reversão contra o dado."
        )
    elif peso_alta_ref > 0 and peso_baixa_ref > 0 and not tem_dominancia:
        cor_borda = "#FFD600"
        cls_bloco = "rot-amarelo"
        veredito = f"PACOTE MISTO / CABO DE GUERRA (peso Alta {ativo_cor}: {peso_alta_ref} × peso Baixa {ativo_cor}: {peso_baixa_ref})"
        interpretacao = (
            "Sinais opostos equilibrados no mesmo horário: espere fechar 5Min e veja qual lado VALE3, IFNC e DI1FUT realmente assumem."
        )
        confluencia_fazer = (
            "Priorize falso rompimento nas extremidades perto de muros do Cockpit-B3 / painel-posicoes-b3: "
            "fundo varrido no WIN com IFNC acima do próprio fundo (Plot5) ou topo varrido no WIN com IFNC abaixo do topo (Plot6)."
        )
        confluencia_evitar = (
            "Evite perseguir rompimento no meio do canal ou operar contra rompimento alinhado de WIN + IFNC."
        )
    elif peso_alta_ref > peso_baixa_ref:
        cor_borda = "#00E676"
        cls_bloco = "rot-verde"
        outro_ativo = "WDO" if ativo_cor == "WIN" else "WIN"
        rot_pacote = "PACOTE ALINHADO" if peso_baixa_ref == 0 else "PACOTE DOMINANTE"
        veredito = f"{rot_pacote}: VIÉS ALTA {ativo_cor} / BAIXA {outro_ativo} (peso {peso_alta_ref} × {peso_baixa_ref})"
        interpretacao = (
            f"Visão favorece alta de {ativo_cor} e queda de {outro_ativo} — só opere a favor se os correlacionados acompanharem."
        )
        confluencia_fazer = (
            "A favor do dado: confirme VALE3/IFNC firmes e DI1FUT/DXY cedendo. "
            "Contra o dado (absorção): topo varrido no WIN com IFNC abaixo do próprio topo (Plot6)."
        )
        confluencia_evitar = (
            "Se WIN e IFNC romperem o topo juntos (com WDO perdendo mínima), evite vender contra o dado."
        )
    elif peso_baixa_ref > peso_alta_ref:
        cor_borda = "#FF5252"
        cls_bloco = "rot-vermelho"
        outro_ativo = "WDO" if ativo_cor == "WIN" else "WIN"
        rot_pacote = "PACOTE ALINHADO" if peso_alta_ref == 0 else "PACOTE DOMINANTE"
        veredito = f"{rot_pacote}: VIÉS BAIXA {ativo_cor} / ALTA {outro_ativo} (peso {peso_baixa_ref} × {peso_alta_ref})"
        interpretacao = (
            f"Visão favorece queda de {ativo_cor} e alta de {outro_ativo} — só opere a favor se os correlacionados acompanharem."
        )
        confluencia_fazer = (
            "A favor do dado: confirme DI1FUT/DXY subindo e IFNC/VALE3 cedendo. "
            "Contra o dado (absorção): fundo varrido no WIN com IFNC acima do próprio fundo (Plot5)."
        )
        confluencia_evitar = (
            "Se WIN e IFNC romperem o fundo juntos (com WDO rompendo máxima), evite comprar contra o dado."
        )
    else:
        cor_borda = "#FFD600"
        cls_bloco = "rot-amarelo"
        veredito = f"PACOTE EM LINHA ({em_linha_qtd} dado(s) sem surpresa)"
        interpretacao = "Sem desvio relevante frente à referência; siga a correlação técnica normal de VALE3, PETR4, IFNC e DI1FUT."
        confluencia_fazer = (
            "Trabalhe os muros do Cockpit-B3 / painel-posicoes-b3 validando divergência entre WIN e IFNC (Plot5 / Plot6)."
        )
        confluencia_evitar = (
            "Evite operar reversão se tanto WIN quanto IFNC romperem o próprio extremo juntos."
        )

    st.markdown(
        f'<div class="card-bloco" style="border-left: 5px solid {cor_borda};">'
        f'<div class="titulo-hora" style="color: {cor_borda};">🕒 {dia_atual} • Horário {hora} ({moedas_bloco} • {len(itens_render)} dado(s)) — {veredito}</div>'
        f'<div class="linha-card"><span class="{cls_bloco}">Interpretação do conjunto:</span> {interpretacao}</div>'
        f'<div class="linha-card"><b>Regra da janela:</b> {nota_janela_horario(hora)}</div>'
        f'<div class="linha-card"><span class="{cls_bloco}">Correlação / confluência — o que confirmar:</span> {confluencia_fazer}</div>'
        f'<div class="linha-card"><span class="{cls_bloco}">Quando descartar / o que evitar:</span> {confluencia_evitar}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    with st.expander(f"Ver legenda de correlação dos {len(itens_render)} dado(s) das {hora}", expanded=(len(itens_render) <= 3)):
        for moeda, ev, badge, regra, legenda_item, cls_item, cor_ev, texto_conf in itens_render:
            st.markdown(
                f'<div class="card-dado" style="border-left: 4px solid {cor_ev};">'
                f'<div><span class="titulo-evento" style="color: {cor_ev};">{moeda} — {ev}</span> &nbsp;|&nbsp; {badge}</div>'
                f'<div class="linha-card"><span class="{cls_item}">O que mede:</span> {regra["resumo"]}</div>'
                f'<div class="linha-card"><span class="{cls_item}">Legenda automática:</span> {legenda_item}</div>'
                f'<div class="linha-card"><span class="{cls_item}">Confirmação de correlação (a favor):</span> {texto_conf}</div>'
                f'<div class="linha-card"><span class="rot-vermelho">Descartar se:</span> {regra["descarte"]}</div>'
                f'<div class="linha-card"><span class="rot-acima">Acima:</span> {regra["acima"]} &nbsp;|&nbsp; <span class="rot-vermelho">Abaixo:</span> {regra["abaixo"]}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )
