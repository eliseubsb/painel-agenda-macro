import base64
import re
from pathlib import Path
import pandas as pd
import requests
import streamlit as st

st.set_page_config(
    page_title="Agenda Econômica B3 • Correlação Macro (Ordem Original)",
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
    div[data-testid="stExpander"] summary p {
        color: #F8FAFC !important;
        font-size: 0.95rem !important;
        font-weight: 700 !important;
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
MOEDAS_EXTERNAS = {"CN", "JP", "EU", "DE", "UK"}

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
        "DI1FUT cedendo + IFNC subindo (acompanha visão macro de compra no WIN / venda no WDO)",
        "DI1FUT subindo + IFNC caindo (acompanha visão macro de venda no WIN / compra no WDO)",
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
        +1,
        "Energia/commodities: estoques menores ou queda de oferta tendem a sustentar petróleo e PETR4 (peso forte no WIN).",
        "WIN: apoio se PETR4 ceder menos / pressão se petróleo cair | WDO: neutro a firme",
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
        "Se IFNC e VALE3 divergirem da direção macro do dado, descarte entrada a favor da notícia.",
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
def classificar_evento_b3(nome_evento, moeda=""):
    up = str(nome_evento).upper()
    m_up = str(moeda).strip().upper()

    if m_up == "CN":
        return {
            "tipo": "china",
            "sinal_acima": +1,
            "resumo": "China (minério e commodities): dado forte ou estímulo puxa VALE3 e siderúrgicas (peso forte no WIN).",
            "acima": "WIN: apoio de ALTA (minério/VALE3) | WDO: alívio de BAIXA",
            "abaixo": "WIN: pressão de BAIXA (minério/VALE3) | WDO: apoio de ALTA",
            "conf_alta_win": "VALE3 e IFNC acima da abertura/máxima após 10h00 BRT (busca compra no WIN / venda no WDO)",
            "conf_baixa_win": "VALE3 caindo após 10h00 BRT + WDO acima da abertura (busca venda no WIN / compra no WDO)",
            "descarte": "Se o dado da China veio forte mas VALE3 cair às 10h00 BRT, descarte a compra no WIN a favor do dado.",
        }

    if m_up == "JP":
        return {
            "tipo": "japao",
            "sinal_acima": -1,
            "resumo": "Japão (carry trade e juros globais): aperto ou inflação alta em Tóquio pressiona risco e Treasuries.",
            "acima": "WIN: pressão de BAIXA (desmonte de risco) | WDO: apoio de ALTA",
            "abaixo": "WIN: apoio de ALTA (alívio de risco) | WDO: alívio de BAIXA",
            "conf_alta_win": "DXY cedendo + IFNC e VALE3 subindo (busca compra no WIN / venda no WDO)",
            "conf_baixa_win": "DXY e DI1FUT subindo + IFNC caindo (busca venda no WIN / compra no WDO)",
            "descarte": "Se DXY e DI1FUT não acompanharem na abertura das 09h00 BRT, o choque asiático já foi absorvido.",
        }

    if m_up in ("EU", "DE"):
        return {
            "tipo": "europa",
            "sinal_acima": +1,
            "resumo": "Europa (peso de 57,6% do euro no DXY): dado forte fortalece o euro e tende a ceder o DXY.",
            "acima": "WIN: apoio moderado de ALTA (DXY cede) | WDO: alívio de BAIXA",
            "abaixo": "WIN: pressão moderada de BAIXA (DXY sobe) | WDO: apoio de ALTA",
            "conf_alta_win": "DXY cedendo + VALE3 e IFNC subindo (busca compra no WIN / venda no WDO)",
            "conf_baixa_win": "DXY subindo + WDO rompendo máxima (busca compra no WDO / venda no WIN)",
            "descarte": "Se o DXY andar ao contrário do dado europeu, descarte o viés externo.",
        }

    if m_up == "UK":
        return {
            "tipo": "reino_unido",
            "sinal_acima": +1,
            "resumo": "Reino Unido (libra pesa 11,9% no DXY e contagia juros globais na abertura de Londres).",
            "acima": "WIN: apoio moderado de ALTA (DXY cede) | WDO: alívio de BAIXA",
            "abaixo": "WIN: pressão moderada de BAIXA (DXY sobe) | WDO: apoio de ALTA",
            "conf_alta_win": "DXY cedendo + IFNC e VALE3 firmes (busca compra no WIN / venda no WDO)",
            "conf_baixa_win": "DXY e DI1FUT subindo + WDO firme (busca compra no WDO / venda no WIN)",
            "descarte": "Se DXY e DI1FUT não acompanharem às 09h00 BRT, descarte o viés de Londres.",
        }

    for chaves, tipo, sinal_acima, resumo, txt_acima, txt_abaixo, c_alta, c_baixa, desc in REGRAS_B3:
        if any(k in up for k in chaves):
            return {
                "tipo": tipo,
                "sinal_acima": sinal_acima,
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

def nota_janela_horario(hora_str):
    try:
        partes = str(hora_str).strip().split(":")
        hhmm = int(partes[0]) * 100 + int(partes[1])
    except Exception:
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
DIAS_SEMANA = ["Domingo", "Segunda", "Terça", "Quarta", "Quinta", "Sexta"]
COLUNAS_AGENDA = ["Hora", "Moeda", "Evento", "Atual", "Projeção", "Anterior"]
COLUNAS_SEMANA = ["Dia"] + COLUNAS_AGENDA
ARQ_SEMANAL = Path("agenda_semanal.csv")

MAPA_DIAS_TEXTO = {
    "DOMINGO": "Domingo",
    "DOM": "Domingo",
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

MODELO_EXTERNOS_MACRO = [
    {"Hora": "05:00", "Moeda": "EU", "Evento": "IPC / PMI Zona do Euro (Macro)", "Atual": "", "Projeção": "", "Anterior": ""},
    {"Hora": "04:00", "Moeda": "UK", "Evento": "IPC / PIB Reino Unido (Macro)", "Atual": "", "Projeção": "", "Anterior": ""},
    {"Hora": "20:30", "Moeda": "JP", "Evento": "IPC Tóquio / Decisão BoJ (Macro)", "Atual": "", "Projeção": "", "Anterior": ""},
    {"Hora": "22:30", "Moeda": "CN", "Evento": "PMI / Lucro Industrial China (Macro)", "Atual": "", "Projeção": "", "Anterior": ""},
]

AGENDA_INICIAL = [
    {"Hora": "09:00", "Moeda": "BR", "Evento": "IPCA-15 (Mensal) (Dez)", "Atual": "0,67%", "Projeção": "", "Anterior": "0,22%"},
    {"Hora": "09:00", "Moeda": "BR", "Evento": "IPCA-15 Acumulado 12 meses (Anual) (Dez)", "Atual": "5,08%", "Projeção": "", "Anterior": "4,64%"},
    {"Hora": "10:00", "Moeda": "US", "Evento": "Licenças de Construção (Nov)", "Atual": "1,214M", "Projeção": "1,191M", "Anterior": "1,297M"},
    {"Hora": "10:30", "Moeda": "US", "Evento": "Núcleo do Índice de Preços PCE (Anual) (Nov)", "Atual": "3,4%", "Projeção": "3,4%", "Anterior": "3,3%"},
    {"Hora": "10:30", "Moeda": "US", "Evento": "Núcleo do Índice de Preços PCE (Mensal) (Nov)", "Atual": "0,2%", "Projeção": "0,2%", "Anterior": "0,3%"},
    {"Hora": "10:30", "Moeda": "US", "Evento": "PIB dos EUA (Trimestral) (Q3)", "Atual": "4,3%", "Projeção": "4,3%", "Anterior": "2,2%"},
    {"Hora": "10:30", "Moeda": "US", "Evento": "Pedidos Iniciais por Seguro-Desemprego", "Atual": "181K", "Projeção": "190K", "Anterior": "181K"},
    {"Hora": "10:30", "Moeda": "US", "Evento": "Gastos Pessoais (Mensal) (Nov)", "Atual": "0,4%", "Projeção": "0,3%", "Anterior": "0,2%"},
    {"Hora": "10:30", "Moeda": "US", "Evento": "Índice de Preços PCE (Mensal) (Nov)", "Atual": "0,1%", "Projeção": "0,1%", "Anterior": "0,3%"},
    {"Hora": "10:30", "Moeda": "US", "Evento": "Índice de Preços PCE (Anual) (Anual) (Nov)", "Atual": "3,8%", "Projeção": "3,7%", "Anterior": "3,9%"},
    {"Hora": "10:30", "Moeda": "US", "Evento": "Núcleo de Preços PCE (Q3)", "Atual": "2,60%", "Projeção": "2,50%", "Anterior": "3,30%"},
    {"Hora": "10:30", "Moeda": "US", "Evento": "Índice de Preços do PIB (Trimestral) (Q3)", "Atual": "2,0%", "Projeção": "1,8%", "Anterior": "6,1%"},
    {"Hora": "10:30", "Moeda": "US", "Evento": "Pedidos de Bens Duravéis (Mensal) (Nov)", "Atual": "-1,6%", "Projeção": "-0,7%", "Anterior": "0,1%"},
    {"Hora": "10:30", "Moeda": "US", "Evento": "Núcleo de Pedidos de Bens Duráveis (Mensal) (Nov)", "Atual": "-0,2%", "Projeção": "0,4%", "Anterior": "0,5%"},
    {"Hora": "10:30", "Moeda": "US", "Evento": "Pedidos Contínuos por Seguro-Desemprego", "Atual": "1.652K", "Projeção": "", "Anterior": "1.671K"},
    {"Hora": "12:00", "Moeda": "US", "Evento": "Venda de Casas Novas (Nov)", "Atual": "562K", "Projeção": "655K", "Anterior": "632K"},
    {"Hora": "12:00", "Moeda": "US", "Evento": "Vendas de Casas Novas (Mensal) (Nov)", "Atual": "-11,1%", "Projeção": "", "Anterior": "2,8%"},
    {"Hora": "12:30", "Moeda": "US", "Evento": "Estoques de Petróleo Bruto", "Atual": "0,828M", "Projeção": "-0,900M", "Anterior": "-2,074M"},
    {"Hora": "12:30", "Moeda": "US", "Evento": "Estoques de Petróleo em Cushing", "Atual": "1,218M", "Projeção": "", "Anterior": "-0,257M"},
    {"Hora": "14:30", "Moeda": "BR", "Evento": "Fluxo Cambial Estrangeiro", "Atual": "-2,843B", "Projeção": "", "Anterior": "-1,515B"},
    {"Hora": "15:00", "Moeda": "US", "Evento": "Contagem de Sondas Baker Hughes", "Atual": "477", "Projeção": "", "Anterior": "476"},
    {"Hora": "15:00", "Moeda": "US", "Evento": "Contagem Total de Sondas dos EUA por Baker Hughes", "Atual": "614", "Projeção": "", "Anterior": "612"},
    {"Hora": "15:00", "Moeda": "US", "Evento": "Leilão TIPS a 5 anos", "Atual": "2,712%", "Projeção": "", "Anterior": "2,367%"},
    {"Hora": "15:30", "Moeda": "US", "Evento": "GDPNow do Fed de Atlanta (Q4)", "Atual": "0,8%", "Projeção": "1,5%", "Anterior": "1,5%"},
]
def detectar_dia_cabecalho(linha):
    limpa = re.sub(r"[^A-ZÇÃÉÍÓÚ\- ]", "", str(linha or "").upper()).strip()
    if limpa in MAPA_DIAS_TEXTO:
        return MAPA_DIAS_TEXTO[limpa]
    primeiro_token = limpa.split(" ")[0] if limpa else ""
    if primeiro_token in MAPA_DIAS_TEXTO and ("," in str(linha) or "FEIRA" in limpa):
        return MAPA_DIAS_TEXTO[primeiro_token]
    return None

def interpretar_texto_por_dia(texto_bruto, dia_padrao):
    padrao_hora = re.compile(r"^\d{2}:\d{2}$")
    linhas = [ln.rstrip("\r") for ln in str(texto_bruto or "").splitlines()]
    linhas = [ln for ln in linhas if ln.strip() != ""]
    por_dia = {}
    dia_corrente = dia_padrao
    i = 0
    while i < len(linhas):
        ln_strip = linhas[i].strip()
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
        moeda = linhas[i + 1].strip()
        evento = re.sub(r"\s+", " ", linhas[i + 2].strip())
        i += 3

        brutos_vals = []
        while i < len(linhas):
            prox = linhas[i].strip()
            if padrao_hora.match(prox) or detectar_dia_cabecalho(prox) is not None:
                break
            for p in linhas[i].split("\t"):
                brutos_vals.append(p.strip())
            i += 1

        while brutos_vals and brutos_vals[-1] == "":
            brutos_vals.pop()

        if len(brutos_vals) >= 3:
            atual, proj, ant = brutos_vals[0], brutos_vals[1], brutos_vals[2]
        elif len(brutos_vals) == 2:
            atual, proj, ant = brutos_vals[0], "", brutos_vals[1]
        elif len(brutos_vals) == 1:
            atual, proj, ant = brutos_vals[0], "", ""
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

def _url_api_github(repo):
    host_api = ".".join(["api", "github", "com"])
    return f"https://{host_api}/repos/{repo}/contents/{ARQ_SEMANAL.name}"

def _ler_csv_github():
    token, repo, branch = _cfg_github()
    if not token or not repo:
        return None
    url = f"{_url_api_github(repo)}?ref={branch}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    try:
        r = requests.get(url, headers=headers, timeout=10)
        if r.status_code == 200:
            conteudo_b64 = r.json().get("content", "")
            return base64.b64decode(conteudo_b64).decode("utf-8")
    except Exception:
        pass
    return None

def _gravar_csv_github(texto_csv):
    token, repo, branch = _cfg_github()
    if not token or not repo:
        return False
    url = _url_api_github(repo)
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    sha_atual = None
    try:
        r_get = requests.get(f"{url}?ref={branch}", headers=headers, timeout=10)
        if r_get.status_code == 200:
            sha_atual = r_get.json().get("sha")
        payload = {
            "message": "Atualiza agenda_semanal.csv pelo painel",
            "content": base64.b64encode(texto_csv.encode("utf-8")).decode("ascii"),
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
    texto_remoto = _ler_csv_github()
    if texto_remoto:
        ARQ_SEMANAL.write_text(texto_remoto, encoding="utf-8")
    if ARQ_SEMANAL.exists():
        try:
            df_s = pd.read_csv(ARQ_SEMANAL, dtype=str).fillna("")
            for c in COLUNAS_SEMANA:
                if c not in df_s.columns:
                    df_s[c] = ""
            for d in DIAS_SEMANA:
                mapa[d] = df_s[df_s["Dia"] == d][COLUNAS_AGENDA].reset_index(drop=True)
            return mapa
        except Exception:
            pass
    mapa["Segunda"] = pd.DataFrame(AGENDA_INICIAL, columns=COLUNAS_AGENDA)
    return mapa

def exportar_dataframe_semanal(mapa_dias):
    partes = []
    for d in DIAS_SEMANA:
        df_d = mapa_dias.get(d, pd.DataFrame(columns=COLUNAS_AGENDA)).fillna("")
        if not df_d.empty:
            tmp = df_d[COLUNAS_AGENDA].copy()
            tmp.insert(0, "Dia", d)
            partes.append(tmp)
    if not partes:
        return pd.DataFrame(columns=COLUNAS_SEMANA)
    return pd.concat(partes, ignore_index=True)

def salvar_semana_disco(mapa_dias):
    df_all = exportar_dataframe_semanal(mapa_dias)
    texto_csv = df_all.to_csv(index=False)
    ARQ_SEMANAL.write_text(texto_csv, encoding="utf-8")
    return _gravar_csv_github(texto_csv)
st.title("📅 Agenda Econômica B3 • Correlação Macro (Ordem Exata Colada)")
st.caption("Checklist de correlação para validar se VALE3, PETR4, IFNC, DI1FUT e DXY acompanham a visão macro do dado.")

if "agenda_semana" not in st.session_state:
    st.session_state["agenda_semana"] = carregar_semana_salva()
for _d_init in DIAS_SEMANA:
    if _d_init not in st.session_state["agenda_semana"]:
        st.session_state["agenda_semana"][_d_init] = pd.DataFrame(columns=COLUNAS_AGENDA)
if "dia_ativo" not in st.session_state:
    st.session_state["dia_ativo"] = "Segunda"

cols_dias = st.columns(len(DIAS_SEMANA))
for idx_d, nome_dia in enumerate(DIAS_SEMANA):
    qtd_d = len(st.session_state["agenda_semana"][nome_dia])
    tipo_btn = "primary" if st.session_state["dia_ativo"] == nome_dia else "secondary"
    with cols_dias[idx_d]:
        if st.button(f"{nome_dia} ({qtd_d})", key=f"btn_dia_{nome_dia}", type=tipo_btn, use_container_width=True):
            st.session_state["dia_ativo"] = nome_dia
            st.rerun()

dia_atual = st.session_state["dia_ativo"]

ativo_cor = st.radio(
    "Ativo de referência das cores (Verde = alta do ativo | Vermelho = baixa do ativo):",
    ["WIN", "WDO"],
    horizontal=True,
    key="ativo_ref_cores",
)
fator_ativo = 1 if ativo_cor == "WIN" else -1

df_dia_completo = st.session_state["agenda_semana"][dia_atual][COLUNAS_AGENDA].fillna("").reset_index(drop=True)
moedas_dia_up = df_dia_completo["Moeda"].astype(str).str.strip().str.upper()
qtd_ext_dia = int(moedas_dia_up.isin(MOEDAS_EXTERNAS).sum())
if dia_atual == "Segunda":
    df_dom_cnt = st.session_state["agenda_semana"].get("Domingo", pd.DataFrame(columns=COLUNAS_AGENDA))
    m_dom_up = df_dom_cnt["Moeda"].astype(str).str.strip().str.upper()
    ev_dom_ok = df_dom_cnt["Evento"].astype(str).str.strip() != ""
    qtd_ext_dia += int((m_dom_up.isin(MOEDAS_EXTERNAS) & ev_dom_ok).sum())

mostrar_macro = st.toggle(
    f"Mostrar países externos na tabela e no resumo macro ({qtd_ext_dia} item(ns): CN, EU, DE, UK, JP)",
    value=False,
    key="toggle_macro_externo",
)

with st.expander("📋 Colar agenda / Importar documento semanal (.csv ou .txt)", expanded=False):
    texto_colado = st.text_area(
        f"Cole eventos para {dia_atual} (pode incluir CN, EU, DE, UK e JP junto com BR e US) ou a semana inteira separando por Domingo a Sexta:",
        height=200,
        key="caixa_cola_agenda",
    )
    if st.button("Aplicar lista colada sem apagar os outros dias"):
        novos_por_dia = interpretar_texto_por_dia(texto_colado, dia_atual)
        if not novos_por_dia:
            st.warning("Nenhum bloco iniciado por horário HH:MM foi reconhecido no texto colado.")
        else:
            for d_k, df_k in novos_por_dia.items():
                st.session_state["agenda_semana"][d_k] = df_k
            ok_gh = salvar_semana_disco(st.session_state["agenda_semana"])
            resumo_dias = ", ".join(f"{d} ({len(df_k)})" for d, df_k in novos_por_dia.items())
            sufixo_gh = " e gravado no GitHub." if ok_gh else " localmente (configure GITHUB_TOKEN/GITHUB_REPO nos Secrets para persistir entre reinícios)."
            st.success(f"Salvo na ordem exata em: {resumo_dias}{sufixo_gh}")
            st.rerun()

    st.markdown("---")
    df_backup_semana = exportar_dataframe_semanal(st.session_state["agenda_semana"])
    st.download_button(
        f"📥 Baixar semana inteira (.csv) ({ARQ_SEMANAL.name})",
        df_backup_semana.to_csv(index=False).encode("utf-8"),
        ARQ_SEMANAL.name,
        "text/csv",
        key="dl_backup_semana",
    )
    arq_backup = st.file_uploader(
        "Importar documento semanal (.csv ou .txt):",
        type=["csv", "txt"],
        key="up_backup_semana",
    )
    if arq_backup is not None and st.button("Importar e salvar semana"):
        if arq_backup.name.upper().endswith(".TXT"):
            conteudo_txt = arq_backup.read().decode("utf-8", errors="ignore")
            novos_txt = interpretar_texto_por_dia(conteudo_txt, dia_atual)
            if not novos_txt:
                st.warning("Nenhum bloco iniciado por horário HH:MM foi reconhecido no arquivo .txt.")
            else:
                for d_k, df_k in novos_txt.items():
                    st.session_state["agenda_semana"][d_k] = df_k
                ok_gh = salvar_semana_disco(st.session_state["agenda_semana"])
                sufixo_gh = " e gravado no GitHub." if ok_gh else " localmente."
                st.success(f"Arquivo .txt importado na ordem exata{sufixo_gh}")
                st.rerun()
        else:
            df_rest = pd.read_csv(arq_backup, dtype=str).fillna("")
            for c in COLUNAS_SEMANA:
                if c not in df_rest.columns:
                    df_rest[c] = ""
            novo_mapa = {d: pd.DataFrame(columns=COLUNAS_AGENDA) for d in DIAS_SEMANA}
            for d in DIAS_SEMANA:
                novo_mapa[d] = df_rest[df_rest["Dia"] == d][COLUNAS_AGENDA].reset_index(drop=True)
            st.session_state["agenda_semana"] = novo_mapa
            ok_gh = salvar_semana_disco(novo_mapa)
            sufixo_gh = " e gravado no GitHub." if ok_gh else " localmente."
            st.success(f"Semana restaurada ({len(df_rest)} evento(s)){sufixo_gh}")
            st.rerun()
st.markdown(f"### 1. {dia_atual} — Tabela na ordem exata colada (edite `Atual` e `Projeção` direto na célula)")
if st.button(f"➕ Adicionar linhas CN, EU, UK e JP em {dia_atual}"):
    df_atual_dia = st.session_state["agenda_semana"][dia_atual][COLUNAS_AGENDA].fillna("")
    moedas_presentes = set(df_atual_dia["Moeda"].astype(str).str.strip().str.upper().tolist())
    faltantes = [m for m in MODELO_EXTERNOS_MACRO if m["Moeda"] not in moedas_presentes]
    if faltantes:
        df_comb = pd.concat([df_atual_dia, pd.DataFrame(faltantes, columns=COLUNAS_AGENDA)], ignore_index=True)
        st.session_state["agenda_semana"][dia_atual] = df_comb
        salvar_semana_disco(st.session_state["agenda_semana"])
        st.rerun()
    else:
        st.info(f"{dia_atual} já possui linhas de CN, EU, UK e JP na tabela.")

df_base_tab = st.session_state["agenda_semana"][dia_atual][COLUNAS_AGENDA].fillna("").reset_index(drop=True)
mask_ext_tab = df_base_tab["Moeda"].astype(str).str.strip().str.upper().isin(MOEDAS_EXTERNAS)
df_ext_oculto = df_base_tab[mask_ext_tab].reset_index(drop=True)
df_para_editor = df_base_tab if mostrar_macro else df_base_tab[~mask_ext_tab].reset_index(drop=True)

df_edit = st.data_editor(
    df_para_editor,
    use_container_width=True,
    hide_index=True,
    num_rows="dynamic",
    column_config={"_index": None},
    key=f"editor_ordem_exata_{dia_atual}_{int(mostrar_macro)}",
)

df_edit_vis = df_edit[COLUNAS_AGENDA].fillna("").reset_index(drop=True)
if mostrar_macro:
    df_edit_completo = df_edit_vis
else:
    df_edit_completo = pd.concat([df_edit_vis, df_ext_oculto], ignore_index=True).reset_index(drop=True)

if not df_edit_completo.equals(df_base_tab):
    st.session_state["agenda_semana"][dia_atual] = df_edit_completo
    ARQ_SEMANAL.write_text(exportar_dataframe_semanal(st.session_state["agenda_semana"]).to_csv(index=False), encoding="utf-8")

if st.button(f"💾 Salvar alterações de {dia_atual} no GitHub"):
    st.session_state["agenda_semana"][dia_atual] = df_edit_completo
    ok_gh = salvar_semana_disco(st.session_state["agenda_semana"])
    if ok_gh:
        st.success(f"{dia_atual} gravado permanentemente em {ARQ_SEMANAL.name} no GitHub ({len(df_edit_completo)} linha(s)).")
    else:
        st.info(f"{dia_atual} salvo localmente ({len(df_edit_completo)} linha(s)). Configure GITHUB_TOKEN e GITHUB_REPO nos Secrets para gravar no GitHub.")
st.markdown(f"### 2. {dia_atual} — Correlação macro por horário e checklist de confirmação (cores base: {ativo_cor})")
df_todos = df_edit_completo[df_edit_completo["Evento"].astype(str).str.strip() != ""].copy()
df_todos["_moeda_up"] = df_todos["Moeda"].astype(str).str.strip().str.upper()

df_ext = df_todos[df_todos["_moeda_up"].isin(MOEDAS_EXTERNAS)].copy()
df_valid = df_todos[df_todos["_moeda_up"].isin({"BR", "US"})].copy()

if dia_atual == "Segunda":
    df_dom = st.session_state["agenda_semana"].get("Domingo", pd.DataFrame(columns=COLUNAS_AGENDA)).copy()
    df_dom = df_dom[df_dom["Evento"].astype(str).str.strip() != ""].copy()
    if not df_dom.empty:
        df_dom["_moeda_up"] = df_dom["Moeda"].astype(str).str.strip().str.upper()
        df_dom = df_dom[df_dom["_moeda_up"].isin(MOEDAS_EXTERNAS)].copy()
        if not df_dom.empty:
            df_dom["Hora"] = "Dom " + df_dom["Hora"].astype(str).str.strip()
            df_ext = pd.concat([df_dom, df_ext], ignore_index=True)

if df_valid.empty:
    st.info(f"Nenhum evento BR/US salvo para {dia_atual}. Abra 'Colar agenda / Importar documento semanal' acima ou adicione linhas na tabela.")

if mostrar_macro and not df_ext.empty:
    ext_alta = 0
    ext_baixa = 0
    linhas_ext = []

    for _, r_ext in df_ext.iterrows():
        m_ext = r_ext["_moeda_up"]
        ev_ext = str(r_ext.get("Evento", "")).strip()
        h_ext = str(r_ext.get("Hora", "")).strip()
        at_s = str(r_ext.get("Atual", "") or "").strip()
        pr_s = str(r_ext.get("Projeção", "") or "").strip()
        an_s = str(r_ext.get("Anterior", "") or "").strip()

        reg_e = classificar_evento_b3(ev_ext, m_ext)
        v_at = converter_numero(at_s)
        v_pr = converter_numero(pr_s)
        v_ref = v_pr if v_pr is not None else converter_numero(an_s)

        if v_at is None or v_ref is None or abs(v_at - v_ref) < 1e-9:
            linhas_ext.append(f"• {h_ext} ({m_ext}) {ev_ext}: neutro / aguardando — validar VALE3, IFNC e DXY")
        else:
            lado_win_e = reg_e["sinal_acima"] if v_at > v_ref else -reg_e["sinal_acima"]
            dir_e = lado_win_e * fator_ativo
            conf_e = reg_e["conf_alta_win"] if lado_win_e >= 0 else reg_e["conf_baixa_win"]
            if dir_e > 0:
                ext_alta += 1
                linhas_ext.append(f"• {h_ext} ({m_ext}) {ev_ext}: ALTA {ativo_cor} — confirmar com: {conf_e}")
            elif dir_e < 0:
                ext_baixa += 1
                linhas_ext.append(f"• {h_ext} ({m_ext}) {ev_ext}: BAIXA {ativo_cor} — confirmar com: {conf_e}")

    if ext_alta > 0 and ext_baixa == 0:
        cor_ext = "#00E676"
        resumo_ext = f"Madrugada a favor de ALTA em {ativo_cor} ({ext_alta} sinal(is))"
    elif ext_baixa > 0 and ext_alta == 0:
        cor_ext = "#FF5252"
        resumo_ext = f"Madrugada a favor de BAIXA em {ativo_cor} ({ext_baixa} sinal(is))"
    else:
        cor_ext = "#FFD600"
        resumo_ext = "Madrugada mista ou neutra"

    itens_html = "<br>".join(linhas_ext)
    with st.expander(f"🌍 Macro externo (Domingo, CN, EU, DE, UK, JP) — {resumo_ext}", expanded=False):
        st.markdown(
            f'<div class="card-bloco" style="border-left: 5px solid {cor_ext};">'
            f'<div class="linha-card">{itens_html}</div>'
            f'<div class="linha-card"><b>Regra de correlação:</b> só opere na direção externa se VALE3, IFNC e DXY confirmarem '
            f'após 10h00 BRT; se divergirem (Plot5/Plot6), descarte a entrada a favor da notícia.</div>'
            f'</div>',
            unsafe_allow_html=True,
        )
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

        regra = classificar_evento_b3(ev, moeda)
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
            badge = '<span class="badge-neutro">Aguardando divulgação</span>'
            legenda_item = "Preencha Atual (e Projeção ou Anterior) para calcular a leitura."
            texto_conf = f"Alta WIN: {regra['conf_alta_win']} | Baixa WIN: {regra['conf_baixa_win']}"
        elif abs(v_at - v_ref) < 1e-9:
            em_linha_qtd += 1
            cls_item = "rot-amarelo"
            cor_ev = "#FFD600"
            badge = f'<span class="badge-neutro">Em linha ({atual_s} ={tag_ref} {ref_s})</span>'
            legenda_item = "Veio igual à referência: sem surpresa isolada; observe os demais dados do mesmo minuto."
            texto_conf = f"Alta WIN: {regra['conf_alta_win']} | Baixa WIN: {regra['conf_baixa_win']}"
        elif v_at > v_ref:
            lado_win = regra["sinal_acima"]
            direcao_ref = lado_win * fator_ativo
            texto_conf = regra["conf_alta_win"] if lado_win >= 0 else regra["conf_baixa_win"]
            if direcao_ref > 0:
                peso_alta_ref += 1
                cls_item = "rot-verde"
                cor_ev = "#00E676"
                badge = f'<span class="badge-alta">Acima ({atual_s} vs{tag_ref} {ref_s}) • Viés ALTA {ativo_cor}</span>'
            elif direcao_ref < 0:
                peso_baixa_ref += 1
                cls_item = "rot-vermelho"
                cor_ev = "#FF5252"
                badge = f'<span class="badge-baixa">Acima ({atual_s} vs{tag_ref} {ref_s}) • Viés BAIXA {ativo_cor}</span>'
            else:
                cls_item = "rot-amarelo"
                cor_ev = "#FFD600"
                badge = f'<span class="badge-neutro">Acima ({atual_s} vs{tag_ref} {ref_s}) • Neutro</span>'
            legenda_item = f"Leitura imediata: {regra['acima']}."
        else:
            lado_win = -regra["sinal_acima"]
            direcao_ref = lado_win * fator_ativo
            texto_conf = regra["conf_alta_win"] if lado_win >= 0 else regra["conf_baixa_win"]
            if direcao_ref > 0:
                peso_alta_ref += 1
                cls_item = "rot-verde"
                cor_ev = "#00E676"
                badge = f'<span class="badge-alta">Abaixo ({atual_s} vs{tag_ref} {ref_s}) • Viés ALTA {ativo_cor}</span>'
            elif direcao_ref < 0:
                peso_baixa_ref += 1
                cls_item = "rot-vermelho"
                cor_ev = "#FF5252"
                badge = f'<span class="badge-baixa">Abaixo ({atual_s} vs{tag_ref} {ref_s}) • Viés BAIXA {ativo_cor}</span>'
            else:
                cls_item = "rot-amarelo"
                cor_ev = "#FFD600"
                badge = f'<span class="badge-neutro">Abaixo ({atual_s} vs{tag_ref} {ref_s}) • Neutro</span>'
            legenda_item = f"Leitura imediata: {regra['abaixo']}."

        itens_render.append((moeda, ev, badge, regra, legenda_item, cls_item, cor_ev, texto_conf))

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
    elif peso_alta_ref > 0 and peso_baixa_ref > 0:
        cor_borda = "#FFD600"
        cls_bloco = "rot-amarelo"
        veredito = f"PACOTE MISTO / CABO DE GUERRA (Alta {ativo_cor}: {peso_alta_ref} × Baixa {ativo_cor}: {peso_baixa_ref})"
        interpretacao = (
            "Sinais opostos no mesmo horário: espere fechar 5Min e veja qual lado VALE3, IFNC e DI1FUT realmente assumem."
        )
        confluencia_fazer = (
            "Priorize falso rompimento nas extremidades perto de muros do Cockpit-B3 / painel-posicoes-b3: "
            "fundo varrido no WIN com IFNC acima do próprio fundo (Plot5) ou topo varrido no WIN com IFNC abaixo do topo (Plot6)."
        )
        confluencia_evitar = (
            "Evite perseguir rompimento no meio do canal ou operar contra rompimento alinhado de WIN + IFNC."
        )
    elif peso_alta_ref > 0:
        cor_borda = "#00E676"
        cls_bloco = "rot-verde"
        outro_ativo = "WDO" if ativo_cor == "WIN" else "WIN"
        veredito = f"PACOTE ALINHADO: VIÉS ALTA {ativo_cor} / BAIXA {outro_ativo} (força {peso_alta_ref})"
        interpretacao = (
            f"Visão macro favorece alta de {ativo_cor} e queda de {outro_ativo} — só opere a favor se os correlacionados acompanharem."
        )
        confluencia_fazer = (
            "A favor do dado: confirme VALE3/IFNC firmes e DI1FUT/DXY cedendo. "
            "Contra o dado (absorção): topo varrido no WIN com IFNC abaixo do próprio topo (Plot6)."
        )
        confluencia_evitar = (
            "Se WIN e IFNC romperem o topo juntos (com WDO perdendo mínima), evite vender contra o dado."
        )
    elif peso_baixa_ref > 0:
        cor_borda = "#FF5252"
        cls_bloco = "rot-vermelho"
        outro_ativo = "WDO" if ativo_cor == "WIN" else "WIN"
        veredito = f"PACOTE ALINHADO: VIÉS BAIXA {ativo_cor} / ALTA {outro_ativo} (força {peso_baixa_ref})"
        interpretacao = (
            f"Visão macro favorece queda de {ativo_cor} e alta de {outro_ativo} — só opere a favor se os correlacionados acompanharem."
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
