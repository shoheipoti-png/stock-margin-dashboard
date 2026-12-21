"""
views/watchlist_manager.py
ウォッチリストのGoogleスプレッドシート永続化およびサイドバーUI
"""
import streamlit as st

from core.data_loader import get_cached_gspread_client, get_secret
from core.gcp_client import safe_overwrite_worksheet
from core.utils import clean_ticker_code

DEFAULT_WATCHLIST = [
    {"code": "6315", "name": "TOWA"},
    {"code": "6323", "name": "ローツェ"},
    {"code": "285A", "name": "キオクシアHD"},
    {"code": "6857", "name": "アドバンテスト"},
]


def get_watchlist_worksheet():
    sheet_id = get_secret("WATCHLIST_SPREADSHEET_ID")
    if not sheet_id:
        return None
    client = get_cached_gspread_client()
    if not client:
        return None
    try:
        return client.open_by_key(sheet_id).sheet1
    except Exception:
        return None


def load_watchlist_from_sheet():
    try:
        ws = get_watchlist_worksheet()
        if not ws:
            return DEFAULT_WATCHLIST.copy()

        all_values = ws.get_all_values()
        if not all_values or len(all_values) <= 1:
            save_watchlist_to_sheet(DEFAULT_WATCHLIST)
            return DEFAULT_WATCHLIST.copy()

        watchlist = []
        for row in all_values[1:]:
            if not row:
                continue
            c = clean_ticker_code(row[0])
            n = str(row[1]).strip() if len(row) > 1 else ""
            if c and c != "CODE":
                watchlist.append({"code": c, "name": n})

        return watchlist if watchlist else DEFAULT_WATCHLIST.copy()
    except Exception:
        return DEFAULT_WATCHLIST.copy()


def save_watchlist_to_sheet(items):
    try:
        ws = get_watchlist_worksheet()
        if not ws:
            st.sidebar.warning("WATCHLIST_SPREADSHEET_ID または認証設定が未登録です。")
            return

        old_row_count = len(ws.get_all_values())
        rows = [["code", "name"]]
        for item in items:
            c = item.get("code") if isinstance(item, dict) else item
            n = item.get("name", "") if isinstance(item, dict) else ""
            rows.append([clean_ticker_code(c), str(n).strip()])

        safe_overwrite_worksheet(ws, rows, old_row_count=old_row_count)
    except Exception as e:
        st.sidebar.error(f"シート保存失敗: {e}")


def init_watchlist_state():
    if "watchlist" not in st.session_state:
        st.session_state.watchlist = load_watchlist_from_sheet()


def toggle_favorite(code, name=""):
    code_str = clean_ticker_code(code)
    current = st.session_state.watchlist
    existing_codes = [
        clean_ticker_code(item.get("code") if isinstance(item, dict) else item)
        for item in current
    ]

    if code_str in existing_codes:
        st.session_state.watchlist = [
            item
            for item in current
            if clean_ticker_code(item.get("code") if isinstance(item, dict) else item) != code_str
        ]
    else:
        display_name = name if name else code_str
        st.session_state.watchlist.append({"code": code_str, "name": display_name})

    save_watchlist_to_sheet(st.session_state.watchlist)


def is_favorite(code):
    code_str = clean_ticker_code(code)
    current = st.session_state.get("watchlist", [])
    existing_codes = [
        clean_ticker_code(item.get("code") if isinstance(item, dict) else item)
        for item in current
    ]
    return code_str in existing_codes


def remove_item(code):
    code_str = clean_ticker_code(code)
    st.session_state.watchlist = [
        item
        for item in st.session_state.watchlist
        if clean_ticker_code(item.get("code") if isinstance(item, dict) else item) != code_str
    ]
    save_watchlist_to_sheet(st.session_state.watchlist)


