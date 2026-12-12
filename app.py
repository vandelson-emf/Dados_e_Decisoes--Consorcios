"""
Dashboard de Cartas de Consórcio (contempladas e novas) — Dados e Decisões

Como rodar:
    pip install -r requirements.txt
    streamlit run app.py

A pasta das planilhas pode ser definida:
  1) no campo "Pasta das planilhas" na barra lateral, ou
  2) na variável PASTA_PLANILHAS de um arquivo .env ao lado deste app.py.

Na pasta:
  - "Contempladas.xlsx" é a base das cartas contempladas;
  - cada um dos demais .xlsx é a base de cartas novas de uma administradora, cujo nome é
    o nome do arquivo sem a extensão (ex.: "BB Consorcios.xlsx").
"""
from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from composicao import CRITERIOS, compor_cartas
from dados import (administradora_do_arquivo, ler_cartas_novas, ler_contempladas,
                   localizar_planilhas)
from pdf_proposta import DadosProposta, brl, gerar_pdf, pct, transferencia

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

CONTEMPLADAS, NOVAS = "contempladas", "novas"
ROTULO_BASE = {CONTEMPLADAS: "Cartas Contempladas", NOVAS: "Cartas Novas"}

st.set_page_config(page_title="Cartas de Consórcio", page_icon="📄", layout="wide")

# --------------------------------------------------------------------------- #
# Estado da sessão
#   grupos -> lista de opções adicionadas pela aba Composição, cada uma um dict
#             {"ids": [IDs das cartas], "base": "contempladas"|"novas",
#              "entrada": entrada ofertada (só cartas novas) ou None}.
#             Cada opção sai em tabela própria no PDF.
#   versao -> muda quando as opções são alteradas por botões, para "zerar" as
#             marcações guardadas internamente pelas tabelas editáveis
#   origem -> assinatura dos arquivos carregados; se mudar, a proposta é zerada
#   comp_params -> {base: parâmetros da última busca}, para cada base do seletor
# --------------------------------------------------------------------------- #
ss = st.session_state
ss.setdefault("grupos", [])
ss.setdefault("versao", 0)
ss.setdefault("origem", None)
ss.setdefault("comp_params", {})
ss.setdefault("ent_ofertada", {})


def _bump():
    ss.versao += 1


@st.cache_data(show_spinner="Lendo planilha de cartas contempladas...")
def carregar_contempladas(caminho: str, modificado: float) -> pd.DataFrame:
    # 'modificado' entra na chave do cache: se o arquivo mudar, é relido.
    return ler_contempladas(caminho)


@st.cache_data(show_spinner="Lendo planilha de cartas novas...")
def carregar_novas(caminho: str, modificado: float) -> pd.DataFrame:
    return ler_cartas_novas(caminho, administradora_do_arquivo(caminho))


# --------------------------------------------------------------------------- #
# Barra lateral: origem dos dados
# --------------------------------------------------------------------------- #
bases: dict[str, pd.DataFrame] = {}
assinatura: dict[str, tuple] = {CONTEMPLADAS: (), NOVAS: ()}

