"""
core/margin_parser.py
JPX 銘柄別信用取引残高PDF（_mtall.pdf）パーサー

設計方針:
1. 実績ある既存パーサーの銘柄特定・ETF除外・株数抽出ロジックを完全継承。
2. 金額（Val.）行は桁数増加で左方向へ伸びるため、既存株数抽出で実測した
   各列の右端座標（x1）の中央値を自動キャリブレーションして抽出する。
3. 奇数ページ最終行の「改ページ跨ぎ（株数＝現ページ最下部、金額＝次ページ最上部）」に対応。
"""
import datetime
import io
import re
import statistics
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import pdfplumber
import requests
from bs4 import BeautifulSoup

from core.config import (
    ANCHOR_CODES,
    DEFAULT_HTTP_HEADERS,
    ETF_EXCLUDE_KEYWORDS,
    HTTP_TIMEOUT_SEC,
    JPX_MARGIN_URL,
)
from core.utils import clean_int, safe_div

# 既存実績のある株数カラム物理グリッド境界（cx基準）
SHS_COL_BOUNDS: Dict[str, Tuple[float, float]] = {
    "sell_tot": (255.0, 310.0),
    "buy_tot": (365.0, 430.0),
    "sell_gen": (490.0, 540.0),
    "sell_std": (570.0, 620.0),
    "buy_gen": (650.0, 705.0),
    "buy_std": (740.0, 790.0),
}
COL_KEYS = ("sell_tot", "sell_gen", "sell_std", "buy_tot", "buy_gen", "buy_std")


@dataclass
class MarginRowRecord:
    date: str
    code: str
    raw_name: str
    # 株数（修復後）
    sell_tot_shs: int
    sell_gen_shs: int
    sell_std_shs: int
    buy_tot_shs: int
    buy_gen_shs: int
    buy_std_shs: int
    # 金額（円・修復後）
    sell_tot_val: Optional[int] = None
    sell_gen_val: Optional[int] = None
    sell_std_val: Optional[int] = None
    buy_tot_val: Optional[int] = None
    buy_gen_val: Optional[int] = None
    buy_std_val: Optional[int] = None
    # 検証用メタ情報
    page_num: int = 0
    val_paired: bool = False
    val_paired_by_fallback: bool = False
    val_paired_cross_page: bool = False
    raw_shs_mismatch: bool = False
    raw_val_mismatch: bool = False
    val_code_mismatch: bool = False


@dataclass
class MarginParseResult:
    report_date: str
    records: Dict[str, MarginRowRecord]
    col_right_x1: Dict[str, float]
    col_x1_stats: Dict[str, Dict[str, float]]
    diagnostics: Dict[str, object] = field(default_factory=dict)


def get_latest_margin_pdf_url() -> Optional[str]:
    """JPXのページから最新の銘柄別信用取引残高PDFのURLを取得"""
    res = requests.get(JPX_MARGIN_URL, headers=DEFAULT_HTTP_HEADERS, timeout=HTTP_TIMEOUT_SEC)
    res.raise_for_status()
    res.encoding = res.apparent_encoding
    soup = BeautifulSoup(res.text, "html.parser")
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "_mtall.pdf" in href:
            return href if href.startswith("http") else "https://www.jpx.co.jp" + href
    return None


def download_margin_pdf(pdf_url: str) -> bytes:
    """PDFをバイナリでダウンロード"""
    res = requests.get(pdf_url, headers=DEFAULT_HTTP_HEADERS, timeout=30)
    res.raise_for_status()
    return res.content


