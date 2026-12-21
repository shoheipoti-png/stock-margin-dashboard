"""
core/analytics.py
需給データ（個人信用［株数＋平均取得単価6種］、機関空売り、株価・出来高）の統合集計モデル
"""
import datetime
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from core.utils import clean_ticker_code, safe_div

JST = datetime.timezone(datetime.timedelta(hours=9))


class SupplyDemandModel:
    """銘柄の需給統合データモデル（純粋な数値・ステータスを保持）"""

    def __init__(
        self,
        ticker: str,
        company_name: str,
        dates: List[str],
        institutions: List[str],
        margin_records: Dict[str, Dict[str, Any]],
        short_records: Dict[Tuple[str, str], Tuple[float, float]],
        total_short_by_date: Dict[str, Optional[float]],
        daily_inst_data: Dict[Tuple[str, str], Dict[str, Any]],
        daily_total_estimated: Dict[str, Optional[float]],
        price_records: Dict[str, Dict[str, Any]],
    ):
        self.ticker = ticker
        self.company_name = company_name
        self.dates = dates  # 最新日付順 (降順)
        self.institutions = institutions
        self.margin_records = margin_records
        self.short_records = short_records
        self.total_short_by_date = total_short_by_date
        self.daily_inst_data = daily_inst_data
        self.daily_total_estimated = daily_total_estimated
        self.price_records = price_records

    @property
    def title_label(self) -> str:
        return f"{self.ticker}（{self.company_name}）" if self.company_name else self.ticker


def _to_optional_int(val: Any) -> Optional[int]:
    if val is None or pd.isna(val):
        return None
    try:
        return int(round(float(val)))
    except Exception:
        return None


