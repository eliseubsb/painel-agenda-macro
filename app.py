import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="Agenda Econômica B3 • Manual (Ordem Original)",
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
    ),
    (
        ("CAGED",),
        "emprego_formal",
        -1,
        "Emprego formal no Brasil: criação acima da projeção aponta atividade aquecida, mantendo DI1 e WDO firmes.",
        "WIN: limitado por DI1 firme | WDO: apoio de ALTA",
        "WIN: apoio de ALTA (alívio no DI1) | WDO: viés de BAIXA",
    ),
    (
        ("IPCA", "PCE", "CPI", "PPI", "IGP", "IPC-", "INFLA", "PRICE", "PREÇOS", "PRECOS", "TIPS"),
        "inflacao",
        -1,
        "Pressão de preços/juros reais: acima da projeção tende a puxar juros (DI1 / Treasuries) para cima, pressionando WIN e apoiando WDO.",
        "WIN: pressão de BAIXA | WDO: apoio de ALTA (juros sobem)",
        "WIN: apoio de ALTA | WDO: alívio de BAIXA (juros cedem)",
    ),
    (
        ("SEGURO-DESEMPREGO", "JOBLESS", "CLAIMS", "UNEMPLOYMENT", "DESEMPREGO"),
        "desemprego",
        +1,
        "Lógica invertida: número maior indica emprego esfriando (alívio de juros); número menor indica emprego apertado.",
        "WIN: apoio de ALTA | WDO: alívio de BAIXA (emprego esfriando)",
        "WIN: pressão de BAIXA | WDO: apoio de ALTA (emprego apertado)",
    ),
    (
        ("PIB", "GDP", "BENS DUR", "DURAV", "DURABLE", "GASTOS", "CONSUMO", "RENDA", "LICEN", "CASAS", "RETAIL", "VAREJO", "PAYROLL", "NFP", "PMI", "ISM", "IBC-BR", "SERVIÇOS", "INDUSTRIAL"),
        "atividade",
        -1,
        "Força de atividade e consumo: número forte sustenta juros/dólar firme; número fraco traz alívio de juros, salvo medo de recessão.",
        "WIN: limitado por juros/dólar firme | WDO: apoio de ALTA",
        "WIN: apoio de ALTA se não indicar recessão | WDO: viés de BAIXA",
    ),
]

REGRA_PADRAO = (
    "atividade",
    0,
    "Dado secundário: confirme o efeito real olhando DI1FUT e IFNC após o primeiro candle de 5Min.",
    "WIN/WDO: impacto moderado — validar no fechamento de 5Min",
    "WIN/WDO: impacto moderado — validar no fechamento de 5Min",
)

