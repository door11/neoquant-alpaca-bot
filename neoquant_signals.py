import datetime
import warnings
from typing import Dict, List

import numpy as np
import pandas as pd
import yfinance as yf

warnings.filterwarnings("ignore")


# --- NEOQUANT CONTROL PANEL (adapted for live signals) ---
LOOKBACK = 21  # EWMA span for momentum
MIN_SCORE_DEFAULT = 0.0
CROSS_SECTIONAL_PERCENTILE = 0.1  # kept for future use if needed
VOLATILITY_LOOKBACK = 21
MIN_SHARPE_FILTER = 0.05

MASTER_WATCHLIST: Dict[str, str] = {
    "NVDA": "TECH",
    "TSLA": "TECH",
    "AAPL": "TECH",
    "GOOGL": "TECH",
    "AMZN": "TECH",
    "MSFT": "TECH",
    "AVGO": "TECH",
    "WMT": "BORING",
    "KO": "BORING",
    "PG": "BORING",
    "JNJ": "BORING",
    "PEP": "BORING",
    "CAT": "CYCLIC",
    "GS": "FIN",
    "JPM": "FIN",
    "DE": "CYCLIC",
    "XOM": "CYCLIC",
    "LLY": "HEALTH",
    "UNH": "HEALTH",
    "PFE": "HEALTH",
    "DHR": "HEALTH",
    "GLD": "SAFETY",
    "XLV": "SAFETY",
    "SPY": "MARKET",
    "BIL": "SAFETY",
}


def get_daily_signals(
    lookback: int = LOOKBACK,
    min_score_default: float = MIN_SCORE_DEFAULT,
    volatility_lookback: int = VOLATILITY_LOOKBACK,
    min_sharpe_filter: float = MIN_SHARPE_FILTER,
    period: str = "2y",
) -> List[Dict]:
    """
    Compute today's target portfolio based on the NeoQuant logic.

    Returns a list of dicts like:
        [{ "symbol": "NVDA", "side": "buy", "weight": 0.5, "as_of": "YYYY-MM-DD" }, ...]

    This is designed to be called once per day by a trading bot.
    """

    today = datetime.date.today()

    tickers_to_download = list(MASTER_WATCHLIST.keys())
    if "SPY" not in tickers_to_download:
        tickers_to_download.append("SPY")
    if "BIL" not in tickers_to_download:
        tickers_to_download.append("BIL")

    raw = yf.download(
        tickers_to_download,
        period=period,
        interval="1d",
        auto_adjust=True,
        progress=False,
    )

    if "Close" not in raw:
        return []

    df = raw["Close"].ffill().dropna()

    # Guard: need enough history
    if len(df) < max(lookback, volatility_lookback) + 2:
        return []

    # 1. EWMA momentum scores (similar to prototype but only last date used)
    adj_scores = pd.DataFrame(index=df.index)
    eligible_tickers = [
        t
        for t in MASTER_WATCHLIST.keys()
        if t in df.columns and t not in ("SPY", "BIL")
    ]

    for t in eligible_tickers:
        rets = df[t].pct_change()
        ewma_mean = rets.ewm(span=lookback).mean()
        ewma_std = rets.ewm(span=lookback).std()
        adj_scores[t] = (ewma_mean / ewma_std).fillna(-999)

    last_date = adj_scores.index[-1]

    # Scores on last_date
    daily_scores = adj_scores.loc[last_date].dropna()

    # 2. Volatility / Sharpe filter using recent window
    recent_close = df.loc[df.index <= last_date].tail(volatility_lookback + 1)
    recent_returns = recent_close.pct_change().dropna()

    sharpe_qualified_tickers = []
    for t in eligible_tickers:
        if t in recent_returns.columns and len(recent_returns[t]) == volatility_lookback:
            daily_vol = recent_returns[t].std()
            daily_mean_ret = recent_returns[t].mean()
            sharpe = (daily_mean_ret / daily_vol) * np.sqrt(252) if daily_vol != 0 else -np.inf
            if sharpe > min_sharpe_filter:
                sharpe_qualified_tickers.append(t)

    daily_scores_filtered = daily_scores[daily_scores.index.isin(sharpe_qualified_tickers)]

    # 3. Momentum filter by min_score
    min_score = min_score_default
    momentum_qualified = daily_scores_filtered[daily_scores_filtered > min_score].sort_values(
        ascending=False
    )

    # 4. Select top 3 and fill with BIL
    momentum_qualified_non_bil = momentum_qualified[momentum_qualified.index != "BIL"]
    final_top_3 = momentum_qualified_non_bil.head(3).index.tolist()
    while len(final_top_3) < 3:
        final_top_3.append("BIL")

    # 5. Volatility-weighted allocations for active assets, remaining to BIL
    weights = [0.0, 0.0, 0.0]
    active_assets = [t for t in final_top_3 if t != "BIL"]

    if active_assets:
        volatilities = []
        for ticker in active_assets:
            if ticker in recent_returns.columns and len(recent_returns[ticker]) == volatility_lookback:
                volatilities.append(recent_returns[ticker].std())
            else:
                volatilities.append(np.nan)

        valid_vols = [v for v in volatilities if not np.isnan(v) and v != 0]
        valid_assets = [
            active_assets[i] for i, v in enumerate(volatilities) if not np.isnan(v) and v != 0
        ]

        if valid_assets:
            inv_vols = [1.0 / v for v in valid_vols]
            s = sum(inv_vols)
            norm_weights = [iv / s for iv in inv_vols]

            w_idx = 0
            for i, ticker in enumerate(final_top_3):
                if ticker in valid_assets:
                    weights[i] = norm_weights[w_idx]
                    w_idx += 1

        remaining = 1.0 - sum(weights)
        if "BIL" in final_top_3 and remaining > 0:
            bil_idx = final_top_3.index("BIL")
            weights[bil_idx] += remaining

    # Fallback if everything is zero -> 100% BIL
    if sum(weights) == 0:
        if "BIL" in final_top_3:
            bil_idx = final_top_3.index("BIL")
            weights[bil_idx] = 1.0
        else:
            n = len(final_top_3)
            weights = [1.0 / n] * n

    weights = np.array(weights)
    if weights.sum() != 0:
        weights = weights / weights.sum()

    signals: List[Dict] = []
    as_of = last_date.date().isoformat()
    for ticker, w in zip(final_top_3, weights):
        side = "buy" if w > 0 else "flat"
        signals.append(
            {
                "symbol": ticker,
                "side": side,
                "weight": float(w),
                "as_of": as_of,
            }
        )

    return signals


if __name__ == "__main__":
    sigs = get_daily_signals()
    print("Today's NeoQuant signals:")
    for s in sigs:
        print(s)

