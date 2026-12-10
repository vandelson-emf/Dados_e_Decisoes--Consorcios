"""
Dashboard de Cartas Contempladas — Dados e Decisões

Como rodar:
    pip install -r requirements.txt
    streamlit run app.py

A pasta das planilhas pode ser definida:
  1) no campo "Pasta das planilhas" na barra lateral, ou
  2) na variável PASTA_PLANILHAS de um arquivo .env ao lado deste app.py.
"""
from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from composicao import CRITERIOS, compor_cartas
from dados import listar_planilhas, ler_planilha
from pdf_proposta import DadosProposta, brl, gerar_pdf

BASE = Path(__file__).resolve().parent
try:  # .env é opcional
    from dotenv import load_dotenv
    load_dotenv(BASE / ".env")
except ImportError:
    pass

PASTA_PADRAO = os.getenv("PASTA_PLANILHAS", "planilhas")


def resolver_pasta(texto: str) -> Path:
    """Aceita caminho completo ou relativo. Relativos (ex.: "../Planilhas") são
    contados a partir da pasta do app.py, e não de onde o terminal foi aberto."""
    p = Path(texto.strip().strip('"')).expanduser()
    return p if p.is_absolute() else (BASE / p).resolve()
CONSULTOR_PADRAO = os.getenv("CONSULTOR", "Dados e Decisões")
CONTATO_PADRAO = os.getenv("CONTATO", "")
LOGO = next((BASE / n for n in ("logo.png", "logo.jpg", "logo.jpeg") if (BASE / n).is_file()), None)

st.set_page_config(page_title="Cartas Contempladas", page_icon="📄", layout="wide")

# --------------------------------------------------------------------------- #
# Estado da sessão
#   sel    -> conjunto de IDs (linha do Excel) das cartas escolhidas
#   grupos -> lista de opções (listas de IDs) adicionadas pela aba Composição;
#             cada uma sai em tabela própria no PDF. Cartas em `sel` que não estão
#             em nenhuma opção formam o bloco "Outras cartas selecionadas".
#   versao -> muda quando a seleção é alterada por botões, para "zerar" as
#             marcações guardadas internamente pelas tabelas editáveis
# --------------------------------------------------------------------------- #
ss = st.session_state
ss.setdefault("sel", set())
ss.setdefault("grupos", [])
ss.setdefault("versao", 0)
ss.setdefault("origem", None)


def _bump():
    ss.versao += 1


@st.cache_data(show_spinner="Lendo planilha...")
def carregar_arquivo(caminho: str, modificado: float) -> pd.DataFrame:
    # 'modificado' entra na chave do cache: se o arquivo mudar, é relido.
    return ler_planilha(caminho)


@st.cache_data(show_spinner="Lendo planilha...")
def carregar_upload(conteudo: bytes, nome: str) -> pd.DataFrame:
    from io import BytesIO
    return ler_planilha(BytesIO(conteudo))


# --------------------------------------------------------------------------- #
# Barra lateral: origem dos dados
# --------------------------------------------------------------------------- #
with st.sidebar:
    st.header("Base de cartas")
    pasta = st.text_input("Pasta das planilhas", value=PASTA_PADRAO,
                          help="Caminho completo ou relativo à pasta do app (ex.: ../Planilhas). A planilha com a data de criação mais "
                               "recente (Propriedades > 'Criado em') é carregada automaticamente.")
    pasta = resolver_pasta(pasta)
    st.caption(f"📁 {pasta}")
    st.button("🔄 Verificar novas planilhas", on_click=st.cache_data.clear,
              width="stretch")

    df = None
    origem = None
    try:
        arquivos = listar_planilhas(pasta)
    except FileNotFoundError as e:
        arquivos = []
        st.warning(str(e))

    if arquivos:
        escolha = st.selectbox("Planilha", arquivos, index=0, format_func=lambda a: a.rotulo,
                               help="Por padrão, a criada mais recentemente. Troque para consultar uma anterior.")
        if not escolha.criado_real:
            st.caption("⚠️ Este sistema não informa a data de criação; usando a de modificação.")
        try:
            df = carregar_arquivo(str(escolha.caminho), escolha.caminho.stat().st_mtime)
            origem = escolha.nome
        except Exception as e:  # mostra o erro em vez de derrubar o app
            st.error(f"Não consegui ler **{escolha.nome}**: {e}")
    elif pasta.is_dir():
        st.info("Nenhuma planilha .xlsx encontrada nessa pasta.")

    with st.expander("Ou envie uma planilha", expanded=df is None):
        up = st.file_uploader("Arquivo .xlsx", type=["xlsx", "xlsm"], label_visibility="collapsed")
        if up is not None:
            try:
                df = carregar_upload(up.getvalue(), up.name)
                origem = up.name
            except Exception as e:
                st.error(f"Não consegui ler **{up.name}**: {e}")

