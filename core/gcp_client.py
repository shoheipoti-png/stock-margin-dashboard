"""
core/gcp_client.py
GCPサービスアカウント認証および安全なGoogleスプレッドシート書き込み
"""
import json
import os
from typing import Any, List, Optional

import gspread
from google.oauth2.service_account import Credentials

GCP_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def _col_index_to_letter(col_idx: int) -> str:
    """1始まりの列番号をExcel列名（A, B, ..., Z, AA...）へ変換"""
    result = ""
    n = col_idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        result = chr(65 + rem) + result
    return result


def get_gspread_client(creds_raw: Any = None) -> gspread.Client:
    """認証情報（dict / JSON文字列 / 環境変数）からgspreadクライアントを生成"""
    raw = creds_raw if creds_raw is not None else os.environ.get("GCP_SERVICE_ACCOUNT_KEY")
    if not raw:
        raise ValueError("GCP_SERVICE_ACCOUNT_KEY が設定されていません。")

    if isinstance(raw, dict):
        creds_dict = raw
    elif hasattr(raw, "to_dict"):
        creds_dict = raw.to_dict()
    else:
        creds_dict = json.loads(str(raw).strip())

    credentials = Credentials.from_service_account_info(creds_dict, scopes=GCP_SCOPES)
    return gspread.authorize(credentials)


def safe_overwrite_worksheet(
    worksheet: gspread.Worksheet,
    rows: List[List[Any]],
    old_row_count: Optional[int] = None,
) -> None:
    """
    clear() を先行実行せず、A1から一括上書きした後に余剰行だけをクリアする安全更新
    """
    if not rows:
        raise ValueError("書き込みデータが空のため更新を中断しました。")

    new_row_count = len(rows)
    new_col_count = max(len(r) for r in rows)

    if new_row_count > worksheet.row_count or new_col_count > worksheet.col_count:
        worksheet.resize(
            rows=max(new_row_count, worksheet.row_count),
            cols=max(new_col_count, worksheet.col_count),
        )

    worksheet.update(range_name="A1", values=rows)

    if old_row_count is not None and old_row_count > new_row_count:
        end_col = _col_index_to_letter(max(new_col_count, worksheet.col_count))
        worksheet.batch_clear([f"A{new_row_count + 1}:{end_col}{old_row_count}"])