def _extract_report_date(page0_text: str) -> str:
    """1ページ目テキストから申込み現在日を抽出"""
    m = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})\s*申込み現在", page0_text)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m_kanji = re.search(r"(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日", page0_text)
    if m_kanji:
        return f"{int(m_kanji.group(1)):04d}-{int(m_kanji.group(2)):02d}-{int(m_kanji.group(3)):02d}"
    return datetime.date.today().strftime("%Y-%m-%d")


def _dedupe_anchors_by_y(anchors: List[dict], y_merge_tol: float = 3.0) -> List[dict]:
    """同一行に『株数』『Shs.』等が別ワードで並んだ場合に1行1アンカーへ集約"""
    sorted_a = sorted(anchors, key=lambda w: (w["top"] + w["bottom"]) / 2.0)
    merged: List[dict] = []
    for a in sorted_a:
        ay = (a["top"] + a["bottom"]) / 2.0
        if merged:
            prev_y = (merged[-1]["top"] + merged[-1]["bottom"]) / 2.0
            if abs(ay - prev_y) <= y_merge_tol:
                continue
        merged.append(a)
    return merged


def _identify_code_and_name(row_words: List[dict]) -> Tuple[Optional[str], str]:
    """
    既存 update_data.py と完全一致する銘柄コード特定・ETF除外ロジック
    """
    code = None
    raw_name = ""
    for w in sorted(row_words, key=lambda x: x["x0"]):
        t = w["text"].strip()
        x0 = w["x0"]
        if x0 < 130.0:
            raw_name += t
        elif 165.0 <= x0 < 195.0 and not code:
            m = re.match(r"^([0-9]{3}[0-9A-Za-z])[0A-Za-z]?$", t)
            if m:
                code = m.group(1).upper()

    has_nk_lev = any("日経平均レバ" in w["text"] for w in row_words)

    # 1570（日経レバ）はETF除外対象から例外保持
    if code == "1570":
        return "1570", raw_name or "日経平均レバ"
    if not code and has_nk_lev and "iFree" not in raw_name:
        return "1570", "日経平均レバ"

    # 1570以外の「日経平均レバ」系ETF（1365等）を除外
    if has_nk_lev and code != "1570":
        return None, raw_name

    if not code:
        return None, ""
    if any(k in raw_name for k in ETF_EXCLUDE_KEYWORDS):
        return None, raw_name
    return code, raw_name


def _extract_code_in_val_row(row_words: List[dict], expected_code: str) -> Optional[str]:
    """
    金額行のコード列（165 <= x0 < 195）に印字された証券コードのみを取得（照合用）
    """
    found_codes: List[str] = []
    for w in sorted(row_words, key=lambda x: x["x0"]):
        x0 = w["x0"]
        if 165.0 <= x0 < 195.0:
            m = re.match(r"^([0-9]{3}[0-9A-Za-z])[0A-Za-z]?$", w["text"].strip())
            if m:
                found_codes.append(m.group(1).upper())
    if not found_codes:
        return None
    if expected_code in found_codes:
        return expected_code
    return found_codes[0]


def _extract_shs_cell(row_words: List[dict], x_start: float, x_end: float) -> Tuple[int, Optional[float]]:
    """既存ロジック同一の株数セル抽出＋右端座標 x1 の記録"""
    for w in row_words:
        cx = (w["x0"] + w["x1"]) / 2.0
        if x_start <= cx < x_end:
            t = w["text"].strip()
            if "%" not in t and "▲" not in t and "-" not in t and "*" not in t:
                v = clean_int(t)
                if v > 0:
                    return v, float(w["x1"])
    return 0, None


def _extract_val_cell_by_x1(row_words: List[dict], target_x1: float, tol: float = 5.0) -> Tuple[int, bool]:
    """
    右揃え基準座標 target_x1 による金額セル抽出（実測stdev=0.001pt）
    """
    candidates: List[Tuple[float, int]] = []
    for w in row_words:
        dist = abs(float(w["x1"]) - target_x1)
        if dist <= tol:
            t = w["text"].strip()
            if "%" in t or "▲" in t or "-" in t or "*" in t:
                continue
            t_cleaned = re.sub(r"^(?:金額|Val\.?)+", "", t).strip()
            if not re.match(r"^[0-9,]+$", t_cleaned):
                continue
            candidates.append((dist, clean_int(t_cleaned)))

    if not candidates:
        return 0, False
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1], True


