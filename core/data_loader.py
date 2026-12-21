"""
core/data_loader.py
データ読み込み統合レイヤー
- 個人信用: GitHub Releases 年別Parquet（主・複数年結合対応）→ 失敗時のみGoogle Sheetsフォールバック
- 機関空売り: Google Sheets
- 株価履歴: yfinance
"""
import datetime
import os
import re
from typing import Any, Optional, Tuple

import gspread
import pandas as pd
import streamlit as st
import yfinance as yf

from core.gcp_client import get_gspread_client
from core.margin_store import (
    download_year_parquet,
    empty_margin_df,
    normalize_margin_df,
)
from core.utils import clean_int, clean_ticker_code

JST = datetime.timezone(datetime.timedelta(hours=9))


def jst_today() -> datetime.date:
    return datetime.datetime.now(JST).date()


def get_secret_raw(key: str, default: Any = None) -> Any:
    """Streamlit Secrets優先・環境変数フォールバックで生値を取得"""
    try:
        if key in st.secrets:
            return st.secrets[key]
    except Exception:
        pass
    return os.environ.get(key, default)


def get_secret(key: str, default: str = "") -> str:
    val = get_secret_raw(key, default)
    return str(val).strip() if val is not None else default


@st.cache_resource
def get_cached_gspread_client() -> Optional[gspread.Client]:
    """認証クライアントをアプリプロセス内で再利用"""
    try:
        creds_raw = get_secret_raw("GCP_SERVICE_ACCOUNT_KEY")
        if not creds_raw:
            return None
        return get_gspread_client(creds_raw)
    except Exception as e:
        print(f"GCP認証エラー: {e}")
        return None


@st.cache_data(ttl=1800, show_spinner=False)
def _load_margin_parquet_fresh(year: int) -> pd.DataFrame:
    """当年（および1月中の前年大納会反映用）Parquetを取得（30分キャッシュ）"""
    return download_year_parquet(year)


@st.cache_data(ttl=86400, show_spinner=False)
def _load_margin_parquet_archive(year: int) -> pd.DataFrame:
    """確定済み過去年Parquetを取得（24時間キャッシュ）"""
    return download_year_parquet(year)


def _convert_sheets_values_to_margin_df(existing_data: list) -> pd.DataFrame:
    """バックアップ用スプレッドシート（8列）をParquet共通スキーマへ変換"""
    if not existing_data or len(existing_data) <= 1:
        return empty_margin_df()

    records = []
    for r in existing_data[1:]:
        if len(r) < 8:
            continue
        row_8 = (
            [r[0], r[1], r[3], r[4], r[5], r[6], r[7], r[8]]
            if (len(r) >= 9 and not str(r[2]).replace("-", "").isdigit())
            else r[:8]
        )
        d_str = str(row_8[0]).strip()
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", d_str):
            continue
        code = clean_ticker_code(row_8[1])
        if len(code) != 4:
            continue

        sell_tot = clean_int(row_8[2])
        sell_gen = clean_int(row_8[3])
        sell_std = clean_int(row_8[4])
        buy_tot = clean_int(row_8[5])
        buy_gen = clean_int(row_8[6])
        buy_std = clean_int(row_8[7])

        if sell_tot > 0 and sell_gen == 0 and sell_std == 0:
            sell_std = sell_tot
        if buy_tot > 0 and buy_gen == 0 and buy_std == 0:
            buy_std = buy_tot

        records.append({
            "date": d_str,
            "code": code,
            "sell_gen_shs": sell_gen,
            "sell_std_shs": sell_std,
            "buy_gen_shs": buy_gen,
            "buy_std_shs": buy_std,
            "sell_gen_val": pd.NA,
            "sell_std_val": pd.NA,
            "buy_gen_val": pd.NA,
            "buy_std_val": pd.NA,
        })

    return normalize_margin_df(pd.DataFrame(records))


@st.cache_data(ttl=300, show_spinner=False)
def _load_margin_sheets_all() -> pd.DataFrame:
    """障害時の自動フォールバック用（既存信用スプレッドシート読込）"""
    sheet_id = get_secret("SPREADSHEET_ID")
    client = get_cached_gspread_client()
    if not sheet_id or not client:
        return empty_margin_df()
    worksheet = client.open_by_key(sheet_id).sheet1
    return _convert_sheets_values_to_margin_df(worksheet.get_all_values())


