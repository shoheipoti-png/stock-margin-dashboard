"""
jobs/backup_margin_sheets.py
update_margin.py が出力したCSVを受け取り、バックアップ用Googleスプレッドシートを安全更新する
"""
import argparse
import csv
import datetime
import os
from pathlib import Path

from core.gcp_client import get_gspread_client, safe_overwrite_worksheet


def main():
    parser = argparse.ArgumentParser(description="既存信用スプレッドシートのバックアップ更新")
    parser.add_argument("--input", required=True, help="update_margin.py が出力したCSVパス")
    args = parser.parse_args()

    sheet_id = os.environ.get("SPREADSHEET_ID")
    if not sheet_id:
        raise ValueError("SPREADSHEET_ID が設定されていません。")

    retention_days = int(os.environ.get("SHEETS_RETENTION_DAYS", "450"))
    csv_path = Path(args.input)
    if not csv_path.exists():
        raise FileNotFoundError(f"バックアップCSVが見つかりません: {csv_path}")

    with csv_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))

    if len(rows) <= 1:
        raise ValueError("バックアップCSVにデータ行がありません。")

    headers_row = rows[0]
    new_rows = rows[1:]
    report_date = new_rows[0][0]
    print(
        f"バックアップSheets更新開始: 基準日={report_date} / "
        f"当日件数={len(new_rows):,}件 / 保持日数={retention_days}日"
    )

    client = get_gspread_client()
    worksheet = client.open_by_key(sheet_id).sheet1
    existing_data = worksheet.get_all_values()
    old_row_count = len(existing_data)

    data_rows = []
    if existing_data and len(existing_data[0]) > 0 and existing_data[0][0] == "日付":
        for r in existing_data[1:]:
            if len(r) >= 8:
                row_8 = (
                    [r[0], r[1], r[3], r[4], r[5], r[6], r[7], r[8]]
                    if (len(r) >= 9 and not str(r[2]).replace("-", "").isdigit())
                    else r[:8]
                )
                if row_8[0] != report_date:
                    data_rows.append(row_8)

    cutoff_date_str = (datetime.datetime.now() - datetime.timedelta(days=retention_days)).strftime("%Y-%m-%d")
    filtered_rows = [row for row in data_rows if len(row) > 0 and row[0] >= cutoff_date_str]
    filtered_rows.extend(new_rows)

    print(f"スプレッドシート安全上書き中（全 {len(filtered_rows):,} レコード）...")
    safe_overwrite_worksheet(worksheet, [headers_row] + filtered_rows, old_row_count=old_row_count)
    print(f"バックアップSheets更新完了（基準日: {report_date}）")


if __name__ == "__main__":
    main()
