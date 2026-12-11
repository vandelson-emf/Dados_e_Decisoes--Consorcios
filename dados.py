"""
Leitura e limpeza das planilhas de cartas contempladas.

Correções em relação à versão anterior:
- A "planilha mais recente" é escolhida pela DATA DE CRIAÇÃO do arquivo (propriedade
  "Criado em" do Windows), e não pela ordem alfabética do nome nem pela data de
  modificação (que muda quando você apenas abre e salva um arquivo antigo).
- Arquivos temporários do Excel ("~$...") e arquivos que não são planilhas são ignorados.
- O cabeçalho é localizado automaticamente, mesmo que existam linhas de título acima dele.
- Linhas vazias (que só têm "CONSULTAR" na coluna TRANSFERENCIA) são removidas.
- A coluna TRANSFERENCIA mistura números e textos: ela é separada em valor numérico +
  texto, o que evita o erro do Streamlit/pyarrow ao exibir colunas de tipo misto.
- Nomes de administradoras são padronizados (espaços extras, "BB" x "BANCO DO BRASIL").

Formato atual (dez/2026): uma única coluna de Entrada / % Entrada, já com a comissão
padrão aplicada (antes havia colunas para 3%, 4% e 5%). O "% Entrada" vem em pontos
percentuais (46,91) e é convertido para fração (0,4691). O Código identifica a carta;
o prefixo dele (WB, CV, FG...) é guardado em "prefixo" e usado nas junções.

A carta é identificada pelo Código, e não pelo nº da linha do Excel. O Código aparece
sempre como está na planilha; o índice do DataFrame ("id", interno, nunca exibido) é o
próprio Código ou, se ele se repetir (em administradoras distintas), "Código|Administradora".
"""
from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd

EXTENSOES = {".xlsx", ".xlsm"}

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
# Localização da planilha mais recente
# --------------------------------------------------------------------------- #
def data_criacao(p: Path) -> tuple[datetime, bool]:
    """Data de criação do arquivo no sistema operacional ("Criado em" nas
    Propriedades do Windows). Retorna (data, True) quando o sistema informa a
    criação, ou (data de modificação, False) quando não informa (alguns Linux).

    Obs.: a data de criação gravada DENTRO do Excel não é usada porque fica igual
    em todas as cópias feitas a partir do mesmo modelo."""
    st_ = p.stat()
    nascimento = getattr(st_, "st_birthtime", None)  # Windows (Python 3.12+) e macOS
    if nascimento:
        return datetime.fromtimestamp(nascimento), True
    if os.name == "nt":  # Windows com Python antigo: st_ctime é a criação
        return datetime.fromtimestamp(st_.st_ctime), True
    return datetime.fromtimestamp(st_.st_mtime), False


@dataclass
class ArquivoPlanilha:
    caminho: Path
    criado: datetime
    criado_real: bool  # False = sistema não informa criação; usada a modificação
    modificado: datetime

    @property
    def nome(self) -> str:
        return self.caminho.name

    @property
    def rotulo(self) -> str:
        tipo = "criada" if self.criado_real else "modificada"
        return f"{self.nome}  ({tipo} em {self.criado:%d/%m/%Y %H:%M})"


def listar_planilhas(pasta: str | Path) -> list[ArquivoPlanilha]:
    """Lista as planilhas da pasta, da criada mais recentemente para a mais antiga."""
    pasta = Path(pasta).expanduser()
    if not pasta.is_dir():
        raise FileNotFoundError(f"Pasta não encontrada: {pasta}")
    arquivos = []
    for p in pasta.iterdir():
        if not p.is_file() or p.suffix.lower() not in EXTENSOES:
            continue
        if p.name.startswith(("~$", ".")):  # temporário do Excel / oculto
            continue
        criado, real = data_criacao(p)
        arquivos.append(ArquivoPlanilha(p, criado, real,
                                        datetime.fromtimestamp(p.stat().st_mtime)))
    # Desempate pela modificação, caso duas tenham sido criadas no mesmo instante
    arquivos.sort(key=lambda a: (a.criado, a.modificado), reverse=True)
    return arquivos


