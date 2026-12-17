# Draft notes (Dec 17 sprint, written for this entry):
# 1. hello gives caps/fees; each batch carries events for one slot range, and my reply is the orders list for that batch -- nothing else.
# 2. Guardrail first: 20+ distinct coins need a >=0.01 SOL round trip, so every ticket is at least 0.02 SOL and every buy has a sell rule.
# 3. Five position slots only, so candidates compete: I rank this batch's young coins instead of buying the first create that crosses a line.
# 4. Signal is crowd flow, not one whale: many distinct buyers, buy-leaning
#    net SOL flow, few sells, and a creator who has not dumped yet.
# 5. Reserves window 1-8 SOL, age under 200 slots: earlier and smaller
#    beat mature coins in local grading; the crowd is still arriving.
# 6. Size is 0.03 SOL capped by the harness cap with headroom, never by
#    hope: min(target, 95% of max_buy), skip if under 0.02 SOL. Bigger
#    tickets only paid more curve fees and price impact, so they went.
# 7. Exits are mechanical: +12% take-profit, -5% stop, trailing stop
#    once peak is +8%, a 350-slot time stop, and sell near graduation.
#    A 500-slot buy cooldown and 32-coin cap stop fee bleed from churn:
#    hundreds of round trips lost over 1 SOL locally, 32 made a profit.
# 8. A looser pace tier (smaller ticket) keeps round trips coming when
#    strict setups are scarce, so the guardrail never depends on luck.
# 9. No re-buys of a mint: distinct-coin count matters and a second entry
#    into a faded coin is usually paying for someone else's exit.
# 10. Deterministic only: dicts in insertion order, no clock, no random.
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot
SOL = makefun_bot.LAMPORTS_PER_SOL
flow, bought, held, last_buy = {}, set(), {}, -10**9  # mint->[net,buys,sells,buyers,creator_sold,last_slot]; held->[slot,entry_px,peak_px]

def price(c):
    return c.virtual_quote_reserves / c.virtual_token_reserves if c and c.virtual_token_reserves else 0.0

def on_batch(state, batch):
    global last_buy
    slot, orders, touched = state.slot, [], []
    for e in batch["events"]:
        mint = e["mint"]
        if e["event"] != "TradeEvent":
            continue
        f = flow.setdefault(mint, [0, 0, 0, set(), False, slot])
        amt = int(e.get("sol_amount") or e.get("quote_amount") or 0)
        if e["is_buy"]:
            f[0] += amt; f[1] += 1; f[3].add(e.get("user"))
        else:
            f[0] -= amt; f[2] += 1
            if e.get("user") and e.get("user") == e.get("creator"):
                f[4] = True
        f[5] = slot
        if mint not in touched:
            touched.append(mint)
    if len(flow) > 6000:  # prune stale flow so a 6h window stays light
        for mint in [m for m, f in flow.items() if slot - f[5] > 3000 and m not in state.positions]:
            del flow[mint]
    pending_sell = {p.order["mint"] for p in state.pending.values() if p.order["side"] == "sell"}
    for mint, pos in list(state.positions.items()):  # exits before entries: frees slots and cash
        c, px = state.curves.get(mint), price(state.curves.get(mint))
        h = held.setdefault(mint, [slot, px, px])
        h[2] = max(h[2], px)
        age, gain = slot - h[0], (px / h[1] - 1 if h[1] else 0.0)
        trail = h[2] > h[1] * 1.08 and px < h[2] * 0.95
        if mint not in pending_sell and px and (gain >= 0.12 or gain <= -0.05 or trail
                or age >= 350 or (age >= 150 and gain < -0.015)
                or (c and c.real_quote_reserves > 75 * SOL) or (c and c.complete)):
            orders.append({"side": "sell", "mint": mint, "token_amount": pos.token_amount, "max_slippage_bps": 5000})
    slots = state.hello["caps"]["max_open_positions"] - state.committed_position_count()
    free, tx = state.free_cash_lamports(), state.tx_fee_lamports()
    cands = []
    for mint in touched:
        c, f = state.curves.get(mint), flow.get(mint)
        if not c or not f or c.complete or mint in bought or mint in state.positions or c.created_slot is None:
            continue
        age, res = slot - c.created_slot, c.real_quote_reserves
        strict = (len(bought) < 32 and slot - last_buy >= 500 and 10 <= f[1] and len(f[3]) >= 8
                  and f[0] >= 15 * SOL // 10 and f[2] <= 1
                  and not f[4] and SOL <= res <= 8 * SOL and age <= 200)
        pace = (len(bought) < 26 and slot - last_buy >= 700 and f[1] >= 5 and len(f[3]) >= 4
                and f[0] >= SOL // 2 and f[2] <= 2
                and not f[4] and SOL <= res <= 15 * SOL and age <= 800)
        if strict or pace:
            cands.append((f[0] / max(res, 1) + len(f[3]) / 20.0, mint, strict))
    for _score, mint, strict in sorted(cands, reverse=True):
        if slots <= 0 or len(orders) >= state.hello["caps"]["max_orders_per_batch"]:
            break
        cap = state.max_buy_lamports(mint) * 95 // 100
        amount = min(3 * SOL // 100, cap)
        if amount < 2 * SOL // 100 or free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": amount, "max_slippage_bps": 3000})
        bought.add(mint); last_buy = slot
        held[mint] = [slot, price(state.curves.get(mint)), price(state.curves.get(mint))]
        free -= amount + tx; slots -= 1
    return orders

if __name__ == "__main__":
    makefun_bot.run(on_batch)
