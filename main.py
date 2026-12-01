import sys
import json

EMA_PERIOD = 90
MOM_BARS = 30
MOM_BPS = 40
EXIT_BELOW_BPS = 30
TRAIL_BPS = 150
MIN_HOLD_BARS = 60
COOLDOWN_BARS = 60
WARMUP_MIN_BARS = 93
MAX_SLIPPAGE_BPS = 200


class Bot:
    def __init__(self):
        self.symbol = "CBBTC"
        self.warmup_bars = 0
        self.closes = []
        self.ema = None
        self.bars_seen = 0
        self.entry_bar = None
        self.peak_close = None
        self.cooldown_until = -1
        self.order_seq = 0

    def on_hello(self, msg):
        symbols = msg.get("symbols") or []
        if symbols:
            self.symbol = symbols[0]["symbol"]
        self.warmup_bars = int(msg.get("warmup_bars") or 0)

    def next_client_id(self):
        self.order_seq += 1
        return "o%d" % self.order_seq

    def on_batch(self, msg):
        orders = []
        bar = None
        for b in msg.get("bars") or []:
            if b.get("symbol") == self.symbol:
                bar = b
                break
        account = msg.get("account") or {}
        cash = int(account.get("cash_quote_units") or 0)
        qty = 0
        for pos in account.get("positions") or []:
            if pos.get("symbol") == self.symbol:
                qty = int(pos.get("qty") or 0)
                break
        if bar is not None:
            close = int(bar["c"])
            self.closes.append(close)
            self.bars_seen += 1
            if self.ema is None:
                self.ema = close
            else:
                self.ema = self.ema + (2 * (close - self.ema)) // (EMA_PERIOD + 1)
            if qty > 0:
                if self.entry_bar is None:
                    self.entry_bar = self.bars_seen
                    self.peak_close = close
                elif close > self.peak_close:
                    self.peak_close = close
            else:
                self.entry_bar = None
                self.peak_close = None
            orders = self.decide(close, cash, qty)
        return {"type": "reply", "seq": msg["seq"], "orders": orders}

    def decide(self, close, cash, qty):
        if self.bars_seen < self.warmup_bars:
            return []
        if qty > 0:
            held = self.bars_seen - self.entry_bar
            if held < MIN_HOLD_BARS:
                return []
            below = close * 10000 <= self.ema * (10000 - EXIT_BELOW_BPS)
            trailed = close * 10000 <= self.peak_close * (10000 - TRAIL_BPS)
            if below or trailed:
                self.cooldown_until = self.bars_seen + COOLDOWN_BARS
                return [{
                    "side": "sell",
                    "client_id": self.next_client_id(),
                    "symbol": self.symbol,
                    "qty": str(qty),
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }]
            return []
        if self.bars_seen < WARMUP_MIN_BARS:
            return []
        if self.bars_seen < self.cooldown_until:
            return []
        if cash < 1000000:
            return []
        if close <= self.ema:
            return []
        past = self.closes[-1 - MOM_BARS]
        if close * 10000 < past * (10000 + MOM_BPS):
            return []
        return [{
            "side": "buy",
            "client_id": self.next_client_id(),
            "symbol": self.symbol,
            "notional_quote_units": str(cash),
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }]


def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot.on_hello(msg)
        elif kind == "batch":
            reply = bot.on_batch(msg)
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
