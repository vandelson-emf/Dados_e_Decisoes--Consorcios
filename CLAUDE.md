# CLAUDE.md

Streamlit dashboard that finds single consórcio cards or combinations that fit a client's budget, from two kinds of Excel bases (**cartas contempladas**, already-awarded quotas, and **cartas novas**, new quotas from each administradora), and generates a PDF proposal. Brand: "Dados e Decisões".

**Language:** the UI, identifiers, comments, docstrings and commit messages are all in Brazilian Portuguese. Keep new code and user-facing text in Portuguese and match the existing naming style (`credito`, `entrada`, `lance_min`, `administradora`, …).

## Running

```
pip install -r requirements.txt      # a .venv/ exists in the project root
streamlit run app.py
```

- There are no tests, linter config or build step. To verify a change, run the app (or import the modules and call `ler_contempladas` / `ler_novas` / `compor_cartas` / `gerar_pdf` directly from a script, or drive `app.py` with `streamlit.testing.v1.AppTest`).
- Requires Streamlit ≥ 1.50: the code uses `width="stretch"` (not `use_container_width`), `st.segmented_control`, `st.dataframe(on_select=..., selection_mode=...)`, `st.container(border=True)` and `st.columns(vertical_alignment=...)`.
- `.env` (gitignored, optional) can set `PASTA_PLANILHAS` (spreadsheet folder, absolute or relative to `app.py`; default `planilhas`; the local one points to `dados/`), `CONSULTOR` and `CONTATO` (PDF defaults). There is no `.env.exemplo` in the repo.
- Optional `logo.png`/`.jpg`/`.jpeg` next to `app.py` appears in the PDF header.
- The spreadsheets contain client/quota data and must never be committed (`*.xlsx`/`*.xlsm` are gitignored). Local samples live in `dados/` (`Contempladas.xlsx`, `BB Consorcios.xlsx`). `*.txt` and `*.pdf` are gitignored too (e.g. the local `Prompt.txt`).

## Architecture

Four flat modules, no packages:

| File | Role |
|---|---|
| [app.py](app.py) | Streamlit UI: sidebar (data folder + loaded files), a row of metrics and 2 tabs (Composição, Proposta). Runs top-to-bottom on every rerun. |
| [dados.py](dados.py) | Splits the folder into the contempladas file and the new-card files, reads them and normalizes them into clean DataFrames. |
| [composicao.py](composicao.py) | Search for single cards / combinations matching a desired credit and maximum down payment. |
| [pdf_proposta.py](pdf_proposta.py) | ReportLab PDF generation (in memory → `bytes`), plus `brl()` / `pct()` / `transferencia()` formatters. |

### Data model ([dados.py](dados.py))
- `localizar_planilhas(pasta)` returns `(contempladas, [novas])`: **`Contempladas.xlsx`** (name matched case/accent-insensitively) is the contempladas base; **every other** `.xlsx`/`.xlsm` is a new-card base of one administradora, whose name is the file name without extension (`administradora_do_arquivo`, normalized + `ALIASES_ADMINISTRADORA`, e.g. `BB Consorcios.xlsx` → `BB CONSORCIOS`). There is no "most recent file" logic. `~$` temp files and hidden files are skipped. Raises `FileNotFoundError` if the folder doesn't exist.
- Both readers go through `_ler_tabela`: it detects the header row in the first 20 rows (a row containing `CREDITO` + `PARCELA`, or `CREDITO` + `ADMINISTRADORA`), matches column names after accent removal and uppercasing (`COLUNAS` / `COLUNAS_NOVAS` alias maps; `OBRIGATORIAS` / `OBRIGATORIAS_NOVAS` must be present), keeps only the known columns and creates missing optional ones empty. Rows without a positive credit or without a segment are dropped. Every row gets `base` = `"contempladas"` or `"novas"`.
- Percentages are stored as fractions (0.4691, not 46.91); `_fracao` divides by 100 when the column median is > 1.5. `_numero` parses Brazilian formats (`R$ 1.234,56`, `45%`).
- **Cards are identified by `codigo`**, always shown as-is; the Excel row number is not used anywhere. The DataFrame index (`id`) is an internal key that is never displayed: anything shown to the user must come from `df["codigo"]`, never from the index or from `ids`.