if df is None:
    st.title("Cartas Contempladas")
    st.info("Informe a pasta das planilhas ou envie um arquivo na barra lateral.")
    st.stop()

# Trocou de planilha: a seleção anterior não vale mais (os IDs são as linhas do Excel)
if ss.origem != origem:
    ss.origem = origem
    ss.sel = set()
    ss.grupos = []
    _bump()
ss.sel &= set(df.index)
# Opções perdem as cartas que saíram da seleção; opções vazias somem
ss.grupos = [g for g in ([i for i in g if i in ss.sel] for g in ss.grupos) if g]


def grupos_proposta() -> list[tuple[str, list]]:
    """[(título, IDs)] de cada bloco da proposta, na ordem em que vão para o PDF."""
    out = []
    for k, ids in enumerate(ss.grupos, start=1):
        adms = df.loc[ids, "administradora"].dropna().unique()
        out.append((f"Opção {k}" + (f" — {adms[0]}" if len(adms) == 1 else ""), ids))
    em_grupo = {i for g in ss.grupos for i in g}
    avulsas = [i for i in sorted(ss.sel) if i not in em_grupo]
    if avulsas:
        out.append(("Outras cartas selecionadas" if ss.grupos else "", avulsas))
    return out

# --------------------------------------------------------------------------- #
# Barra lateral: filtros
# --------------------------------------------------------------------------- #
with st.sidebar:
    st.header("Filtros")
    st.caption("Valem para a aba 📋 Cartas disponíveis.")
    op_entrada = st.radio("Opção de entrada exibida", [3, 4, 5], index=2, horizontal=True,
                          format_func=lambda n: f"{n}%")
    col_ent, col_pct = f"entrada_{op_entrada}", f"pct_entrada_{op_entrada}"

    segmentos = sorted(df["segmento"].dropna().unique())
    f_seg = st.multiselect("Segmento", segmentos, placeholder="Todos")

    base_adm = df[df["segmento"].isin(f_seg)] if f_seg else df
    adms = sorted(base_adm["administradora"].dropna().unique())
    f_adm = st.multiselect("Administradora", adms, placeholder="Todas")

    st.caption("Deixe 0 para não limitar.")
    c1, c2 = st.columns(2)
    cred_min = c1.number_input("Crédito mín. (R$)", min_value=0.0, step=10_000.0, format="%.0f")
    cred_max = c2.number_input("Crédito máx. (R$)", min_value=0.0, step=10_000.0, format="%.0f")
    c3, c4 = st.columns(2)
    ent_max = c3.number_input("Entrada máx. (R$)", min_value=0.0, step=5_000.0, format="%.0f")
    parc_max = c4.number_input("Parcela máx. (R$)", min_value=0.0, step=100.0, format="%.0f")
    c5, c6 = st.columns(2)
    prazo_max = c5.number_input("Prazo máx. (meses)", min_value=0, step=12)
    pct_max = c6.number_input("% entrada máx.", min_value=0.0, max_value=100.0, step=5.0, format="%.0f")

    ordenar = st.selectbox("Ordenar por", ["Crédito", "Entrada", "% de entrada", "Parcela", "Prazo"])

filtro = pd.Series(True, index=df.index)
if f_seg:
    filtro &= df["segmento"].isin(f_seg)
if f_adm:
    filtro &= df["administradora"].isin(f_adm)
if cred_min:
    filtro &= df["credito"] >= cred_min
if cred_max:
    filtro &= df["credito"] <= cred_max
if ent_max:
    filtro &= df[col_ent] <= ent_max
if parc_max:
    filtro &= df["parcela"] <= parc_max
if prazo_max:
    filtro &= df["prazo"].fillna(0) <= prazo_max
if pct_max:
    filtro &= df[col_pct] <= pct_max / 100

col_ordem = {"Crédito": "credito", "Entrada": col_ent, "% de entrada": col_pct,
             "Parcela": "parcela", "Prazo": "prazo"}[ordenar]
filtrado = df[filtro].sort_values([col_ordem, "credito"])

