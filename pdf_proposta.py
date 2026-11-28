"""
Geração do PDF de proposta com as cartas selecionadas.

Usa ReportLab, que trata acentos (ç, ã, é...) sem os erros de codificação
("UnicodeEncodeError: 'latin-1' codec...") comuns com a FPDF, e gera o PDF
em memória, pronto para o botão de download do Streamlit.
"""
from __future__ import annotations

from dataclasses import dataclass, field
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


@dataclass
class DadosProposta:
    cliente: str = ""
    consultor: str = "Dados e Decisões"
    contato: str = ""
    opcoes_entrada: list[int] = field(default_factory=lambda: [3])  # 3, 4 e/ou 5
    mostrar_codigo: bool = False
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


def gerar_pdf(cartas: pd.DataFrame, p: DadosProposta) -> bytes:
    if cartas.empty:
        raise ValueError("Nenhuma carta selecionada.")

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=landscape(A4),
        leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=15 * mm,
        title=f"Proposta de cartas contempladas - {p.cliente or 'cliente'}",
        author=p.consultor,
    )
    est = getSampleStyleSheet()
    s_titulo = ParagraphStyle("t", parent=est["Title"], textColor=AZUL, fontSize=18,
                              alignment=0, spaceAfter=2)
    s_sub = ParagraphStyle("s", parent=est["Normal"], textColor=CINZA, fontSize=9)
    s_txt = ParagraphStyle("x", parent=est["Normal"], fontSize=9, leading=12)
    s_cel = ParagraphStyle("c", parent=est["Normal"], fontSize=7.5, leading=9)
    s_cab = ParagraphStyle("h", parent=s_cel, textColor=colors.white, fontName="Helvetica-Bold")
    s_cab_r = ParagraphStyle("hr", parent=s_cab, alignment=TA_RIGHT)

    hoje = date.today()
    validade = hoje + timedelta(days=p.validade_dias)
    els = []

    # ---- Cabeçalho
    titulo = [Paragraph("Proposta de Cartas Contempladas", s_titulo),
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

    info = []
    if p.cliente:
        info.append(f"<b>Cliente:</b> {p.cliente}")
    info.append(f"<b>Consultor:</b> {p.consultor}" + (f" &nbsp;|&nbsp; {p.contato}" if p.contato else ""))
    info.append(f"<b>Cartas apresentadas:</b> {len(cartas)}")
    for linha in info:
        els.append(Paragraph(linha, s_txt))
    els.append(Spacer(1, 4 * mm))

    # ---- Tabela
    larga = len(p.opcoes_entrada) > 1 or p.mostrar_codigo
    colunas = [("Nº", "n", 9, "c")]
    if p.mostrar_codigo:
        colunas.append(("Cód", "codigo", 12, "c"))
    colunas += [("Segmento", "segmento", 20, "l"), ("Administradora", "administradora", 32, "l"),
                ("Crédito", "credito", 26, "r")]
    for n in sorted(p.opcoes_entrada):
        if len(p.opcoes_entrada) == 1:
            colunas += [("Entrada", f"entrada_{n}", 26, "r"), ("% do crédito", f"pct_entrada_{n}", 16, "r")]
        else:
            colunas += [(f"Entrada {n}%", f"entrada_{n}", 26, "r"), ("% créd", f"pct_entrada_{n}", 15, "r")]
    colunas += [("Prazo", "prazo", 13, "r"), ("Parcela", "parcela", 22, "r")]
    if p.mostrar_saldo:
        colunas.append(("Saldo devedor", "saldo_devedor", 26, "r"))
    if p.mostrar_transferencia:
        colunas.append(("Transf." if larga else "Transferência", "transferencia", 22, "r"))

    largura_util = doc.width
    soma = sum(c[2] for c in colunas)
    larguras = [largura_util * c[2] / soma for c in colunas]

    def celula(chave, linha, i):
        if chave == "n":  # nº da linha na planilha base (identifica a cota)
            return str(int(linha["Linha"]))
        if chave == "transferencia":
            v = linha.get("transferencia_valor")
            return brl(v) if pd.notna(v) else str(linha.get("transferencia_texto") or "A consultar")
        v = linha.get(chave)
        if chave.startswith("pct_"):
            return pct(v)
        if chave == "prazo":
            return "-" if pd.isna(v) else f"{int(v)}x"
        if chave in ("credito", "parcela", "saldo_devedor") or chave.startswith("entrada_"):
            return brl(v)
        return "" if v is None or (not isinstance(v, str) and pd.isna(v)) else str(v)

    dados = [[Paragraph(c[0], s_cab_r if c[3] == "r" else s_cab) for c in colunas]]
    ordenadas = cartas.sort_values(["segmento", "credito"])
    for i, (_, linha) in enumerate(ordenadas.iterrows(), start=1):
        dados.append([celula(c[1], linha, i) for c in colunas])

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

    if p.mostrar_total and len(cartas) > 1:
        total = ["Total"] + [""] * (len(colunas) - 1)
        for j, c in enumerate(colunas):
            if c[1] in ("credito", "parcela", "saldo_devedor") or c[1].startswith("entrada_"):
                total[j] = brl(ordenadas[c[1]].sum())
            elif c[1] == "transferencia":
                vals = ordenadas["transferencia_valor"]
                total[j] = brl(vals.sum()) + ("*" if vals.isna().any() else "")
            elif c[1].startswith("pct_entrada_"):
                n = c[1].rsplit("_", 1)[1]
                total[j] = pct(ordenadas[f"entrada_{n}"].sum() / ordenadas["credito"].sum())
        dados.append(total)
        estilo += [("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                   ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#D5DFEA")),
                   ("LINEABOVE", (0, -1), (-1, -1), 0.8, AZUL)]

    tabela = Table(dados, colWidths=larguras, repeatRows=1)
    tabela.setStyle(TableStyle(estilo))
    els.append(tabela)
    els.append(Spacer(1, 5 * mm))

    # ---- Observações
    notas = []
    if p.observacoes.strip():
        notas.append(Paragraph("<b>Observações:</b> " + p.observacoes.strip().replace("\n", "<br/>"), s_txt))
    if p.mostrar_total and len(cartas) > 1:
        notas.append(Paragraph("A linha <b>Total</b> soma os valores das cartas apresentadas "
                               "(útil em caso de junção de cartas).", s_sub))
        if p.mostrar_transferencia and ordenadas["transferencia_valor"].isna().any():
            notas.append(Paragraph("* O total de transferência não inclui as cartas com taxa a consultar.", s_sub))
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
