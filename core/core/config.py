"""
core/config.py
アプリ・バッチ共通の定数および設定管理
"""
import os

# GitHub Releases（B-1案 Parquet公開先）
GITHUB_OWNER = os.environ.get("GITHUB_OWNER", "shoheipoti-png")
GITHUB_REPO = os.environ.get("GITHUB_REPO", "stock-margin-dashboard")
MARGIN_RELEASE_TAG = os.environ.get("MARGIN_RELEASE_TAG", "margin-data")

# JPX公式URL
JPX_MARGIN_URL = "https://www.jpx.co.jp/markets/statistics-equities/margin/01.html"
JPX_SHORT_URL = "https://www.jpx.co.jp/markets/public/short-selling/index.html"

# HTTPリクエスト共通設定
DEFAULT_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
}
HTTP_TIMEOUT_SEC = 15

# ETF・投信の除外キーワード（1570 日経レバは例外として保持）
ETF_EXCLUDE_KEYWORDS = ("投信", "ETF", "受益証券", "連動型", "上場投信")

# 定点監視用アンカー銘柄
ANCHOR_CODES = ("1570", "7011", "9432")

# 検証レポート用の代表銘柄（先頭・アンカー・主力大型・英字コード）
SAMPLE_CHECK_CODES = ("1301", "1570", "285A", "6315", "6857", "7011", "8035", "9432", "9984")
