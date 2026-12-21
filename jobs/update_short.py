"""
jobs/update_short.py
JPX 機関投資家空売りデータ更新（既存Sheets運用・タイムアウト＆安全書込対応版）
"""
import datetime
import io
import os
import re
import urllib.parse
from typing import Optional

import pandas as pd
import requests
from bs4 import BeautifulSoup

from core.config import (
    DEFAULT_HTTP_HEADERS,
    ETF_EXCLUDE_KEYWORDS,
    HTTP_TIMEOUT_SEC,
    JPX_SHORT_URL,
)
from core.gcp_client import get_gspread_client, safe_overwrite_worksheet
from core.utils import clean_int, clean_ticker_code


def get_latest_short_xls_url() -> Optional[str]:
    """JPXの空売り公表ページから最新のShort_Positions.xlsのURLを取得"""
    res = requests.get(JPX_SHORT_URL, headers=DEFAULT_HTTP_HEADERS, timeout=HTTP_TIMEOUT_SEC)
    res.raise_for_status()
    res.encoding = res.apparent_encoding
    soup = BeautifulSoup(res.text, "html.parser")

    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "short_positions.xls" in href.lower():
            return urllib.parse.urljoin(JPX_SHORT_URL, href)
    return None


def clean_float(val) -> float:
    if pd.isna(val):
        return 0.0
    s = str(val).replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return 0.0


def format_date(val) -> str:
    if pd.isna(val):
        return ""
    if isinstance(val, (datetime.datetime, datetime.date)):
        return val.strftime("%Y-%m-%d")
    s = str(val).strip()
    match = re.search(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", s)
    if match:
        return f"{match.group(1)}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
    return s


def main():
    print("=== 機関投資家空売りデータ更新を開始 ===")
    sheet_id = os.environ.get("SHORT_SPREADSHEET_ID")
    if not sheet_id:
        raise ValueError("SHORT_SPREADSHEET_ID が設定されていません。")

    xls_url = get_latest_short_xls_url()
    if not xls_url:
        raise ValueError("エラー: 最新の空売りXLSファイルが見つかりませんでした。")
    print(f"対象XLS URL: {xls_url}")

    res = requests.get(xls_url, headers=DEFAULT_HTTP_HEADERS, timeout=30)
    res.raise_for_status()
    raw_df = pd.read_excel(io.BytesIO(res.content), engine="xlrd")

    disclosure_date = format_date(raw_df.iloc[3, 2]) or datetime.date.today().strftime("%Y-%m-%d")
    print(f"公表年月日: {disclosure_date}")

    data_df = raw_df.iloc[7:].copy()
    parsed_rows = []
    for _, row in data_df.iterrows():
        code = clean_ticker_code(row.iloc[2])
        if not code or not re.match(r"^[0-9A-Za-z]{4}$", code):
            continue

        name = str(row.iloc[3]).replace("\n", " ").strip() if pd.notna(row.iloc[3]) else ""
        if code != "1570" and any(k in name for k in ETF_EXCLUDE_KEYWORDS):
            continue

        calc_date = format_date(row.iloc[1])
        institution = str(row.iloc[5]).replace("\n", " ").strip() if pd.notna(row.iloc[5]) else ""
        ratio = clean_float(row.iloc[10])
        shares = clean_int(row.iloc[11])
        prev_calc_date = format_date(row.iloc[13])
        prev_ratio = clean_float(row.iloc[14])

        # 残高割合0.5%未満は義務消失届のため0株へ正規化
        if ratio < 0.005 or ratio == 0.0:
            shares = 0

        parsed_rows.append([
            disclosure_date,
            calc_date,
            code,
            name,
            institution,
            ratio,
            shares,
            prev_calc_date,
            prev_ratio,
        ])

    print(f"抽出データ件数（ETF除外後）: {len(parsed_rows):,} 件")
    if not parsed_rows:
        raise ValueError("エラー: 抽出可能なデータが 0 件でした。")

    client = get_gspread_client()
    worksheet = client.open_by_key(sheet_id).sheet1
    headers = [
        "公表日", "計算年月日", "銘柄コード", "銘柄名", "機関名",
        "空売り残高割合", "空売り残高数量", "直近計算年月日", "直近空売り残高割合",
    ]
    existing_data = worksheet.get_all_values()
    old_row_count = len(existing_data)
    data_rows = []

    if existing_data and len(existing_data[0]) > 0 and existing_data[0][0] == "公表日":
        for row in existing_data[1:]:
            if len(row) >= 7:
                ratio_val = clean_float(row[5])
                if ratio_val < 0.005 or ratio_val == 0.0:
                    row[6] = "0"
                data_rows.append(row)

    data_rows = [row for row in data_rows if len(row) > 0 and row[0] != disclosure_date]

    cutoff_date_str = (datetime.datetime.now() - datetime.timedelta(days=450)).strftime("%Y-%m-%d")
    filtered_rows = [row for row in data_rows if len(row) > 0 and row[0] >= cutoff_date_str]
    filtered_rows.extend(parsed_rows)

    safe_overwrite_worksheet(worksheet, [headers] + filtered_rows, old_row_count=old_row_count)
    print(f"機関空売りSheets更新完了: 公表日={disclosure_date}, 総行数={len(filtered_rows):,} 件")


if __name__ == "__main__":
    main()
