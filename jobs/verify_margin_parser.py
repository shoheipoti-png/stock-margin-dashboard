"""
jobs/verify_margin_parser.py
フェーズ1-A：既存 update_data.py との全銘柄完全一致チェック ＋ 金額(Val.) 6段階自動検証
（※スプレッドシート・Releasesへの書き込みは一切行わない読み取り専用検証）
"""
import io
import sys
from pathlib import Path

import pdfplumber

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import update_data as legacy_updater
from core.config import SAMPLE_CHECK_CODES
from core.margin_parser import (
    download_margin_pdf,
    get_latest_margin_pdf_url,
    parse_margin_pdf,
    validate_margin_parse_result,
)
from core.utils import safe_div


def run_legacy_parser(pdf_bytes: bytes) -> dict:
    """既存の update_data.py と全く同じ手順で株数を抽出（比較基準）"""
    extracted = {}
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            words = page.extract_words(x_tolerance=2, y_tolerance=2)
            if not words:
                continue
            shs_anchors = [
                w for w in words
                if ("株数" in w["text"] or "Shs" in w["text"]) and 215.0 <= w["x0"] <= 260.0
            ]
            for anchor in shs_anchors:
                y = (anchor["top"] + anchor["bottom"]) / 2.0
                row_words = [
                    w for w in words
                    if abs(((w["top"] + w["bottom"]) / 2.0) - y) <= 4.0
                ]
                code, _, values = legacy_updater.parse_row_numbers_grid(row_words)
                if not code or not values:
                    continue
                extracted[code] = tuple(int(v) for v in values)
    return extracted


def fmt_price(val: float) -> str:
    return f"{val:,.1f}円" if val is not None else "-"