with st.sidebar:
    st.header("Bases de cartas")
    pasta = st.text_input("Pasta das planilhas", value=PASTA_PADRAO,
                          help="Caminho completo ou relativo à pasta do app (ex.: ../Planilhas). "
                               "\"Contempladas.xlsx\" é a base das contempladas; cada um dos "
                               "demais arquivos é a base de cartas novas da administradora "
                               "que dá nome ao arquivo.")
    pasta = resolver_pasta(pasta)
    st.caption(f"📁 {pasta}")
    st.button("🔄 Recarregar planilhas", on_click=st.cache_data.clear, width="stretch")

    arq_cont, arq_novas = None, []
    try:
        arq_cont, arq_novas = localizar_planilhas(pasta)
    except FileNotFoundError as e:
        st.warning(str(e))

    st.subheader("Cartas contempladas")
    if arq_cont is not None:
        try:
            mtime = arq_cont.stat().st_mtime
            bases[CONTEMPLADAS] = carregar_contempladas(str(arq_cont), mtime)
            assinatura[CONTEMPLADAS] = ((arq_cont.name, mtime),)
            st.caption(f"✅ {arq_cont.name} • {len(bases[CONTEMPLADAS]):,} cartas".replace(",", "."))
        except Exception as e:  # mostra o erro em vez de derrubar o app
            st.error(f"Não consegui ler **{arq_cont.name}**: {e}")
    elif pasta.is_dir():
        st.caption("⚠️ Arquivo \"Contempladas.xlsx\" não encontrado na pasta.")

    st.subheader("Cartas novas")
    partes, sig_novas = [], []
    for arq in arq_novas:
        try:
            mtime = arq.stat().st_mtime
            parte = carregar_novas(str(arq), mtime)
            partes.append(parte)
            sig_novas.append((arq.name, mtime))
            st.caption(f"✅ {administradora_do_arquivo(arq)} ({arq.name}) • "
                       f"{len(parte):,} cartas".replace(",", "."))
        except Exception as e:
            st.error(f"Não consegui ler **{arq.name}**: {e}")
    partes = [p for p in partes if not p.empty]
    if partes:
        bases[NOVAS] = pd.concat(partes).sort_values(["segmento", "credito"])
        assinatura[NOVAS] = tuple(sig_novas)
    elif pasta.is_dir() and not arq_novas:
        st.caption("⚠️ Nenhuma planilha de cartas novas na pasta.")

if not bases:
    st.title("Cartas de consórcio")
    st.info("Informe na barra lateral a pasta com \"Contempladas.xlsx\" e/ou as planilhas de "
            "cartas novas.")
    st.stop()

# Texto exibido da transferência (contempladas): ausente = "A confirmar" (nunca R$ 0,00)
if CONTEMPLADAS in bases:
    bases[CONTEMPLADAS]["transferencia_exib"] = bases[CONTEMPLADAS]["transferencia_valor"].map(
        lambda v: transferencia([v]))

# Todas as cartas, para consultar as da proposta (os IDs das duas bases não colidem)
df_todas = pd.concat(list(bases.values()))

repetidos = sorted(df_todas.loc[df_todas["codigo_repetido"].astype(bool), "codigo"].unique())
if repetidos:
    st.sidebar.warning(f"Código(s) repetido(s) na mesma administradora: {', '.join(repetidos)}. "
                       "Confira crédito e prazo para diferenciar as cartas.")

# Mudou algum arquivo: as opções anteriores não valem mais (valores podem ter mudado)
origem = (assinatura[CONTEMPLADAS], assinatura[NOVAS])
if ss.origem != origem:
    ss.origem = origem
    ss.grupos = []
    ss.comp_params = {}
    _bump()
# Opções perdem cartas que não existem mais; opções vazias somem
for g in ss.grupos:
    g["ids"] = [i for i in g["ids"] if i in df_todas.index]
ss.grupos = [g for g in ss.grupos if g["ids"]]


def titulo_grupo(k: int, g: dict) -> str:
    adms = df_todas.loc[g["ids"], "administradora"].dropna().unique()
    tit = f"Opção {k}" + (f" — {adms[0]}" if len(adms) == 1 else "")
    return tit + (" (cartas novas)" if g["base"] == NOVAS else "")


# --------------------------------------------------------------------------- #
# Colunas exibidas, por base
# --------------------------------------------------------------------------- #
COLS = {
    CONTEMPLADAS: ["codigo", "segmento", "administradora", "credito", "entrada", "pct_entrada",
                   "prazo", "parcela", "saldo_devedor", "transferencia_exib"],
    NOVAS: ["codigo", "segmento", "segmento_grupo", "administradora", "bem_ref", "credito",
            "prazo", "parcela", "parcela_futura", "tx_adm", "fundo_reserva", "lance_min_pct",
            "lance_min"],
}
CONFIG_COLS = {
    "codigo": st.column_config.TextColumn("Código", help="Identifica a carta"),
    "segmento": st.column_config.TextColumn("Segmento"),
    "segmento_grupo": st.column_config.TextColumn("Seg.", width="small",
                                                  help="Código do segmento do grupo"),
    "administradora": st.column_config.TextColumn("Administradora"),
    "bem_ref": st.column_config.TextColumn("Bem de referência"),
    "credito": st.column_config.NumberColumn("Crédito", format="R$ %.2f"),
    "entrada": st.column_config.NumberColumn("Entrada", format="R$ %.2f"),
    "pct_entrada": st.column_config.NumberColumn("% entrada", format="percent"),
    "prazo": st.column_config.NumberColumn("Prazo", format="%d"),
    "parcela": st.column_config.NumberColumn("Parcela", format="R$ %.2f"),
    "parcela_futura": st.column_config.NumberColumn("Parcela futura", format="R$ %.2f"),
    "tx_adm": st.column_config.NumberColumn("Tx. adm.", format="percent"),
    "fundo_reserva": st.column_config.NumberColumn("Fd. reserva", format="percent"),
    "lance_min_pct": st.column_config.NumberColumn(
        "Lance mín. (%)", format="percent", help="Coluna \"Mín. Cont.\" da planilha"),
    "lance_min": st.column_config.NumberColumn(
        "Lance mín. (R$)", format="R$ %.2f", help="Lance mín. (%) × crédito"),
    "saldo_devedor": st.column_config.NumberColumn("Saldo devedor", format="R$ %.2f"),
    "transferencia_exib": st.column_config.TextColumn("Transferência"),
}