def build_supply_demand_model(
    ticker: str,
    company_name: str,
    df_margin: pd.DataFrame,
    df_short: pd.DataFrame,
    stock_prices: Dict[str, Dict[str, Any]],
    cutoff_str: str,
) -> SupplyDemandModel:
    """
    共通スキーマの個人信用DF・機関空売りDF・株価履歴から SupplyDemandModel を構築する。
    前日差・キャリーオーバーは cutoff_str より前のルックバック行を含めて計算した後に表示期間へ絞る。
    """
    clean_target = clean_ticker_code(ticker)

    # 1. 銘柄コード正規化フィルタ（英字コード大文字統一）
    if df_margin is not None and not df_margin.empty and "code" in df_margin.columns:
        m_codes = df_margin["code"].map(clean_ticker_code)
        m_all = df_margin.loc[m_codes == clean_target].copy()
    else:
        m_all = pd.DataFrame()

    if df_short is not None and not df_short.empty and "銘柄コード" in df_short.columns:
        s_codes = df_short["銘柄コード"].map(clean_ticker_code)
        s_all = df_short.loc[s_codes == clean_target].copy()
    else:
        s_all = pd.DataFrame()

    short_date_col = "計算年月日" if (not s_all.empty and "計算年月日" in s_all.columns) else "公表日"

    # 2. 全日付軸（ルックバック含む）と表示日付軸の構築
    all_dates_full = set()
    if not m_all.empty and "date" in m_all.columns:
        all_dates_full.update(m_all["date"].dropna().astype(str).tolist())
    if not s_all.empty and short_date_col in s_all.columns:
        all_dates_full.update(s_all[short_date_col].dropna().astype(str).tolist())
    if stock_prices:
        all_dates_full.update(stock_prices.keys())

    chronological_all = sorted(all_dates_full)
    visible_dates_set = {d for d in all_dates_full if d >= cutoff_str}

    if visible_dates_set:
        sorted_dates = sorted(visible_dates_set, reverse=True)
    else:
        today_jst = datetime.datetime.now(JST).date()
        sorted_dates = [
            (today_jst - datetime.timedelta(days=i)).strftime("%Y-%m-%d")
            for i in range(15)
            if (today_jst - datetime.timedelta(days=i)).weekday() < 5
        ][:10]

    # 3. 個人信用辞書の構築（前日差＋平均取得単価6種）
    margin_records: Dict[str, Dict[str, Any]] = {}
    if not m_all.empty and "date" in m_all.columns:
        m_sorted = m_all.sort_values(by="date", ascending=True)
        prev_sell: Optional[float] = None
        prev_buy: Optional[float] = None

        for _, r in m_sorted.iterrows():
            d_str = str(r.get("date", ""))
            sell_gen = float(_to_optional_int(r.get("sell_gen_shs")) or 0)
            sell_std = float(_to_optional_int(r.get("sell_std_shs")) or 0)
            buy_gen = float(_to_optional_int(r.get("buy_gen_shs")) or 0)
            buy_std = float(_to_optional_int(r.get("buy_std_shs")) or 0)

            cur_sell = sell_gen + sell_std
            cur_buy = buy_gen + buy_std

            sell_diff = (cur_sell - prev_sell) if prev_sell is not None else 0.0
            buy_diff = (cur_buy - prev_buy) if prev_buy is not None else 0.0
            prev_sell, prev_buy = cur_sell, cur_buy

            # 金額（過去移行分は None のまま保持し、0 と混同しない）
            s_gen_v = _to_optional_int(r.get("sell_gen_val"))
            s_std_v = _to_optional_int(r.get("sell_std_val"))
            b_gen_v = _to_optional_int(r.get("buy_gen_val"))
            b_std_v = _to_optional_int(r.get("buy_std_val"))

            has_sell_val = (s_gen_v is not None) and (s_std_v is not None)
            has_buy_val = (b_gen_v is not None) and (b_std_v is not None)

            s_tot_v = (s_gen_v + s_std_v) if has_sell_val else None
            b_tot_v = (b_gen_v + b_std_v) if has_buy_val else None

            margin_records[d_str] = {
                "cur_sell": cur_sell,
                "cur_buy": cur_buy,
                "sell_gen": sell_gen,
                "sell_std": sell_std,
                "buy_gen": buy_gen,
                "buy_std": buy_std,
                "sell_diff": sell_diff,
                "buy_diff": buy_diff,
                "sell_tot_val": s_tot_v,
                "sell_gen_val": s_gen_v if has_sell_val else None,
                "sell_std_val": s_std_v if has_sell_val else None,
                "buy_tot_val": b_tot_v,
                "buy_gen_val": b_gen_v if has_buy_val else None,
                "buy_std_val": b_std_v if has_buy_val else None,
                "avg_sell_tot": safe_div(s_tot_v, cur_sell) if has_sell_val else None,
                "avg_sell_gen": safe_div(s_gen_v, sell_gen) if has_sell_val else None,
                "avg_sell_std": safe_div(s_std_v, sell_std) if has_sell_val else None,
                "avg_buy_tot": safe_div(b_tot_v, cur_buy) if has_buy_val else None,
                "avg_buy_gen": safe_div(b_gen_v, buy_gen) if has_buy_val else None,
                "avg_buy_std": safe_div(b_std_v, buy_std) if has_buy_val else None,
            }

    # 4. 機関空売り辞書と時系列差分（全期間ルックバックで正確に構築）
    all_institutions = (
        s_all["機関名"].dropna().unique().tolist()
        if (not s_all.empty and "機関名" in s_all.columns)
        else []
    )
    short_records: Dict[Tuple[str, str], Tuple[float, float]] = {}
    if not s_all.empty and short_date_col in s_all.columns:
        s_sorted = s_all.sort_values(by=short_date_col, ascending=True)
        prev_shares_by_inst: Dict[str, float] = {}
        for d, group in s_sorted.groupby(short_date_col):
            d_str = str(d)
            for _, r in group.iterrows():
                inst = r.get("機関名", "")
                try:
                    shares = float(str(r.get("空売り残高数量", 0)).replace(",", ""))
                except Exception:
                    shares = 0.0
                prev = prev_shares_by_inst.get(inst, 0.0)
                diff = (shares - prev) if prev != 0.0 else 0.0
                prev_shares_by_inst[inst] = shares
                short_records[(d_str, inst)] = (shares, diff)

    # 5. 全営業日キャリーオーバー＆合計残高の算出
    tracking_state = {inst: {"shares": 0.0, "status": "none"} for inst in all_institutions}
    running_inst_shares = {inst: 0.0 for inst in all_institutions}

    daily_inst_data: Dict[Tuple[str, str], Dict[str, Any]] = {}
    daily_total_estimated: Dict[str, Optional[float]] = {}
    total_short_by_date: Dict[str, Optional[float]] = {}

    has_started = False
    sheet_latest_date = (
        s_all[short_date_col].dropna().astype(str).max()
        if (not s_all.empty and short_date_col in s_all.columns)
        else None
    )

    for d in chronological_all:
        day_has_report = any((d, inst) in short_records for inst in all_institutions)
        if day_has_report:
            has_started = True

        day_sum = 0.0
        is_future_or_unreleased = sheet_latest_date is not None and d > sheet_latest_date

        for inst in all_institutions:
            item = short_records.get((d, inst))
            if item and not is_future_or_unreleased:
                shares, diff = item
                if shares > 0:
                    tracking_state[inst] = {"shares": shares, "status": "active"}
                    running_inst_shares[inst] = shares
                    daily_inst_data[(d, inst)] = {
                        "shares": shares,
                        "diff": diff,
                        "is_confirmed": True,
                        "status": "active",
                    }
                    day_sum += shares
                else:
                    tracking_state[inst] = {"shares": 0.0, "status": "released"}
                    running_inst_shares[inst] = 0.0
                    daily_inst_data[(d, inst)] = {
                        "shares": 0.0,
                        "diff": 0.0,
                        "is_confirmed": True,
                        "status": "released",
                    }
            else:
                prev_status = tracking_state[inst]["status"]
                prev_shares = tracking_state[inst]["shares"]

                if is_future_or_unreleased:
                    daily_inst_data[(d, inst)] = {
                        "shares": None,
                        "diff": None,
                        "is_confirmed": False,
                        "status": "none",
                    }
                elif has_started and prev_status == "active" and prev_shares > 0:
                    daily_inst_data[(d, inst)] = {
                        "shares": prev_shares,
                        "diff": None,
                        "is_confirmed": False,
                        "status": "active",
                    }
                    day_sum += prev_shares
                elif prev_status == "released":
                    daily_inst_data[(d, inst)] = {
                        "shares": None,
                        "diff": None,
                        "is_confirmed": False,
                        "status": "released",
                    }
                else:
                    daily_inst_data[(d, inst)] = {
                        "shares": None,
                        "diff": None,
                        "is_confirmed": False,
                        "status": "none",
                    }

        if has_started and not is_future_or_unreleased:
            daily_total_estimated[d] = day_sum
            total_short_by_date[d] = sum(running_inst_shares.values())
        else:
            daily_total_estimated[d] = None
            total_short_by_date[d] = None

    # 表示期間内に残高継続中、または報告（消失含む）があった機関だけを表示対象にする
    visible_institutions = [
        inst
        for inst in all_institutions
        if any(
            (daily_inst_data.get((d, inst), {}).get("status") == "active")
            or (
                daily_inst_data.get((d, inst), {}).get("is_confirmed")
                and daily_inst_data.get((d, inst), {}).get("status") == "released"
            )
            for d in sorted_dates
        )
    ]

    return SupplyDemandModel(
        ticker=clean_target,
        company_name=company_name,
        dates=sorted_dates,
        institutions=visible_institutions,
        margin_records=margin_records,
        short_records=short_records,
        total_short_by_date=total_short_by_date,
        daily_inst_data=daily_inst_data,
        daily_total_estimated=daily_total_estimated,
        price_records=stock_prices,
    )