# --------------------------------------------------------------------------- #
# Cabeçalho e indicadores
# --------------------------------------------------------------------------- #
st.title("Cartas Contempladas")
st.caption(f"Base: **{origem}** • {len(df):,} cartas disponíveis".replace(",", "."))

sel_df = df.loc[sorted(ss.sel)] if ss.sel else df.iloc[0:0]
m1, m2, m3, m4 = st.columns(4)
m1.metric("Cartas no filtro", f"{len(filtrado):,}".replace(",", "."))
m2.metric("Selecionadas p/ proposta", len(sel_df))
m3.metric("Crédito selecionado", brl(sel_df["credito"].sum()) if len(sel_df) else "-")
m4.metric(f"Entrada selecionada ({op_entrada}%)", brl(sel_df[col_ent].sum()) if len(sel_df) else "-")

COLS_TABELA = ["Linha", "codigo", "segmento", "administradora", "credito", col_ent, col_pct,
               "prazo", "parcela", "saldo_devedor", "transferencia_valor"]
CONFIG_COLS = {
    "Selecionar": st.column_config.CheckboxColumn("✔", width="small"),
    "codigo": st.column_config.TextColumn("Código", width="small"),
    "segmento": st.column_config.TextColumn("Segmento"),
    "administradora": st.column_config.TextColumn("Administradora"),
    "credito": st.column_config.NumberColumn("Crédito", format="R$ %.2f"),
    col_ent: st.column_config.NumberColumn(f"Entrada ({op_entrada}%)", format="R$ %.2f"),
    col_pct: st.column_config.NumberColumn("% entrada", format="percent"),
    "prazo": st.column_config.NumberColumn("Prazo", format="%d"),
    "parcela": st.column_config.NumberColumn("Parcela", format="R$ %.2f"),
    "saldo_devedor": st.column_config.NumberColumn("Saldo devedor", format="R$ %.2f"),
    "transferencia_valor": st.column_config.NumberColumn("Transferência", format="R$ %.2f",
                                                         help="Vazio = a consultar"),
    "Linha": st.column_config.NumberColumn("Linha", format="%d", width="small",
                                           help="Nº da linha na planilha base"),
}

# Rótulos fixos: se o texto da aba mudar, o Streamlit volta para a primeira aba.
aba_cartas, aba_comp, aba_prop = st.tabs(
    ["📋 Cartas disponíveis", "🧩 Composição de cartas", "📄 Proposta (PDF)"]
)

# =========================================================================== #
# ABA 1 — Cartas disponíveis (usa os filtros da barra lateral)
# =========================================================================== #
LIMITE_SEL_TODOS = 300


def selecionar_filtrados():
    ss.sel |= set(filtrado.index[:LIMITE_SEL_TODOS])
    _bump()


def desmarcar_filtrados():
    ss.sel -= set(filtrado.index)
    _bump()


def limpar_tudo():
    ss.sel = set()
    ss.grupos = []
    _bump()


with aba_cartas:
    b1, b2, b3, _ = st.columns([1.3, 1.3, 1, 2])
    b1.button("☑️ Marcar todas do filtro", on_click=selecionar_filtrados, width="stretch",
              disabled=filtrado.empty or len(filtrado) > LIMITE_SEL_TODOS,
              help=f"Disponível quando o filtro tem até {LIMITE_SEL_TODOS} cartas.")
    b2.button("⬜ Desmarcar as do filtro", on_click=desmarcar_filtrados, width="stretch")
    b3.button("🗑️ Limpar seleção", on_click=limpar_tudo, width="stretch", disabled=not ss.sel)

    if filtrado.empty:
        st.info("Nenhuma carta atende aos filtros.")
    else:
        vis = filtrado[COLS_TABELA].copy()
        vis.insert(0, "Selecionar", vis.index.isin(ss.sel))
        # A chave muda quando o conjunto de linhas visíveis muda (filtros/ordem) ou quando a
        # seleção é alterada por botões. Assim uma marcação nunca "migra" para outra carta.
        chave = f"tab_{ss.versao}_{hash((origem, tuple(vis.index)))}"
        editado = st.data_editor(
            vis, key=chave, hide_index=True, width="stretch", height=460,
            column_config=CONFIG_COLS, disabled=[c for c in vis.columns if c != "Selecionar"],
        )
        marcados = set(editado.index[editado["Selecionar"].astype(bool)])
        novo = (ss.sel - set(vis.index)) | marcados  # preserva as escolhidas fora do filtro
        if novo != ss.sel:
            ss.sel = novo
            st.rerun()  # atualiza indicadores e a aba Proposta

