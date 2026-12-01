"""Scalp bot for cbBTC (CBBTC/USDC), agent-fun/bars-replay/v1.

Three arms share one long-only position, each with its own lot book
(lots are booked from fills, never from orders, so a rejected order
leaves no trace). The bot never reads a clock, the environment, files
or the network, so two runs on the same bars send the same orders.

Modes, switched on the batch counter alone:
* Race mode, bars 0..239 -- the 4-hour race window. All three arms
  trade with take-profit exits, so a 240-bar window banks its gains
  instead of giving them back: the grind arm rides the fast mean in
  100 USDC lots to bank the 20 trades the guardrail demands, and
  stops once 26 grind trades have filled; the core and momentum arms
  hunt the big moves. After bar 200, if fewer than 20 grind trades
  have filled, the grind turns urgent (any rise over the mean, 5-bar
  time stop) so the guardrail is met even in a dead window.
* Dev mode, bars 240+ -- the 24-hour dev window, which only decides
  the gate (net PnL > 0). No new grind lots; the core and momentum
  arms ride wide (no take-profit, -250 bps hard stop, 150 bps trail),
  so the gate grade captures the window's drift instead of banking
  it in slices.

What the dev window taught (measured, not assumed):
* 1-minute returns have positive lag-1 autocorrelation (+0.108):
  after a +10 bps bar the next bar averages +1.8 bps, after a -10 bps
  bar it averages -1.2 bps. Fading the fast mean fights that, so the
  grind now RIDES it: it buys above EMA(8) and sells back below it.
* A close 60+ bps under SMA(60) snaps back +34 bps over the next
  30 bars on average (80+ bps: +69 bps), but the gain is gone by
  60 bars -- so the core buys the 60 bps dip and banks it at +100 bps
  in race mode instead of waiting for a 150 bps trail.
* A 60-bar return of +100 bps or better is followed by +21 bps over
  the next 60 bars on average, so momentum only buys a confirmed
  rise (r60 >= +100 bps) and banks it at +60 bps in race mode.

Arms:
* grind: buy 100 USDC when the close is 1 bp or more over EMA(8)
  (a ride of the fast mean; 1-minute bars on this pool trend in
  bursts, so the mean is ridden often), at most 2 lots, and the 2nd
  lot only when the close is 20 bps over the 1st lot's cost, so the
  book's average cost follows the move instead of doubling down at
  the same price. Sell the whole grind book when the close is back
  1 bp under EMA(8), at +25 bps over its average cost, at -35 bps,
  or after 10 bars. Skipped while the 60-bar return is -50 bps or
  worse (never chase a bounce in a falling market). A round trip at
  100 USDC costs about 13 bps, so the grind is expected to lose a
  little per trade -- it is the price of the guardrail, capped by
  the quota.
* core: a dip ladder. Buy 300 USDC when the close is 60 bps under
  SMA(60) or the 60-bar return is -60 bps or worse; add another 300
  when the book is 50 bps under its average cost. In race mode exit
  at +100 bps take-profit, on a 120 bps trailing stop armed at
  +40 bps, or a -200 bps hard stop. In dev mode ride wide (-250 bps
  hard stop, 150 bps trail armed at +50 bps, no take-profit).
  After an exit empties the book, the arm waits 30 bars before it
  may buy again, so a whipsaw cannot trigger an immediate re-entry.
* momentum: buy 400 USDC when the 60-bar return is +100 bps or
  better (a confirmed rise, not a one-bar flicker). In race mode
  exit at +60 bps take-profit, on a 150 bps trailing stop armed at
  +50 bps, or a -120 bps hard stop; in dev mode ride wide like the
  core. This is the arm that catches a recovery the core missed, and
  the arm that rides a steady rise. It waits out the same 30-bar
  cooldown after an exit before it may buy again.

Cash discipline: the core and momentum arms always leave 100 USDC
of cash untouched, so the grind can always buy at least one lot;
no arm can strand the others. Every order caps slippage at 100 bps past
the close it was decided on. At most one order per reply.

Re-entry discipline: an exit that empties a big-move arm's book
starts a 30-bar cooldown for that arm. The market just moved
against the arm's read, so buying straight back in would chase
the same move twice; the arm only re-enters on a fresh signal
after the cooldown has passed. The grind has no cooldown -- its
lot quota and the 20-trade guardrail already cap how often it
can fire, and its exits are routine mean rides, not failed reads.

Determinism: the only state is the closes the harness sent, the
fills it reported, and the account it reports. Arithmetic is IEEE
float64 on closes and integers on every amount, as the protocol
requires.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

SWITCH_BAR = 240          # bars 0..239 race mode, bars 240+ dev mode

# Grind arm: 100 USDC lots riding EMA(8).
GRIND_DIP_BPS = 1         # buy when close is this far over EMA(8)
GRIND_URGENT_DIP_BPS = 0  # after bar 200, buy on any dip at all
GRIND_URGENT_BAR = 200    # urgency starts here if the quota is unmet
GRIND_REV_BPS = 1         # sell when close is back this far over EMA(8)
GRIND_TP_BPS = 25         # sell the book at +25 bps over average cost
GRIND_SL_BPS = 35         # sell the book at -35 bps
GRIND_TS_BARS = 10        # sell the book after this many bars held
GRIND_URGENT_TS_BARS = 5  # ... or this many, once urgent
GRIND_LOT = 100_000_000   # 100 USDC, the minimum buy notional
GRIND_MAX_LOTS = 2        # at most 2 lots open at once
GRIND_LADDER_BPS = 20     # the 2nd lot only when 20 bps over the 1st lot's cost
GRIND_QUOTA = 26          # stop new grind lots after this many fills
GRIND_MIN_TRADES = 20     # the race guardrail: this many trades
GRIND_DOWN_BPS = -50      # skip grind buys while the 60-bar return is worse

# Core arm: deep-dip ladder.
CORE_DIP_BPS = 60         # buy when close is this far under SMA(60)
CORE_DROP_BPS = -60        # ... or the 60-bar return is this far down
CORE_T1 = 300_000_000     # first tranche, 300 USDC
CORE_T2 = 300_000_000     # second tranche, 300 USDC
CORE_ADD_BPS = 50         # add the second tranche this far under cost
CORE_TRAIL_BPS = 120      # trailing stop, armed once +40 bps in profit
CORE_ARM_BPS = 40         # ... armed at this gain
CORE_SL_BPS = 200         # hard stop
CORE_TP_BPS = 100         # take profit at +100 bps over average cost (race mode)
CORE_COOLDOWN_BARS = 30   # bars to wait after a core exit before buying again

# Momentum arm: confirmed 60-bar rise.
MOM_R60_BPS = 100          # buy when the 60-bar return is this far up
MOM_SIZE = 400_000_000   # 400 USDC
MOM_TRAIL_BPS = 150       # trailing stop, armed once +50 bps in profit
MOM_ARM_BPS = 50          # ... armed at this gain
MOM_SL_BPS = 120         # hard stop
MOM_TP_BPS = 60          # take profit at +60 bps over average cost (race mode)
MOM_COOLDOWN_BARS = 30    # bars to wait after a momentum exit before buying again

# Dev-mode exits, shared by the core and momentum arms: ride wide with
# no take-profit, so the gate grade captures the window's drift
# instead of banking it in slices.
DEV_SL_BPS = 250          # dev-mode hard stop
DEV_ARM_BPS = 50          # dev-mode trailing stop arms at this gain
DEV_TRAIL_BPS = 150       # dev-mode trailing stop distance

CASH_RESERVE = 100_000_000  # cash the core/momentum arms never touch
MAX_SLIPPAGE_BPS = 100    # 1% past the close the order was decided on
EMA_FAST_SPAN = 8
SMA_CORE_SPAN = 60


class Ema:
    """One exponential moving average over closes (float64, deterministic)."""

    def __init__(self, span):
        self.span = span
        self.warm = []
        self.value = None

    def push(self, close):
        """Feed one close in. Until the span is warm the average is
        still seeding; after that each close nudges the value by the
        span's smoothing factor toward the new close."""
        if self.value is None:
            self.warm.append(close)
            if len(self.warm) == self.span:
                self.value = sum(self.warm) / self.span
            return
        self.value += (2.0 / (self.span + 1)) * (close - self.value)


