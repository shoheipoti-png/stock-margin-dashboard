"""
views/chart_view.py
信用残・機関空売り・出来高、株価（右軸）、平均取得単価（売/買）、信用倍率の複合Plotlyグラフ
"""
import plotly.graph_objects as go

from core.analytics import SupplyDemandModel


def render_combined_chart(
    model: SupplyDemandModel,
    show_price_line: bool = True,
    show_margin_ratio: bool = False,
    show_avg_cost: bool = False,
) -> go.Figure:
    raw_dates = sorted(model.dates)
    title_label = model.title_label
    display_dates = [d[5:] if len(d) >= 10 and d[4] == "-" else d for d in raw_dates]

    vol_list = []
    vol_colors = []
    buy_shares = []
    sell_shares = []
    avg_buy_list = []
    avg_sell_list = []
    inst_shares = []
    price_list = []
    ratio_list = []

    for d in raw_dates:
        p_info = model.price_records.get(d)
        if p_info:
            vol = p_info.get("volume", 0)
            pct = p_info.get("pct", 0.0)
            close = p_info.get("close")
            vol_list.append(vol)
            price_list.append(close)
            if pct > 0:
                vol_colors.append("rgba(239, 83, 80, 0.45)")
            elif pct < 0:
                vol_colors.append("rgba(66, 165, 245, 0.45)")
            else:
                vol_colors.append("rgba(189, 189, 189, 0.45)")
        else:
            vol_list.append(0)
            vol_colors.append("rgba(189, 189, 189, 0.30)")
            price_list.append(None)

        m_info = model.margin_records.get(d)
        if m_info:
            b_val = m_info.get("cur_buy")
            s_val = m_info.get("cur_sell")
            buy_shares.append(b_val)
            sell_shares.append(s_val)
            avg_buy_list.append(m_info.get("avg_buy_tot"))
            avg_sell_list.append(m_info.get("avg_sell_tot"))
            if s_val and s_val > 0 and b_val is not None:
                ratio_list.append(round(b_val / s_val, 2))
            else:
                ratio_list.append(None)
        else:
            buy_shares.append(None)
            sell_shares.append(None)
            avg_buy_list.append(None)
            avg_sell_list.append(None)
            ratio_list.append(None)

        inst_shares.append(model.total_short_by_date.get(d))

    has_price = show_price_line and any(p is not None for p in price_list)
    has_avg_buy = show_avg_cost and any(v is not None for v in avg_buy_list)
    has_avg_sell = show_avg_cost and any(v is not None for v in avg_sell_list)
    has_price_axis = has_price or has_avg_buy or has_avg_sell
    has_ratio = show_margin_ratio and any(r is not None for r in ratio_list)

    fig = go.Figure()

    # 1. 出来高バー（左軸）
    fig.add_trace(
        go.Bar(
            x=display_dates,
            y=vol_list,
            name="出来高",
            marker=dict(color=vol_colors),
            hovertemplate="出来高: %{y:,.0f}株<extra></extra>",
            yaxis="y1",
        )
    )

    # 2. 個人買残ライン（左軸）
    fig.add_trace(
        go.Scatter(
            x=display_dates,
            y=buy_shares,
            mode="lines+markers",
            name="個人 買残合計",
            line=dict(color="#d32f2f", width=2),
            hovertemplate="買残: %{y:,.0f}株<extra></extra>",
            yaxis="y1",
        )
    )

    # 3. 個人売残ライン（左軸）
    fig.add_trace(
        go.Scatter(
            x=display_dates,
            y=sell_shares,
            mode="lines+markers",
            name="個人 売残合計",
            line=dict(color="#1976d2", width=2),
            hovertemplate="売残: %{y:,.0f}株<extra></extra>",
            yaxis="y1",
        )
    )

    # 4. 機関空売り合計ライン（左軸・点線）
    if any(v is not None and v > 0 for v in inst_shares):
        fig.add_trace(
            go.Scatter(
                x=display_dates,
                y=inst_shares,
                mode="lines+markers",
                name="機関空売り合計",
                line=dict(color="#ff9800", width=2, dash="dot"),
                hovertemplate="機関空売り: %{y:,.0f}株<extra></extra>",
                yaxis="y1",
            )
        )

    # 5. 株価ライン（右軸 y2）
    if has_price:
        fig.add_trace(
            go.Scatter(
                x=display_dates,
                y=price_list,
                mode="lines+markers",
                name="株価 (終値)",
                line=dict(color="#37474f", width=2.5),
                marker=dict(size=5, color="#37474f"),
                hovertemplate="株価: %{y:,.1f}円<extra></extra>",
                yaxis="y2",
            )
        )

    # 6. 平均取得単価ライン（右軸 y2・破線）
    if has_avg_buy:
        fig.add_trace(
            go.Scatter(
                x=display_dates,
                y=avg_buy_list,
                mode="lines+markers",
                name="買残 平均単価",
                line=dict(color="#e53935", width=1.8, dash="dash"),
                marker=dict(size=6, symbol="diamond", color="#e53935"),
                hovertemplate="買平均単価: %{y:,.1f}円<extra></extra>",
                yaxis="y2",
                connectgaps=False,
            )
        )

    if has_avg_sell:
        fig.add_trace(
            go.Scatter(
                x=display_dates,
                y=avg_sell_list,
                mode="lines+markers",
                name="売残 平均単価",
                line=dict(color="#1e88e5", width=1.8, dash="dash"),
                marker=dict(size=6, symbol="diamond", color="#1e88e5"),
                hovertemplate="売平均単価: %{y:,.1f}円<extra></extra>",
                yaxis="y2",
                connectgaps=False,
            )
        )

    # 7. 信用倍率ライン
    if has_ratio:
        target_ratio_yaxis = "y3" if has_price_axis else "y2"
        fig.add_trace(
            go.Scatter(
                x=display_dates,
                y=ratio_list,
                mode="lines+markers",
                name="信用倍率",
                line=dict(color="#8e24aa", width=2, dash="dashdot"),
                marker=dict(size=5, color="#8e24aa"),
                hovertemplate="信用倍率: %{y:.2f}倍<extra></extra>",
                yaxis=target_ratio_yaxis,
            )
        )

    right_margin = 80 if (has_price_axis and has_ratio) else (55 if (has_price_axis or has_ratio) else 40)
    layout_args = dict(
        title=f"{title_label} 信用残・機関空売り・出来高推移",
        dragmode=False,
        hovermode="x unified",
        margin=dict(l=40, r=right_margin, t=50, b=30),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        template="plotly_white",
        bargap=0.35,
        xaxis=dict(type="category", title_text="日付", fixedrange=True, tickangle=0),
        yaxis=dict(title_text="株数（出来高 / 信用残）", fixedrange=True),
    )

    if has_price_axis:
        y2_title = "株価 / 平均単価（円）" if (has_avg_buy or has_avg_sell) else "株価（円）"
        layout_args["yaxis2"] = dict(
            title_text=y2_title,
            overlaying="y",
            side="right",
            fixedrange=True,
            showgrid=False,
        )

    if has_ratio:
        if has_price_axis:
            layout_args["yaxis3"] = dict(
                title_text="信用倍率（倍）",
                overlaying="y",
                side="right",
                position=0.96,
                fixedrange=True,
                showgrid=False,
            )
        else:
            layout_args["yaxis2"] = dict(
                title_text="信用倍率（倍）",
                overlaying="y",
                side="right",
                fixedrange=True,
                showgrid=False,
            )

    fig.update_layout(**layout_args)
    return fig