def move_item_by_code(code, direction):
    code_str = clean_ticker_code(code)
    items = st.session_state.watchlist
    idx = -1
    for i, it in enumerate(items):
        c = clean_ticker_code(it.get("code") if isinstance(it, dict) else it)
        if c == code_str:
            idx = i
            break
    if idx == -1:
        return
    new_idx = idx + direction
    if 0 <= new_idx < len(items):
        items[idx], items[new_idx] = items[new_idx], items[idx]
        st.session_state.watchlist = items
        save_watchlist_to_sheet(items)


def render_watchlist_ui():
    watchlist = st.session_state.watchlist
    if not watchlist:
        st.info("「★ 追加」でお気に入り銘柄を登録できます")
        return

    st.markdown("""
        <style>
        div[data-testid="stSidebar"] div.row-widget.stButton > button {
            text-align: left !important;
            padding: 6px 10px !important;
            font-size: 13.5px !important;
            font-weight: 500 !important;
            min-height: 38px !important;
            border-radius: 6px !important;
            border: 1px solid #e0e0e0 !important;
            background-color: #ffffff !important;
            box-shadow: 0 1px 2px rgba(0,0,0,0.04) !important;
        }
        div[data-testid="stSidebar"] div.row-widget.stButton > button:hover {
            border-color: #2962ff !important;
            color: #2962ff !important;
        }
        </style>
    """, unsafe_allow_html=True)

    for idx, item in enumerate(watchlist):
        c_code = item.get("code") if isinstance(item, dict) else item
        c_name = item.get("name") if isinstance(item, dict) else ""

        col_main, col_del = st.columns([0.82, 0.18])
        with col_main:
            label = f"**{c_code}**  {c_name[:5]}" if c_name else f"**{c_code}**"
            if st.button(label, key=f"btn_sel_{c_code}_{idx}", use_container_width=True):
                st.session_state.current_ticker = c_code
                st.rerun()

        with col_del:
            if st.button("✕", key=f"btn_del_{c_code}_{idx}", help=f"{c_code} を削除", use_container_width=True):
                remove_item(c_code)
                st.rerun()

    st.markdown("---")

    with st.expander("📝 テキストで一括並び替え", expanded=False):
        st.caption("行をカット＆ペーストで並び替えて「並び順を反映」を押してください")
        lines = [
            f"{it.get('code', '')} {it.get('name', '')}".strip() if isinstance(it, dict) else str(it)
            for it in watchlist
        ]
        edited_text = st.text_area(
            "ウォッチリスト一覧（編集可）",
            value="\n".join(lines),
            height=180,
            key="batch_reorder_textarea",
        )

        if st.button("並び順を反映", key="btn_apply_batch", use_container_width=True):
            new_lines = [l.strip() for l in edited_text.splitlines() if l.strip()]
            new_watchlist = []
            item_map = {
                clean_ticker_code(it.get("code") if isinstance(it, dict) else it): it
                for it in watchlist
            }

            for line in new_lines:
                parts = line.split(maxsplit=1)
                c = clean_ticker_code(parts[0])
                n = parts[1] if len(parts) > 1 else ""
                if c in item_map:
                    orig = item_map[c]
                    orig_name = orig.get("name") if isinstance(orig, dict) else n
                    new_watchlist.append({"code": c, "name": orig_name})
                else:
                    new_watchlist.append({"code": c, "name": n})

            st.session_state.watchlist = new_watchlist
            save_watchlist_to_sheet(new_watchlist)
            st.rerun()

    with st.expander("↕️ 単品で並び順の微調整", expanded=False):
        options = [
            f"{it.get('code', '')} {it.get('name', '')}".strip()
            for it in watchlist
        ]
        selected_target = st.selectbox("微調整する銘柄を選択", options, key="reorder_target_select")
        if selected_target:
            target_code = selected_target.split()[0]
            col_up, col_down = st.columns(2)
            with col_up:
                if st.button("⬆️ 上へ", use_container_width=True, key="btn_move_up"):
                    move_item_by_code(target_code, -1)
                    st.rerun()
            with col_down:
                if st.button("⬇️ 下へ", use_container_width=True, key="btn_move_down"):
                    move_item_by_code(target_code, 1)
                    st.rerun()