# =========================================================================== #
# ABA 2 — Composição de cartas
# =========================================================================== #
@st.cache_data(show_spinner="Buscando cartas e combinações...")
def buscar_composicoes(_df, origem_, params: tuple) -> pd.DataFrame:
    # _df não entra na chave do cache; a planilha é identificada por 'origem_'
    p = dict(params)
    return compor_cartas(_df, **p)


def adicionar_opcao(ids, substituir=False):
    ids = list(ids)
    linhas = ", ".join(map(str, ids))
    if substituir:
        ss.sel = set(ids)
        ss.grupos = [ids]
        ss.msg_comp = f"Proposta substituída pelas cartas das linhas {linhas}."
    else:
        ss.sel |= set(ids)
        ja = next((k for k, g in enumerate(ss.grupos, 1) if set(g) == set(ids)), None)
        if ja:
            ss.msg_comp = f"Essas cartas já estão na proposta como Opção {ja}."
        else:
            ss.grupos.append(ids)
            ss.msg_comp = f"Cartas das linhas {linhas} adicionadas como Opção {len(ss.grupos)}."
    ss.msg_comp += " Veja a aba 📄 Proposta (PDF)."
    _bump()


def remover_grupo(k):
    g = ss.grupos.pop(k)
    restantes = {i for outro in ss.grupos for i in outro}
    ss.sel -= {i for i in g if i not in restantes}
    _bump()