def main():
    print("=" * 72)
    print("フェーズ1-A: 新パーサー非破壊検証（既存株数全件Diff ＋ 金額Val.6段階チェック）")
    print("=" * 72)

    pdf_url = get_latest_margin_pdf_url()
    if not pdf_url:
        raise RuntimeError("JPX PDF URLの取得に失敗しました。")
    print(f"対象PDF URL: {pdf_url}")

    pdf_bytes = download_margin_pdf(pdf_url)
    print(f"PDFダウンロード完了: {len(pdf_bytes):,} bytes\n")

    # 1. 新パーサー実行
    result = parse_margin_pdf(pdf_bytes)
    records = result.records
    total = len(records)
    print(
        f"[基本情報] 基準日: {result.report_date} / 抽出銘柄数: {total:,} 件 "
        f"/ 実測行間(median_dy): {result.diagnostics['median_dy']}pt"
    )

    print("\n--- [参考] 自動キャリブレーションされた各列の右端座標 (x1) ---")
    for k, st in result.col_x1_stats.items():
        print(
            f"  {k:8s}: median={st['median']:6.2f}, "
            f"min={st['min']:6.2f}, max={st['max']:6.2f}, "
            f"stdev={st['stdev']:.3f} (n={st['count']})"
        )

    # 2. 既存 update_data.py との全銘柄Diff検証
    print("\n--- [検証1] 既存 update_data.py との株数全銘柄突き合わせ ---")
    legacy = run_legacy_parser(pdf_bytes)
    legacy_codes = set(legacy.keys())
    new_codes = set(records.keys())
    only_legacy = sorted(legacy_codes - new_codes)
    only_new = sorted(new_codes - legacy_codes)

    value_diffs = []
    for code in sorted(legacy_codes & new_codes):
        r = records[code]
        new_tuple = (
            r.sell_tot_shs, r.sell_gen_shs, r.sell_std_shs,
            r.buy_tot_shs, r.buy_gen_shs, r.buy_std_shs,
        )
        if legacy[code] != new_tuple:
            value_diffs.append((code, legacy[code], new_tuple))

    print(f"  既存抽出件数: {len(legacy):,} 件 / 新抽出件数: {total:,} 件")
    print(f"  既存のみ存在: {len(only_legacy)} 件 {only_legacy[:10]}")
    print(f"  新のみ存在  : {len(only_new)} 件 {only_new[:10]}")
    print(f"  株数値差分  : {len(value_diffs)} 件")
    for code, old_t, new_t in value_diffs[:10]:
        print(f"    差分 [{code}] old={old_t} / new={new_t}")

    # 3. 金額行ペアリング率 & コード照合
    print("\n--- [検証2] 金額 (Val.) 行ペアリング精度 ---")
    paired_cnt = sum(1 for r in records.values() if r.val_paired)
    fb_cnt = result.diagnostics["fallback_paired_count"]
    cp_cnt = result.diagnostics["cross_page_paired_count"]
    unpaired = result.diagnostics["unpaired_codes"]
    code_mm = result.diagnostics["val_code_mismatch_codes"]
    print(
        f"  ペアリング成功: {paired_cnt:,} / {total:,} 件 "
        f"({paired_cnt / max(total, 1) * 100:.2f}%) "
        f"[改ページ跨ぎ救済: {cp_cnt} 件 / 行間フォールバック: {fb_cnt} 件]"
    )
    print(f"  未ペアリング  : {len(unpaired)} 件 {unpaired[:10]}")
    print(f"  コード不一致  : {len(code_mm)} 件 {code_mm[:10]}")
    for dbg in result.diagnostics["unpaired_debug"]:
        print(
            f"    未ペア詳細 [{dbg['code']}] p.{dbg['page']} "
            f"y_shs={dbg['y_shs']} next_y={dbg['next_y_shs']}"
        )
        print(f"      周辺ワード(text, x0, x1, dy): {dbg['words']}")

    # 4. 数学的整合性（修復前の生抽出値で評価）
    print("\n--- [検証3] 内訳整合性（合計 == 一般 + 制度） ---")
    raw_shs_mm = sum(1 for r in records.values() if r.raw_shs_mismatch)
    raw_val_mm = sum(1 for r in records.values() if r.val_paired and r.raw_val_mismatch)
    post_val_mm = sum(
        1 for r in records.values()
        if r.val_paired and (
            r.sell_tot_val != ((r.sell_gen_val or 0) + (r.sell_std_val or 0))
            or r.buy_tot_val != ((r.buy_gen_val or 0) + (r.buy_std_val or 0))
        )
    )
    print(f"  株数・生抽出不一致: {raw_shs_mm} / {total:,} 件 ({raw_shs_mm / max(total, 1) * 100:.2f}%)")
    print(f"  金額・生抽出不一致: {raw_val_mm} / {paired_cnt:,} 件 ({raw_val_mm / max(paired_cnt, 1) * 100:.2f}%)")
    print(f"  金額・修復後不一致: {post_val_mm} / {paired_cnt:,} 件")
    for s in result.diagnostics["raw_val_mismatch_samples"]:
        print(f"    生金額不一致例 [{s['code']}] p.{s['page']} raw={s['raw']}")

    # 5. 株数⇔金額の論理矛盾スキャン
    print("\n--- [検証4] 株数⇔金額の論理矛盾（取りこぼし・誤読検知） ---")
    logic_err_total = 0
    for r in records.values():
        if not r.val_paired:
            continue
        pairs = [
            (r.sell_tot_shs, r.sell_tot_val),
            (r.sell_gen_shs, r.sell_gen_val),
            (r.sell_std_shs, r.sell_std_val),
            (r.buy_tot_shs, r.buy_tot_val),
            (r.buy_gen_shs, r.buy_gen_val),
            (r.buy_std_shs, r.buy_std_val),
        ]
        for s, v in pairs:
            if (s > 0 and (v is None or v == 0)) or (s == 0 and v and v > 0):
                logic_err_total += 1
    print(f"  論理矛盾セル総数: {logic_err_total} セル（全 {paired_cnt * 6:,} セル中）")
    for sample in result.diagnostics["logic_error_samples"][:5]:
        print(
            f"    異常例 [{sample['code']}] p.{sample['page']} col={sample['col']} "
            f"shs={sample['shs']} val={sample['val']}"
        )
        print(f"      Val行ワード(text, x0, x1): {sample['val_words']}")

    # 6. 平均取得単価の現実性・クロスチェック
    print("\n--- [検証5] 平均取得単価の異常値・区分間乖離スキャン ---")
    extreme_price_alerts = []
    cross_ratio_alerts = []
    for code, r in records.items():
        if not r.val_paired:
            continue
        p_sell = safe_div(r.sell_tot_val, r.sell_tot_shs)
        p_buy = safe_div(r.buy_tot_val, r.buy_tot_shs)
        p_b_gen = safe_div(r.buy_gen_val, r.buy_gen_shs)
        p_b_std = safe_div(r.buy_std_val, r.buy_std_shs)

        for label, px in [("売計", p_sell), ("買計", p_buy)]:
            if px is not None and (px < 1.0 or px > 500_000.0):
                extreme_price_alerts.append((code, label, round(px, 1)))

        if p_sell and p_buy:
            ratio = max(p_sell, p_buy) / min(p_sell, p_buy)
            if ratio >= 3.0:
                cross_ratio_alerts.append((code, "売vs買", round(p_sell, 1), round(p_buy, 1), round(ratio, 2)))
        if p_b_gen and p_b_std:
            ratio_b = max(p_b_gen, p_b_std) / min(p_b_gen, p_b_std)
            if ratio_b >= 3.0:
                cross_ratio_alerts.append((code, "一般買vs制度買", round(p_b_gen, 1), round(p_b_std, 1), round(ratio_b, 2)))

    print(f"  極端単価警告 (<1円 または >50万円): {len(extreme_price_alerts)} 件 {extreme_price_alerts[:10]}")
    print(f"  同一銘柄内の区分間3倍以上乖離     : {len(cross_ratio_alerts)} 件 {cross_ratio_alerts[:10]}")

    # 7. 代表銘柄の検算テーブル出力
    print("\n--- [検証6] 主要銘柄 検算テーブル（PDFとの目視照合用） ---")
    for code in SAMPLE_CHECK_CODES:
        if code not in records:
            print(f"  [{code}] 抽出なし")
            continue
        r = records[code]
        ps_tot = safe_div(r.sell_tot_val, r.sell_tot_shs)
        ps_gen = safe_div(r.sell_gen_val, r.sell_gen_shs)
        ps_std = safe_div(r.sell_std_val, r.sell_std_shs)
        pb_tot = safe_div(r.buy_tot_val, r.buy_tot_shs)
        pb_gen = safe_div(r.buy_gen_val, r.buy_gen_shs)
        pb_std = safe_div(r.buy_std_val, r.buy_std_shs)
        print(f"  [{code}] {r.raw_name} (p.{r.page_num})")
        print(
            f"    売残: 合計={r.sell_tot_shs:,}株 / {(r.sell_tot_val or 0):,}円 (平均 {fmt_price(ps_tot)}) "
            f"| 一般={fmt_price(ps_gen)} / 制度={fmt_price(ps_std)}"
        )
        print(
            f"    買残: 合計={r.buy_tot_shs:,}株 / {(r.buy_tot_val or 0):,}円 (平均 {fmt_price(pb_tot)}) "
            f"| 一般={fmt_price(pb_gen)} / 制度={fmt_price(pb_std)}"
        )

    print("\n--- [最終判定] 本番バリデーション実行 ---")
    validate_margin_parse_result(result)
    print("OK: 本番バリデーションを通過しました。")


if __name__ == "__main__":
    main()
