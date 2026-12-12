"""
Leitura e limpeza das planilhas de cartas.

A pasta das planilhas tem dois tipos de arquivo:
- "Contempladas.xlsx": base única das cartas contempladas (várias administradoras,
  identificadas na coluna "Admin."). Lida por `ler_contempladas`.
- Qualquer outro .xlsx/.xlsm: cartas NOVAS de uma administradora. O nome do arquivo,
  sem a extensão, é o nome da administradora (ex.: "BB Consorcios.xlsx"). Todos esses
  arquivos são lidos por `ler_novas` e reunidos num único DataFrame, com a coluna
  "administradora" preenchida a partir do nome do arquivo.
Arquivos temporários do Excel ("~$...") e ocultos são ignorados.

Contempladas — formato atual (dez/2026):
`Código | Seg. | Admin. | Crédito | Entrada | % Entrada | Prazo | Parcela | S. Devedor | Transf.`
- Uma única Entrada / % Entrada, já com a comissão padrão. "% Entrada" vem em pontos
  percentuais (46,91) e é convertido para fração (0,4691).
- O Código identifica a carta; o prefixo dele (WB, CV, FG...) vai para "prefixo" e define
  quais cartas podem ser juntadas.
- TRANSFERENCIA mistura números e textos ("CONSULTAR"): só o número é guardado em
  "transferencia_valor"; ausente = "A confirmar" (função pdf_proposta.transferencia).

Cartas novas — formato da BB Consórcio Mais:
`Grupo | Prazo | Vagas | Seg. | Bem | Bem Ref. | Tx. Adm. | Fd. Res. | Seguro | Crédito |
 Parcela | Assembleia | Vencimento | Mín. Cont. | P. Futura`
- Não há Código: ele é montado como "Grupo-Bem" (ex.: "1615-610").
- Não há Entrada: a entrada (lance) é informada pelo usuário na composição.
- "Seg." traz códigos do grupo (MO, AU, IM-180...), traduzidos por SEGMENTOS_CODIGO.
- "Saldo devedor" = valor total do plano = Crédito × (1 + Tx. Adm. + Fd. Res.).
- Grupo 0 = grupo em formação (coluna "em_formacao").
- "FIXO" no Bem Ref. = grupo de lance fixo (coluna "lance_fixo").

O índice do DataFrame ("id") é interno e nunca exibido. Nas contempladas é o Código (ou
"Código|Administradora" se repetir); nas novas é "NOVA|Administradora|Código". Assim os
IDs das duas bases nunca colidem e cartas das duas podem ir juntas para a proposta.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import pandas as pd

EXTENSOES = {".xlsx", ".xlsm"}
ARQUIVO_CONTEMPLADAS = "CONTEMPLADAS"  # nome do arquivo (sem extensão, normalizado)

# Nome interno -> possíveis nomes na planilha (sem acento, maiúsculo)
COLUNAS = {
    "codigo": ["CODIGO", "COD", "COD."],
    "segmento": ["SEGMENTO", "SEG.", "SEG", "TIPO"],
    "administradora": ["ADMINISTRADORA", "ADMIN.", "ADMIN", "ADM", "ADM."],
    "credito": ["CREDITO", "VALOR DO CREDITO", "CARTA"],
    "entrada": ["ENTRADA", "VALOR DA ENTRADA"],
    "pct_entrada": ["% ENTRADA", "% DA ENTRADA", "PERCENTUAL DE ENTRADA"],
    "prazo": ["PRAZO", "PARCELAS RESTANTES"],
    "parcela": ["PARCELA", "VALOR DA PARCELA"],
    "saldo_devedor": ["SALDO DEVEDOR", "S. DEVEDOR", "S.DEVEDOR", "SALDO"],
    "transferencia": ["TRANSFERENCIA", "TRANSF.", "TRANSF", "TAXA DE TRANSFERENCIA"],
}
OBRIGATORIAS = ["codigo", "segmento", "administradora", "credito", "entrada", "prazo", "parcela"]

COLUNAS_NOVAS = {
    "grupo": ["GRUPO"],
    "prazo": ["PRAZO"],
    "segmento": ["SEG.", "SEG", "SEGMENTO"],
    "bem": ["BEM"],
    "bem_ref": ["BEM REF.", "BEM REF", "BEM REFERENCIA", "DESCRICAO"],
    "tx_adm": ["TX. ADM.", "TX ADM", "TAXA DE ADMINISTRACAO", "TX. ADM"],
    "fundo_reserva": ["FD. RES.", "FD RES", "FUNDO DE RESERVA", "FD. RES"],
    "credito": ["CREDITO", "VALOR DO CREDITO"],
    "parcela": ["PARCELA", "VALOR DA PARCELA"],
    "lance_min_pct": ["MIN. CONT.", "MIN CONT", "MIN. CONT", "MINIMO CONTEMPLACAO"],
    "parcela_futura": ["P. FUTURA", "P FUTURA", "PARCELA FUTURA"],
}
OBRIGATORIAS_NOVAS = ["grupo", "segmento", "credito", "prazo", "parcela"]

# Códigos de segmento dos grupos (planilhas de cartas novas)
SEGMENTOS_CODIGO = {
    "MO": "VEÍCULOS",
    "AU": "VEÍCULOS",
    "AI": "VEÍCULOS",
    "TC": "VEÍCULOS",
    "EE": "ELETROELETRÔNICOS",
    "IM-180": "IMÓVEIS",
    "IM-240": "IMÓVEIS",
}
SEGMENTOS_TEXTO = {"IMOVEIS": "IMÓVEIS", "VEICULOS": "VEÍCULOS",
                   "IMOVEL": "IMÓVEIS", "VEICULO": "VEÍCULOS",
                   "ELETROELETRONICOS": "ELETROELETRÔNICOS"}

ALIASES_ADMINISTRADORA = {
    "BB": "BANCO DO BRASIL",
    "ITAU": "ITAÚ",
    "TRADICAO": "TRADIÇÃO",
    "UNIAO CATARINENSE": "UNIÃO CATARINENSE",
    "TRIANGULO": "TRIÂNGULO",
    "UNSIFISA": "UNIFISA",
}


def _sem_acento(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto))
    return "".join(c for c in texto if not unicodedata.combining(c))


def _norm(texto) -> str:
    return re.sub(r"\s+", " ", _sem_acento(texto).strip().upper())


# --------------------------------------------------------------------------- #
# Localização dos arquivos
# --------------------------------------------------------------------------- #
def localizar_planilhas(pasta: str | Path) -> tuple[Path | None, list[Path]]:
    """Retorna (arquivo das contempladas ou None, [arquivos de cartas novas])."""
    pasta = Path(pasta).expanduser()
    if not pasta.is_dir():
        raise FileNotFoundError(f"Pasta não encontrada: {pasta}")
    contempladas, novas = None, []
    for p in sorted(pasta.iterdir(), key=lambda x: x.name.lower()):
        if not p.is_file() or p.suffix.lower() not in EXTENSOES:
            continue
        if p.name.startswith(("~$", ".")):  # temporário do Excel / oculto
            continue
        if _norm(p.stem) == ARQUIVO_CONTEMPLADAS:
            contempladas = p
        else:
            novas.append(p)
    return contempladas, novas


def administradora_do_arquivo(caminho: str | Path) -> str:
    """Nome da administradora a partir do nome do arquivo (sem extensão)."""
    nome = _norm(Path(caminho).stem)
    return ALIASES_ADMINISTRADORA.get(nome, nome)


# --------------------------------------------------------------------------- #
# Leitura e limpeza (comum)
# --------------------------------------------------------------------------- #
def _achar_linha_cabecalho(bruto: pd.DataFrame) -> int:
    for i in range(min(len(bruto), 20)):
        valores = {_norm(v) for v in bruto.iloc[i].tolist() if pd.notna(v)}
        if {"CREDITO", "PARCELA"} <= valores or {"CREDITO", "ADMINISTRADORA"} <= valores:
            return i
    raise ValueError(
        "Não encontrei o cabeçalho (linha com 'CRÉDITO' e 'PARCELA') nas 20 primeiras linhas."
    )


def _mapear_colunas(colunas, aliases: dict[str, list[str]],
                    obrigatorias: list[str]) -> dict[str, str]:
    norm_para_original = {}
    for c in colunas:
        if pd.notna(c):
            norm_para_original.setdefault(_norm(c), c)
    mapa = {}
    for interno, candidatos in aliases.items():
        for cand in candidatos:
            if cand in norm_para_original:
                mapa[norm_para_original[cand]] = interno
                break
    faltando = [c for c in obrigatorias if c not in mapa.values()]
    if faltando:
        raise ValueError(f"Colunas obrigatórias não encontradas na planilha: {faltando}")
    return mapa


def _ler_tabela(caminho, aliases: dict[str, list[str]],
                obrigatorias: list[str]) -> pd.DataFrame:
    """Lê a planilha, acha o cabeçalho e devolve só as colunas conhecidas, já renomeadas
    para os nomes internos (as que faltarem são criadas vazias)."""
    bruto = pd.read_excel(caminho, header=None, dtype=object, engine="openpyxl")
    linha_cab = _achar_linha_cabecalho(bruto)
    df = bruto.iloc[linha_cab + 1:].reset_index(drop=True)
    df.columns = bruto.iloc[linha_cab].tolist()
    mapa = _mapear_colunas(df.columns, aliases, obrigatorias)
    df = df[list(mapa.keys())].rename(columns=mapa)
    for interno in aliases:
        if interno not in df.columns:
            df[interno] = pd.NA
    return df


def _numero(serie: pd.Series) -> pd.Series:
    """Converte para número aceitando '1.234,56', 'R$ 1.234,56', '45%' etc."""
    if pd.api.types.is_numeric_dtype(serie):
        return serie.astype(float)

    def conv(v):
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return float("nan")
        if isinstance(v, (int, float)):
            return float(v)
        s = str(v).strip().replace("R$", "").replace(" ", "")
        pct = s.endswith("%")
        s = s.rstrip("%")
        if "," in s:
            s = s.replace(".", "").replace(",", ".")
        try:
            n = float(s)
        except ValueError:
            return float("nan")
        return n / 100 if pct else n

    return serie.map(conv).astype(float)


def _fracao(serie: pd.Series) -> pd.Series:
    """Percentuais em pontos (46,91) viram fração (0,4691). Textos com '%' já foram
    divididos em _numero; aqui trata os números puros, olhando a mediana da coluna."""
    if serie.notna().any() and serie.median(skipna=True) > 1.5:
        return serie / 100
    return serie


def _texto(serie: pd.Series) -> pd.Series:
    return serie.map(lambda v: _norm(v) if pd.notna(v) and str(v).strip() else pd.NA)


# --------------------------------------------------------------------------- #
# Cartas contempladas
# --------------------------------------------------------------------------- #
def ler_contempladas(caminho) -> pd.DataFrame:
    """Lê a base das cartas contempladas (caminho ou arquivo em memória)."""
    df = _ler_tabela(caminho, COLUNAS, OBRIGATORIAS)

    for col in ["codigo", "segmento", "administradora"]:
        df[col] = _texto(df[col])
    df["segmento"] = df["segmento"].replace(SEGMENTOS_TEXTO)
    df["administradora"] = df["administradora"].replace(ALIASES_ADMINISTRADORA)

    for col in ["credito", "entrada", "pct_entrada", "prazo", "parcela", "saldo_devedor"]:
        df[col] = _numero(df[col])

    # Transferência: só o número; textos como "CONSULTAR" viram NaN (= "A confirmar")
    df["transferencia_valor"] = _numero(df["transferencia"])
    df = df.drop(columns="transferencia")

    # Remove linhas sem carta (a planilha tem ~1.000 linhas só com "CONSULTAR")
    df = df[df["credito"].notna() & (df["credito"] > 0) & df["segmento"].notna()].copy()

    df["pct_entrada"] = _fracao(df["pct_entrada"])
    faltando = df["pct_entrada"].isna() & df["entrada"].notna()
    df.loc[faltando, "pct_entrada"] = df.loc[faltando, "entrada"] / df.loc[faltando, "credito"]

    df["prazo"] = df["prazo"].round().astype("Int64")
    df["administradora"] = df["administradora"].fillna("NÃO INFORMADA")
    # Prefixo do código (ex.: "WB" em "WB-201490"): define quais cartas podem ser juntadas
    df["prefixo"] = df["codigo"].str.extract(r"^([A-Z0-9]+)-", expand=False).fillna("")
    df["base"] = "contempladas"

    # ID interno (nunca exibido): o Código; se ele se repetir, "Código|Administradora".
    # Se ainda assim repetir (mesmo código na mesma administradora), ganha "#2", "#3"...
    # e a carta é marcada em "codigo_repetido" para o app avisar.
    df["codigo"] = df["codigo"].fillna("SEM CÓDIGO").astype(str)
    ids = df["codigo"].where(~df["codigo"].duplicated(keep=False),
                             df["codigo"] + "|" + df["administradora"])
    df["codigo_repetido"] = ids.duplicated(keep=False)
    ocorrencia = ids.groupby(ids).cumcount()
    ids = ids.where(ocorrencia == 0, ids + "#" + (ocorrencia + 1).astype(str))
    df.index = pd.Index(ids, name="id")
    return df.sort_values(["segmento", "credito"])


# --------------------------------------------------------------------------- #
# Cartas novas
# --------------------------------------------------------------------------- #
def ler_cartas_novas(caminho, administradora: str) -> pd.DataFrame:
    """Lê a planilha de cartas novas de UMA administradora."""
    df = _ler_tabela(caminho, COLUNAS_NOVAS, OBRIGATORIAS_NOVAS)

    seg = _texto(df["segmento"])
    df["segmento_grupo"] = seg  # código original (MO, AU, IM-180...)
    df["segmento"] = seg.map(lambda s: SEGMENTOS_CODIGO.get(s, SEGMENTOS_TEXTO.get(s, s))
                             if pd.notna(s) else pd.NA)
    df["bem_ref"] = df["bem_ref"].map(
        lambda v: re.sub(r"\s+", " ", str(v)).strip() if pd.notna(v) else "")

    for col in ["grupo", "bem", "prazo", "credito", "parcela", "tx_adm", "fundo_reserva",
                "lance_min_pct", "parcela_futura"]:
        df[col] = _numero(df[col])
    df = df[df["credito"].notna() & (df["credito"] > 0) & df["segmento"].notna()].copy()
    for col in ["tx_adm", "fundo_reserva", "lance_min_pct"]:
        df[col] = _fracao(df[col])

    def inteiro(v):
        return "" if pd.isna(v) else str(int(round(v)))

    df["codigo"] = [f"{inteiro(g)}-{inteiro(b)}".strip("-") or "SEM CÓDIGO"
                    for g, b in zip(df["grupo"], df["bem"])]
    df["grupo"] = df["grupo"].round().astype("Int64")
    df["prazo"] = df["prazo"].round().astype("Int64")
    df["administradora"] = administradora
    df["prefixo"] = ""  # novas: junção por administradora, sem prefixo
    # Grupo 0 = grupo em formação (sem assembleia nem lance mínimo); o app deixa escolher
    # se essas cartas entram na composição
    df["em_formacao"] = (df["grupo"] == 0).fillna(False).astype(bool)
    # Grupo de lance fixo ("FIXO" no Bem Ref., ex.: "LANCE LIVRE FIXO 20"): o "Mín. Cont."
    # é o próprio percentual fixo, não um lance mínimo; o app deixa escolher se entram
    df["lance_fixo"] = df["bem_ref"].map(lambda v: bool(re.search(r"\bFIXO\b", _norm(v))))
    df["base"] = "novas"
    # Entrada não vem da planilha: é o lance que o cliente oferta (informado no app)
    df["entrada"] = float("nan")
    df["pct_entrada"] = float("nan")
    df["transferencia_valor"] = float("nan")
    # Lance mínimo de referência (último contemplado), em R$
    df["lance_min"] = df["lance_min_pct"] * df["credito"]
    # Valor total do plano (= saldo devedor de uma cota nova)
    df["saldo_devedor"] = df["credito"] * (1 + df["tx_adm"].fillna(0)
                                           + df["fundo_reserva"].fillna(0))

    ids = "NOVA|" + administradora + "|" + df["codigo"]
    df["codigo_repetido"] = ids.duplicated(keep=False)
    ocorrencia = ids.groupby(ids).cumcount()
    ids = ids.where(ocorrencia == 0, ids + "#" + (ocorrencia + 1).astype(str))
    df.index = pd.Index(ids, name="id")
    return df.drop(columns="bem")


def ler_novas(caminhos) -> pd.DataFrame:
    """Lê e junta as planilhas de cartas novas; a administradora vem do nome do arquivo."""
    partes = [ler_cartas_novas(c, administradora_do_arquivo(c)) for c in caminhos]
    partes = [p for p in partes if not p.empty]
    if not partes:
        return pd.DataFrame()
    return pd.concat(partes).sort_values(["segmento", "credito"])