with aba_comp:
    st.markdown("Informe o que o cliente procura. O app busca **cartas isoladas** e "
                "**junções de cartas da mesma administradora e do mesmo código** cuja soma "
                "de crédito cubra o valor desejado sem ultrapassar a entrada disponível.")
    c0, c00 = st.columns([1, 2])
    seg_c = c0.selectbox("Segmento", segmentos, key="seg_c")
    adm_c = c00.multiselect("Somente estas administradoras (opcional)",
                            sorted(df.loc[df["segmento"] == seg_c, "administradora"].unique()),
                            placeholder="Todas", key="adm_c")
    with st.form("form_comp"):
        c3, c2 = st.columns(2)  # crédito à esquerda, entrada à direita
        ent_c = c2.number_input("Entrada disponível (R$)", min_value=0.0, step=5_000.0,
                                format="%.2f", value=float(ss.get("ent_c_ult", 0.0)))
        cred_c = c3.number_input("Crédito desejado (R$)", min_value=0.0, step=10_000.0,
                                 format="%.2f", value=float(ss.get("cred_c_ult", 0.0)))
        c4, c5, c6, c7 = st.columns(4)
        op_c = c4.radio("Opção de entrada", [3, 4, 5], horizontal=True,
                        index=[3, 4, 5].index(op_entrada), format_func=lambda n: f"{n}%")
        folga_c = c5.number_input("Crédito a mais aceito (%)", min_value=0, max_value=100,
                                  value=10, step=5,
                                  help="Ex.: 10% → aceita somas entre o valor desejado e 10% acima.")
        max_c = c6.slider("Máx. de cartas na junção", 1, 4, 3,
                          help="Mais cartas = mais opções, porém busca mais demorada.")
        crit_c = c7.selectbox("Ordenar por", list(CRITERIOS))
        buscar = st.form_submit_button("🔎 Buscar opções", type="primary")

    if buscar:
        if ent_c <= 0 or cred_c <= 0:
            st.warning("Informe o crédito desejado e a entrada disponível.")
        else:
            ss.ent_c_ult, ss.cred_c_ult = ent_c, cred_c
            ss.comp_params = (
                ("segmento", seg_c), ("entrada_max", float(ent_c)),
                ("credito_desejado", float(cred_c)), ("op_entrada", int(op_c)),
                ("folga", folga_c / 100), ("max_cartas", int(max_c)),
                ("administradoras", tuple(adm_c) or None), ("criterio", CRITERIOS[crit_c]),
            )
            ss.pop("msg_comp", None)

    if ss.get("comp_params"):
        params = ss.comp_params
        p = dict(params)
        res = buscar_composicoes(df, origem, params)
        if res.empty:
            st.info("Nenhuma carta ou junção atende a esses critérios. Experimente aumentar a "
                    "entrada, a folga de crédito ou o número máximo de cartas.")
        else:
            res["excedente"] = res["credito"] - p["credito_desejado"] # type: ignore
            n1 = int((res["n_cartas"] == 1).sum())
            st.success(f"{len(res)} opções encontradas — {n1} com carta única e "
                       f"{len(res) - n1} com junção de cartas. Clique numa linha para ver as cartas.")
            mostrar = ["opcao", "administradora", "codigo", "n_cartas", "linhas", "credito",
                       "excedente", "entrada", "pct_entrada", "parcela", "prazo",
                       "saldo_devedor", "transferencia", "custo_credito"]
            cfg = {
                "opcao": st.column_config.NumberColumn("Opção", width="small"),
                "administradora": "Administradora",
                "codigo": st.column_config.TextColumn("Código", width="small"),
                "n_cartas": st.column_config.NumberColumn("Cartas", width="small"),
                "linhas": st.column_config.TextColumn("Linhas na planilha"),
                "credito": st.column_config.NumberColumn("Crédito total", format="R$ %.2f"),
                "excedente": st.column_config.NumberColumn("Acima do desejado", format="R$ %.2f"),
                "entrada": st.column_config.NumberColumn(f"Entrada ({p['op_entrada']}%)", format="R$ %.2f"),
                "pct_entrada": st.column_config.NumberColumn("% entrada", format="percent"),
                "parcela": st.column_config.NumberColumn("Parcela total", format="R$ %.2f"),
                "prazo": st.column_config.TextColumn("Prazo (meses)"),
                "saldo_devedor": st.column_config.NumberColumn("Saldo devedor", format="R$ %.2f"),
                "transferencia": st.column_config.NumberColumn("Transferência", format="R$ %.2f"),
                "custo_credito": st.column_config.NumberColumn(
                    "Custo / crédito", format="%.3f",
                    help="(Entrada + saldo devedor + transferência) ÷ crédito. Quanto menor, melhor."),
            }
            evento = st.dataframe(
                res[mostrar], column_config=cfg, hide_index=True, width="stretch", height=420,
                on_select="rerun", selection_mode="single-row",
                key=f"res_comp_{hash((origem, params))}",
            )
            linhas_sel = evento.selection.rows if evento and evento.selection else []
            if linhas_sel:
                opc = res.iloc[linhas_sel[0]]
                ids = list(opc["ids"])
                st.markdown(f"**Opção {opc['opcao']}** — {opc['administradora']} / código "
                            f"{opc['codigo']} — {opc['n_cartas']} carta(s)")
                det = df.loc[ids, [c for c in COLS_TABELA if c not in (col_ent, col_pct)]
                             + [f"entrada_{p['op_entrada']}", f"pct_entrada_{p['op_entrada']}"]]
                cfg_det = dict(CONFIG_COLS)
                cfg_det[f"entrada_{p['op_entrada']}"] = st.column_config.NumberColumn(
                    f"Entrada ({p['op_entrada']}%)", format="R$ %.2f")
                cfg_det[f"pct_entrada_{p['op_entrada']}"] = st.column_config.NumberColumn(
                    "% entrada", format="percent")
                st.dataframe(det, column_config=cfg_det, hide_index=True, width="stretch")
                if opc["transf_a_consultar"]:
                    st.caption("⚠️ Há carta com taxa de transferência a consultar (não somada).")
                b1, b2, _ = st.columns([1, 1, 2])
                b1.button("➕ Adicionar à proposta", type="primary", width="stretch",
                          on_click=adicionar_opcao, args=(ids, False))
                b2.button("🔁 Usar só esta opção", width="stretch",
                          on_click=adicionar_opcao, args=(ids, True),
                          help="Substitui as cartas já selecionadas por estas.")
            if ss.get("msg_comp"):
                st.success(ss.msg_comp)