**Contempladas (`ler_contempladas`)**
- Format (since Dec/2026): `Código | Seg. | Admin. | Crédito | Entrada | % Entrada | Prazo | Parcela | S. Devedor | Transf.`. A **single** down payment (`Entrada`), already priced at the standard commission. Older `Entrada 3%/4%/5%` files are not supported. A missing `% Entrada` is computed as entrada / crédito.
- Columns: `codigo, prefixo, segmento, administradora, credito, entrada, pct_entrada, prazo (Int64), parcela, saldo_devedor, transferencia_valor (float), codigo_repetido, base`.
- `prefixo` is the part of the code before the hyphen (`WB`, `CV`, `FG`, `LM`, `CD`); it's treated as the supplier and defines which cards can be combined.
- `TRANSFERENCIA` mixes numbers and text such as "CONSULTAR". Only the number is kept in `transferencia_valor`; text becomes NaN. **A missing transfer fee must never be shown as R$ 0,00**: always format it with `pdf_proposta.transferencia(valores)` ("A confirmar", "R$ x" or "R$ x + a confirmar"). In the app it's precomputed as `transferencia_exib`.
- `id` is the Código, or `Código|Administradora` when the code repeats; if it still collides, `#2`, `#3`… are appended and the card is flagged in `codigo_repetido`.
- Administradora names are normalized via `ALIASES_ADMINISTRADORA` (missing → `NÃO INFORMADA`), and segments via `SEGMENTOS_TEXTO` to `IMÓVEIS` / `VEÍCULOS`.

**Cartas novas (`ler_cartas_novas` per file, `ler_novas` concatenates)**
- Format (BB Consórcio Mais): `Grupo | Prazo | Vagas | Seg. | Bem | Bem Ref. | Tx. Adm. | Fd. Res. | Seguro | Crédito | Parcela | Assembleia | Vencimento | Mín. Cont. | P. Futura`. Unmapped columns (Vagas, Seguro, Assembleia, Vencimento and the side legend table with no header) are ignored.
- No Código in the file: `codigo` = `"Grupo-Bem"` (e.g. `1615-610`). `id` = `NOVA|ADMINISTRADORA|codigo` (+ `#2`… and `codigo_repetido` on collision), so it never collides with contempladas IDs and both bases can be concatenated (`df_todas` in the app).
- `Seg.` holds group codes, mapped by `SEGMENTOS_CODIGO` (MO/AU/AI/TC → `VEÍCULOS`, EE → `ELETROELETRÔNICOS`, IM-180/IM-240 → `IMÓVEIS`); the original code stays in `segmento_grupo`.
- **No down payment in the file**: `entrada`, `pct_entrada` and `transferencia_valor` are NaN. The entrada is the lance the client offers, typed by the user in the Composição tab, and stored per option.
- Extra columns: `grupo (Int64), bem_ref, tx_adm, fundo_reserva, lance_min_pct` (from "Mín. Cont."), `lance_min` (= `lance_min_pct × credito`; the typed entrada must cover the sum of it in a composition), `parcela_futura`. `saldo_devedor` = total do plano = `credito × (1 + tx_adm + fundo_reserva)`. `prefixo` is `""`. The `Bem` column is only used to build the code and then dropped.
- `em_formacao` = `grupo == 0` (groups still being formed: no assembly date, "Mín. Cont." = 0). A toggle in the novas form ("Incluir grupos em formação", off by default) decides whether they enter the search; `buscar_composicoes` pops `incluir_formacao` from `params` and filters `_df` before calling `compor_cartas`.
- `lance_fixo` = "FIXO" as a word in `bem_ref` (e.g. "LANCE LIVRE FIXO 20", "SUST LANCE FIXO 20"): fixed-bid groups, whose "Mín. Cont." is the fixed bid % rather than a minimum, which skews the lance-mínimo rule. Same mechanism: toggle "Incluir grupos de lance fixo" (off by default), param `incluir_lance_fixo`. Both toggles show, in their help, how many cards of the selected segment they affect.

