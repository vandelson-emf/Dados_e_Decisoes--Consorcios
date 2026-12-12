"""
Geração do PDF de proposta com as cartas selecionadas.

Usa ReportLab, que trata acentos (ç, ã, é...) sem os erros de codificação
("UnicodeEncodeError: 'latin-1' codec...") comuns com a FPDF, e gera o PDF
em memória, pronto para o botão de download do Streamlit.

Cada opção sai em tabela própria. As colunas dependem da base das cartas (coluna "base"):
contempladas (entrada, saldo devedor, transferência) ou novas (grupo/bem, taxa de
administração e lance mínimo de referência). Nas cartas novas a
entrada é o lance ofertado pelo cliente, informado por opção, e sai abaixo da tabela.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (Image, KeepTogether, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

AZUL = colors.HexColor("#0B3C5D")
AZUL_CLARO = colors.HexColor("#E8EEF4")
CINZA = colors.HexColor("#5F6B76")


def brl(v) -> str:
    if v is None or pd.isna(v):
        return "-"
    s = f"{float(v):,.2f}"
    return "R$ " + s.replace(",", "X").replace(".", ",").replace("X", ".")


def pct(v) -> str:
    if v is None or pd.isna(v):
        return "-"
    return f"{float(v) * 100:.1f}%".replace(".", ",")


def transferencia(valores) -> str:
    """Texto da transferência de uma carta ou da soma de várias. Valor ausente nunca vira
    R$ 0,00 (o cliente poderia achar que não há custo): sai "A confirmar"."""
    v = pd.Series(valores, dtype=float)
    if v.isna().all():
        return "A confirmar"
    return brl(v.sum()) + (" + a confirmar" if v.isna().any() else "")


@dataclass
class DadosProposta:
    cliente: str = ""
    consultor: str = "Dados e Decisões"
    contato: str = ""
    mostrar_saldo: bool = True
    mostrar_transferencia: bool = True
    mostrar_total: bool = True
    validade_dias: int = 2
    observacoes: str = ""
    logo: Path | None = None
    referencia: str = ""  # nome/data da planilha de origem


def _rodape(canvas, doc, texto):
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(CINZA)
    w, _ = doc.pagesize
    canvas.drawString(doc.leftMargin, 8 * mm, texto)
    canvas.drawRightString(w - doc.rightMargin, 8 * mm, f"Página {doc.page}")
    canvas.restoreState()


# (título da opção, cartas da opção) ou (título, cartas, entrada ofertada — cartas novas)
Grupo = tuple[str, pd.DataFrame] | tuple[str, pd.DataFrame, float | None]


def _eh_nova(g: pd.DataFrame) -> bool:
    return "base" in g and bool((g["base"] == "novas").all())


def gerar_pdf(cartas: pd.DataFrame | list[Grupo], p: DadosProposta) -> bytes:
    """Gera o PDF. 'cartas' pode ser um DataFrame (uma tabela única) ou uma lista de
    (título, DataFrame[, entrada ofertada]), uma por opção — cada opção sai em tabela
    própria, com seu total."""
    if isinstance(cartas, pd.DataFrame):
        brutos = [("", cartas)]
    else:
        brutos = list(cartas)
    grupos = [(g[0], g[1], g[2] if len(g) > 2 else None) for g in brutos if not g[1].empty]
    if not grupos:
        raise ValueError("Nenhuma carta selecionada.")
    tem_novas = any(_eh_nova(g) for _, g, _ in grupos)
    nome_doc = ("Proposta de Cartas Contempladas" if not tem_novas
                else "Proposta de Cartas de Consórcio")

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=landscape(A4),
        leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=15 * mm,
        title=f"{nome_doc} - {p.cliente or 'cliente'}",
        author=p.consultor,
    )
    est = getSampleStyleSheet()
    s_titulo = ParagraphStyle("t", parent=est["Title"], textColor=AZUL, fontSize=18,
                              alignment=0, spaceAfter=2)
    s_sub = ParagraphStyle("s", parent=est["Normal"], textColor=CINZA, fontSize=9)
    s_txt = ParagraphStyle("x", parent=est["Normal"], fontSize=9, leading=12)
    s_grupo = ParagraphStyle("g", parent=est["Heading3"], textColor=AZUL, fontSize=11,
                             fontName="Helvetica-Bold",
                             spaceBefore=0, spaceAfter=3)
    s_cel = ParagraphStyle("c", parent=est["Normal"], fontSize=7.5, leading=9)
    s_cab = ParagraphStyle("h", parent=s_cel, textColor=colors.white, fontName="Helvetica-Bold")
    s_cab_r = ParagraphStyle("hr", parent=s_cab, alignment=TA_RIGHT)

    hoje = date.today()
    validade = hoje + timedelta(days=p.validade_dias)
    els = []

    # ---- Cabeçalho
    titulo = [Paragraph(nome_doc, s_titulo),
              Paragraph(f"Emitida em {hoje:%d/%m/%Y} &nbsp;•&nbsp; "
                        f"Válida até {validade:%d/%m/%Y}, sujeita à disponibilidade", s_sub)]
    if p.logo and Path(p.logo).is_file():
        img = Image(str(p.logo))
        prop = img.imageWidth / img.imageHeight
        img.drawHeight = 16 * mm
        img.drawWidth = 16 * mm * prop
        cab = Table([[titulo, img]], colWidths=[None, img.drawWidth + 2 * mm])
        cab.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                 ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
        els.append(cab)
    else:
        els.extend(titulo)
    els.append(Spacer(1, 4 * mm))

    n_cartas = len(set().union(*(set(g.index) for _, g, _ in grupos)))
    info = []
    if p.cliente:
        info.append(f"<b>Cliente:</b> {p.cliente}")
    info.append(f"<b>Consultor:</b> {p.consultor}" + (f" &nbsp;|&nbsp; {p.contato}" if p.contato else ""))
    if len(grupos) > 1:
        info.append(f"<b>Opções apresentadas:</b> {len(grupos)} &nbsp;|&nbsp; "
                    f"<b>Cartas:</b> {n_cartas}")
    else:
        info.append(f"<b>Cartas apresentadas:</b> {n_cartas}")
    for linha in info:
        els.append(Paragraph(linha, s_txt))
    els.append(Spacer(1, 4 * mm))

    # ---- Colunas (dependem da base: contempladas ou novas)
    col_contempladas = [("Código", "codigo", 17, "c"),
                        ("Segmento", "segmento", 20, "l"),
                        ("Administradora", "administradora", 32, "l"),
                        ("Crédito", "credito", 26, "r"),
                        ("Entrada", "entrada", 26, "r"), ("% do crédito", "pct_entrada", 16, "r"),
                        ("Prazo", "prazo", 13, "r"), ("Parcela", "parcela", 22, "r")]
    if p.mostrar_saldo:
        col_contempladas.append(("Saldo devedor", "saldo_devedor", 26, "r"))
    if p.mostrar_transferencia:
        col_contempladas.append(("Transferência", "transferencia", 22, "r"))

    col_novas = [("Código", "codigo", 15, "c"),
                 ("Segmento", "segmento", 22, "l"),
                 ("Administradora", "administradora", 26, "l"),
                 ("Bem de referência", "bem_ref", 38, "l"),
                 ("Crédito", "credito", 24, "r"),
                 ("Prazo", "prazo", 12, "r"), ("Parcela", "parcela", 20, "r"),
                 ("Tx. adm.", "tx_adm", 13, "r"),
                 ("Lance mín. ref.", "lance_min_pct", 16, "r")]

    SOMAVEIS = ("credito", "entrada", "parcela", "saldo_devedor")

    def celula(chave, linha):
        if chave == "transferencia":
            return transferencia([linha.get("transferencia_valor")])
        v = linha.get(chave)
        if chave in ("pct_entrada", "tx_adm", "lance_min_pct"):
            return pct(v)
        if chave == "prazo":
            return "-" if pd.isna(v) else f"{int(v)}x"
        if chave in SOMAVEIS:
            return brl(v)
        return "" if v is None or (not isinstance(v, str) and pd.isna(v)) else str(v)

    def montar_tabela(cartas_g: pd.DataFrame) -> Table:
        colunas = col_novas if _eh_nova(cartas_g) else col_contempladas
        soma = sum(c[2] for c in colunas)
        larguras = [doc.width * c[2] / soma for c in colunas]
        dados = [[Paragraph(c[0], s_cab_r if c[3] == "r" else s_cab) for c in colunas]]
        ordenadas = cartas_g.sort_values(["segmento", "credito"])
        for _, linha in ordenadas.iterrows():
            dados.append([Paragraph(celula(c[1], linha), s_cel) if c[1] == "bem_ref"
                          else celula(c[1], linha) for c in colunas])

        estilo = [
            ("BACKGROUND", (0, 0), (-1, 0), AZUL),
            ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 1), (-1, -1), 7.5),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, AZUL_CLARO]),
            ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9D3DD")),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]
        for j, c in enumerate(colunas):
            if c[3] == "r":
                estilo.append(("ALIGN", (j, 1), (j, -1), "RIGHT"))
            elif c[3] == "c":
                estilo.append(("ALIGN", (j, 1), (j, -1), "CENTER"))

        if p.mostrar_total and len(ordenadas) > 1:
            total = ["Total"] + [""] * (len(colunas) - 1)
            for j, c in enumerate(colunas):
                if c[1] in SOMAVEIS:
                    total[j] = brl(ordenadas[c[1]].sum())
                elif c[1] == "transferencia":
                    total[j] = transferencia(ordenadas["transferencia_valor"])
                elif c[1] == "pct_entrada":
                    total[j] = pct(ordenadas["entrada"].sum() / ordenadas["credito"].sum())
            dados.append(total)
            estilo += [("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                       ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#D5DFEA")),
                       ("LINEABOVE", (0, -1), (-1, -1), 0.8, AZUL)]

        tabela = Table(dados, colWidths=larguras, repeatRows=1)
        tabela.setStyle(TableStyle(estilo))
        return tabela

    # ---- Uma tabela por opção
    for titulo_g, cartas_g, entrada_g in grupos:
        bloco = []
        if titulo_g:
            bloco.append(Paragraph(titulo_g, s_grupo))
        bloco.append(montar_tabela(cartas_g))
        if _eh_nova(cartas_g) and entrada_g is not None:
            cred = cartas_g["credito"].sum()
            bloco.append(Spacer(1, 1.5 * mm))
            bloco.append(Paragraph(
                f"<b>Entrada (lance) ofertada:</b> {brl(entrada_g)} "
                f"({pct(entrada_g / cred) if cred else '-'} do crédito)", s_txt))
        els.append(KeepTogether(bloco))  # título não fica sozinho no fim da página
        els.append(Spacer(1, 6 * mm))

    tem_total = p.mostrar_total and any(len(g) > 1 for _, g, _ in grupos)

    # ---- Observações
    notas = []
    if p.observacoes.strip():
        notas.append(Paragraph("<b>Observações:</b> " + p.observacoes.strip().replace("\n", "<br/>"), s_txt))
    if tem_total:
        notas.append(Paragraph(
            "A linha <b>Total</b> soma os valores das cartas " +
            ("de cada opção" if len(grupos) > 1 else "apresentadas") +
            " (útil em caso de junção de cartas).", s_sub))
    if tem_novas:
        notas.append(Paragraph(
            "<b>Cartas novas</b> (ainda não contempladas): a contemplação depende de sorteio ou "
            "lance nas assembleias do grupo. O <b>lance mínimo de referência</b> é o percentual "
            "do último lance contemplado e não garante a contemplação.", s_sub))
    notas.append(Spacer(1, 2 * mm))
    notas.append(Paragraph(
        "Valores sujeitos a confirmação junto à administradora e à disponibilidade da carta no "
        "momento do fechamento. Parcelas e saldo devedor podem sofrer reajuste conforme o índice "
        "do grupo. Esta proposta não constitui reserva da carta.", s_sub))
    els.append(KeepTogether(notas))

    rodape = f"{p.consultor}" + (f" • {p.contato}" if p.contato else "")
    if p.referencia:
        rodape += f" • Base: {p.referencia}"
    doc.build(els, onFirstPage=lambda c, d: _rodape(c, d, rodape),
              onLaterPages=lambda c, d: _rodape(c, d, rodape))
    return buf.getvalue()