def _repair_totals(tot: int, gen: int, std: int) -> Tuple[int, bool]:
    """合計＝一般＋制度の整合チェックおよび既存ルール準拠の自己修復"""
    calc_tot = gen + std
    raw_mismatch = (tot != calc_tot)
    repaired_tot = tot
    if (tot == 0 and calc_tot > 0) or (abs(tot - calc_tot) > 100 and calc_tot > 0):
        repaired_tot = calc_tot
    return repaired_tot, raw_mismatch


def parse_margin_pdf(pdf_bytes: bytes) -> MarginParseResult:
    """
    JPX信用残PDFを1パスで読み込み、株数＋金額（Val.）を同時抽出する。
    """
    page_cache: List[Tuple[int, List[dict], List[dict], List[dict]]] = []
    col_x1_samples: Dict[str, List[float]] = {k: [] for k in COL_KEYS}
    shs_stage_rows: List[Tuple[int, int, float, float, bool, str, str, Dict[str, int], bool]] = []

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        if not pdf.pages:
            raise ValueError("PDFにページが存在しません。")

        p0_text = pdf.pages[0].extract_text() or ""
        report_date = _extract_report_date(p0_text)

        # Pass 1: 全ページのワード取得・株数抽出・右端座標 x1 の自動キャリブレーション収集
        for page_idx, page in enumerate(pdf.pages):
            words = page.extract_words(x_tolerance=2, y_tolerance=2)
            if not words:
                continue

            raw_shs_anchors = [
                w for w in words
                if ("株数" in w["text"] or "Shs" in w["text"]) and 215.0 <= w["x0"] <= 260.0
            ]
            raw_val_anchors = [
                w for w in words
                if ("金額" in w["text"] or "Val" in w["text"])
                and 175.0 <= w["x0"] <= 265.0
                and w["x1"] <= 280.0
            ]

            shs_anchors = _dedupe_anchors_by_y(raw_shs_anchors)
            val_anchors = _dedupe_anchors_by_y(raw_val_anchors)
            cache_idx = len(page_cache)
            page_cache.append((page_idx + 1, words, shs_anchors, val_anchors))

            last_idx = len(shs_anchors) - 1
            for a_idx, anchor in enumerate(shs_anchors):
                y_shs = (anchor["top"] + anchor["bottom"]) / 2.0
                is_last_on_page = (a_idx == last_idx)
                next_y_shs = (
                    (shs_anchors[a_idx + 1]["top"] + shs_anchors[a_idx + 1]["bottom"]) / 2.0
                    if not is_last_on_page
                    else y_shs + 25.0
                )
                row_words = [
                    w for w in words
                    if abs(((w["top"] + w["bottom"]) / 2.0) - y_shs) <= 4.0
                ]

                code, raw_name = _identify_code_and_name(row_words)
                if not code:
                    continue

                shs_vals: Dict[str, int] = {}
                for k, (x_start, x_end) in SHS_COL_BOUNDS.items():
                    val, x1 = _extract_shs_cell(row_words, x_start, x_end)
                    shs_vals[k] = val
                    if x1 is not None:
                        col_x1_samples[k].append(x1)

                repaired_sell, sell_mm = _repair_totals(
                    shs_vals["sell_tot"], shs_vals["sell_gen"], shs_vals["sell_std"]
                )
                repaired_buy, buy_mm = _repair_totals(
                    shs_vals["buy_tot"], shs_vals["buy_gen"], shs_vals["buy_std"]
                )
                shs_vals["sell_tot"] = repaired_sell
                shs_vals["buy_tot"] = repaired_buy

                shs_stage_rows.append((
                    cache_idx,
                    page_idx + 1,
                    y_shs,
                    next_y_shs,
                    is_last_on_page,
                    code,
                    raw_name,
                    shs_vals,
                    sell_mm or buy_mm,
                ))

    # 各列の右端座標 x1 の中央値とばらつき統計を確定
    col_right_x1: Dict[str, float] = {}
    col_x1_stats: Dict[str, Dict[str, float]] = {}
    for k in COL_KEYS:
        samples = col_x1_samples[k]
        if samples:
            med = float(statistics.median(samples))
            col_right_x1[k] = med
            col_x1_stats[k] = {
                "median": round(med, 2),
                "min": round(min(samples), 2),
                "max": round(max(samples), 2),
                "stdev": round(statistics.pstdev(samples), 3) if len(samples) > 1 else 0.0,
                "count": len(samples),
            }
        else:
            fallback_x1 = SHS_COL_BOUNDS[k][1] - 2.0
            col_right_x1[k] = fallback_x1
            col_x1_stats[k] = {
                "median": fallback_x1,
                "min": 0.0,
                "max": 0.0,
                "stdev": 0.0,
                "count": 0,
            }

    # 全ページ実測の「株数行 → 金額行」Y間隔（dy）の中央値を算出
    dy_samples: List[float] = []
    for cache_idx, _, y_shs, next_y_shs, _, _, _, _, _ in shs_stage_rows:
        _, _, _, val_anchors = page_cache[cache_idx]
        for va in val_anchors:
            y_val = (va["top"] + va["bottom"]) / 2.0
            dy = y_val - y_shs
            if 0.5 < dy <= 22.0 and y_val < (next_y_shs - 1.0):
                dy_samples.append(dy)
                break
    median_dy = float(statistics.median(dy_samples)) if dy_samples else 6.0

    # Pass 2: 同一ページ → 行間フォールバック → 次ページ先頭（改ページ跨ぎ）の順で金額行を抽出
    records: Dict[str, MarginRowRecord] = {}
    unpaired_codes: List[str] = []
    unpaired_debug: List[dict] = []
    val_code_mismatch_codes: List[str] = []
    raw_val_mismatch_samples: List[dict] = []
    logic_error_samples: List[dict] = []

    for cache_idx, page_num, y_shs, next_y_shs, is_last_on_page, code, raw_name, shs_vals, raw_shs_mm in shs_stage_rows:
        _, words, _, val_anchors = page_cache[cache_idx]

        target_words: List[dict] = words
        best_y_val: Optional[float] = None
        best_dy = 999.0
        used_fallback = False
        used_cross_page = False

        # 1) 同一ページ内の Val. アンカーによる通常ペアリング
        for va in val_anchors:
            y_val = (va["top"] + va["bottom"]) / 2.0
            dy = y_val - y_shs
            if 0.5 < dy <= 22.0 and y_val < (next_y_shs - 1.0):
                if dy < best_dy:
                    best_dy = dy
                    best_y_val = y_val

        # 2) 同一ページ内の実測 median_dy によるフォールバック探索
        if best_y_val is None:
            cand_y = y_shs + median_dy
            if cand_y < (next_y_shs - 1.0):
                cand_words = [
                    w for w in words
                    if abs(((w["top"] + w["bottom"]) / 2.0) - cand_y) <= 3.0
                ]
                matched_any = any(
                    _extract_val_cell_by_x1(cand_words, col_right_x1[k])[1]
                    for k in COL_KEYS
                )
                if matched_any:
                    best_y_val = cand_y
                    used_fallback = True

        # 3) 改ページ跨ぎ救済（現ページ最終銘柄の金額行が次ページ最上部に送られたケース）
        if best_y_val is None and is_last_on_page and (cache_idx + 1 < len(page_cache)):
            _, next_words, next_shs_anchors, next_val_anchors = page_cache[cache_idx + 1]
            first_next_shs_y = (
                (next_shs_anchors[0]["top"] + next_shs_anchors[0]["bottom"]) / 2.0
                if next_shs_anchors
                else 9999.0
            )
            # 次ページの最初の株数行より上に孤立している Val. アンカーを探索
            orphan_vals = [
                va for va in next_val_anchors
                if ((va["top"] + va["bottom"]) / 2.0) < (first_next_shs_y - 1.0)
            ]
            if orphan_vals:
                top_va = orphan_vals[0]
                best_y_val = (top_va["top"] + top_va["bottom"]) / 2.0
                target_words = next_words
                used_cross_page = True
            else:
                # 万一 Val. アンカーがISIN結合で取れない場合も、次ページ先頭の証券コード一致行を探索
                for w in sorted(next_words, key=lambda x: x["top"]):
                    wy = (w["top"] + w["bottom"]) / 2.0
                    if wy >= first_next_shs_y - 1.0:
                        break
                    if 165.0 <= w["x0"] < 195.0:
                        m = re.match(r"^([0-9]{3}[0-9A-Za-z])[0A-Za-z]?$", w["text"].strip())
                        if m and m.group(1).upper() == code:
                            best_y_val = wy
                            target_words = next_words
                            used_cross_page = True
                            used_fallback = True
                            break

        rec = MarginRowRecord(
            date=report_date,
            code=code,
            raw_name=raw_name,
            sell_tot_shs=shs_vals["sell_tot"],
            sell_gen_shs=shs_vals["sell_gen"],
            sell_std_shs=shs_vals["sell_std"],
            buy_tot_shs=shs_vals["buy_tot"],
            buy_gen_shs=shs_vals["buy_gen"],
            buy_std_shs=shs_vals["buy_std"],
            page_num=page_num,
            raw_shs_mismatch=raw_shs_mm,
        )

        if best_y_val is not None:
            val_row_words = [
                w for w in target_words
                if abs(((w["top"] + w["bottom"]) / 2.0) - best_y_val) <= 3.5
            ]

            val_code = _extract_code_in_val_row(val_row_words, code)
            if val_code and val_code != code:
                rec.val_code_mismatch = True
                val_code_mismatch_codes.append(f"{code}!={val_code}(p.{page_num})")
            else:
                raw_vals = {
                    k: _extract_val_cell_by_x1(val_row_words, col_right_x1[k])[0]
                    for k in COL_KEYS
                }
                rep_sell_v, sell_v_mm = _repair_totals(
                    raw_vals["sell_tot"], raw_vals["sell_gen"], raw_vals["sell_std"]
                )
                rep_buy_v, buy_v_mm = _repair_totals(
                    raw_vals["buy_tot"], raw_vals["buy_gen"], raw_vals["buy_std"]
                )

                rec.val_paired = True
                rec.val_paired_by_fallback = used_fallback
                rec.val_paired_cross_page = used_cross_page
                rec.sell_tot_val = rep_sell_v
                rec.sell_gen_val = raw_vals["sell_gen"]
                rec.sell_std_val = raw_vals["sell_std"]
                rec.buy_tot_val = rep_buy_v
                rec.buy_gen_val = raw_vals["buy_gen"]
                rec.buy_std_val = raw_vals["buy_std"]
                rec.raw_val_mismatch = sell_v_mm or buy_v_mm

                if rec.raw_val_mismatch and len(raw_val_mismatch_samples) < 5:
                    raw_val_mismatch_samples.append({
                        "code": code,
                        "page": page_num,
                        "raw": raw_vals,
                    })

                pairs = [
                    ("sell_tot", rec.sell_tot_shs, rec.sell_tot_val),
                    ("sell_gen", rec.sell_gen_shs, rec.sell_gen_val),
                    ("sell_std", rec.sell_std_shs, rec.sell_std_val),
                    ("buy_tot", rec.buy_tot_shs, rec.buy_tot_val),
                    ("buy_gen", rec.buy_gen_shs, rec.buy_gen_val),
                    ("buy_std", rec.buy_std_shs, rec.buy_std_val),
                ]
                for col_label, shs_n, val_n in pairs:
                    if (shs_n > 0 and (val_n is None or val_n == 0)) or (shs_n == 0 and val_n and val_n > 0):
                        if len(logic_error_samples) < 15:
                            logic_error_samples.append({
                                "code": code,
                                "page": page_num,
                                "col": col_label,
                                "shs": shs_n,
                                "val": val_n,
                                "val_words": [
                                    (w["text"], round(w["x0"], 1), round(w["x1"], 1))
                                    for w in sorted(val_row_words, key=lambda x: x["x0"])
                                    if w["x0"] >= 180.0
                                ],
                            })
        else:
            unpaired_codes.append(f"{code}(p.{page_num})")
            if len(unpaired_debug) < 5:
                around_words = [
                    (
                        w["text"],
                        round(w["x0"], 1),
                        round(w["x1"], 1),
                        round((w["top"] + w["bottom"]) / 2.0 - y_shs, 1),
                    )
                    for w in sorted(words, key=lambda x: (x["top"], x["x0"]))
                    if -2.0 <= ((w["top"] + w["bottom"]) / 2.0 - y_shs) <= 24.0
                    and w["x0"] >= 160.0
                ]
                unpaired_debug.append({
                    "code": code,
                    "page": page_num,
                    "y_shs": round(y_shs, 1),
                    "next_y_shs": round(next_y_shs, 1),
                    "words": around_words[:25],
                })

        records[code] = rec

    diagnostics = {
        "median_dy": round(median_dy, 2),
        "fallback_paired_count": sum(1 for r in records.values() if r.val_paired_by_fallback),
        "cross_page_paired_count": sum(1 for r in records.values() if r.val_paired_cross_page),
        "unpaired_codes": unpaired_codes,
        "unpaired_debug": unpaired_debug,
        "val_code_mismatch_codes": val_code_mismatch_codes,
        "raw_val_mismatch_samples": raw_val_mismatch_samples,
        "logic_error_samples": logic_error_samples,
    }
    return MarginParseResult(
        report_date=report_date,
        records=records,
        col_right_x1=col_right_x1,
        col_x1_stats=col_x1_stats,
        diagnostics=diagnostics,
    )


