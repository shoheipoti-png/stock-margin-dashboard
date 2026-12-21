"""
core/margin_store.py
年別Parquet（株数＋金額）のスキーマ正規化・マージ・GitHub Releases I/O
"""
import io
from pathlib import Path
from typing import Dict

import pandas as pd
import requests

from core.config import (
    DEFAULT_HTTP_HEADERS,
    GITHUB_OWNER,
    GITHUB_REPO,
    MARGIN_RELEASE_TAG,
)
from core.margin_parser import MarginRowRecord
from core.utils import clean_ticker_code

PARQUET_COLUMNS = [
    "date",
    "code",
    "sell_gen_shs",
    "sell_std_shs",
    "buy_gen_shs",
    "buy_std_shs",
    "sell_gen_val",
    "sell_std_val",
    "buy_gen_val",
    "buy_std_val",
]

SHS_COLUMNS = ("sell_gen_shs", "sell_std_shs", "buy_gen_shs", "buy_std_shs")
VAL_COLUMNS = ("sell_gen_val", "sell_std_val", "buy_gen_val", "buy_std_val")


def get_parquet_filename(year: int) -> str:
    return f"margin_{year}.parquet"


def get_parquet_release_url(year: int) -> str:
    filename = get_parquet_filename(year)
    return (
        f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}"
        f"/releases/download/{MARGIN_RELEASE_TAG}/{filename}"
    )


def empty_margin_df() -> pd.DataFrame:
    data = {
        "date": pd.Series(dtype="string"),
        "code": pd.Series(dtype="string"),
    }
    for col in SHS_COLUMNS:
        data[col] = pd.Series(dtype="int64")
    for col in VAL_COLUMNS:
        data[col] = pd.Series(dtype="Int64")
    return pd.DataFrame(data, columns=PARQUET_COLUMNS)


def normalize_margin_df(df: pd.DataFrame) -> pd.DataFrame:
    """スキーマ・型・重複排除・ソートを統一"""
    if df is None or df.empty:
        return empty_margin_df()

    out = df.copy()
    for col in PARQUET_COLUMNS:
        if col not in out.columns:
            out[col] = pd.NA if col in VAL_COLUMNS else (0 if col in SHS_COLUMNS else "")

    out = out[PARQUET_COLUMNS]
    out["date"] = out["date"].astype(str).str.strip()
    out["code"] = out["code"].map(clean_ticker_code)

    # 不正な日付・コード行を除去
    valid_mask = (
        out["date"].str.match(r"^\d{4}-\d{2}-\d{2}$", na=False)
        & (out["code"].str.len() == 4)
    )
    out = out[valid_mask].copy()
    if out.empty:
        return empty_margin_df()

    out["date"] = out["date"].astype("string")
    out["code"] = out["code"].astype("string")

    for col in SHS_COLUMNS:
        out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0).round().astype("int64")
    for col in VAL_COLUMNS:
        out[col] = pd.to_numeric(out[col], errors="coerce").round().astype("Int64")

    out = out.drop_duplicates(subset=["date", "code"], keep="last")
    out = out.sort_values(by=["date", "code"], ascending=[True, True]).reset_index(drop=True)
    return out


def records_to_margin_df(records: Dict[str, MarginRowRecord]) -> pd.DataFrame:
    """パーサー出力（MarginRowRecord辞書）をParquetスキーマのDataFrameへ変換"""
    rows = []
    for r in records.values():
        rows.append({
            "date": r.date,
            "code": r.code,
            "sell_gen_shs": r.sell_gen_shs,
            "sell_std_shs": r.sell_std_shs,
            "buy_gen_shs": r.buy_gen_shs,
            "buy_std_shs": r.buy_std_shs,
            "sell_gen_val": r.sell_gen_val if r.val_paired else pd.NA,
            "sell_std_val": r.sell_std_val if r.val_paired else pd.NA,
            "buy_gen_val": r.buy_gen_val if r.val_paired else pd.NA,
            "buy_std_val": r.buy_std_val if r.val_paired else pd.NA,
        })
    return normalize_margin_df(pd.DataFrame(rows))


def download_year_parquet(year: int, timeout: int = 30) -> pd.DataFrame:
    """GitHub Releasesから指定年のParquetを取得（未作成404時は空DF）"""
    url = get_parquet_release_url(year)
    res = requests.get(url, headers=DEFAULT_HTTP_HEADERS, timeout=timeout, allow_redirects=True)
    if res.status_code == 404:
        return empty_margin_df()
    res.raise_for_status()
    return normalize_margin_df(pd.read_parquet(io.BytesIO(res.content)))


def load_local_or_release_parquet(output_dir: Path, year: int) -> pd.DataFrame:
    """ローカル出力先にファイルがあればそれを優先読み込み、なければReleasesから取得"""
    local_path = output_dir / get_parquet_filename(year)
    if local_path.exists():
        return normalize_margin_df(pd.read_parquet(local_path))
    return download_year_parquet(year)


def merge_margin_data(
    existing_df: pd.DataFrame,
    new_df: pd.DataFrame,
    overwrite_existing_dates: bool = True,
) -> pd.DataFrame:
    """既存データと新規データを日付単位で安全マージ"""
    base = normalize_margin_df(existing_df)
    inc = normalize_margin_df(new_df)

    if base.empty:
        return inc
    if inc.empty:
        return base

    if overwrite_existing_dates:
        new_dates = set(inc["date"].unique())
        base_kept = base[~base["date"].isin(new_dates)]
        combined = pd.concat([base_kept, inc], ignore_index=True)
    else:
        existing_dates = set(base["date"].unique())
        inc_new = inc[~inc["date"].isin(existing_dates)]
        combined = pd.concat([base, inc_new], ignore_index=True)

    return normalize_margin_df(combined)


def save_year_parquet(df: pd.DataFrame, output_dir: Path, year: int) -> Path:
    """指定年のParquetファイルをzstd圧縮で保存"""
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / get_parquet_filename(year)
    norm_df = normalize_margin_df(df)
    norm_df.to_parquet(out_path, engine="pyarrow", compression="zstd", index=False)
    return out_path
