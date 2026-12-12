# Dashboard de Cartas de Consórcio — Dados e Decisões

Encontra cartas de consórcio isoladas ou junções de cartas que atendem ao crédito e à entrada de
um cliente, a partir das planilhas de **cartas contempladas** e de **cartas novas** de cada
administradora, e gera a proposta em PDF.

## Instalação (uma vez)
```
pip install -r requirements.txt
```
Requer Python 3.10+ e Streamlit 1.50 ou mais recente.

## Configuração (opcional)
1. Crie um arquivo `.env` ao lado do `app.py` com as variáveis que quiser:
   ```
   PASTA_PLANILHAS=../Planilhas
   CONSULTOR=Dados e Decisões
   CONTATO=(00) 00000-0000
   ```
   - `PASTA_PLANILHAS`: pasta com as planilhas, com caminho completo ou relativo à pasta do
     `app.py`. Padrão: `planilhas`. Também dá para digitar a pasta direto na barra lateral do app.
   - `CONSULTOR` e `CONTATO`: valores que já vêm preenchidos no formulário do PDF.
2. Coloque um `logo.png` (ou `.jpg`) ao lado do `app.py` para ele sair no cabeçalho do PDF.

## Uso
```
streamlit run app.py
```
- Na pasta das planilhas:
  - **`Contempladas.xlsx`** é a base das cartas contempladas;
  - **cada um dos demais arquivos** `.xlsx`/`.xlsm` é a base de cartas novas de uma
    administradora, e o nome do arquivo (sem a extensão) é o nome da administradora
    (ex.: `BB Consorcios.xlsx`). Todas as bases de cartas novas são reunidas numa só.
- A barra lateral mostra os arquivos carregados e quantas cartas cada um tem. Um arquivo que não
  puder ser lido aparece com o erro, sem derrubar o app.
- Quando uma planilha for atualizada na pasta, clique em **🔄 Recarregar planilhas**. Se algum
  arquivo mudou, as opções já adicionadas à proposta são descartadas (os valores podem ter mudado).

## Formato das planilhas
O cabeçalho é localizado automaticamente nas 20 primeiras linhas, e os nomes das colunas são
reconhecidos sem diferenciar acentos e maiúsculas.

**Contempladas.xlsx**
`Código | Seg. | Admin. | Crédito | Entrada | % Entrada | Prazo | Parcela | S. Devedor | Transf.`
- **Entrada** e **% Entrada** já vêm com a comissão padrão aplicada (uma única opção de entrada).
- **% Entrada** pode vir em pontos percentuais (46,91): o app converte.
- **Código** identifica a carta em todo o app e no PDF (ex.: `WB-201490`); o prefixo antes do
  hífen (`WB`) é usado nas junções. Códigos repetidos em administradoras diferentes são tratados
  como cartas distintas. Se o mesmo código se repetir na mesma administradora, o app avisa na barra
  lateral.
- **Transf.** pode ter textos como "CONSULTAR": nesses casos a transferência aparece como
  **"A confirmar"** (nunca como R$ 0,00).

**Cartas novas** (ex.: BB Consórcio Mais)
`Grupo | Prazo | Vagas | Seg. | Bem | Bem Ref. | Tx. Adm. | Fd. Res. | Seguro | Crédito | Parcela | Assembleia | Vencimento | Mín. Cont. | P. Futura`
- O código da carta é montado como **Grupo-Bem** (ex.: `1615-610`).
- **Seg.**: MO, AU, AI e TC = Veículos; EE = Eletroeletrônicos; IM-180 e IM-240 = Imóveis.
- Não há coluna de entrada: a **entrada (lance) ofertada pelo cliente** é informada na composição.
- **Lance mín.** = Mín. Cont. × Crédito. Na composição, a entrada informada precisa ser igual ou
  maior que a soma dos lances mínimos das cartas.
- **Grupo 0** = grupo em formação. A opção "Incluir grupos em formação" (desligada por padrão)
  define se essas cartas entram na busca.
- **"FIXO" no Bem Ref.** (ex.: `LANCE LIVRE FIXO 20`) = grupo de lance fixo, em que o Mín. Cont. é
  o percentual do lance fixo. A opção "Incluir grupos de lance fixo" (desligada por padrão) define
  se essas cartas entram na busca.
- O valor total do plano (crédito + taxa de administração + fundo de reserva) não é exibido; ele é
  usado só no critério "Menor custo total / crédito".

## Aba "🧩 Composição de cartas"
Escolha a base (**Cartas Contempladas** ou **Cartas Novas**) e o segmento, filtre administradoras
se quiser e informe o crédito desejado e a entrada disponível. Os campos são os mesmos nas duas
bases:

| Campo | Padrão | O que faz |
|---|---|---|
| Crédito a mais aceito (%) | 10% | Aceita somas de crédito entre o desejado e esse % acima. |
| Entrada a mais aceita (%) | 0% | Tolerância sobre a entrada (0% = não ultrapassa). |
| Máx. de cartas na junção | 3 | De 1 a 4 cartas por opção. |
| Ordenar por | Menor % de entrada | Também: menor entrada total, menor custo total / crédito, menor parcela total, menos cartas. |

- **Cartas Contempladas**: o app lista cartas isoladas e junções **da mesma administradora e do
  mesmo prefixo de código**, com a soma das entradas dentro da entrada disponível (+ tolerância).
- **Cartas Novas**: a entrada disponível é o lance que o cliente vai ofertar e vale como entrada de
  todas as opções. O app lista cartas isoladas e junções **da mesma administradora** (e do mesmo
  segmento) cuja **soma dos lances mínimos seja igual ou menor que a entrada informada**
  (+ tolerância). Na tabela de resultados, o lance mínimo fica ao lado da entrada para comparar.

Clique numa opção para ver as cartas e use **➕ Adicionar à proposta** (ou **🔁 Usar só esta opção**,
que substitui as opções já adicionadas). Cada opção sai em tabela própria no PDF, e dá para
misturar opções de contempladas e de cartas novas na mesma proposta. As escolhas de cada base
ficam guardadas ao alternar entre elas.

Para manter a busca rápida, em cada grupo são combinadas no máximo 60 cartas e são mostradas no
máximo 100 opções.

## Aba "📄 Proposta (PDF)"
- Cada opção adicionada aparece com seu crédito e entrada. Desmarque **Manter** para retirar uma
  carta, use **🗑️ Remover opção** para tirar a opção inteira ou **🗑️ Limpar proposta** para
  recomeçar.
- Preencha cliente, consultor, contato, validade (padrão 2 dias) e observações, escolha se o PDF
  mostra saldo devedor, transferência (só contempladas) e a linha de total, e clique em
  **📥 Baixar PDF da proposta**.
- O PDF sai em A4 paisagem, com uma tabela por opção. Nas cartas novas, a entrada (lance) ofertada
  aparece abaixo da tabela, junto com uma nota explicando que a contemplação depende de sorteio ou
  lance.

## Arquivos
- `app.py`: interface (Streamlit)
- `composicao.py`: busca de cartas isoladas e junções
- `dados.py`: localização das planilhas, leitura e limpeza
- `pdf_proposta.py`: geração do PDF
- `planilhas/`: pasta padrão das planilhas (os arquivos `.xlsx`/`.xlsm` não vão para o GitHub)
