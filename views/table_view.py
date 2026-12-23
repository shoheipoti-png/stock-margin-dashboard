"""
views/table_view.py
需給統合HTMLテーブル（個人信用を「残高（株数）」2列と「平均取得単価（円・含み損益率）」2列に分離）
"""
import datetime

from core.analytics import SupplyDemandModel

INSTITUTION_SHORT_NAMES = {
    "barclays": "Barc",
    "goldman": "GOLD",
    "jpm": "JPM",
    "merrill": "MERR",
    "nomura": "Nomu",
    "ubs": "UBS",
    "morgan stanley": "モルガン",
    "モルガン・スタンレー": "モルガン",
    "bnp": "BNP",
    "citigroup": "Citi",
    "citi": "Citi",
    "credit suisse": "CS",
    "societe generale": "SG",
    "integrated core": "Inte",
    "pdt": "PDT",
    "arrowstreet": "Arro",
    "qube": "Qube",
    "jane street": "Jane",
}


def get_short_inst_name(full_name: str) -> str:
    if not full_name:
        return "その他"
    fn_lower = str(full_name).lower()
    for key, val in INSTITUTION_SHORT_NAMES.items():
        if key in fn_lower:
            return val
    return str(full_name)[:6]


def smart_format(val) -> str:
    if val is None or val == "" or val == "-":
        return "-"
    try:
        num = float(str(val).replace(",", ""))
        if abs(num) >= 1_000_000:
            return f"{num / 1_000_000:.2f}M"
        if abs(num) >= 1_000:
            return f"{num / 1_000:.1f}K"
        return f"{int(num):,}"
    except Exception:
        return str(val)


def format_change(num) -> tuple:
    if num is None or num == "" or num == "-":
        return "-", "#666666", "transparent"
    try:
        val = float(str(num).replace(",", ""))
        if val == 0:
            return "0", "#666666", "#f0f2f6"
        color = "#d32f2f" if val > 0 else "#1976d2"
        bg = "#ffebee" if val > 0 else "#e3f2fd"
        sign = "+" if val > 0 else ""
        if abs(val) >= 1_000_000:
            f_str = f"{sign}{val / 1_000_000:.2f}M"
        elif abs(val) >= 1_000:
            f_str = f"{sign}{val / 1_000:.1f}K"
        else:
            f_str = f"{sign}{int(val):,}"
        return f_str, color, bg
    except Exception:
        return str(num), "#666666", "#f0f2f6"


def format_pct(num) -> tuple:
    if num is None:
        return "-", "#666666"
    try:
        val = float(num)
        if val == 0:
            return "0.0%", "#666666"
        color = "#d32f2f" if val > 0 else "#1976d2"
        sign = "+" if val > 0 else ""
        return f"{sign}{val:.1f}%", color
    except Exception:
        return "-", "#666666"


def format_unit_price(val, with_yen: bool = True) -> str:
    if val is None:
        return ""
    try:
        num = float(val)
        txt = f"{num:,.0f}" if num >= 1000 else f"{num:,.1f}"
        return f"{txt}円" if with_yen else txt
    except Exception:
        return ""


def format_pnl_pct(avg_price, close_price, side: str) -> tuple:
    """
    各建玉の含み損益率（終値基準）:
      買残: (終値 - 平均単価) / 平均単価 * 100
      売残: (平均単価 - 終値) / 平均単価 * 100
    """
    if avg_price is None or close_price is None or avg_price <= 0:
        return "", "#666666"
    try:
        if side == "buy":
            pnl = (float(close_price) - float(avg_price)) / float(avg_price) * 100.0
        else:
            pnl = (float(avg_price) - float(close_price)) / float(avg_price) * 100.0
        sign = "+" if pnl > 0 else ""
        col = "#d32f2f" if pnl > 0 else ("#1976d2" if pnl < 0 else "#666666")
        return f"{sign}{pnl:.1f}%", col
    except Exception:
        return "", "#666666"


def _format_pnl_badge(avg_price, close_price, side: str) -> tuple:
    pnl_str, pnl_col = format_pnl_pct(avg_price, close_price, side)
    if not pnl_str:
        return "", "#666666", "transparent"
    if pnl_col == "#d32f2f":
        return pnl_str, pnl_col, "#ffebee"
    if pnl_col == "#1976d2":
        return pnl_str, pnl_col, "#e3f2fd"
    return pnl_str, pnl_col, "#f0f2f6"