def load_margin_for_ticker(clean_target: str, cutoff_str: str) -> Tuple[pd.DataFrame, str]:
    """
    指定銘柄の個人信用データを年別Parquetから必要年だけ結合・抽出して返す。
    前日差の正確な計算のため cutoff_str より15日前のルックバックを含める。
    戻り値: (df_margin_for_ticker, source_name)
    """
    code = clean_ticker_code(clean_target)
    try:
        cutoff_date = datetime.date.fromisoformat(cutoff_str)
    except ValueError:
        cutoff_date = jst_today() - datetime.timedelta(days=30)

    lookback_date = cutoff_date - datetime.timedelta(days=15)
    lookback_str = lookback_date.strftime("%Y-%m-%d")

    today = jst_today()
    start_year = lookback_date.year
    end_year = today.year

    slices = []
    loaded_any_parquet = False
    parquet_failed = False

    for year in range(start_year, end_year + 1):
        try:
            is_fresh_target = (year >= end_year) or (year == end_year - 1 and today.month == 1)
            df_y = _load_margin_parquet_fresh(year) if is_fresh_target else _load_margin_parquet_archive(year)
            if not df_y.empty:
                loaded_any_parquet = True
                mask = (df_y["code"] == code) & (df_y["date"] >= lookback_str)
                sub = df_y.loc[mask]
                if not sub.empty:
                    slices.append(sub.copy())
        except Exception as e:
            parquet_failed = True
            print(f"Parquet読み込み失敗 (year={year}): {e}")

    if loaded_any_parquet:
        if slices:
            combined = pd.concat(slices, ignore_index=True)
            combined = combined.sort_values(by="date", ascending=True).reset_index(drop=True)
            return combined, "parquet"
        return empty_margin_df(), "parquet"

    # Parquetを1年も読み込めなかった場合のみSheetsへ自動フォールバック
    if parquet_failed or not loaded_any_parquet:
        try:
            df_fb = _load_margin_sheets_all()
            if not df_fb.empty:
                mask = (df_fb["code"] == code) & (df_fb["date"] >= lookback_str)
                return df_fb.loc[mask].copy().sort_values(by="date", ascending=True), "sheets_fallback"
        except Exception as e:
            print(f"Sheetsフォールバック読み込み失敗: {e}")

    return empty_margin_df(), "empty"


@st.cache_data(ttl=300, show_spinner=False)
def _load_short_sheets_all() -> pd.DataFrame:
    """機関空売りスプレッドシート全体を読み込みキャッシュ"""
    try:
        sheet_id = get_secret("SHORT_SPREADSHEET_ID")
        client = get_cached_gspread_client()
        if not sheet_id or not client:
            return pd.DataFrame()
        worksheet = client.open_by_key(sheet_id).sheet1
        return pd.DataFrame(worksheet.get_all_records())
    except Exception as e:
        print(f"機関空売りSheets読み込みエラー: {e}")
        return pd.DataFrame()


def load_short_for_ticker(clean_target: str) -> pd.DataFrame:
    """指定銘柄の機関空売り履歴を全期間分抽出（キャリーオーバー・前日差精度確保のため）"""
    df_all = _load_short_sheets_all()
    if df_all.empty or "銘柄コード" not in df_all.columns:
        return pd.DataFrame()
    code = clean_ticker_code(clean_target)
    s_codes = df_all["銘柄コード"].map(clean_ticker_code)
    return df_all.loc[s_codes == code].copy()


@st.cache_data(ttl=3600, show_spinner=False)
def get_stock_prices(ticker_code: str) -> dict:
    """yfinanceから過去株価履歴（終値・前日比%・出来高）を取得"""
    clean_code = clean_ticker_code(ticker_code)
    prices = {}
    try:
        stock = yf.Ticker(f"{clean_code}.T")
        hist = stock.history(period="1y")
        if not hist.empty:
            hist = hist.sort_index(ascending=True)
            hist["Pct"] = hist["Close"].pct_change() * 100
            for dt, row in hist.iterrows():
                d_str = dt.strftime("%Y-%m-%d")
                prices[d_str] = {
                    "close": float(row["Close"]) if pd.notna(row["Close"]) else None,
                    "pct": float(row["Pct"]) if pd.notna(row["Pct"]) else 0.0,
                    "volume": int(row["Volume"]) if pd.notna(row["Volume"]) else 0,
                }
    except Exception:
        pass
    return prices