### Composition search (`composicao.compor_cartas`)
- Combinations only use cards from the **same administradora and the same non-empty `prefixo`**. Cards without a prefix appear only as single options, unless `combinar_sem_prefixo=True` (used for cartas novas: any cards of the same administradora and segment can be combined).
- `entrada_max=None` disables the down-payment ceiling. `coluna_entrada` is the per-card column summed against the ceiling (`"entrada"` by default). `entrada_fixa` replaces the sum of the cards' entradas as the option's `entrada`.
- **Cartas novas**: the app passes `entrada_max` = `entrada_fixa` = the value typed in "Entrada disponível" and `coluna_entrada="lance_min"`. So **the typed entrada must be ≥ the sum of the cards' lance mínimo** (× (1 + `folga_entrada`) when a tolerance is set), every option's `entrada` is the typed value and `pct_entrada` = entrada / crédito total. The lance mínimo doesn't enter `custo_credito`. "Acima da entrada" = sum of lance mínimo − typed entrada. Since the entrada is the same for every option, "Menor entrada total" only sorts through its tie-breakers, and "Menor % de entrada" favors options with more credit.
- Constraints: sum of credit in `[desejado, desejado × (1 + folga)]`; sum of `coluna_entrada` ≤ `entrada_max × (1 + folga_entrada)`. `folga_entrada` defaults to 0, so the ceiling is hard unless the user sets a tolerance. When it's > 0, the results show an "Acima da entrada" column.
- Performance guards: only the `pool=60` cards per group with the lowest `coluna_entrada` / crédito (lowest % entrada for contempladas, lowest % lance mínimo for novas; lowest custo/crédito when there is no ceiling) are combined; the recursion stops after `TETO=200_000` steps per group; at most `por_grupo=5` results are kept per group (heap; the app passes 50 for cartas novas, since each administradora is a single group); at most `limite=100` overall. The UI caps `max_cartas` at 4.
- `CRITERIOS` maps the UI labels to sort keys (same list for both bases). Lower is better, with ties broken by % entrada, then number of cards, then parcela.
- Returns one row per option (`opcao` numbered from 1), with `administradora`, `prefixo`, `codigos` (the cards' codes), `ids` (tuple of card IDs) and aggregated metrics: `n_cartas, credito, entrada, pct_entrada, parcela, prazo` (text, `"60"` or `"50 a 60"`), `saldo_devedor, transferencia, transf_a_consultar, custo_total, custo_credito` (= (entrada + saldo + transferência) / crédito; NaN entries count as 0, so for novas it's total do plano / crédito) and `lance_min` (summed when present).

### App flow ([app.py](app.py))
- **Sidebar**: the data folder (`resolver_pasta`: relative paths are resolved from `app.py`'s folder), a "🔄 Recarregar planilhas" button (clears `st.cache_data`), the list of loaded files with card counts, read errors per file (shown instead of crashing) and a warning listing repeated codes (`codigo_repetido`, both bases). There are no sidebar filters and no card-browsing tab. If neither base loads, the app shows an info message and `st.stop()`s.
- **Metrics row**: number of contempladas, number of novas, options in the proposal, total credit in the proposal.
- **🧩 Composição de cartas**: an `st.segmented_control` (`key="base_c"`, only the bases that loaded) chooses **Cartas Contempladas** or **Cartas Novas**. Then segment, optional administradoras and a form with **the same fields and sort criteria for both bases**: Crédito desejado, Entrada disponível, Crédito a mais aceito (default 10%), Entrada a mais aceita (default 0%), Máx. de cartas (1–4, default 3), Ordenar por; plus the two toggles for novas. Both crédito and entrada must be > 0. For novas, "Entrada disponível" is the client's lance. Clicking a result row shows its cards, with "➕ Adicionar à proposta" and "🔁 Usar só esta opção" (replaces all options). `adicionar_opcao` won't add an option with the same cards and entrada twice; its feedback goes to `ss.msg_comp`.
- **📄 Proposta (PDF)**: each option in a bordered container with a summary, "🗑️ Remover opção" and a `st.data_editor` with a "Manter" checkbox (unchecking removes the card; an option left empty disappears); "🗑️ Limpar proposta"; then the PDF form (cliente, consultor, contato, validade in days (default 2), checkboxes for saldo devedor / transferência (disabled when no option is contempladas) and total row, observações) and the download button. The PDF is regenerated on every rerun; its footer references the loaded file names.

### App state
`st.session_state` holds:
- `grupos`: a list of options added from the Composição tab, each a dict `{"ids": [...], "base": "contempladas"|"novas", "entrada": float|None}` (`entrada` = offered lance, novas only). Each becomes its own table in the PDF. There is no loose selection. On every rerun, IDs that no longer exist are dropped and empty options removed.
- `versao`: a counter bumped by `_bump()` whenever `grupos` changes programmatically. It's part of every `st.data_editor` key (and of the remove buttons' keys), so that stale checkbox state from the widget is discarded.
- `origem`: signature `(((name, mtime)…) contempladas, ((name, mtime)…) novas)` of the loaded files. When it changes, `grupos` and `comp_params` are reset, because card values may differ.
- `comp_params` / `ent_ofertada`: `{base: …}` with the last search parameters (a tuple of pairs) and offered entrada.
- `msg_comp`: last feedback message from adding an option; cleared on a new search.
- `_<key>`: mirrors of the Composição widget values (see `_restaurar` below).