# --------------------------------------------------------------------------- #
# Cabeçalho e indicadores
# --------------------------------------------------------------------------- #
st.title("Cartas de consórcio")
ids_prop = list(dict.fromkeys(i for g in ss.grupos for i in g["ids"]))
m1, m2, m3, m4 = st.columns(4)
m1.metric("Cartas contempladas",
          f"{len(bases[CONTEMPLADAS]):,}".replace(",", ".") if CONTEMPLADAS in bases else "-")
m2.metric("Cartas novas", f"{len(bases[NOVAS]):,}".replace(",", ".") if NOVAS in bases else "-")
m3.metric("Opções na proposta", len(ss.grupos))
m4.metric("Crédito na proposta",
          brl(df_todas.loc[ids_prop, "credito"].sum()) if ids_prop else "-")

# Rótulos fixos: se o texto da aba mudar, o Streamlit volta para a primeira aba.
aba_comp, aba_prop = st.tabs(["🧩 Composição de cartas", "📄 Proposta (PDF)"])


# =========================================================================== #
# ABA 1 — Composição de cartas
# =========================================================================== #
@st.cache_data(show_spinner="Buscando cartas e combinações...")
def buscar_composicoes(_df, origem_, params: tuple) -> pd.DataFrame:
    # _df não entra na chave do cache; a base é identificada por 'origem_'
    p = dict(params)
    # Filtros só das cartas novas (colunas que só existem nessa base)
    for param, coluna in (("incluir_formacao", "em_formacao"), ("incluir_lance_fixo", "lance_fixo")):
        if not p.pop(param, True) and coluna in _df:
            _df = _df[~_df[coluna]]
    return compor_cartas(_df, **p)


def adicionar_opcao(ids, base, entrada, substituir=False):
    ids = list(ids)
    codigos = ", ".join(df_todas.loc[ids, "codigo"])
    novo = {"ids": ids, "base": base, "entrada": entrada}
    if substituir:
        ss.grupos = [novo]
        ss.msg_comp = f"Proposta substituída pelas cartas {codigos}."
    else:
        ja = next((k for k, g in enumerate(ss.grupos, 1)
                   if set(g["ids"]) == set(ids) and g["entrada"] == entrada), None)
        if ja:
            ss.msg_comp = f"Essas cartas já estão na proposta como Opção {ja}."
        else:
            ss.grupos.append(novo)
            ss.msg_comp = f"Cartas {codigos} adicionadas como Opção {len(ss.grupos)}."
    ss.msg_comp += " Veja a aba 📄 Proposta (PDF)."
    _bump()


def remover_grupo(k):
    ss.grupos.pop(k)
    _bump()


def limpar_tudo():
    ss.grupos = []
    _bump()


def _restaurar(chave: str, validos=None, padrao=None):
    """O Streamlit descarta o valor de um widget quando ele deixa de ser exibido (ao trocar
    de base no seletor). Antes de criar o widget, restaura a última escolha guardada em
    "_<chave>" (só valores ainda válidos) ou, na primeira vez, o 'padrao'. O widget não
    deve receber value=/index= (o valor inicial vem daqui). Depois dele, chame _guardar."""
    if chave in ss:
        return
    if f"_{chave}" in ss:
        valor = ss[f"_{chave}"]
        if validos is not None:
            if isinstance(valor, list):
                valor = [v for v in valor if v in validos]
            elif valor not in validos:
                valor = padrao
    else:
        valor = padrao
    if valor is not None:
        ss[chave] = valor