def _build_margin_shares_cell_html(tot_shs, diff_shs, gen_shs, std_shs) -> str:
    if tot_shs is None and gen_shs is None and std_shs is None:
        return '<div style="color:#888888 !important;">-</div>'

    tot_str = smart_format(tot_shs)
    chg_str, chg_col, chg_bg = format_change(diff_shs)
    gen_str = smart_format(gen_shs)
    std_str = smart_format(std_shs)

    return (
        f'<div style="font-weight:bold;font-size:0.98em;color:#1a1a1a !important;white-space:nowrap;">{tot_str}</div>'
        f'<div style="margin:2px 0;white-space:nowrap;">'
        f'<span style="color:{chg_col} !important;background-color:{chg_bg} !important;'
        f'font-size:0.80em;padding:1px 4px;border-radius:2px;display:inline-block;">{chg_str}</span>'
        f'</div>'
        f'<div style="color:#555555 !important;font-size:0.80em;white-space:nowrap;">般: {gen_str}</div>'
        f'<div style="color:#555555 !important;font-size:0.80em;white-space:nowrap;">制: {std_str}</div>'
    )


def _build_margin_avg_cell_html(avg_tot, avg_gen, avg_std, close_val, side: str) -> str:
    tot_price_str = format_unit_price(avg_tot, with_yen=True)
    gen_price_str = format_unit_price(avg_gen, with_yen=False)
    std_price_str = format_unit_price(avg_std, with_yen=False)

    if not tot_price_str and not gen_price_str and not std_price_str:
        return '<div style="color:#888888 !important;">-</div>'

    tot_display = tot_price_str if tot_price_str else "-"
    pnl_str, pnl_col, pnl_bg = _format_pnl_badge(avg_tot, close_val, side)
    pnl_title = (
        "買い方の含み損益率: (終値-平均単価)÷平均単価"
        if side == "buy"
        else "売り方の含み損益率: (平均単価-終値)÷平均単価"
    )
    if pnl_str:
        pnl_html = (
            f'<span style="color:{pnl_col} !important;background-color:{pnl_bg} !important;'
            f'font-size:0.80em;font-weight:600;padding:1px 4px;border-radius:2px;display:inline-block;" '
            f'title="{pnl_title}">{pnl_str}</span>'
        )
    else:
        pnl_html = '<span style="color:#999999 !important;font-size:0.80em;">-</span>'

    gen_display = gen_price_str if gen_price_str else "-"
    std_display = std_price_str if std_price_str else "-"

    return (
        f'<div style="font-weight:bold;font-size:0.96em;color:#1a1a1a !important;white-space:nowrap;">{tot_display}</div>'
        f'<div style="margin:2px 0;white-space:nowrap;">{pnl_html}</div>'
        f'<div style="color:#555555 !important;font-size:0.80em;white-space:nowrap;">般: {gen_display}</div>'
        f'<div style="color:#555555 !important;font-size:0.80em;white-space:nowrap;">制: {std_display}</div>'
    )


