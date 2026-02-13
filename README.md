## NeoQuant Alpaca Lumibot Bot

This project wires your NeoQuant EWMA momentum signals into a once-per-day
Lumibot strategy that trades via Alpaca, designed for a **cash account under \$25k**
and to **avoid same-day round trips**.

### Files

- `neoquant_signals.py`  
  - Implements `get_daily_signals()`, which:
    - Downloads data for a fixed watchlist via `yfinance`.
    - Computes EWMA momentum + Sharpe filters (similar to your prototype).
    - Selects a top-3 portfolio (filling with `BIL` when needed).
    - Returns a list of `{"symbol", "side", "weight", "as_of"}` dicts for today.

- `neoquant_alpaca_bot.py`  
  - Defines `NeoQuantDailyStrategy(Strategy)`:
    - `sleeptime = "1D"` → runs **once per day**.
    - Uses only a fraction of account cash (default 90%) for allocations.
    - Tracks `entry_dates` per symbol and **refuses to close/reduce positions on the same date they were opened**, helping avoid PDT-style same-day round trips.
  - Exposes `main()` which:
    - Builds an `Alpaca` broker from environment variables.
    - Attaches the strategy to a `Trader`.
    - Calls `trader.run_all()` for live trading.

- `requirements.txt`  
  - Python dependencies for the bot.

### Setup

1. **Create and activate a virtual environment (recommended)**

   ```bash
   cd C:\\Users\\lukem
   python -m venv .venv
   .venv\\Scripts\\activate
   ```

2. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

3. **Configure Alpaca credentials**

   Make sure your Alpaca account is a **CASH** account if you want to avoid
   PDT/day-trading rules. Then set the following environment variables
   (PowerShell example):

   ```powershell
   $env:ALPACA_API_KEY="YOUR_KEY_HERE"
   $env:ALPACA_API_SECRET="YOUR_SECRET_HERE"
   $env:ALPACA_BASE_URL="https://paper-api.alpaca.markets"
   ```

   - Keep your **capital under \$25k** and use a **cash account**.
   - This strategy:
     - Trades **once per day**.
     - **Does not intentionally open and close a position on the same day**, based on `entry_dates`.

### Running the bot

From the project directory (with your virtual environment activated and
environment variables set):

```bash
python neoquant_alpaca_bot.py
```

The strategy will:

- At each daily iteration:
  - Call `get_daily_signals()` to get the current top-3 portfolio and weights.
  - Sell symbols that are no longer in the signal set **only if they’ve been held overnight**.
  - Buy/adjust symbols toward the NeoQuant target allocations using a fraction of your cash.

### Notes / Safety

- This code is for educational purposes only and is **not financial or legal advice**.
- Always start on **paper trading** (`paper=True` in the Alpaca broker).
- Check Alpaca’s dashboard to confirm your account type is **CASH**, not margin.
- With < \$25k and this once-per-day, no-same-day-round-trip logic, you should
  be much less likely to run into PDT or good-faith violation issues, but
  broker rules can change; always verify with Alpaca’s current documentation.