def _guardar(chave: str):
    if chave in ss:
        ss[f"_{chave}"] = ss[chave]


with aba_comp:
    disponiveis = [b for b in (CONTEMPLADAS, NOVAS) if b in bases]
    base = st.segmented_control("Base de cartas", disponiveis, default=disponiveis[0],
                                required=True, format_func=ROTULO_BASE.get, key="base_c")
    df = bases[base]
    novas = base == NOVAS

    if novas:
        st.markdown("Informe o que o cliente procura e a **entrada (lance) que ele vai ofertar**. "
                    "O app busca **cartas novas isoladas** e **junções de cartas da mesma "
                    "administradora** cuja soma de crédito cubra o valor desejado.")
    else:
        st.markdown("Informe o que o cliente procura. O app busca **cartas isoladas** e "
                    "**junções de cartas da mesma administradora e do mesmo prefixo de código** "
                    "(ex.: WB, CV) cuja soma de crédito cubra o valor desejado sem ultrapassar "
                    "a entrada disponível.")

    segmentos = sorted(df["segmento"].dropna().unique())
    c0, c00 = st.columns([1, 2])
    _restaurar(f"seg_c_{base}", segmentos)
    seg_c = c0.selectbox("Segmento", segmentos, key=f"seg_c_{base}")
    _guardar(f"seg_c_{base}")
    adms_seg = sorted(df.loc[df["segmento"] == seg_c, "administradora"].unique())
    _restaurar(f"adm_c_{base}", adms_seg)
    adm_c = c00.multiselect("Somente estas administradoras (opcional)", adms_seg,
                            placeholder="Todas", key=f"adm_c_{base}")
    _guardar(f"adm_c_{base}")
    # Mesmos campos e critérios nas duas bases. Nas cartas novas a entrada não vem da
    # planilha: o valor informado é a entrada de cada opção.
    criterios = CRITERIOS
    with st.form(f"form_comp_{base}"):
        # Todos os campos têm key por base e são restaurados ao voltar para a base
        k = {nome: f"{nome}_{base}" for nome in
             ("ent_c", "cred_c", "folga_e", "folga_c", "max_c", "crit_c")}
        _restaurar(k["ent_c"], padrao=0.0)
        _restaurar(k["cred_c"], padrao=0.0)
        _restaurar(k["folga_e"], padrao=0)
        _restaurar(k["folga_c"], padrao=10)
        _restaurar(k["max_c"], padrao=3)
        _restaurar(k["crit_c"], list(criterios), padrao=next(iter(criterios)))
        c3, c2 = st.columns(2)  # crédito à esquerda, entrada à direita
        ent_c = c2.number_input(
            "Entrada disponível (R$)", min_value=0.0, step=5_000.0, format="%.2f",
            key=k["ent_c"],
            help=("Nas cartas novas, é a entrada (lance) que o cliente vai ofertar: vale para "
                  "todas as opções, entra no % de entrada e na proposta, e precisa ser igual ou "
                  "maior que a soma dos lances mínimos das cartas.") if novas else None)
        cred_c = c3.number_input("Crédito desejado (R$)", min_value=0.0, step=10_000.0,
                                 format="%.2f", key=k["cred_c"])
        c5, c4, c6, c7 = st.columns(4)
        folga_e = c4.number_input("Entrada a mais aceita (%)", min_value=0, max_value=100,
                                  step=5, key=k["folga_e"],
                                  help="Ex.: 5% → aceita entradas até 5% acima da entrada "
                                       "disponível. 0% = não ultrapassa a entrada disponível."
                                       + (" Nas cartas novas, aceita opções cuja soma dos lances "
                                          "mínimos passe até esse % da entrada informada."
                                          if novas else ""))
        folga_c = c5.number_input("Crédito a mais aceito (%)", min_value=0, max_value=100,
                                  step=5, key=k["folga_c"],
                                  help="Ex.: 10% → aceita somas entre o valor desejado e 10% acima.")
        max_c = c6.slider("Máx. de cartas na junção", 1, 4, key=k["max_c"],
                          help="Mais cartas = mais opções, porém busca mais demorada.")
        crit_c = c7.selectbox("Ordenar por", list(criterios), key=k["crit_c"])
        for chave in k.values():
            _guardar(chave)
        incluir_formacao = incluir_lance_fixo = False
        if novas:
            do_seg = df["segmento"] == seg_c
            n_form = int(df.loc[do_seg, "em_formacao"].sum())
            n_fixo = int(df.loc[do_seg, "lance_fixo"].sum())
            t1, t2 = st.columns(2)
            _restaurar("incluir_formacao", padrao=False)
            incluir_formacao = t1.toggle(
                "Incluir grupos em formação", key="incluir_formacao",
                help=f"Cartas de grupos em formação (Grupo 0): ainda sem assembleia e sem "
                     f"lance mínimo definido. Neste segmento: {n_form} carta(s).")
            _guardar("incluir_formacao")
            _restaurar("incluir_lance_fixo", padrao=False)
            incluir_lance_fixo = t2.toggle(
                "Incluir grupos de lance fixo", key="incluir_lance_fixo",
                help=f"Cartas com \"FIXO\" no bem de referência (ex.: LANCE LIVRE FIXO 20). "
                     f"Nelas o \"Mín. Cont.\" é o percentual do lance fixo, e não um lance "
                     f"mínimo. Neste segmento: {n_fixo} carta(s).")
            _guardar("incluir_lance_fixo")
        buscar = st.form_submit_button("🔎 Buscar opções", type="primary")

    if buscar:
        if cred_c <= 0 or ent_c <= 0:
            st.warning("Informe o crédito desejado e a entrada disponível.")
        else:
            ss.comp_params[base] = (
                ("segmento", seg_c),
                ("entrada_max", float(ent_c)),
                ("credito_desejado", float(cred_c)),
                ("folga", folga_c / 100), ("folga_entrada", folga_e / 100),
                ("max_cartas", int(max_c)),
                ("administradoras", tuple(adm_c) or None),
                ("criterio", criterios[crit_c]),
                ("combinar_sem_prefixo", novas),
                # Novas: cada administradora é um único grupo (sem prefixo); com 5 opções
                # por grupo, uma administradora daria só 5 resultados.
                ("por_grupo", 50 if novas else 5),
                ("entrada_fixa", float(ent_c) if novas else None),
                # Novas: a soma dos lances mínimos não pode passar da entrada informada
                ("coluna_entrada", "lance_min" if novas else "entrada"),
                ("incluir_formacao", bool(incluir_formacao)),
                ("incluir_lance_fixo", bool(incluir_lance_fixo)),
            )
            ss.ent_ofertada[base] = float(ent_c) if novas else None
            ss.pop("msg_comp", None)

    params = ss.comp_params.get(base)
    if params:
        p = dict(params)
        entrada_ofertada = ss.ent_ofertada.get(base)
        res = buscar_composicoes(df, (base, assinatura[base]), params)
        if res.empty:
            st.info("Nenhuma carta ou junção atende a esses critérios. Experimente aumentar "
                    + ("a folga de crédito ou o número máximo de cartas." if novas else
                       "a entrada, as folgas de crédito e de entrada ou o número máximo de cartas."))
        else:
            res = res.copy()
            res["excedente"] = res["credito"] - p["credito_desejado"]
            if novas:
                # quanto a soma dos lances mínimos passa da entrada informada (com folga)
                res["acima_entrada"] = (res["lance_min"] - p["entrada_max"]).clip(lower=0)
            else:
                res["transferencia"] = res["ids"].map(
                    lambda ids: transferencia(df.loc[list(ids), "transferencia_valor"]))
                res["acima_entrada"] = (res["entrada"] - p["entrada_max"]).clip(lower=0)
            n1 = int((res["n_cartas"] == 1).sum())
            st.success(f"{len(res)} opções encontradas — {n1} com carta única e "
                       f"{len(res) - n1} com junção de cartas. Clique numa linha para ver as cartas.")
            if novas:
                # Lance mín. ao lado da entrada informada, para comparar
                mostrar = ["opcao", "administradora", "n_cartas", "codigos", "credito",
                           "excedente", "lance_min", "entrada", "pct_entrada", "prazo",
                           "parcela"]
            else:
                mostrar = ["opcao", "administradora", "prefixo", "n_cartas", "codigos", "credito",
                           "excedente", "entrada", "pct_entrada", "prazo", "parcela",
                           "saldo_devedor", "transferencia"]
            if p.get("folga_entrada"):  # só faz sentido quando a entrada pode ser ultrapassada
                mostrar.insert(mostrar.index("pct_entrada"), "acima_entrada")
            cfg = {
                "opcao": st.column_config.NumberColumn("Opção", width="small"),
                "administradora": "Administradora",
                "prefixo": st.column_config.TextColumn("Prefixo", width="small"),
                "n_cartas": st.column_config.NumberColumn("Cartas", width="small"),
                "codigos": st.column_config.TextColumn("Códigos"),
                "credito": st.column_config.NumberColumn("Crédito total", format="R$ %.2f"),
                "excedente": st.column_config.NumberColumn("Acima do desejado", format="R$ %.2f"),
                "entrada": st.column_config.NumberColumn(
                    "Entrada informada" if novas else "Entrada total", format="R$ %.2f"),
                "acima_entrada": st.column_config.NumberColumn(
                    "Acima da entrada", format="R$ %.2f",
                    help=("Quanto a soma dos lances mínimos passa da entrada informada." if novas
                          else "Quanto a entrada total passa da entrada disponível informada.")),
                "pct_entrada": st.column_config.NumberColumn("% entrada", format="percent"),
                "parcela": st.column_config.NumberColumn("Parcela total", format="R$ %.2f"),
                "prazo": st.column_config.TextColumn("Prazo (meses)"),
                "lance_min": st.column_config.NumberColumn(
                    "Lance mín. (R$)", format="R$ %.2f",
                    help="Soma de \"Mín. Cont.\" × crédito das cartas. Precisa ser menor ou igual à entrada informada."),
                "saldo_devedor": st.column_config.NumberColumn(
                    "Saldo devedor", format="R$ %.2f"),
                "transferencia": st.column_config.TextColumn("Transferência"),
            }
            evento = st.dataframe(
                res[mostrar], column_config=cfg, hide_index=True, width="stretch", height=420,
                on_select="rerun", selection_mode="single-row",
                key=f"res_comp_{hash((base, origem, params))}",
            )
            linhas_sel = evento.selection.rows if evento and evento.selection else []
            if linhas_sel:
                opc = res.iloc[linhas_sel[0]]
                ids = list(opc["ids"])
                st.markdown(f"**Opção {opc['opcao']}** — {opc['administradora']}"
                            + (f" / prefixo {opc['prefixo']}" if opc["prefixo"] else "")
                            + f" — {opc['n_cartas']} carta(s)")
                st.dataframe(df.loc[ids, COLS[base]], column_config=CONFIG_COLS,
                             hide_index=True, width="stretch")
                if not novas and opc["transf_a_consultar"]:
                    st.caption("⚠️ Há carta com taxa de transferência a confirmar (não incluída nos valores).")
                b1, b2, _ = st.columns([1, 1, 2])
                b1.button("➕ Adicionar à proposta", type="primary", width="stretch",
                          on_click=adicionar_opcao, args=(ids, base, entrada_ofertada, False))
                b2.button("🔁 Usar só esta opção", width="stretch",
                          on_click=adicionar_opcao, args=(ids, base, entrada_ofertada, True),
                          help="Substitui as opções já adicionadas por esta.")
            if ss.get("msg_comp"):
                st.success(ss.msg_comp)