Things to keep in mind when editing the UI:
- The keys of the data editors also include `hash(tuple(visible index))`, so a checkbox can't "migrate" to another card. Keep this pattern for any new editable table. The results `st.dataframe` key includes `hash((base, origem, params))` for the same reason (a stale row selection).
- After changing `ss.grupos` from a button or callback, call `_bump()`. Inside the main flow, follow it with `st.rerun()`.
- Display columns differ per base: `COLS[base]` (one shared `CONFIG_COLS`). For novas, the total do plano (`saldo_devedor`) is **not shown** anywhere (results, card tables, PDF); it's only used by the "Menor custo total / crédito" criterion. Transfer columns don't apply to novas. In the novas results table, `lance_min` sits right before the entrada informada, for comparison.
- Streamlit discards a keyed widget's value when it stops being rendered (e.g. the segment/administradora selectors of the other base, or the novas-only toggles). So every Composição widget is wrapped with `_restaurar(key, valid_options, padrao=default)` before and `_guardar(key)` after: the choice is mirrored in `ss["_<key>"]` and restored on return; the first value comes from `padrao`. Segment, administradoras and the form fields have per-base keys (`seg_c_<base>`, `adm_c_<base>`, `ent_c_<base>`, …); the two toggles exist only for novas and use fixed keys (`incluir_formacao`, `incluir_lance_fixo`). Such widgets must not get `value=`/`index=` (setting both triggers a Streamlit warning, and a changing `value` changes the widget's identity).
- **Tab labels must stay constant.** If the text of `st.tabs` changes between reruns, Streamlit jumps back to the first tab.
- Caching: `carregar_contempladas` / `carregar_novas(caminho, mtime)` use the mtime as part of the cache key (new-card files are cached one by one and concatenated in the app; `ler_novas` is not used by the app). `buscar_composicoes(_df, origem_, params)` keeps `_df` out of the hash, so `origem_` = `(base, file signature)` identifies the data, and `params` must be a hashable tuple of pairs.

### PDF ([pdf_proposta.py](pdf_proposta.py))
- ReportLab was chosen over FPDF to avoid latin-1 encoding errors with accents. Don't switch libraries.
- The layout is A4 landscape. `gerar_pdf` accepts either one DataFrame or a list of `(title, DataFrame[, entrada_ofertada])` tuples, one table per group (kept together with its title), each with an optional "Total" row when it has more than one card. The first column is always the card's Código. Option titles come from `titulo_grupo` in the app ("Opção k — ADMINISTRADORA", plus "(cartas novas)").
- Columns are chosen per group from its `base` column: contempladas (entrada, % do crédito, saldo devedor and transferência, the last two optional) or novas (bem de referência, tx. adm., lance mín. ref.; no total do plano), with an "Entrada (lance) ofertada" line under the table and an explanatory note at the end. The title is "Proposta de Cartas Contempladas" or, if any group is novas, "Proposta de Cartas de Consórcio".
- Options are passed through the `DadosProposta` dataclass (cliente, consultor, contato, column toggles, validade, observações, logo, referência). Currency is formatted with `brl()` (`R$ 1.234,56`), percentages with `pct()`.

## Conventions
- `from __future__ import annotations` at the top of every module, and type hints on public functions.
- `# type: ignore` is used sparingly to silence Pylance warnings on pandas/Streamlit calls. That's acceptable here.
- Commit messages are short and in Portuguese (e.g. "Definir 5% como entrada padrão").
