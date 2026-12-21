"""
app.py
株価・信用残（株数＋平均取得単価）・機関空売りダッシュボード エントリポイント
"""
import datetime
import re

import streamlit as st
import streamlit.components.v1 as components

from core.analytics import build_supply_demand_model
from core.data_loader import (
    get_secret,
    get_stock_prices,
    jst_today,
    load_margin_for_ticker,
    load_short_for_ticker,
)
from core.utils import clean_ticker_code
from core.yahoo_scraper import fetch_yahoo_complete_data
from views.chart_view import render_combined_chart
from views.table_view import render_institution_summary_html, render_main_table_html
from views.tv_panel_view import render_tv_panel
from views.watchlist_manager import (
    init_watchlist_state,
    is_favorite,
    render_watchlist_ui,
    toggle_favorite,
)

DAYS_MAP = {"直近1ヶ月": 30, "直近3ヶ月": 90, "直半年": 180, "1年": 365}


def prepare_supply_demand_data(clean_target: str, period_option: str):
    """通常画面・TVパネル共通のデータ取得・最新株価補完・需給モデル構築"""
    selected_days = DAYS_MAP.get(period_option, 30)
    cutoff_str = (jst_today() - datetime.timedelta(days=selected_days)).strftime("%Y-%m-%d")

    stock_data = fetch_yahoo_complete_data(clean_target)

    company_name = stock_data.get("company_name", "").strip()
    if not company_name:
        for item in st.session_state.get("watchlist", []):
            if clean_ticker_code(item.get("code", "")) == clean_target:
                company_name = item.get("name", "").strip()
                break

    df_margin, margin_source = load_margin_for_ticker(clean_target, cutoff_str)
    df_short = load_short_for_ticker(clean_target)
    stock_prices = get_stock_prices(clean_target)

    # 深夜・未確定日足の終値・前日比自動補完処理
    if stock_prices and stock_data.get("price"):
        latest_p_date = max(stock_prices.keys())
        try:
            y_price_val = float(str(stock_data["price"]).replace(",", ""))
            if stock_prices[latest_p_date].get("close") is None:
                stock_prices[latest_p_date]["close"] = y_price_val

            if stock_prices[latest_p_date].get("pct", 0.0) == 0.0 and stock_data.get("change_pct"):
                m_p = re.search(r"([+-]?[0-9.]+)", str(stock_data["change_pct"]))
                if m_p:
                    stock_prices[latest_p_date]["pct"] = float(m_p.group(1))
        except Exception:
            pass

    model = build_supply_demand_model(
        ticker=clean_target,
        company_name=company_name,
        df_margin=df_margin,
        df_short=df_short,
        stock_prices=stock_prices,
        cutoff_str=cutoff_str,
    )
    return stock_data, company_name, model, margin_source


# クエリパラメータ判定
query_mode = st.query_params.get("mode", "")
query_ticker = st.query_params.get("ticker", "")
is_tv_panel = (query_mode == "tv_panel")

st.set_page_config(
    page_title="株価・信用残・機関空売りダッシュボード",
    layout="wide",
    initial_sidebar_state="collapsed" if is_tv_panel else "expanded",
)

# アプローチ2：TV下部パネルモード
if is_tv_panel:
    render_tv_panel(clean_ticker_code(query_ticker), prepare_supply_demand_data)
    st.stop()

# ==============================================================================
# 通常ダッシュボードモード
# ==============================================================================
init_watchlist_state()

if "active_view" not in st.session_state:
    st.session_state.active_view = "supply_demand"

with st.sidebar:
    st.header("📋 ウォッチリスト")
    st.caption("クリックで即時分析 / ✕で削除")
    render_watchlist_ui()
    st.divider()

st.title("株価・信用残・機関空売りダッシュボード")

if "current_ticker" not in st.session_state:
    st.session_state.current_ticker = "6315"

ticker = st.text_input("銘柄コード（4桁）を入力してください", value=st.session_state.current_ticker)
if ticker != st.session_state.current_ticker:
    st.session_state.current_ticker = ticker

