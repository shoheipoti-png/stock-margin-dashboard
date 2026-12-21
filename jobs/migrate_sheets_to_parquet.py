"""
jobs/migrate_sheets_to_parquet.py
既存の個人信用スプレッドシート（株数）を年別Parquetへ安全移行するワンタイムジョブ
"""
import argparse
import os
import re
from pathlib import Path

import pandas as pd

from core.gcp_client import get_gspread_client
from core.margin_store import (
    download_year_parquet,
    merge_margin_data,
    normalize_margin_df,
    save_year_parquet,
)
from core.utils import clean_int, clean_ticker_code


def main():
    parser = argparse.ArgumentParser(description="既存信用スプレッドシートの過去データを年別Parquetへ移行")
    parser.add_argument("--output-dir", default="dist_parquet", help="Parquet出力ディレクトリ")
    args = parser.parse_args()

    sheet_id = os.environ.get("SPREADSHEET_ID")
    if not sheet_id:
        raise ValueError("SPREADSHEET_ID が設定されていません。")

    print("既存スプレッドシートから過去株数データを読み込み中...")
    client = get_gspread_client()
    worksheet = client.open_by_key(sheet_id).sheet1
    existing_data = worksheet.get_all_values()

    if not existing_data or len(existing_data) <= 1:
        raise ValueError("既存スプレッドシートにデータが存在しません。")

    records = []
    fallback_tot_only_cnt = 0
    mismatch_cnt = 0

    for r in existing_data[1:]:
        if len(r) < 8:
            continue
        # 旧9列形式が残っていた場合の互換処理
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

        # 万一内訳が両方0で合計のみ存在する古い行があれば制度列に保持して合計を欠損させない
        if sell_tot > 0 and sell_gen == 0 and sell_std == 0:
            sell_std = sell_tot
            fallback_tot_only_cnt += 1
        if buy_tot > 0 and buy_gen == 0 and buy_std == 0:
            buy_std = buy_tot
            fallback_tot_only_cnt += 1

        if sell_tot != (sell_gen + sell_std) or buy_tot != (buy_gen + buy_std):
            mismatch_cnt += 1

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

    df_all = normalize_margin_df(pd.DataFrame(records))
    print(
        f"読み込み完了: {len(df_all):,} 行 "
        f"(期間: {df_all['date'].min()} 〜 {df_all['date'].max()}, "
        f"合計単独救済: {fallback_tot_only_cnt}件, 内訳不一致行: {mismatch_cnt}件)"
    )

    output_dir = Path(args.output_dir)
    df_all["_year"] = df_all["date"].str.slice(0, 4).astype(int)

    for year, group in df_all.groupby("_year"):
        year_df = group.drop(columns=["_year"])
        existing_release_df = download_year_parquet(int(year))
        # Releases側に既に存在する日付（金額あり等）は保護しつつ過去分のみ追加
        merged = merge_margin_data(existing_release_df, year_df, overwrite_existing_dates=False)
        out_path = save_year_parquet(merged, output_dir, int(year))
        size_mb = out_path.stat().st_size / (1024 * 1024)
        print(
            f"  [年={year}] 保存完了: {out_path.name} "
            f"({len(merged):,} 行, {merged['date'].nunique()} 営業日, {size_mb:.2f} MB)"
        )

    print("過去データのParquet移行ファイル生成が完了しました。")


if __name__ == "__main__":
    main()
