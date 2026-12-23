import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import requests
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="Agenda Econômica B3 • Leitura Automática WIN / WDO",
    page_icon="📅",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
<style>
    .stApp { background-color: #090C10; color: #E2E8F0; }
    label[data-testid="stWidgetLabel"] p { color: #E2E8F0 !important; font-weight: 600 !important; }
    .card-bloco {
        background-color: #11161D;
        border: 1px solid #30363D;
        border-radius: 8px;
        padding: 14px 16px;
        margin-top: 10px;
        margin-bottom: 8px;
        font-size: 0.89rem;
        line-height: 1.5;
    }
    .card-dado {
        background-color: #0D1117;
        border: 1px solid #232A34;
        border-radius: 6px;
        padding: 10px 14px;
        margin-bottom: 6px;
        font-size: 0.84rem;
        line-height: 1.45;
    }
    .badge-alta { color: #00E676; font-weight: 700; }
    .badge-baixa { color: #FF5252; font-weight: 700; }
    .badge-neutro { color: #FFD600; font-weight: 700; }
</style>
""",
    unsafe_allow_html=True,
)

# sinal_acima: -1 = pressiona WIN para baixo / apoia WDO para cima (hawkish)
#              +1 = apoia WIN para cima / cede WDO para baixo (dovish)
REGRAS_B3 = [
    (
        ("IPCA", "PCE", "CPI", "PPI", "IGP", "INFLA", "PRICE", "PREÇOS", "PRECOS"),
        "inflacao",
        -1,
        "Pressão de preços: acima da projeção tende a puxar juros (DI1 / Treasuries) para cima, pressionando WIN e apoiando WDO.",
        "WIN: pressão de BAIXA | WDO: apoio de ALTA (juros sobem)",
        "WIN: apoio de ALTA | WDO: alívio de BAIXA (juros cedem)",
    ),
    (
        ("SEGURO-DESEMPREGO", "JOBLESS", "CLAIMS", "UNEMPLOYMENT", "DESEMPREGO"),
        "desemprego",
        +1,
        "Lógica invertida: mais pedidos indicam emprego esfriando (alívio de juros); menos pedidos indicam emprego apertado.",
        "WIN: apoio de ALTA | WDO: alívio de BAIXA (emprego esfriando)",
        "WIN: pressão de BAIXA | WDO: apoio de ALTA (emprego apertado)",
    ),
    (
        ("PIB", "GDP", "BENS DUR", "DURABLE", "GASTOS", "CONSUMO", "RENDA", "LICEN", "RETAIL", "VAREJO", "PAYROLL", "NFP", "PMI", "ISM"),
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

COLUNAS_AGENDA = ["Data", "Hora", "Moeda", "Import.", "Evento", "Atual", "Projeção", "Anterior"]
FUSO_BR = ZoneInfo("America/Sao_Paulo")
AGORA_BR = datetime.now(FUSO_BR)
HOJE_STR = AGORA_BR.strftime("%Y-%m-%d")
ARQ_MENSAL = Path(f"agenda_mensal_{AGORA_BR.strftime('%Y_%m')}.csv")

BASE_EXEMPLO_FOTO = [
    {"Data": HOJE_STR, "Hora": "09:00", "Moeda": "BR", "Import.": "★★☆", "Evento": "IPCA-15 Acumulado 12 meses (Anual) (Dez)", "Atual": "5,08%", "Projeção": "4,64%", "Anterior": "4,64%"},
    {"Data": HOJE_STR, "Hora": "10:00", "Moeda": "US", "Import.": "★★☆", "Evento": "Licenças de Construção (Nov)", "Atual": "1,214M", "Projeção": "1,191M", "Anterior": "1,297M"},
    {"Data": HOJE_STR, "Hora": "10:30", "Moeda": "US", "Import.": "★★★", "Evento": "Núcleo do Índice de Preços PCE (Anual) (Nov)", "Atual": "3,4%", "Projeção": "3,4%", "Anterior": "3,3%"},
    {"Data": HOJE_STR, "Hora": "10:30", "Moeda": "US", "Import.": "★★★", "Evento": "Núcleo do Índice de Preços PCE (Mensal) (Nov)", "Atual": "0,2%", "Projeção": "0,2%", "Anterior": "0,3%"},
    {"Data": HOJE_STR, "Hora": "10:30", "Moeda": "US", "Import.": "★★★", "Evento": "PIB dos EUA (Trimestral) (Q3)", "Atual": "4,3%", "Projeção": "4,3%", "Anterior": "2,2%"},
    {"Data": HOJE_STR, "Hora": "10:30", "Moeda": "US", "Import.": "★★★", "Evento": "Pedidos Iniciais por Seguro-Desemprego", "Atual": "181K", "Projeção": "190K", "Anterior": "181K"},
    {"Data": HOJE_STR, "Hora": "10:30", "Moeda": "US", "Import.": "★★☆", "Evento": "Gastos Pessoais (Mensal) (Nov)", "Atual": "0,4%", "Projeção": "0,3%", "Anterior": "0,2%"},
    {"Data": HOJE_STR, "Hora": "10:30", "Moeda": "US", "Import.": "★★☆", "Evento": "Índice de Preços PCE (Mensal) (Nov)", "Atual": "0,1%", "Projeção": "0,1%", "Anterior": "0,3%"},
    {"Data": HOJE_STR, "Hora": "10:30", "Moeda": "US", "Import.": "★★☆", "Evento": "Índice de Preços PCE (Anual) (Nov)", "Atual": "3,8%", "Projeção": "3,7%", "Anterior": "3,9%"},
    {"Data": HOJE_STR, "Hora": "10:30", "Moeda": "US", "Import.": "★★☆", "Evento": "Pedidos de Bens Duráveis (Mensal) (Nov)", "Atual": "-1,6%", "Projeção": "-0,7%", "Anterior": "0,1%"},
    {"Data": HOJE_STR, "Hora": "10:30", "Moeda": "US", "Import.": "★★☆", "Evento": "Pedidos Contínuos por Seguro-Desemprego", "Atual": "1.652K", "Projeção": "1.671K", "Anterior": ""},
    {"Data": HOJE_STR, "Hora": "10:30", "Moeda": "US", "Import.": "★★☆", "Evento": "Renda Pessoal (Mensal) (Nov)", "Atual": "0,3%", "Projeção": "0,3%", "Anterior": "0,8%"},
]
@st.cache_data(ttl=3600)
def buscar_semana_online():
    mapa_imp = {"High": "★★★", "Medium": "★★☆", "Low": "★☆☆"}
    linhas = []
    try:
        url_feed = "https://faireconomy.media"
        r = requests.get(url_feed, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        if r.status_code == 200 and r.text.lstrip().startswith("["):
            for item in r.json():
                moeda = str(item.get("country", "")).upper()
                if moeda not in ("USD", "BRL"):
                    continue
                dt_raw = item.get("date", "")
                if not dt_raw:
                    continue
                dt_br = datetime.fromisoformat(dt_raw.replace("Z", "+00:00")).astimezone(FUSO_BR)
                linhas.append({
                    "Data": dt_br.strftime("%Y-%m-%d"),
                    "Hora": dt_br.strftime("%H:%M"),
                    "Moeda": "US" if moeda == "USD" else "BR",
                    "Import.": mapa_imp.get(item.get("impact", ""), "★☆☆"),
                    "Evento": str(item.get("title", "")).strip(),
                    "Atual": str(item.get("actual", "") or "").strip(),
                    "Projeção": str(item.get("forecast", "") or "").strip(),
                    "Anterior": str(item.get("previous", "") or "").strip(),
                })
    except Exception:
        pass
    return pd.DataFrame(linhas, columns=COLUNAS_AGENDA)

def carregar_banco_mensal():
    if ARQ_MENSAL.exists():
        try:
            df_m = pd.read_csv(ARQ_MENSAL, dtype=str).fillna("")
            for c in COLUNAS_AGENDA:
                if c not in df_m.columns:
                    df_m[c] = ""
            return df_m[COLUNAS_AGENDA]
        except Exception:
            pass
    return pd.DataFrame(columns=COLUNAS_AGENDA)

def mesclar_e_salvar_mensal(df_base, df_novo):
    partes = [d for d in (df_base, df_novo) if d is not None and not d.empty]
    if not partes:
        return pd.DataFrame(columns=COLUNAS_AGENDA)
    tudo = pd.concat(partes, ignore_index=True).fillna("")
    for c in COLUNAS_AGENDA:
        tudo[c] = tudo[c].astype(str).str.strip()
    tudo = tudo[tudo["Evento"] != ""].copy()
    tudo["_chave"] = tudo["Data"] + "|" + tudo["Hora"] + "|" + tudo["Moeda"] + "|" + tudo["Evento"].str.upper()

    registros = {}
    for _, r in tudo.iterrows():
        ch = r["_chave"]
        if ch not in registros:
            registros[ch] = {c: r[c] for c in COLUNAS_AGENDA}
        else:
            for c in ("Import.", "Atual", "Projeção", "Anterior"):
                if r[c] != "":
                    registros[ch][c] = r[c]

    df_final = pd.DataFrame(list(registros.values()), columns=COLUNAS_AGENDA)
    if not df_final.empty:
        df_final = df_final.sort_values(["Data", "Hora", "Moeda", "Evento"]).reset_index(drop=True)
    df_final.to_csv(ARQ_MENSAL, index=False, encoding="utf-8")
    return df_final

st.title("📅 Agenda Econômica B3 • Leitura Automática (WIN e WDO)")
st.caption("Busca a semana USD/BRL automaticamente e acumula cada evento no arquivo mensal local para consulta e atualização contínua.")

df_salvo = carregar_banco_mensal()
df_online = buscar_semana_online()

if not df_online.empty:
    df_mes = mesclar_e_salvar_mensal(df_salvo, df_online)
    status_fonte = f"Feed semanal sincronizado ({len(df_online)} evento(s) USD/BRL) • Total salvo no mês: {len(df_mes)}"
else:
    df_mes = df_salvo
    status_fonte = f"Feed semanal indisponível no momento • Eventos salvos no mês: {len(df_mes)}"

st.caption(status_fonte)

col_f1, col_f2, col_f3 = st.columns([1.3, 1.2, 1.5])
with col_f1:
    visao = st.selectbox("Período exibido:", ["Hoje", "Semana atual", "Mês salvo completo"])
with col_f2:
    filtro_imp = st.multiselect("Importância:", ["★★★", "★★☆", "★☆☆"], default=["★★★", "★★☆"])
with col_f3:
    if st.button("🔄 Sincronizar Feed Online (cache 1h)"):
        st.cache_data.clear()
        st.rerun()

with st.expander("Importar / Exportar backup mensal (.csv)", expanded=False):
    arq_imp = st.file_uploader("Carregar backup mensal (.csv) para mesclar no mês atual:", type=["csv"], key="up_agenda_mes")
    if arq_imp is not None:
        df_up = pd.read_csv(arq_imp, dtype=str).fillna("")
        for c in COLUNAS_AGENDA:
            if c not in df_up.columns:
                df_up[c] = ""
        df_mes = mesclar_e_salvar_mensal(df_mes, df_up[COLUNAS_AGENDA])
        st.success(f"Backup mesclado: {len(df_mes)} evento(s) salvos em {ARQ_MENSAL.name}.")
    if not df_mes.empty:
        st.download_button(
            f"📥 Baixar {ARQ_MENSAL.name}",
            df_mes.to_csv(index=False).encode("utf-8"),
            ARQ_MENSAL.name,
            "text/csv",
            key="dl_agenda_mes",
        )
if df_mes.empty:
    st.info("Nenhum evento salvo ainda para o mês atual; usando a base inicial editável até o feed responder.")
    df_vis = pd.DataFrame(BASE_EXEMPLO_FOTO)
elif visao == "Hoje":
    df_vis = df_mes[df_mes["Data"] == HOJE_STR].copy()
    if df_vis.empty:
        st.info(f"Sem eventos USD/BRL listados especificamente para {HOJE_STR}; exibindo o mês salvo ({len(df_mes)} evento(s)).")
        df_vis = df_mes.copy()
elif visao == "Semana atual":
    datas_sem = set(df_online["Data"].unique()) if not df_online.empty else {HOJE_STR}
    df_vis = df_mes[df_mes["Data"].isin(datas_sem)].copy()
else:
    df_vis = df_mes.copy()

if filtro_imp and not df_vis.empty:
    df_vis = df_vis[df_vis["Import."].isin(filtro_imp)].reset_index(drop=True)

st.markdown("### 1. Tabela editável (edite `Atual` / `Projeção` ou adicione eventos BR/US)")
df_edit = st.data_editor(df_vis[COLUNAS_AGENDA], use_container_width=True, hide_index=True, num_rows="dynamic")

if st.button("💾 Salvar alterações no arquivo do mês"):
    df_mes = mesclar_e_salvar_mensal(df_mes, df_edit)
    st.success(f"Salvo em {ARQ_MENSAL.name} ({len(df_mes)} evento(s) no mês).")

st.markdown("### 2. Leitura automática por data/horário e legenda de cada dado")
df_valid = df_edit[df_edit["Evento"].astype(str).str.strip() != ""].copy()

for (data_ev, hora), grupo in df_valid.groupby(["Data", "Hora"], sort=True):
    moedas_bloco = ", ".join(sorted(grupo["Moeda"].astype(str).unique()))
    peso_win_alta = 0
    peso_win_baixa = 0
    em_linha_qtd = 0
    aguardando_qtd = 0
    itens_render = []

    for _, row in grupo.iterrows():
        ev = str(row.get("Evento", "")).strip()
        moeda = str(row.get("Moeda", "")).strip()
        imp = str(row.get("Import.", "")).strip()
        atual_s = str(row.get("Atual", "") or "").strip()
        proj_s = str(row.get("Projeção", "") or "").strip()

        peso_imp = 2 if imp == "★★★" else 1
        regra = classificar_evento_b3(ev)
        v_at = converter_numero(atual_s)
        v_pr = converter_numero(proj_s)

        if v_at is None or v_pr is None:
            aguardando_qtd += 1
            badge = '<span class="badge-neutro">Aguardando</span>'
            legenda_item = "Sem número final ainda — acompanhe os dois cenários abaixo."
        elif abs(v_at - v_pr) < 1e-9:
            em_linha_qtd += 1
            badge = f'<span class="badge-neutro">Em linha ({atual_s} = {proj_s})</span>'
            legenda_item = "Veio igual à projeção: sem surpresa isolada; observe os demais dados do mesmo minuto."
        elif v_at > v_pr:
            direcao_win = regra["sinal_acima"]
            if direcao_win > 0:
                peso_win_alta += peso_imp
            elif direcao_win < 0:
                peso_win_baixa += peso_imp
            badge = f'<span class="badge-alta">Acima ({atual_s} vs {proj_s})</span>'
            legenda_item = f"Leitura imediata: {regra['acima']}."
        else:
            direcao_win = -regra["sinal_acima"]
            if direcao_win > 0:
                peso_win_alta += peso_imp
            elif direcao_win < 0:
                peso_win_baixa += peso_imp
            badge = f'<span class="badge-baixa">Abaixo ({atual_s} vs {proj_s})</span>'
            legenda_item = f"Leitura imediata: {regra['abaixo']}."

        itens_render.append((moeda, imp, ev, badge, regra, legenda_item))

    if aguardando_qtd == len(itens_render):
        cor_borda = "#FFD600"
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
    elif peso_win_alta > 0 and peso_win_baixa > 0:
        cor_borda = "#FFD600"
        veredito = f"PACOTE MISTO / CABO DE GUERRA (Alívio WIN: {peso_win_alta} × Pressão WIN/WDO: {peso_win_baixa})"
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
    elif peso_win_baixa > 0:
        cor_borda = "#FF5252"
        veredito = f"PACOTE ALINHADO: WDO PARA CIMA / WIN PARA BAIXO (força {peso_win_baixa})"
        interpretacao = (
            "Pressão de juros/dólar predominante no horário: viés favorece WDO para cima e WIN para baixo "
            "enquanto DI1FUT e dólar confirmarem após o primeiro candle de 5Min."
        )
        confluencia_fazer = (
            "Se o WIN furar um fundo perto de um muro do Cockpit-B3 / painel-posicoes-b3 e fechar de volta acima "
            "enquanto o IFNC segura acima do próprio fundo (Plot5 do seu indicador NTSL), o mercado absorveu a notícia ruim."
        )
        confluencia_evitar = (
            "Como o pacote veio alinhado, se tanto WIN quanto IFNC romperem o próprio fundo juntos "
            "(com o WDO rompendo máxima para o lado oposto), evite operar reversão (compra) contra o dado."
        )
    elif peso_win_alta > 0:
        cor_borda = "#00E676"
        veredito = f"PACOTE ALINHADO: WIN PARA CIMA / WDO PARA BAIXO (força {peso_win_alta})"
        interpretacao = (
            "Alívio de juros/dólar predominante no horário: viés favorece WIN para cima e WDO cedendo "
            "enquanto DI1FUT recuar e o IFNC acompanhar."
        )
        confluencia_fazer = (
            "Se o WIN furar um topo perto de um muro do Cockpit-B3 / painel-posicoes-b3 e fechar de volta abaixo "
            "enquanto o IFNC segura abaixo do próprio topo (Plot6 do seu indicador NTSL), o mercado absorveu a notícia boa."
        )
        confluencia_evitar = (
            "Como o pacote veio alinhado, se tanto WIN quanto IFNC romperem o próprio topo juntos "
            "(com o WDO rompendo mínima para o lado oposto), evite operar reversão (venda) contra o dado."
        )
    else:
        cor_borda = "#58A6FF"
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
        f'<div class="card-bloco" style="border-left: 4px solid {cor_borda};">'
        f'<b>🕒 {data_ev} às {hora} ({moedas_bloco} • {len(itens_render)} dado(s)) — {veredito}</b><br>'
        f'• <b>Interpretação do conjunto:</b> {interpretacao}<br>'
        f'• <b>Regra da janela:</b> {nota_janela_horario(hora)}<br>'
        f'• <b>Confluência final — o que observar (absorção):</b> {confluencia_fazer}<br>'
        f'• <b>Confluência final — o que evitar:</b> {confluencia_evitar}'
        f'</div>',
        unsafe_allow_html=True,
    )

    with st.expander(f"Ver legenda individual dos {len(itens_render)} dado(s) de {data_ev} às {hora}", expanded=(len(itens_render) <= 3)):
        for moeda, imp, ev, badge, regra, legenda_item in itens_render:
            st.markdown(
                f'<div class="card-dado">'
                f'<b>{moeda} • {imp} — {ev}</b> &nbsp;|&nbsp; {badge}<br>'
                f'<b>O que mede:</b> {regra["resumo"]}<br>'
                f'<b>Legenda automática:</b> {legenda_item}<br>'
                f'<b>Acima:</b> {regra["acima"]} &nbsp;|&nbsp; <b>Abaixo:</b> {regra["abaixo"]}'
                f'</div>',
                unsafe_allow_html=True,
            )