if ticker:
    clean_target = clean_ticker_code(ticker)

    # A. 詳細ビュー
    if st.session_state.active_view == "detail":
        stock_data = fetch_yahoo_complete_data(clean_target)
        company_name = stock_data.get("company_name", "").strip()
        title_label = f"{clean_target}（{company_name}）" if company_name else clean_target

        col_back, col_d_title = st.columns([0.15, 0.85])
        with col_back:
            if st.button("⬅ 需給画面へ戻る", use_container_width=True):
                st.session_state.active_view = "supply_demand"
                st.rerun()
        with col_d_title:
            st.subheader(f"📑 {title_label} の詳細データ分析")
        st.info("💡 詳細データ分析画面（日証金速報・信用倍率推移など）は現在設計・準備中です。")

    # B. 需給メインビュー
    else:
        period_option = st.selectbox("表示期間を選択：", list(DAYS_MAP.keys()), index=0)
        stock_data, company_name, model, margin_source = prepare_supply_demand_data(clean_target, period_option)

        if margin_source == "sheets_fallback":
            st.warning("⚠️ GitHub ReleasesのParquet取得に失敗したため、バックアップ用スプレッドシート（株数のみ）へ自動切替中です。")

        title_label = model.title_label
        fav_status = is_favorite(clean_target)
        btn_label = "★ 削除" if fav_status else "★ 追加"

        col_title, col_fav, col_detail, _ = st.columns([0.45, 0.12, 0.18, 0.25])
        with col_title:
            st.subheader(f"{title_label} のデータ分析")
        with col_fav:
            st.write("")
            if st.button(btn_label, use_container_width=True):
                toggle_favorite(clean_target, company_name)
                st.rerun()
        with col_detail:
            st.write("")
            if st.button("🔍 詳細データ ➔", use_container_width=True):
                st.session_state.active_view = "detail"
                st.rerun()

        s_bg = stock_data.get("settlement_bg", "#f0f2f6")
        s_col = stock_data.get("settlement_color", "#333333")
        s_date = stock_data.get("settlement_date", "-")

        fund_html = f"""
        <div style="background-color: #f8f9fa; border: 1px solid #e1e4e8; border-radius: 6px; padding: 7px 12px; margin-bottom: 12px; font-size: 13px; color: #333; display: flex; flex-wrap: wrap; gap: 16px; align-items: center;">
            <div><span style="color: #666;">市場/貸借:</span> <b>{stock_data.get('market', '-')} / {stock_data.get('margin_type', '貸借')}</b></div>
            <div><span style="color: #666;">業種:</span> <b>{stock_data.get('industry', '-')}</b></div>
            <div><span style="color: #666;">時価総額:</span> <b>{stock_data.get('market_cap', '-')}</b></div>
            <div><span style="color: #666;">予想PER:</span> <b>{stock_data.get('per', '-')}</b></div>
            <div><span style="color: #666;">実績PBR:</span> <b>{stock_data.get('pbr', '-')}</b></div>
            <div><span style="color: #666;">配当利回り:</span> <b>{stock_data.get('dividend_yield', '-')}</b></div>
            <div>
                <span style="color: #666;">決算予定:</span>
                <span style="background-color: {s_bg}; color: {s_col}; padding: 2px 8px; border-radius: 4px; font-weight: bold; display: inline-block;">
                    {s_date}
                </span>
            </div>
        </div>
        """
        st.markdown(fund_html, unsafe_allow_html=True)

        tse_price = f"{stock_data['price']} 円" if stock_data["price"] else "-"
        tse_delta = (
            f"{stock_data['change_val']} ({stock_data['change_pct']})"
            if stock_data["change_val"] and stock_data["change_pct"]
            else stock_data["change_val"]
        )
        pts_price = f"{stock_data['pts_price']} 円" if stock_data["pts_price"] else "-"
        pts_delta = (
            f"{stock_data['pts_diff_val']} ({stock_data['pts_diff_pct']})"
            if stock_data["pts_diff_val"] and stock_data["pts_diff_pct"]
            else stock_data["pts_diff_val"]
        )

        q_col1, q_col2, _ = st.columns([0.30, 0.30, 0.40])
        with q_col1:
            st.metric(label="リアルタイム株価 / 前日比・騰落率", value=tse_price, delta=tse_delta)
        with q_col2:
            st.metric(label="夜間PTS株価 / 東証終値比", value=pts_price, delta=pts_delta)

        c_check1, c_check2, c_check3, c_check4 = st.columns([0.23, 0.19, 0.27, 0.31])
        with c_check1:
            show_price = st.checkbox("📈 株価推移（右軸）", value=True)
        with c_check2:
            show_ratio = st.checkbox("⚖️ 信用倍率", value=False)
        with c_check3:
            show_avg_cost = st.checkbox("💰 平均単価（売/買）", value=True)
        with c_check4:
            show_tv = st.checkbox("📊 TradingViewを表示 (PC用)", value=False)

        if show_tv:
            tv_layout_id = get_secret("TV_LAYOUT_ID")
            if tv_layout_id:
                tv_url = f"https://jp.tradingview.com/chart/{tv_layout_id}/?symbol=TSE:{clean_target}"
                components.iframe(tv_url, height=650, scrolling=False)
            else:
                st.warning("TV_LAYOUT_ID が Streamlit Secrets に未登録です。")

        fig = render_combined_chart(
            model=model,
            show_price_line=show_price,
            show_margin_ratio=show_ratio,
            show_avg_cost=show_avg_cost,
        )
        st.plotly_chart(
            fig,
            use_container_width=True,
            config={"scrollZoom": False, "displayModeBar": False, "doubleClick": False},
        )

        if model.institutions:
            inst_summary_html = render_institution_summary_html(model.institutions, model.title_label)
            components.html(inst_summary_html, height=min(180, 40 + len(model.institutions) * 28), scrolling=True)

        html_table = render_main_table_html(model=model)
        components.html(html_table, height=750, scrolling=True)
