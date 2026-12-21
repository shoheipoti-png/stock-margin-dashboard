"""
core/utils.py
銘柄コード正規化・数値クレンジング等の共通ユーティリティ
"""
from typing import Any, Optional


def clean_ticker_code(val: Any) -> str:
    """銘柄コードを4文字大文字へ正規化（285A等の英字コード対応）"""
    if val is None:
        return ""
    s = str(val).strip()
    if not s or s.lower() == "nan":
        return ""
    s = s.split(".")[0].strip().upper()
    return s[:4] if len(s) >= 4 else s


def clean_int(val: Any) -> int:
    """カンマ・記号付き数値を非負整数へ変換"""
    if val is None:
        return 0
    s = (
        str(val)
        .replace(",", "")
        .replace("▲", "")
        .replace("-", "")
        .replace("%", "")
        .strip()
    )
    if not s:
        return 0
    try:
        return int(float(s))
    except Exception:
        return 0


def safe_div(numerator: Optional[float], denominator: Optional[float]) -> Optional[float]:
    """ゼロ除算・欠損安全な割り算"""
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return float(numerator) / float(denominator)
