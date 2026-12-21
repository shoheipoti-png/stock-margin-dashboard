# stock-margin-dashboard Architecture

## 1. Directory Layers
- `app.py`: Streamlit entry point (routes normal dashboard / `tv_panel` mode).
- `core/`: Shared domain logic and I/O (zero UI rendering).
  - `config.py`: Constants (zero Streamlit dependency for batch safety).
  - `utils.py`: Ticker normalization and numeric helpers.
  - `gcp_client.py`: Centralized GCP service account auth & safe sheet overwrite.
  - `margin_parser.py`: JPX `_mtall.pdf` parser (right-edge `x1` calibration & cross-page pairing).
  - `margin_store.py`: Yearly Parquet schema, GitHub Releases download/merge/save.
  - `yahoo_scraper.py`: Single-request Yahoo! Finance quote/PTS/fundamentals scraper.
  - `data_loader.py`: Secrets lookup, multi-year Parquet loader (Sheets fallback), short data, yfinance prices.
  - `analytics.py`: Supply/demand model (6 avg acquisition prices, unrealized P&L%, lookback diffs).
- `jobs/`: Batch scripts run by GitHub Actions (`requirements-batch.txt`).
  - `update_margin.py`: Single-pass PDF fetch -> yearly Parquet + backup CSV export.
  - `backup_margin_sheets.py`: Reads backup CSV and safely overwrites margin Google Sheet.
  - `update_short.py`: Institutional short-selling XLS updater (Google Sheet).
- `views/`: Streamlit presentation modules.
  - `chart_view.py`: Plotly combined chart (price, volume, margin, short, margin ratio, avg cost).
  - `table_view.py`: Compact HTML supply/demand table (4-line credit cell with avg cost & P&L%).
  - `tv_panel_view.py`: Compact panel view for TradingView iframe embedding.
  - `watchlist_manager.py`: Google Sheet persisted watchlist sidebar UI.

## 2. Margin Parquet Schema (GitHub Releases tag: `margin-data`)
Files: `margin_YYYY.parquet` (zstd compression).
Columns:
- `date` (string, `YYYY-MM-DD`, application base date)
- `code` (string, 4-char uppercase ticker)
- `sell_gen_shs`, `sell_std_shs`, `buy_gen_shs`, `buy_std_shs` (`int64`)
- `sell_gen_val`, `sell_std_val`, `buy_gen_val`, `buy_std_val` (`Int64`, nullable JPY)

Totals and 6 average unit prices are never stored; they are computed in `core/analytics.py`.

## 3. Required Secrets
- GitHub Actions: `GCP_SERVICE_ACCOUNT_KEY`, `SPREADSHEET_ID`, `SHORT_SPREADSHEET_ID`
- Streamlit Cloud: `GCP_SERVICE_ACCOUNT_KEY`, `SPREADSHEET_ID`, `SHORT_SPREADSHEET_ID`, `WATCHLIST_SPREADSHEET_ID`, `TV_LAYOUT_ID`

## 4. Guardrails
- Keep `core/config.py`, `core/utils.py`, `core/gcp_client.py`, `core/margin_parser.py`, `core/margin_store.py` free of `streamlit` imports.
- Do not commit Parquet binaries to Git history; always publish to Release tag `margin-data`.
- Do not use `worksheet.clear()` before `worksheet.update()`; use `safe_overwrite_worksheet()`.
