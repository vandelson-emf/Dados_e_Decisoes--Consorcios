# Dashboard de Cartas Contempladas — Dados e Decisões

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
- O app carrega a planilha com a **data de criação mais recente** (Propriedades do arquivo > "Criado em").
  Atenção: copiar um arquivo antigo para a pasta cria uma "nova" data de criação; mover dentro do mesmo disco mantém a original.
  Planilhas antigas continuam disponíveis no seletor "Planilha".
- Quando uma planilha nova for salva na pasta, clique em **🔄 Verificar novas planilhas**.
- Filtre, marque as cartas (a seleção é mantida ao trocar os filtros), revise em
  "Cartas selecionadas", preencha os dados do cliente e clique em **📥 Baixar PDF da proposta**.

## Formato da planilha
Colunas esperadas (o cabeçalho é localizado automaticamente):
`Código | Seg. | Admin. | Crédito | Entrada | % Entrada | Prazo | Parcela | S. Devedor | Transf.`
- **Entrada** e **% Entrada** já vêm com a comissão padrão aplicada (uma única opção de entrada).
- **% Entrada** pode vir em pontos percentuais (46,91) — o app converte.
- **Código** identifica a carta em todo o app e no PDF (ex.: `WB-201490`); o prefixo antes do hífen (`WB`) é usado nas junções.
  Códigos repetidos em administradoras diferentes são tratados como cartas distintas. Se o mesmo código se repetir na mesma administradora, o app avisa na barra lateral.

## Aba "Composição de cartas"
Informe o segmento, o crédito desejado e a entrada disponível. O app lista cartas isoladas e
junções de até 4 cartas **da mesma administradora e do mesmo prefixo de código**, com:
- soma de crédito entre o valor desejado e o desejado + folga (padrão 10%);
- soma das entradas dentro da entrada disponível + folga de entrada (padrão 0%, ou seja, sem ultrapassar).
Clique numa opção para ver as cartas e use **➕ Adicionar à proposta**; o PDF é gerado na aba
**📄 Proposta (PDF)**. Para manter a busca rápida, em cada administradora+prefixo são combinadas
as 60 cartas com menor % de entrada.

## Arquivos
- `app.py` — interface (Streamlit)
- `composicao.py` — busca de cartas isoladas e junções
- `dados.py` — localização da planilha mais recente, leitura e limpeza
- `pdf_proposta.py` — geração do PDF
- `planilhas/` — pasta padrão das planilhas (os arquivos .xlsx não vão para o GitHub)
