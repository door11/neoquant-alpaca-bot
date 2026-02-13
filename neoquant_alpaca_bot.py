import os
from datetime import date, timedelta
from typing import Dict

from lumibot.brokers import Alpaca
from lumibot.entities import Asset
from lumibot.strategies.strategy import Strategy
from lumibot.traders import Trader

from neoquant_signals import get_daily_signals


class NeoQuantDailyStrategy(Strategy):
    """
    Once-per-day Lumibot strategy that:
    - Uses NeoQuant EWMA momentum signals.
    - Trades via Alpaca.
    - Avoids same-day round trips to stay clear of PDT-style issues.
    """

    def initialize(self, allocation_buffer: float = 0.90):
        # Run once per day
        self.sleeptime = "1D"

        # Only use part of available cash to avoid unsettled-cash issues
        self.allocation_buffer = allocation_buffer

        # Track when each symbol position was first opened (for PDT safety)
        self.entry_dates: Dict[str, date] = {}

        self.log_message("NeoQuantDailyStrategy initialized.")

    def on_trading_iteration(self):
        today = self.now.date()

        # 1) Get current account and available cash
        account = self.get_account()
        try:
            cash = float(account.cash)
        except Exception:
            cash = 0.0

        if cash <= 0:
            self.log_message("No cash available; skipping trades for today.")
            return

        # Use only a fraction of the cash to be conservative
        tradable_cash = cash * self.allocation_buffer

        # 2) Get today's NeoQuant signals
        signals = get_daily_signals()
        if not signals:
            self.log_message("No NeoQuant signals produced; skipping today.")
            return

        buy_signals = [s for s in signals if s["side"].lower() == "buy"]
        if not buy_signals:
            self.log_message("No BUY signals from NeoQuant; skipping today.")
            return

        # Normalize weights from the signal list (just in case)
        total_weight = sum(max(0.0, s.get("weight", 0.0)) for s in buy_signals)
        if total_weight <= 0:
            self.log_message("Signal weights sum to 0; skipping today.")
            return

        for s in buy_signals:
            s["norm_weight"] = max(0.0, s.get("weight", 0.0)) / total_weight

        # 3) Handle sells/reductions for symbols no longer in signals
        current_positions = self.get_positions()
        current_symbols = {pos.symbol for pos in current_positions}
        target_symbols = {s["symbol"] for s in buy_signals}

        for pos in current_positions:
            symbol = pos.symbol

            # Initialize entry date if missing (older position)
            if symbol not in self.entry_dates:
                self.entry_dates[symbol] = today - timedelta(days=1)

            # If not in today's targets, only sell if held overnight
            if symbol not in target_symbols:
                if self.entry_dates[symbol] < today:
                    self.log_message(
                        f"Selling out of {symbol} (no longer in signals, held overnight)."
                    )
                    asset = Asset(symbol, "stock", "USD")
                    self.sell_all(asset)
                    # You can keep entry_dates history or delete; we keep it for now
                else:
                    self.log_message(
                        f"Skipping sell for {symbol}; would be same-day round trip."
                    )

        # 4) Allocate to today's targets
        for sig in buy_signals:
            symbol = sig["symbol"]
            weight = sig["norm_weight"]
            target_dollars = tradable_cash * weight

            asset = Asset(symbol, "stock", "USD")

            # Last price for sizing
            try:
                price = float(self.get_last_price(asset))
            except Exception:
                self.log_message(f"Could not get price for {symbol}; skipping.")
                continue

            if price <= 0:
                self.log_message(f"Invalid price for {symbol}; skipping.")
                continue

            # Existing exposure
            existing_position = self.get_position(symbol)
            existing_value = float(existing_position.market_value) if existing_position else 0.0

            diff_dollars = target_dollars - existing_value

            # Skip tiny adjustments
            if abs(diff_dollars) < max(10.0, 0.01 * tradable_cash):
                continue

            qty = int(diff_dollars / price)

            if qty > 0:
                # Buy/increase position
                self.log_message(f"Buying {qty} shares of {symbol}.")
                self.buy(asset, qty)
                # Record (or refresh) entry date
                self.entry_dates[symbol] = today

            elif qty < 0:
                # Before reducing, ensure we are not making a same-day round trip
                if symbol not in self.entry_dates:
                    self.entry_dates[symbol] = today - timedelta(days=1)

                if self.entry_dates[symbol] < today:
                    self.log_message(f"Selling {abs(qty)} shares of {symbol}.")
                    self.sell(asset, abs(qty))
                else:
                    self.log_message(
                        f"Skipping sell adjustment for {symbol}; avoiding same-day round trip."
                    )


def build_alpaca_broker() -> Alpaca:
    """
    Build an Alpaca broker instance using environment variables:
        ALPACA_API_KEY
        ALPACA_API_SECRET
        ALPACA_BASE_URL   (e.g., https://paper-api.alpaca.markets)

    Make sure your Alpaca account is a CASH account if you want to avoid PDT.
    """
    api_key = os.environ.get("ALPACA_API_KEY", "")
    api_secret = os.environ.get("ALPACA_API_SECRET", "")
    base_url = os.environ.get("ALPACA_BASE_URL", "https://paper-api.alpaca.markets")

    if not api_key or not api_secret:
        raise RuntimeError(
            "ALPACA_API_KEY and ALPACA_API_SECRET must be set in your environment."
        )

    # paper=True uses the paper trading environment
    broker = Alpaca(api_key, api_secret, paper=True, base_url=base_url)
    return broker


def main():
    """
    Entry point: build broker, attach strategy, and run live.
    """
    broker = build_alpaca_broker()

    trader = Trader(broker=broker)
    trader.add_strategy(NeoQuantDailyStrategy)
    trader.run_all()


if __name__ == "__main__":
    main()