# =========================================================================== #
# ABA 2 — Proposta (opções adicionadas + PDF)
# =========================================================================== #
with aba_prop:
    titulo_sel = f"Opções da proposta ({len(ss.grupos)})"
    st.subheader(titulo_sel)
    if not ss.grupos:
        st.info("Adicione uma opção na aba 🧩 Composição de cartas.")
    else:
        st.caption("Cada opção sai em tabela própria no PDF. Desmarque \"Manter\" para retirar "
                   "uma carta da opção.")
        tirar: dict[int, set] = {}
        for k, g in enumerate(ss.grupos):
            ids, base_g = g["ids"], g["base"]
            cfg_sel = dict(CONFIG_COLS)
            cfg_sel["Manter"] = st.column_config.CheckboxColumn(
                "Manter", width="small", help="Desmarque para retirar da proposta")
            with st.container(border=True):
                h1, h2 = st.columns([4, 1])
                bloco = df_todas.loc[ids]
                cred = bloco["credito"].sum()
                if base_g == NOVAS:
                    ent = g["entrada"] or 0.0
                    resumo = f"entrada ofertada {brl(ent)} ({pct(ent / cred) if cred else '-'})"
                else:
                    resumo = f"entrada {brl(bloco['entrada'].sum())}"
                h1.markdown(f"**{titulo_grupo(k + 1, g)}** — {len(ids)} carta(s) • "
                            f"crédito {brl(cred)} • {resumo}")
                h2.button("🗑️ Remover opção", key=f"rm_g_{ss.versao}_{k}", width="stretch",
                          on_click=remover_grupo, args=(k,))
                ver = bloco[COLS[base_g]].copy().sort_values(["segmento", "credito"])
                ver.insert(0, "Manter", True)
                editado_sel = st.data_editor(
                    ver, key=f"sel_{ss.versao}_{k}_{hash(tuple(ver.index))}", hide_index=True,
                    width="stretch", column_config=cfg_sel,
                    disabled=[c for c in ver.columns if c != "Manter"],
                )
                fora = set(editado_sel.index[~editado_sel["Manter"].astype(bool)])
                if fora:
                    tirar[k] = fora
        if tirar:
            for k, fora in tirar.items():
                ss.grupos[k]["ids"] = [i for i in ss.grupos[k]["ids"] if i not in fora]
            ss.grupos = [g for g in ss.grupos if g["ids"]]
            _bump()
            st.rerun()
        st.button("🗑️ Limpar proposta", on_click=limpar_tudo, key="limpar_prop")

        st.subheader("Gerar proposta em PDF")
        tem_contempladas = any(g["base"] == CONTEMPLADAS for g in ss.grupos)
        with st.container(border=True):
            c1, c2, c3 = st.columns(3)
            cliente = c1.text_input("Nome do cliente")
            consultor = c2.text_input("Consultor / empresa", value=CONSULTOR_PADRAO)
            contato = c3.text_input("Contato (telefone / e-mail)", value=CONTATO_PADRAO)

            c5, c6, c7, c8 = st.columns([1.2, 1, 1, 1], vertical_alignment="bottom")
            validade = c5.number_input("Validade (dias)", min_value=1, max_value=30, value=2)
            mostrar_saldo = c6.checkbox("Saldo devedor", value=True,
                                        disabled=not tem_contempladas,
                                        help="Só se aplica às cartas contempladas.")
            mostrar_transf = c7.checkbox("Transferência", value=True,
                                         disabled=not tem_contempladas,
                                         help="Só se aplica às cartas contempladas.")
            mostrar_total = c8.checkbox("Linha de total", value=True)
            obs = st.text_area("Observações para o cliente (opcional)", height=80)

            referencia = " + ".join(n for sig in origem for n, _ in sig)
            dados_pdf = DadosProposta(
                cliente=cliente.strip(), consultor=consultor.strip() or "Dados e Decisões",
                contato=contato.strip(),
                mostrar_saldo=mostrar_saldo, mostrar_transferencia=mostrar_transf,
                mostrar_total=mostrar_total, validade_dias=int(validade), observacoes=obs,
                logo=LOGO, referencia=referencia,
            )
            try:
                pdf = gerar_pdf([(titulo_grupo(k, g), df_todas.loc[g["ids"]], g["entrada"])
                                 for k, g in enumerate(ss.grupos, start=1)], dados_pdf)
                slug = re.sub(r"[^\w\-]+", "_", cliente.strip(), flags=re.UNICODE).strip("_") or "cliente"
                st.download_button(
                    "📥 Baixar PDF da proposta", data=pdf, mime="application/pdf", type="primary",
                    file_name=f"Proposta_{slug}_{date.today():%Y-%m-%d}.pdf", width="stretch",
                )
            except Exception as e:
                st.error(f"Erro ao gerar o PDF: {e}")