# --------------------------------------------------------------------------- #
# Leitura e limpeza
# --------------------------------------------------------------------------- #
def _achar_linha_cabecalho(bruto: pd.DataFrame) -> int:
    for i in range(min(len(bruto), 20)):
        valores = {_norm(v) for v in bruto.iloc[i].tolist() if pd.notna(v)}
        if {"CREDITO", "PARCELA"} <= valores or {"CREDITO", "ADMINISTRADORA"} <= valores:
            return i
    raise ValueError(
        "Não encontrei o cabeçalho (linha com 'CRÉDITO' e 'PARCELA') nas 20 primeiras linhas."
    )


def _mapear_colunas(colunas) -> dict[str, str]:
    norm_para_original = {}
    for c in colunas:
        if pd.notna(c):
            norm_para_original.setdefault(_norm(c), c)
    mapa = {}
    for interno, candidatos in COLUNAS.items():
        for cand in candidatos:
            if cand in norm_para_original:
                mapa[norm_para_original[cand]] = interno
                break
    faltando = [c for c in OBRIGATORIAS if c not in mapa.values()]
    if faltando:
        raise ValueError(f"Colunas obrigatórias não encontradas na planilha: {faltando}")
    return mapa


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


def ler_planilha(caminho) -> pd.DataFrame:
    """Aceita um caminho ou um arquivo em memória (upload)."""
    bruto = pd.read_excel(caminho, header=None, dtype=object, engine="openpyxl")
    linha_cab = _achar_linha_cabecalho(bruto)
    df = bruto.iloc[linha_cab + 1 :].reset_index(drop=True)
    df.columns = bruto.iloc[linha_cab].tolist()

    mapa = _mapear_colunas(df.columns)
    df = df[list(mapa.keys())].rename(columns=mapa)

    # Garante que todas as colunas existam
    for interno in COLUNAS:
        if interno not in df.columns:
            df[interno] = pd.NA

    # Textos
    for col in ["codigo", "segmento", "administradora"]:
        df[col] = df[col].map(lambda v: _norm(v) if pd.notna(v) and str(v).strip() else pd.NA)
    df["segmento"] = df["segmento"].replace({"IMOVEIS": "IMÓVEIS", "VEICULOS": "VEÍCULOS",
                                              "IMOVEL": "IMÓVEIS", "VEICULO": "VEÍCULOS"})
    df["administradora"] = df["administradora"].replace(ALIASES_ADMINISTRADORA)

    # Números
    for col in ["credito", "entrada", "pct_entrada", "prazo", "parcela", "saldo_devedor"]:
        df[col] = _numero(df[col])

    # Transferência: número quando houver, senão o texto (ex.: "CONSULTAR")
    transf_txt = df["transferencia"].astype("string").str.strip()
    df["transferencia_valor"] = _numero(df["transferencia"])
    df["transferencia_texto"] = transf_txt.where(df["transferencia_valor"].isna(), pd.NA)
    df["transferencia_texto"] = df["transferencia_texto"].str.capitalize().fillna("A consultar")
    df = df.drop(columns="transferencia")

    # Remove linhas sem carta (a planilha tem ~1.000 linhas só com "CONSULTAR")
    df = df[df["credito"].notna() & (df["credito"] > 0) & df["segmento"].notna()]

    # % de entrada: a planilha traz em pontos percentuais (46,91); o app usa fração (0,4691).
    # Textos com "%" já foram divididos por 100 em _numero; aqui trata os números puros.
    if df["pct_entrada"].median(skipna=True) > 1.5:
        df["pct_entrada"] = df["pct_entrada"] / 100
    faltando = df["pct_entrada"].isna() & df["entrada"].notna()
    df.loc[faltando, "pct_entrada"] = df.loc[faltando, "entrada"] / df.loc[faltando, "credito"]

    df["prazo"] = df["prazo"].round().astype("Int64")
    df["administradora"] = df["administradora"].fillna("NÃO INFORMADA")
    # Prefixo do código (ex.: "WB" em "WB-201490"): define quais cartas podem ser juntadas
    df["prefixo"] = df["codigo"].str.extract(r"^([A-Z0-9]+)-", expand=False).fillna("")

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
