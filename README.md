# Dashboard de Cartas de Consórcio — Dados e Decisões

## Instalação (uma vez)
```
pip install -r requirements.txt
```

## Configuração
1. Copie `.env.exemplo` para `.env` e informe em `PASTA_PLANILHAS` o caminho da pasta com as planilhas — completo ou relativo à pasta do `app.py` (ex.: `../Planilhas`).
   (Também dá para digitar a pasta direto na barra lateral do app.)
2. Opcional: coloque um `logo.png` ao lado do `app.py` para ele sair no cabeçalho do PDF.

## Uso
```
streamlit run app.py
```
- Na pasta das planilhas:
  - **`Contempladas.xlsx`** é a base das cartas contempladas;
  - **cada um dos demais arquivos** `.xlsx` é a base de cartas novas de uma administradora, e o
    nome do arquivo (sem a extensão) é o nome da administradora (ex.: `BB Consorcios.xlsx`).
    Todas as bases de cartas novas são reunidas numa só.
- Quando uma planilha for atualizada na pasta, clique em **🔄 Recarregar planilhas**.
- Na aba **🧩 Composição de cartas**, escolha **Cartas Contempladas** ou **Cartas Novas**, busque as
  opções e adicione as escolhidas à proposta. Na aba **📄 Proposta (PDF)**, revise as opções, preencha
  os dados do cliente e clique em **📥 Baixar PDF da proposta**.

## Formato das planilhas
O cabeçalho é localizado automaticamente.

**Contempladas.xlsx**
`Código | Seg. | Admin. | Crédito | Entrada | % Entrada | Prazo | Parcela | S. Devedor | Transf.`
- **Entrada** e **% Entrada** já vêm com a comissão padrão aplicada (uma única opção de entrada).
- **% Entrada** pode vir em pontos percentuais (46,91) — o app converte.
- **Código** identifica a carta em todo o app e no PDF (ex.: `WB-201490`); o prefixo antes do hífen (`WB`) é usado nas junções.
  Códigos repetidos em administradoras diferentes são tratados como cartas distintas. Se o mesmo código se repetir na mesma administradora, o app avisa na barra lateral.

**Cartas novas** (ex.: BB Consórcio Mais)
`Grupo | Prazo | Vagas | Seg. | Bem | Bem Ref. | Tx. Adm. | Fd. Res. | Seguro | Crédito | Parcela | Assembleia | Vencimento | Mín. Cont. | P. Futura`
- O código da carta é montado como **Grupo-Bem** (ex.: `1615-610`).
- **Grupo 0** = grupo em formação. Na composição, a opção "Incluir grupos em formação" (desligada
  por padrão) define se essas cartas entram na busca.
- **"FIXO" no Bem Ref.** (ex.: `LANCE LIVRE FIXO 20`) = grupo de lance fixo, em que o Mín. Cont. é o
  percentual do lance fixo. A opção "Incluir grupos de lance fixo" (desligada por padrão) define se
  essas cartas entram na busca.
- **Seg.**: MO, AU, AI e TC = Veículos; EE = Eletroeletrônicos; IM-180 e IM-240 = Imóveis.
- Não há coluna de entrada: a **entrada (lance) ofertada pelo cliente** é informada na composição.
- **Lance mín.** = Mín. Cont. × Crédito. Na composição, a entrada informada precisa ser igual ou maior que a soma dos lances mínimos das cartas.

## Aba "Composição de cartas"
Escolha a base, o segmento e informe o crédito desejado.
- **Cartas Contempladas**: informe a entrada disponível. O app lista cartas isoladas e junções de até
  4 cartas **da mesma administradora e do mesmo prefixo de código**, com soma de crédito entre o valor
  desejado e o desejado + folga (padrão 10%) e soma das entradas dentro da entrada disponível + folga
  de entrada (padrão 0%, ou seja, sem ultrapassar).
- **Cartas Novas**: mesmos campos e critérios. A entrada disponível é o lance que o cliente vai
  ofertar e vale como entrada de cada opção. O app lista cartas isoladas e junções de cartas **da
  mesma administradora** (e do mesmo segmento) cuja soma de crédito cubra o valor desejado e cuja
  **soma dos lances mínimos seja igual ou menor que a entrada informada** (+ folga de entrada, se houver).

Clique numa opção para ver as cartas e use **➕ Adicionar à proposta**; cada opção sai em tabela própria
no PDF. Para manter a busca rápida, em cada grupo são combinadas no máximo 60 cartas.

## Arquivos
- `app.py` — interface (Streamlit)
- `composicao.py` — busca de cartas isoladas e junções
- `dados.py` — localização das planilhas, leitura e limpeza
- `pdf_proposta.py` — geração do PDF
- `planilhas/` — pasta padrão das planilhas (os arquivos .xlsx não vão para o GitHub)