# =========================================================================== #
# ABA 3 — Proposta (cartas selecionadas + PDF)
# =========================================================================== #
with aba_prop:
    grupos = grupos_proposta()
    titulo_sel = f"Cartas selecionadas ({len(sel_df)})"
    if len(grupos) > 1:
        titulo_sel += f" em {len(grupos)} blocos"
    st.subheader(titulo_sel)
    if sel_df.empty:
        st.info("Marque cartas na aba 📋 Cartas disponíveis ou adicione uma opção na aba "
                "🧩 Composição de cartas.")
    else:
        st.caption("Cada opção adicionada pela aba 🧩 Composição sai em tabela própria no PDF. "
                   "Cartas marcadas na aba 📋 vão juntas no bloco \"Outras cartas selecionadas\".")
        cfg_sel = dict(CONFIG_COLS)
        cfg_sel["Manter"] = st.column_config.CheckboxColumn("Manter", width="small",
                                                            help="Desmarque para retirar da proposta")
        cfg_sel.pop("Selecionar")
        tirar_de_grupo, tirar_avulsas = {}, set()
        for k, (tit, ids) in enumerate(grupos):
            eh_grupo = k < len(ss.grupos)
            with st.container(border=True):
                h1, h2 = st.columns([4, 1])
                bloco = df.loc[ids]
                h1.markdown(f"**{tit or 'Cartas selecionadas'}** — {len(ids)} carta(s) • "
                            f"crédito {brl(bloco['credito'].sum())} • "
                            f"entrada ({op_entrada}%) {brl(bloco[col_ent].sum())}")
                if eh_grupo:
                    h2.button("🗑️ Remover opção", key=f"rm_g_{ss.versao}_{k}", width="stretch",
                              on_click=remover_grupo, args=(k,))
                ver = bloco[COLS_TABELA].copy().sort_values(["segmento", "credito"])
                ver.insert(0, "Manter", True)
                editado_sel = st.data_editor(
                    ver, key=f"sel_{ss.versao}_{k}_{hash(tuple(ver.index))}", hide_index=True,
                    width="stretch", column_config=cfg_sel,
                    disabled=[c for c in ver.columns if c != "Manter"],
                )
                fora = set(editado_sel.index[~editado_sel["Manter"].astype(bool)])
                if fora:
                    if eh_grupo:
                        tirar_de_grupo[k] = fora
                    else:
                        tirar_avulsas |= fora
        if tirar_de_grupo or tirar_avulsas:
            for k, fora in tirar_de_grupo.items():
                ss.grupos[k] = [i for i in ss.grupos[k] if i not in fora]
            restantes = {i for g in ss.grupos for i in g}
            ss.sel -= tirar_avulsas | {i for f in tirar_de_grupo.values() for i in f
                                       if i not in restantes}
            ss.grupos = [g for g in ss.grupos if g]
            _bump()
            st.rerun()
        st.button("🗑️ Limpar seleção", on_click=limpar_tudo, key="limpar_prop")

        st.subheader("Gerar proposta em PDF")
        with st.container(border=True):
            c1, c2, c3 = st.columns(3)
            cliente = c1.text_input("Nome do cliente")
            consultor = c2.text_input("Consultor / empresa", value=CONSULTOR_PADRAO)
            contato = c3.text_input("Contato (telefone / e-mail)", value=CONTATO_PADRAO)

            c4, c5 = st.columns([2, 1])
            opcoes = c4.multiselect("Opções de entrada no PDF", [3, 4, 5], default=[op_entrada],
                                    format_func=lambda n: f"{n}%",
                                    help="Escolha mais de uma para o cliente comparar.")
            validade = c5.number_input("Validade (dias)", min_value=1, max_value=30, value=2)

            c6, c7, c8, c9 = st.columns(4)
            mostrar_saldo = c6.checkbox("Saldo devedor", value=True)
            mostrar_transf = c7.checkbox("Transferência", value=True)
            mostrar_total = c8.checkbox("Linha de total", value=True)
            mostrar_codigo = c9.checkbox("Código interno", value=False,
                                         help="Normalmente não é enviado ao cliente.")
            obs = st.text_area("Observações para o cliente (opcional)", height=80)

            if not opcoes:
                st.warning("Escolha ao menos uma opção de entrada.")
            else:
                dados_pdf = DadosProposta(
                    cliente=cliente.strip(), consultor=consultor.strip() or "Dados e Decisões",
                    contato=contato.strip(), opcoes_entrada=opcoes, mostrar_codigo=mostrar_codigo,
                    mostrar_saldo=mostrar_saldo, mostrar_transferencia=mostrar_transf,
                    mostrar_total=mostrar_total, validade_dias=int(validade), observacoes=obs,
                    logo=LOGO, referencia=origem, # type: ignore
                )
                try:
                    pdf = gerar_pdf([(t, df.loc[ids]) for t, ids in grupos], dados_pdf)
                    slug = re.sub(r"[^\w\-]+", "_", cliente.strip(), flags=re.UNICODE).strip("_") or "cliente"
                    st.download_button(
                        "📥 Baixar PDF da proposta", data=pdf, mime="application/pdf", type="primary",
                        file_name=f"Proposta_{slug}_{date.today():%Y-%m-%d}.pdf", width="stretch",
                    )
                except Exception as e:
                    st.error(f"Erro ao gerar o PDF: {e}")