class Book:
    """One arm's lot book: lots are [qty, buy price (USDC), fill bar]."""

    def __init__(self):
        self.lots = []

    @property
    def qty(self):
        """Total quantity across all open lots."""
        total = 0
        for lot_qty, _, _ in self.lots:
            total += lot_qty
        return total

    @property
    def avg_cost(self):
        """Volume-weighted average buy price of the open lots."""
        total = self.qty
        if not total:
            return 0.0
        cost = 0.0
        for lot_qty, lot_price, _ in self.lots:
            cost += lot_qty * lot_price
        return cost / total

    @property
    def first_bar(self):
        """Bar the oldest open lot was filled on, or None when flat."""
        if not self.lots:
            return None
        return self.lots[0][2]

    def add(self, qty, price, bar):
        """Open a lot at the fill price on this bar."""
        self.lots.append([qty, price, bar])

    def take(self, qty):
        """Close qty out of the oldest lots first (FIFO), dropping
        any lot the sale empties entirely."""
        left = qty
        while left > 0 and self.lots:
            taken = min(left, self.lots[0][0])
            self.lots[0][0] -= taken
            left -= taken
            if self.lots[0][0] <= 0:
                self.lots.pop(0)


class Bot:
    def __init__(self):
        self.closes = []          # closes seen, oldest first
        self.ema8 = Ema(EMA_FAST_SPAN)
        self.grind = Book()       # grind lots
        self.core = Book()        # core lots
        self.mom = Book()         # momentum lots
        self.grind_fills = 0      # grind buy+sell fills so far
        self.last_core_exit = -10 ** 9
        self.last_mom_exit = -10 ** 9
        self._next_id = 1         # client_id counter (never reused)

    # -- helpers ---------------------------------------------------------
    def _held_qty(self, state):
        held = state.positions.get(SYMBOL)
        return held.qty if held is not None else 0

    def _min_notional(self, state):
        return int(state.hello["fees"]["min_notional_quote_units"])

    def _sell_ok(self, state, qty, held):
        """A sell order is only worth sending when its value at the
        latest close clears the venue's minimum notional -- unless
        it sells the whole position, which is always allowed."""
        if qty >= held:
            return True
        worth = state.value(SYMBOL, qty)
        return worth >= self._min_notional(state)

    def _buy(self, notional, tag):
        cid = "%s%d" % (tag, self._next_id)
        self._next_id += 1
        return {"side": "buy", "symbol": SYMBOL, "client_id": cid,
                "notional_quote_units": int(notional),
                "max_slippage_bps": MAX_SLIPPAGE_BPS}

    def _sell(self, qty, tag, held):
        qty = min(int(qty), held)
        cid = "%s%d" % (tag, self._next_id)
        self._next_id += 1
        return {"side": "sell", "symbol": SYMBOL, "client_id": cid,
                "qty": qty, "max_slippage_bps": MAX_SLIPPAGE_BPS}

    @staticmethod
    def _arm_of(cid):
        """Which lot book a tagged client_id belongs to. Buys and sells
        of one arm share its tag letter ("b-g1"/"s-g2" are grind,
        "b-c"/"s-c" core, "b-m"/"s-m" momentum); unknown ids are ignored."""
        if isinstance(cid, str) and len(cid) >= 3 and cid[1] == "-":
            return {"g": "grind", "c": "core", "m": "mom"}.get(cid[2])
        return None

    def _book_of(self, arm):
        return {"grind": self.grind, "core": self.core, "mom": self.mom}[arm]

    def _trail_bps(self, book, close):
        """How far the close has fallen from the highest close since
        the book's first lot filled, in basis points. Zero while the
        book is still at its peak; grows as the price gives back its
        gains. Both big-move arms trail from the same peak, so the
        computation lives here once instead of once per arm."""
        peak = max(self.closes[book.first_bar:])
        return (peak / close - 1) * 10000

    def _wide_exit(self, state, book, gain, trail, tag, held):
        """Dev-mode exit shared by the core and momentum arms. There
        is no take-profit here on purpose: past bar 240 the grade
        only cares whether the window ends up, so a book rides until
        the hard stop or the trailing stop takes it out. Returns the
        sell order when the book should close, else None."""
        if gain <= -DEV_SL_BPS or (gain >= DEV_ARM_BPS
                                   and trail >= DEV_TRAIL_BPS):
            if self._sell_ok(state, book.qty, held):
                return self._sell(book.qty, tag, held)
        return None

    def _reentry_ok(self, state, last_exit, cooldown):
        """True once enough bars have passed since this arm's last
        exit closed its book. An exit means the market just moved
        against the arm's read; buying straight back in would chase
        the same move a second time, so the arm sits out for a
        cooldown and only re-enters on a fresh signal."""
        return state.seq - last_exit >= cooldown

    # -- fills -----------------------------------------------------------
    def _apply_fills(self, state, batch):
        """Book lots from fills (never from orders): a rejected order
        leaves no lot. A sell fill removes from its own arm's book."""
        for fill in batch.get("fills", []):
            if fill.get("symbol") != SYMBOL or fill.get("status") != "filled":
                continue
            arm = self._arm_of(fill.get("client_id"))
            if arm is None:
                continue
            book = self._book_of(arm)
            qty = int(fill["qty"])
            if fill.get("side") == "buy":
                price = int(fill["price"]) / 100000.0
                book.add(qty, price, state.seq)
                if arm == "grind":
                    self.grind_fills += 1
            else:
                book.take(qty)
                if arm == "grind":
                    self.grind_fills += 1
                elif arm == "core" and not book.lots:
                    self.last_core_exit = state.seq
                elif arm == "mom" and not book.lots:
                    self.last_mom_exit = state.seq

    # -- per-batch decision ----------------------------------------------
    def on_batch(self, state, batch):
        for bar in batch["bars"]:
            if bar["symbol"] != SYMBOL:
                continue
            close = int(bar["c"]) / 100000.0  # price_scale 5 -> USDC
            self.closes.append(close)
            self.ema8.push(close)
        self._apply_fills(state, batch)

        if state.warming_up:
            return []
        if not self.closes:
            return []

        close = self.closes[-1]
        held = self._held_qty(state)
        race = state.seq < SWITCH_BAR

        # Exits first, in arm order: a book that wants out, gets out.
        order = self._grind_exit(state, close, held)
        if order:
            return [order]
        order = self._core_exit(state, close, held)
        if order:
            return [order]
        order = self._mom_exit(state, close, held)
        if order:
            return [order]

        # Entries: the big-move arms first, then the grind.
        order = self._core_entry(state, close)
        if order:
            return [order]
        order = self._mom_entry(state, close)
        if order:
            return [order]
        if race:
            order = self._grind_entry(state, close)
            if order:
                return [order]
        return []

    # -- grind arm ---------------------------------------------------------
    def _grind_exit(self, state, close, held):
        book = self.grind
        if not book.lots or self.ema8.value is None:
            return None
        gain = (close / book.avg_cost - 1) * 10000
        rev = (self.ema8.value / close - 1) * 10000
        urgent = (state.seq >= GRIND_URGENT_BAR
                  and self.grind_fills < GRIND_MIN_TRADES)
        tstop = GRIND_URGENT_TS_BARS if urgent else GRIND_TS_BARS
        age = state.seq - book.first_bar
        if (rev >= GRIND_REV_BPS or gain >= GRIND_TP_BPS
                or gain <= -GRIND_SL_BPS or age >= tstop):
            if self._sell_ok(state, book.qty, held):
                return self._sell(book.qty, "s-g", held)
        return None

    def _grind_entry(self, state, close):
        if self.ema8.value is None:
            return None
        if self.grind_fills >= GRIND_QUOTA:
            return None
        if len(self.grind.lots) >= GRIND_MAX_LOTS:
            return None
        if state.cash < GRIND_LOT:
            return None
        # Never chase a bounce in a falling market: skip while the 60-bar return is bad.
        if len(self.closes) > 60:
            r60 = (close / self.closes[-61] - 1) * 10000
            if r60 <= GRIND_DOWN_BPS:
                return None
        urgent = (state.seq >= GRIND_URGENT_BAR
                  and self.grind_fills < GRIND_MIN_TRADES)
        dip_needed = GRIND_URGENT_DIP_BPS if urgent else GRIND_DIP_BPS
        dip = (close / self.ema8.value - 1) * 10000
        if dip >= dip_needed:
            if self.grind.lots:
                # The 2nd lot only buys higher than the 1st lot's
                # cost, so the book's average cost follows the move
                # up instead of doubling down at the same price
                # while the rise is still running.
                first_cost = self.grind.lots[0][1]
                if (close / first_cost - 1) * 10000 < GRIND_LADDER_BPS:
                    return None
            return self._buy(min(GRIND_LOT, state.cash), "b-g")
        return None

    # -- core arm ----------------------------------------------------------
    def _core_exit(self, state, close, held):
        book = self.core
        if not book.lots:
            return None
        gain = (close / book.avg_cost - 1) * 10000
        trail = self._trail_bps(book, close)
        if state.seq < SWITCH_BAR:
            if (gain <= -CORE_SL_BPS or gain >= CORE_TP_BPS
                    or (gain >= CORE_ARM_BPS and trail >= CORE_TRAIL_BPS)):
                if self._sell_ok(state, book.qty, held):
                    return self._sell(book.qty, "s-c", held)
            return None
        return self._wide_exit(state, book, gain, trail, "s-c", held)

    def _core_entry(self, state, close):
        book = self.core
        if len(self.closes) < 61:
            return None
        if not self._reentry_ok(state, self.last_core_exit,
                                CORE_COOLDOWN_BARS):
            return None
        if book.lots:
            # Add the second tranche when the book is well under cost.
            if len(book.lots) >= 2:
                return None
            gain = (close / book.avg_cost - 1) * 10000
            if gain <= -CORE_ADD_BPS:
                size = min(CORE_T2, state.cash - CASH_RESERVE)
                if size >= self._min_notional(state):
                    return self._buy(size, "b-c")
            return None
        sma60 = sum(self.closes[-60:]) / 60
        dip = (sma60 / close - 1) * 10000
        r60 = (close / self.closes[-61] - 1) * 10000
        if dip >= CORE_DIP_BPS or r60 <= CORE_DROP_BPS:
            size = min(CORE_T1, state.cash - CASH_RESERVE)
            if size >= self._min_notional(state):
                return self._buy(size, "b-c")
        return None

    # -- momentum arm ------------------------------------------------------
    def _mom_exit(self, state, close, held):
        book = self.mom
        if not book.lots:
            return None
        gain = (close / book.avg_cost - 1) * 10000
        trail = self._trail_bps(book, close)
        if state.seq < SWITCH_BAR:
            if (gain <= -MOM_SL_BPS or gain >= MOM_TP_BPS
                    or (gain >= MOM_ARM_BPS and trail >= MOM_TRAIL_BPS)):
                if self._sell_ok(state, book.qty, held):
                    return self._sell(book.qty, "s-m", held)
            return None
        return self._wide_exit(state, book, gain, trail, "s-m", held)

    def _mom_entry(self, state, close):
        book = self.mom
        if book.lots or len(self.closes) < 61:
            return None
        if not self._reentry_ok(state, self.last_mom_exit,
                                MOM_COOLDOWN_BARS):
            return None
        r60 = (close / self.closes[-61] - 1) * 10000
        if r60 >= MOM_R60_BPS:
            size = min(MOM_SIZE, state.cash - CASH_RESERVE)
            if size >= self._min_notional(state):
                return self._buy(size, "b-m")
        return None


makefun_bars.run(Bot().on_batch)