def validate_margin_parse_result(result: MarginParseResult) -> None:
    """
    本番運用向け多層バリデーション（異常時は例外を送出して書き込みを中断）
    """
    records = result.records
    total_count = len(records)
    if total_count < 3500:
        raise ValueError(f"抽出件数が異常に少ないです ({total_count} < 3500)")

    # 1. ペアリング率
    paired_count = sum(1 for r in records.values() if r.val_paired)
    paired_rate = (paired_count / total_count) * 100.0
    if paired_rate < 99.0:
        raise ValueError(f"金額行ペアリング率が低すぎます ({paired_rate:.2f}% < 99.0%)")

    # 2. アンカー銘柄検証（株数＋金額＋妥当な平均単価）
    for acode in ANCHOR_CODES:
        if acode not in records:
            raise ValueError(f"必須アンカー銘柄 [{acode}] が欠落しています")
        r = records[acode]
        if r.buy_tot_shs <= 0 or not r.buy_tot_val or r.buy_tot_val <= 0:
            raise ValueError(f"アンカー銘柄 [{acode}] の買残株数または金額が 0 です")
        avg_buy = safe_div(r.buy_tot_val, r.buy_tot_shs)
        if avg_buy is None or not (50.0 <= avg_buy <= 500_000.0):
            raise ValueError(f"アンカー銘柄 [{acode}] の平均買単価が異常値です: {avg_buy}")

    # 3. 修復後の内訳整合性チェック（株数・金額）
    shs_bad = sum(
        1 for r in records.values()
        if r.sell_tot_shs != (r.sell_gen_shs + r.sell_std_shs)
        or r.buy_tot_shs != (r.buy_gen_shs + r.buy_std_shs)
    )
    val_bad = sum(
        1 for r in records.values()
        if r.val_paired and (
            r.sell_tot_val != ((r.sell_gen_val or 0) + (r.sell_std_val or 0))
            or r.buy_tot_val != ((r.buy_gen_val or 0) + (r.buy_std_val or 0))
        )
    )
    if (shs_bad / total_count) * 100.0 > 3.0:
        raise ValueError(f"株数の内訳不整合率が3%を超過: {shs_bad}/{total_count}")
    if (val_bad / max(paired_count, 1)) * 100.0 > 3.0:
        raise ValueError(f"金額の内訳不整合率が3%を超過: {val_bad}/{paired_count}")
