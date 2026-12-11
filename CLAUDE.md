# CLAUDE.md

Streamlit dashboard for browsing **cartas contempladas** (already-awarded consórcio quotas) from Excel spreadsheets, finding single cards or combinations that fit a client's budget, and generating a PDF proposal. Brand: "Dados e Decisões".

**Language:** the UI, identifiers, comments, docstrings and commit messages are all in Brazilian Portuguese. Keep new code and user-facing text in Portuguese and match the existing naming style (`credito`, `entrada_5`, `administradora`, …).

## Running

```
pip install -r requirements.txt      # a .venv/ exists in the project root
streamlit run app.py
```

- There are no tests, linter config or build step. To verify a change, run the app (or import the modules and call `ler_planilha` / `compor_cartas` / `gerar_pdf` directly from a script).
- Requires Streamlit ≥ 1.50: the code uses `width="stretch"` (not `use_container_width`), `st.dataframe(on_select=..., selection_mode=...)` and `st.container(border=True)`.
- `.env` (gitignored, optional) can set `PASTA_PLANILHAS` (spreadsheet folder, absolute or relative to `app.py`; default `planilhas`), `CONSULTOR` and `CONTATO` (PDF defaults). The README mentions a `.env.exemplo`, but the repo doesn't have one.
- Optional `logo.png`/`.jpg`/`.jpeg` next to `app.py` appears in the PDF header.
- The spreadsheets contain client/quota data and must never be committed (`*.xlsx`/`*.xlsm` are gitignored). Local samples live in `dados/`.

## Architecture

Four flat modules, no packages:

| File | Role |
|---|---|
| [app.py](app.py) | Streamlit UI: sidebar (data source + filters) and 3 tabs. Runs top-to-bottom on every rerun. |
| [dados.py](dados.py) | Finds spreadsheets in a folder, reads them and normalizes them into a clean DataFrame. |
| [composicao.py](composicao.py) | Search for single cards / combinations matching a desired credit and maximum down payment. |
| [pdf_proposta.py](pdf_proposta.py) | ReportLab PDF generation (in memory → `bytes`), plus `brl()` / `pct()` formatters. |

### Data model (`dados.ler_planilha`)
- **The most recent spreadsheet is picked by the file's OS creation date** (`st_birthtime`, or `st_ctime` on Windows), *not* by name or mtime. This is deliberate; see the module docstring. `~$` temp files and hidden files are skipped.
- The header row is detected automatically in the first 20 rows. Column names are matched after accent removal and uppercasing, via the `COLUNAS` alias map; `OBRIGATORIAS` must be present.
- Internal columns: `codigo, segmento, administradora, credito, entrada_{3,4,5}, pct_entrada_{3,4,5}, prazo (Int64), parcela, saldo_devedor, transferencia_valor (float), transferencia_texto, Linha`.
- `TRANSFERENCIA` mixes numbers and text such as "CONSULTAR". It's split into `transferencia_valor` + `transferencia_texto` because mixed types break pyarrow/Streamlit. NaN `transferencia_valor` means "a consultar".
- **Card ID = `Linha` = the row number in the original Excel file.** It's also the DataFrame index (`id`). IDs are only stable within one file.
- Percentages are fractions (0.05, not 5). `_numero` parses Brazilian formats (`R$ 1.234,56`, `45%`).
- Administradora names are normalized via `ALIASES_ADMINISTRADORA`, and segments to `IMÓVEIS` / `VEÍCULOS`.

### Composition search (`composicao.compor_cartas`)
- Combinations only use cards from the **same administradora and the same non-empty código**. Cards without a code appear only as single options.
- Constraints: sum of credit in `[desejado, desejado × (1 + folga)]`; sum of `entrada_{op}` ≤ `entrada_max`.
- Performance guards: only the `pool=60` cards with the lowest % entrada per group are combined, the recursion stops after `TETO=200_000` steps per group, at most `por_grupo=5` results are kept per group (heap), and at most `limite=100` overall. The UI caps `max_cartas` at 4.
- `CRITERIOS` maps the UI labels to sort keys. Lower is better, with ties broken by % entrada, then number of cards, then parcela.
- Returns one row per option, with `ids` (tuple of card IDs) and aggregated metrics (`custo_credito` = (entrada + saldo + transferência) / crédito).

### App state ([app.py](app.py))
`st.session_state` holds:
- `sel`: a set of selected card IDs.
- `grupos`: a list of ID lists, one per option added from the Composição tab. Each becomes its own table in the PDF. Selected IDs that aren't in any group form the "Outras cartas selecionadas" block (`grupos_proposta()`).
- `versao`: a counter bumped by `_bump()` whenever the selection changes programmatically. It's part of every `st.data_editor` key, so that stale checkbox state from the widget is discarded.
- `origem`: the loaded file's name. When it changes, `sel` and `grupos` are reset, because IDs are row numbers of a different file.

Things to keep in mind when editing the UI:
- The keys of the data editors also include `hash(tuple(visible index))`, so a checkbox can't "migrate" to another card when filters or sorting change. Keep this pattern for any new editable table.
- After changing `ss.sel` or `ss.grupos` from a button or callback, call `_bump()`. Inside the main flow, follow it with `st.rerun()`.
- The selection in the "Cartas disponíveis" tab preserves selected cards outside the current filter: `(sel - visible) | checked`.
- **Tab labels must stay constant.** If the text of `st.tabs` changes between reruns, Streamlit jumps back to the first tab.
- Caching: `carregar_arquivo(caminho, mtime)` uses the mtime as part of the cache key. `buscar_composicoes(_df, origem_, params)` keeps `_df` out of the hash, so `origem_` identifies the data, and `params` must be a hashable tuple of pairs. The "🔄 Verificar novas planilhas" button clears `st.cache_data`.
- The sidebar filters only apply to the "📋 Cartas disponíveis" tab. The Composição tab has its own inputs in an `st.form`.
- The default down-payment option is **5%** (`index=2` in the sidebar radio). The PDF defaults to whatever option is chosen in the sidebar.

### PDF ([pdf_proposta.py](pdf_proposta.py))
- ReportLab was chosen over FPDF to avoid latin-1 encoding errors with accents. Don't switch libraries.
- The layout is A4 landscape. `gerar_pdf` accepts either one DataFrame or a list of `(title, DataFrame)` pairs, one table per group, each with an optional "Total" row. The "Nº" column is the spreadsheet `Linha`.
- Options are passed through the `DadosProposta` dataclass. Currency is formatted with `brl()` (`R$ 1.234,56`).

## Conventions
- `from __future__ import annotations` at the top of every module, and type hints on public functions.
- `# type: ignore` is used sparingly to silence Pylance warnings on pandas/Streamlit calls (see recent commits). That's acceptable here.
- Commit messages are short and in Portuguese (e.g. "Definir 5% como entrada padrão").