def classificar_evento_b3(nome_evento):
    up = str(nome_evento).upper()
    for chaves, tipo, sinal_acima, resumo, txt_acima, txt_abaixo in REGRAS_B3:
        if any(k in up for k in chaves):
            return {
                "tipo": tipo,
                "sinal_acima": sinal_acima,
                "resumo": resumo,
                "acima": txt_acima,
                "abaixo": txt_abaixo,
            }
    return {
        "tipo": REGRA_PADRAO[0],
        "sinal_acima": REGRA_PADRAO[1],
        "resumo": REGRA_PADRAO[2],
        "acima": REGRA_PADRAO[3],
        "abaixo": REGRA_PADRAO[4],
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
COLUNAS_AGENDA = ["Hora", "Moeda", "Evento", "Atual", "Projeção", "Anterior"]
FUSO_BR = ZoneInfo("America/Sao_Paulo")
AGORA_BR = datetime.now(FUSO_BR)
ARQ_MANUAL = Path(f"agenda_manual_{AGORA_BR.strftime('%Y_%m_%d')}.csv")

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
def interpretar_texto_colado(texto_bruto):
    padrao_hora = re.compile(r"^\d{2}:\d{2}$")
    linhas = [ln.rstrip("\r") for ln in str(texto_bruto or "").splitlines()]
    linhas = [ln for ln in linhas if ln.strip() != ""]
    itens = []
    i = 0
    while i < len(linhas):
        ln_strip = linhas[i].strip()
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
        while i < len(linhas) and not padrao_hora.match(linhas[i].strip()):
            partes_tab = linhas[i].split("\t")
            for p in partes_tab:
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

        itens.append({
            "Hora": hora,
            "Moeda": moeda,
            "Evento": evento,
            "Atual": atual,
            "Projeção": proj,
            "Anterior": ant,
        })
    return pd.DataFrame(itens, columns=COLUNAS_AGENDA)

def carregar_agenda_salva():
    if ARQ_MANUAL.exists():
        try:
            df_s = pd.read_csv(ARQ_MANUAL, dtype=str).fillna("")
            for c in COLUNAS_AGENDA:
                if c not in df_s.columns:
                    df_s[c] = ""
            if not df_s.empty:
                return df_s[COLUNAS_AGENDA]
        except Exception:
            pass
    return pd.DataFrame(AGENDA_INICIAL, columns=COLUNAS_AGENDA)

st.title("📅 Agenda Econômica B3 • Entrada Manual (Ordem Exata Colada)")
st.caption("Sem busca automática e sem ordenação alfabética: mantém exatamente a sequência em que você colou os eventos.")

ativo_cor = st.radio(
    "Ativo de referência das cores (Verde = alta do ativo | Vermelho = baixa do ativo):",
    ["WIN", "WDO"],
    horizontal=True,
    key="ativo_ref_cores",
)
fator_ativo = 1 if ativo_cor == "WIN" else -1

if "df_agenda_ordem" not in st.session_state:
    st.session_state["df_agenda_ordem"] = carregar_agenda_salva()

with st.expander("📋 Colar nova agenda (mantém a ordem exata copiada)", expanded=False):
    texto_colado = st.text_area(
        "Cole aqui os eventos no formato Hora / Moeda / Evento / Atual / Projeção / Anterior:",
        height=200,
        key="caixa_cola_agenda",
    )
    if st.button("Aplicar lista colada na ordem exata"):
        df_novo = interpretar_texto_colado(texto_colado)
        if df_novo.empty:
            st.warning("Nenhum bloco iniciado por horário HH:MM foi reconhecido no texto colado.")
        else:
            st.session_state["df_agenda_ordem"] = df_novo
            df_novo.to_csv(ARQ_MANUAL, index=False, encoding="utf-8")
            st.success(f"{len(df_novo)} evento(s) carregados na ordem exata em que foram colados.")
            st.rerun()

    st.markdown("---")
    df_backup_atual = st.session_state["df_agenda_ordem"][COLUNAS_AGENDA].fillna("")
    st.download_button(
        f"📥 Baixar backup (.csv) na ordem exata ({ARQ_MANUAL.name})",
        df_backup_atual.to_csv(index=False).encode("utf-8"),
        ARQ_MANUAL.name,
        "text/csv",
        key="dl_backup_ordem_exata",
    )
    arq_backup = st.file_uploader(
        "Subir backup (.csv) salvo anteriormente (substitui mantendo a ordem):",
        type=["csv"],
        key="up_backup_ordem_exata",
    )
    if arq_backup is not None and st.button("Restaurar backup (.csv)"):
        df_rest = pd.read_csv(arq_backup, dtype=str).fillna("")
        for c in COLUNAS_AGENDA:
            if c not in df_rest.columns:
                df_rest[c] = ""
        df_rest = df_rest[COLUNAS_AGENDA].reset_index(drop=True)
        st.session_state["df_agenda_ordem"] = df_rest
        df_rest.to_csv(ARQ_MANUAL, index=False, encoding="utf-8")
        st.success(f"Backup restaurado na ordem exata ({len(df_rest)} evento(s)).")
        st.rerun()
st.markdown("### 1. Tabela na ordem exata colada (edite `Atual` e `Projeção` direto na célula)")
df_edit = st.data_editor(
    st.session_state["df_agenda_ordem"][COLUNAS_AGENDA],
    use_container_width=True,
    hide_index=True,
    num_rows="dynamic",
    column_config={"_index": None},
    key="editor_ordem_exata",
)

if st.button("💾 Salvar valores atualizados"):
    df_salvar = df_edit[COLUNAS_AGENDA].fillna("")
    st.session_state["df_agenda_ordem"] = df_salvar
    df_salvar.to_csv(ARQ_MANUAL, index=False, encoding="utf-8")
    st.success(f"Salvo em {ARQ_MANUAL.name} preservando a ordem exata ({len(df_salvar)} linha(s)).")

st.markdown(f"### 2. Leitura automática por horário e legenda de cada dado (cores base: {ativo_cor})")
df_valid = df_edit[df_edit["Evento"].astype(str).str.strip() != ""].copy()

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
        elif abs(v_at - v_ref) < 1e-9:
            em_linha_qtd += 1
            cls_item = "rot-amarelo"
            cor_ev = "#FFD600"
            badge = f'<span class="badge-neutro">Em linha ({atual_s} ={tag_ref} {ref_s})</span>'
            legenda_item = "Veio igual à referência: sem surpresa isolada; observe os demais dados do mesmo minuto."
        elif v_at > v_ref:
            direcao_ref = regra["sinal_acima"] * fator_ativo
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
            direcao_ref = -regra["sinal_acima"] * fator_ativo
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

        itens_render.append((moeda, ev, badge, regra, legenda_item, cls_item, cor_ev))
    if aguardando_qtd == len(itens_render):
        cor_borda = "#FFD600"
        cls_bloco = "rot-amarelo"
        veredito = "PACOTE AGUARDANDO DIVULGAÇÃO"
        interpretacao = "Prepare os níveis do Cockpit-B3 / painel-posicoes-b3 e evite clicar no primeiro segundo."
        confluencia_fazer = (
            "Se o pacote sair desfavorável ao WIN (inflação/juros para cima), mas o WIN furar um fundo perto de um muro "
            "do Cockpit-B3 / painel-posicoes-b3 e fechar de volta acima enquanto o IFNC segura acima do próprio fundo "
            "(Plot5 do seu indicador NTSL), o mercado absorveu a notícia ruim (espelho no topo com Plot6 se sair favorável)."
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
            "Sinais opostos no mesmo horário: resultado esperado é varredura de máxima e mínima nos primeiros minutos, "
            "não tendência limpa imediata. Espere fechar 5Min e valide se há divergência entre WIN e IFNC."
        )
        confluencia_fazer = (
            "Priorize falso rompimento nas extremidades perto de muros do Cockpit-B3 / painel-posicoes-b3: "
            "fundo varrido no WIN com IFNC segurando acima do próprio fundo (Plot5) ou topo varrido no WIN "
            "com IFNC abaixo do próprio topo (Plot6)."
        )
        confluencia_evitar = (
            "Evite perseguir rompimento no meio do canal ou entrar se tanto WIN quanto IFNC romperem "
            "o próprio extremo juntos (com o WDO rompendo para o lado oposto)."
        )
    elif peso_alta_ref > 0:
        cor_borda = "#00E676"
        cls_bloco = "rot-verde"
        outro_ativo = "WDO" if ativo_cor == "WIN" else "WIN"
        veredito = f"PACOTE ALINHADO: VIÉS ALTA {ativo_cor} / BAIXA {outro_ativo} (força {peso_alta_ref})"
        interpretacao = (
            f"Predomínio a favor da alta de {ativo_cor} e queda de {outro_ativo} "
            "enquanto DI1FUT e fluxo confirmarem após o primeiro candle de 5Min."
        )
        confluencia_fazer = (
            "Se o WIN furar um topo perto de um muro do Cockpit-B3 / painel-posicoes-b3 e fechar de volta abaixo "
            "enquanto o IFNC segura abaixo do próprio topo (Plot6 do seu indicador NTSL), o mercado absorveu a notícia boa."
        )
        confluencia_evitar = (
            "Como o pacote veio alinhado, se tanto WIN quanto IFNC romperem o próprio topo juntos "
            "(com o WDO rompendo mínima para o lado oposto), evite operar reversão (venda) contra o dado."
        )
    elif peso_baixa_ref > 0:
        cor_borda = "#FF5252"
        cls_bloco = "rot-vermelho"
        outro_ativo = "WDO" if ativo_cor == "WIN" else "WIN"
        veredito = f"PACOTE ALINHADO: VIÉS BAIXA {ativo_cor} / ALTA {outro_ativo} (força {peso_baixa_ref})"
        interpretacao = (
            f"Predomínio a favor da queda de {ativo_cor} e alta de {outro_ativo} "
            "enquanto DI1FUT e fluxo confirmarem após o primeiro candle de 5Min."
        )
        confluencia_fazer = (
            "Se o WIN furar um fundo perto de um muro do Cockpit-B3 / painel-posicoes-b3 e fechar de volta acima "
            "enquanto o IFNC segura acima do próprio fundo (Plot5 do seu indicador NTSL), o mercado absorveu a notícia ruim."
        )
        confluencia_evitar = (
            "Como o pacote veio alinhado, se tanto WIN quanto IFNC romperem o próprio fundo juntos "
            "(com o WDO rompendo máxima para o lado oposto), evite operar reversão (compra) contra o dado."
        )
    else:
        cor_borda = "#FFD600"
        cls_bloco = "rot-amarelo"
        veredito = f"PACOTE EM LINHA ({em_linha_qtd} dado(s) sem surpresa)"
        interpretacao = "Sem desvio relevante frente à projeção; mantenha a leitura técnica normal dos muros e do fluxo."
        confluencia_fazer = (
            "Trabalhe os muros do Cockpit-B3 / painel-posicoes-b3 validando divergência entre WIN e IFNC "
            "(Plot5 no fundo e Plot6 no topo do seu indicador NTSL)."
        )
        confluencia_evitar = (
            "Evite operar reversão se tanto WIN quanto IFNC romperem o próprio extremo juntos "
            "(com o WDO rompendo para o lado oposto)."
        )

    st.markdown(
        f'<div class="card-bloco" style="border-left: 5px solid {cor_borda};">'
        f'<div class="titulo-hora" style="color: {cor_borda};">🕒 Horário {hora} ({moedas_bloco} • {len(itens_render)} dado(s)) — {veredito}</div>'
        f'<div class="linha-card"><span class="{cls_bloco}">Interpretação do conjunto:</span> {interpretacao}</div>'
        f'<div class="linha-card"><b>Regra da janela:</b> {nota_janela_horario(hora)}</div>'
        f'<div class="linha-card"><span class="{cls_bloco}">Confluência final — o que observar (absorção):</span> {confluencia_fazer}</div>'
        f'<div class="linha-card"><span class="{cls_bloco}">Confluência final — o que evitar:</span> {confluencia_evitar}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    with st.expander(f"Ver legenda individual dos {len(itens_render)} dado(s) das {hora}", expanded=(len(itens_render) <= 3)):
        for moeda, ev, badge, regra, legenda_item, cls_item, cor_ev in itens_render:
            st.markdown(
                f'<div class="card-dado" style="border-left: 4px solid {cor_ev};">'
                f'<div><span class="titulo-evento" style="color: {cor_ev};">{moeda} — {ev}</span> &nbsp;|&nbsp; {badge}</div>'
                f'<div class="linha-card"><span class="{cls_item}">O que mede:</span> {regra["resumo"]}</div>'
                f'<div class="linha-card"><span class="{cls_item}">Legenda automática:</span> {legenda_item}</div>'
                f'<div class="linha-card"><span class="rot-acima">Acima:</span> {regra["acima"]} &nbsp;|&nbsp; <span class="rot-vermelho">Abaixo:</span> {regra["abaixo"]}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )
