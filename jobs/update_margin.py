"""
jobs/update_margin.py
JPX信用残PDFを1回だけ取得・解析し、当年Parquet更新とSheetsバックアップ用CSV出力を実行
"""
import argparse
import csv
from pathlib import Path

from core.config import ANCHOR_CODES
from core.margin_parser import (
    download_margin_pdf,
    get_latest_margin_pdf_url,
    parse_margin_pdf,
    validate_margin_parse_result,
)
from core.margin_store import (
    load_local_or_release_parquet,
    merge_margin_data,
    records_to_margin_df,
    save_year_parquet,
)
from core.utils import safe_div


def export_backup_csv(records, csv_path: Path) -> None:
    """バックアップ用スプレッドシートへ渡す8列CSVを出力（JPX再アクセス回避用）"""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    headers = [
        "日付", "銘柄コード",
        "売残(合計)", "売残(一般)", "売残(制度)",
        "買残(合計)", "買残(一般)", "買残(制度)",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        for code in sorted(records.keys()):
            r = records[code]
            writer.writerow([
                r.date,
                r.code,
                str(r.sell_tot_shs),
                str(r.sell_gen_shs),
                str(r.sell_std_shs),
                str(r.buy_tot_shs),
                str(r.buy_gen_shs),
                str(r.buy_std_shs),
            ])


def main():
    parser = argparse.ArgumentParser(description="JPX個人信用残の日次Parquet更新")
    parser.add_argument("--output-dir", default="dist_parquet", help="Parquet出力ディレクトリ")
    parser.add_argument("--export-backup", default="", help="Sheetsバックアップ用CSVの出力先")
    parser.add_argument("--dry-run", action="store_true", help="検証のみ実行しファイル出力しない")
    args = parser.parse_args()

    print("=== JPX個人信用残データ更新（Parquet版）を開始 ===")
    pdf_url = get_latest_margin_pdf_url()
    if not pdf_url:
        raise ValueError("エラー: JPX PDF URLが取得できませんでした。")
    print(f"対象PDF URL: {pdf_url}")

    pdf_bytes = download_margin_pdf(pdf_url)
    result = parse_margin_pdf(pdf_bytes)
    validate_margin_parse_result(result)

    total = len(result.records)
    paired = sum(1 for r in result.records.values() if r.val_paired)
    print(
        f"解析・バリデーション通過: 基準日={result.report_date} / "
        f"銘柄数={total:,}件 / 金額ペアリング={paired:,}/{total:,} "
        f"(改ページ跨ぎ={result.diagnostics['cross_page_paired_count']}件)"
    )

    for acode in ANCHOR_CODES:
        r = result.records[acode]
        avg_s = safe_div(r.sell_tot_val, r.sell_tot_shs)
        avg_b = safe_div(r.buy_tot_val, r.buy_tot_shs)
        avg_s_str = f"{avg_s:,.1f}円" if avg_s is not None else "-"
        avg_b_str = f"{avg_b:,.1f}円" if avg_b is not None else "-"
        print(
            f"  定点観測 [{acode}]: "
            f"売={r.sell_tot_shs:,}株(平均 {avg_s_str}) / "
            f"買={r.buy_tot_shs:,}株(平均 {avg_b_str})"
        )

    if args.dry_run:
        print("ドライラン完了（ファイル保存・アップロードはスキップされました）")
        return

    # 1. 当年Parquetへマージ保存
    target_year = int(result.report_date[:4])
    output_dir = Path(args.output_dir)
    existing_df = load_local_or_release_parquet(output_dir, target_year)
    today_df = records_to_margin_df(result.records)
    merged_df = merge_margin_data(existing_df, today_df, overwrite_existing_dates=True)

    out_path = save_year_parquet(merged_df, output_dir, target_year)
    size_mb = out_path.stat().st_size / (1024 * 1024)
    val_days = merged_df.dropna(subset=["buy_std_val"])["date"].nunique()
    print(
        f"Parquet保存完了: {out_path.name} "
        f"(全 {len(merged_df):,} 行, {merged_df['date'].nunique()} 営業日, "
        f"うち金額付き {val_days} 営業日, {size_mb:.2f} MB)"
    )

    # 2. Sheetsバックアップ用CSV出力（指定時）
    if args.export_backup:
        csv_path = Path(args.export_backup)
        export_backup_csv(result.records, csv_path)
        print(f"Sheetsバックアップ用CSV出力完了: {csv_path} ({total:,} 件)")


if __name__ == "__main__":
    main()