def render_institution_summary_html(institutions: list, title_label: str) -> str:
    if not institutions:
        return ""
    rows = [
        f'<tr style="background:#fff !important; color:#1a1a1a !important;">'
        f'<td style="padding:6px 8px; border:1px solid #ddd; text-align:center; font-weight:bold; background:#f7f9fa !important; width:50px;">{idx}</td>'
        f'<td style="padding:6px 12px; border:1px solid #ddd; text-align:left; font-size:13px; font-weight:500;">{inst}</td>'
        f'</tr>'
        for idx, inst in enumerate(institutions, 1)
    ]
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="color-scheme" content="light">
    <style>:root {{ color-scheme: light; }} body {{ margin:0; background:#fff !important; color:#1a1a1a !important; font-family:-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }} table {{ width:100%; border-collapse:collapse; background:#fff !important; }}</style>
    </head><body><div style="margin-bottom:8px; border:1px solid #d0d7de; border-radius:6px; overflow:hidden;">
    <div style="background:#262730 !important; color:#fff !important; padding:7px 12px; font-weight:bold; font-size:13px;">🏢 {title_label} 空売り参加機関一覧 ({len(institutions)}社)</div>
    <table><thead><tr style="background:#f0f2f6 !important; color:#333 !important;"><th style="padding:5px 8px; border:1px solid #ddd; width:50px; text-align:center; font-size:12px;">No.</th><th style="padding:5px 12px; border:1px solid #ddd; text-align:left; font-size:12px;">空売り機関名</th></tr></thead>
    <tbody>{"".join(rows)}</tbody></table></div></body></html>"""


def render_main_table_html(model: SupplyDemandModel) -> str:
    institutions = model.institutions
    sorted_dates = model.dates
    inst_count = len(institutions)

    header_tr1 = (
        '<tr style="background-color: #262730 !important; color: #ffffff !important;">'
        '<th rowspan="2" style="border: 1px solid #444; padding: 8px; text-align: center; width: 6%; color: #ffffff !important;">Date</th>'
        '<th rowspan="2" style="border: 1px solid #444; padding: 8px; text-align: center; width: 10%; color: #ffffff !important;">株価<br>前日比</th>'
        '<th rowspan="2" style="border: 1px solid #444; padding: 8px; text-align: center; width: 7%; color: #ffffff !important;">出来高</th>'
    )
    if inst_count > 0:
        header_tr1 += f'<th colspan="{inst_count}" style="border: 1px solid #444; padding: 8px; text-align: center; color: #ffffff !important;">機関投資家の空売り</th>'
    header_tr1 += (
        '<th rowspan="2" style="border: 1px solid #444; padding: 8px; text-align: center; width: 7%; color: #ffffff !important;">全増減<br>(合計)</th>'
        '<th rowspan="2" style="border: 1px solid #444; padding: 8px; text-align: center; width: 6%; color: #ffffff !important;">信用倍率</th>'
        '<th colspan="2" style="border: 1px solid #444; border-left: 2px solid #777; padding: 8px 4px; text-align: center; color: #ffffff !important; white-space: nowrap;">個人信用残 (株数)</th>'
        '<th colspan="2" style="border: 1px solid #444; border-left: 2px solid #777; padding: 8px 4px; text-align: center; color: #ffffff !important; white-space: nowrap;" title="%は各建玉の含み損益率（買: (終値-単価)÷単価 / 売: (単価-終値)÷単価）">平均取得単価 (円・損益%)</th>'
        '</tr>'
    )

    header_tr2 = '<tr style="background-color: #3b3c43 !important; color: #ffffff !important;">'
    for idx, inst in enumerate(institutions, 1):
        short_label = get_short_inst_name(inst)
        header_tr2 += f'<th style="border: 1px solid #555; padding: 6px; text-align: center; color: #ffffff !important;" title="{inst}">{idx}<br>{short_label}</th>'
    header_tr2 += (
        '<th style="border: 1px solid #555; border-left: 2px solid #777; padding: 6px 4px; text-align: center; width: 7.5%; color: #ffffff !important;">売</th>'
        '<th style="border: 1px solid #555; padding: 6px 4px; text-align: center; width: 7.5%; color: #ffffff !important;">買</th>'
        '<th style="border: 1px solid #555; border-left: 2px solid #777; padding: 6px 4px; text-align: center; width: 6.5%; color: #ffffff !important;">売</th>'
        '<th style="border: 1px solid #555; padding: 6px 4px; text-align: center; width: 6.5%; color: #ffffff !important;">買</th>'
        '</tr>'
    )

    rows_html = []
    for i, d in enumerate(sorted_dates):
        try:
            dt = datetime.datetime.strptime(d, "%Y-%m-%d")
            date_str = dt.strftime("%m/%d<br>%a")
        except Exception:
            date_str = d

        prev_d = sorted_dates[i + 1] if i + 1 < len(sorted_dates) else None
        prev_price_info = model.price_records.get(prev_d) if prev_d else None

        # 1. 株価・出来高セル
        price_info = model.price_records.get(d)
        close_val = None
        if price_info:
            pct_val = price_info.get("pct", 0)
            close_val = price_info.get("close")
            cur_vol = price_info.get("volume", 0)
            vol_str = smart_format(cur_vol)

            if prev_price_info and close_val is not None and prev_price_info.get("close") is not None:
                p_diff = close_val - prev_price_info["close"]
                sign_diff = "+" if p_diff > 0 else ""
                diff_text = f" ({sign_diff}{p_diff:,.0f}円)"
            else:
                diff_text = ""

            close_display = f"{close_val:,.0f}円{diff_text}" if close_val is not None else "-"
            pct_display, _ = format_pct(pct_val)

            if pct_val > 0:
                p_col, p_bg = "#d32f2f", "#ffebee"
            elif pct_val < 0:
                p_col, p_bg = "#1976d2", "#e3f2fd"
            else:
                p_col, p_bg = "#333333", "#f0f2f6"

            price_cell_html = (
                f'<div style="font-weight: bold; font-size: 0.92em; color: {p_col} !important; background-color: {p_bg} !important; padding: 2px 4px; border-radius: 3px; display: inline-block; white-space: nowrap;">{close_display}</div>'
                f'<div style="font-weight: 500; font-size: 0.8em; color: {p_col} !important; margin-top: 2px;">{pct_display}</div>'
            )

            if prev_price_info and cur_vol is not None and prev_price_info.get("volume") is not None:
                v_diff = cur_vol - prev_price_info["volume"]
                v_col, v_bg = (
                    ("#d32f2f", "#ffebee")
                    if v_diff > 0
                    else (("#1976d2", "#e3f2fd") if v_diff < 0 else ("#333333", "#f0f2f6"))
                )
            else:
                v_col, v_bg = "#333333", "transparent"

            vol_cell_html = f'<div style="font-weight: bold; font-size: 0.92em; color: {v_col} !important; background-color: {v_bg} !important; padding: 2px 4px; border-radius: 3px; display: inline-block;">{vol_str}</div>'
        else:
            price_cell_html = '<div style="color: #666666 !important;">-</div>'
            vol_cell_html = '<div style="color: #666666 !important;">-</div>'

        # 2. 機関別セル
        inst_tds = ""
        for inst in institutions:
            inst_obj = model.daily_inst_data.get((d, inst), {})
            status = inst_obj.get("status", "none")
            is_confirmed = inst_obj.get("is_confirmed", False)
            shares = inst_obj.get("shares")
            diff = inst_obj.get("diff")

            if status == "released" and is_confirmed:
                inst_tds += (
                    '<td style="text-align: center; vertical-align: middle; border: 1px solid #ddd; padding: 6px; background-color: #ffffff !important;">'
                    '<div style="font-weight: bold; font-size: 0.85em; color: #777777 !important; background-color: #f0f2f6; border-radius: 3px; padding: 2px;">消失 (&lt;0.5%)</div>'
                    '</td>'
                )
            elif is_confirmed and status == "active" and shares is not None:
                d_str, d_col, d_bg = format_change(diff)
                inst_tds += (
                    '<td style="text-align: center; vertical-align: middle; border: 1px solid #ddd; padding: 6px; background-color: #ffffff !important; color: #1a1a1a !important;">'
                    f'<div style="font-weight: bold; font-size: 0.92em; color: #1a1a1a !important;">{smart_format(shares)}</div>'
                    f'<div style="color: {d_col} !important; background-color: {d_bg} !important; font-size: 0.8em; padding: 1px; border-radius: 2px;">{d_str}</div>'
                    '</td>'
                )
            elif not is_confirmed and status == "active" and shares is not None:
                inst_tds += (
                    '<td style="text-align: center; vertical-align: middle; border: 1px solid #ddd; padding: 6px; background-color: #fafbfc !important; color: #666666 !important;">'
                    f'<div style="font-size: 0.9em; color: #666666 !important;" title="直近の報告値を保持">({smart_format(shares)})</div>'
                    '<div style="color: #999999 !important; font-size: 0.75em;">変動なし</div>'
                    '</td>'
                )
            else:
                inst_tds += '<td style="text-align: center; vertical-align: middle; border: 1px solid #ddd; padding: 6px; background-color: #ffffff !important; color: #888888 !important;">-</td>'

        # 3. 全増減セル
        cur_tot = model.daily_total_estimated.get(d)
        prev_tot = model.daily_total_estimated.get(prev_d) if prev_d else None
        if cur_tot is not None:
            tot_str = smart_format(cur_tot)
            if prev_tot is not None:
                all_diff_str, all_diff_col, all_diff_bg = format_change(cur_tot - prev_tot)
            else:
                all_diff_str, all_diff_col, all_diff_bg = "-", "#666", "transparent"
            all_change_html = (
                f'<div style="font-weight: bold; font-size: 0.92em; color: #1a1a1a !important;">{tot_str}</div>'
                f'<div style="color: {all_diff_col} !important; background-color: {all_diff_bg} !important; font-size: 0.8em; padding: 1px; border-radius: 2px; margin-top: 2px;">{all_diff_str}</div>'
            )
        else:
            all_change_html = '<div style="color: #888888 !important;">-</div>'

        # 4. 信用倍率 & 個人信用残（株数） & 平均取得単価（円・含み損益率）
        m_info = model.margin_records.get(d)
        if m_info is not None:
            cur_sell = m_info["cur_sell"]
            cur_buy = m_info["cur_buy"]

            if cur_sell and cur_sell > 0 and cur_buy is not None:
                ratio = cur_buy / cur_sell
                ratio_str = f"{ratio:.2f}倍"
                if ratio < 1.0:
                    r_col, r_bg = "#1976d2", "#e3f2fd"
                elif ratio >= 10.0:
                    r_col, r_bg = "#d32f2f", "#ffebee"
                else:
                    r_col, r_bg = "#1a1a1a", "#f0f2f6"
            else:
                ratio_str, r_col, r_bg = "-", "#888888", "transparent"

            sell_shs_html = _build_margin_shares_cell_html(
                tot_shs=cur_sell,
                diff_shs=m_info.get("sell_diff"),
                gen_shs=m_info.get("sell_gen"),
                std_shs=m_info.get("sell_std"),
            )
            buy_shs_html = _build_margin_shares_cell_html(
                tot_shs=cur_buy,
                diff_shs=m_info.get("buy_diff"),
                gen_shs=m_info.get("buy_gen"),
                std_shs=m_info.get("buy_std"),
            )
            sell_avg_html = _build_margin_avg_cell_html(
                avg_tot=m_info.get("avg_sell_tot"),
                avg_gen=m_info.get("avg_sell_gen"),
                avg_std=m_info.get("avg_sell_std"),
                close_val=close_val,
                side="sell",
            )
            buy_avg_html = _build_margin_avg_cell_html(
                avg_tot=m_info.get("avg_buy_tot"),
                avg_gen=m_info.get("avg_buy_gen"),
                avg_std=m_info.get("avg_buy_std"),
                close_val=close_val,
                side="buy",
            )
        else:
            ratio_str, r_col, r_bg = "-", "#888888", "transparent"
            empty_cell = '<div style="color:#888888 !important;">-</div>'
            sell_shs_html = empty_cell
            buy_shs_html = empty_cell
            sell_avg_html = empty_cell
            buy_avg_html = empty_cell

        margin_ratio_html = (
            f'<div style="font-weight: bold; font-size: 0.92em; color: {r_col} !important; '
            f'background-color: {r_bg} !important; padding: 2px 4px; border-radius: 3px; display: inline-block; white-space: nowrap;">'
            f'{ratio_str}</div>'
        )

        row_html = (
            '<tr style="background-color: #ffffff !important;">'
            f'<td style="text-align: center; vertical-align: middle; border: 1px solid #ddd; padding: 6px; background-color: #ffffff !important; color: #1a1a1a !important;">{date_str}</td>'
            f'<td style="text-align: center; vertical-align: middle; border: 1px solid #ddd; padding: 6px; background-color: #ffffff !important; color: #1a1a1a !important;">{price_cell_html}</td>'
            f'<td style="text-align: center; vertical-align: middle; border: 1px solid #ddd; padding: 6px; background-color: #ffffff !important; color: #1a1a1a !important;">{vol_cell_html}</td>'
            f'{inst_tds}'
            f'<td style="text-align: center; vertical-align: middle; border: 1px solid #ddd; padding: 6px; background-color: #ffffff !important; color: #1a1a1a !important;">{all_change_html}</td>'
            f'<td style="text-align: center; vertical-align: middle; border: 1px solid #ddd; padding: 6px; background-color: #ffffff !important; color: #1a1a1a !important;">{margin_ratio_html}</td>'
            f'<td style="text-align: center; vertical-align: middle; border: 1px solid #ddd; border-left: 2px solid #b0bec5; padding: 6px 5px; line-height: 1.35; background-color: #ffffff !important; color: #1a1a1a !important;">{sell_shs_html}</td>'
            f'<td style="text-align: center; vertical-align: middle; border: 1px solid #ddd; padding: 6px 5px; line-height: 1.35; background-color: #ffffff !important; color: #1a1a1a !important;">{buy_shs_html}</td>'
            f'<td style="text-align: center; vertical-align: middle; border: 1px solid #ddd; border-left: 2px solid #b0bec5; padding: 6px 5px; line-height: 1.35; background-color: #ffffff !important; color: #1a1a1a !important;">{sell_avg_html}</td>'
            f'<td style="text-align: center; vertical-align: middle; border: 1px solid #ddd; padding: 6px 5px; line-height: 1.35; background-color: #ffffff !important; color: #1a1a1a !important;">{buy_avg_html}</td>'
            '</tr>'
        )
        rows_html.append(row_html)

    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="color-scheme" content="light">'
        '<style>:root { color-scheme: light; } body { margin:0; background:#fff !important; color:#1a1a1a !important; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }</style>'
        '</head><body>'
        '<table style="width:100%; border-collapse: collapse; font-size: 13px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); background-color: #ffffff !important;">'
        f'<thead>{header_tr1}{header_tr2}</thead>'
        f'<tbody>{"".join(rows_html)}</tbody>'
        '</table></body></html>'
    )
