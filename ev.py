"""
Spots Tesla Wall Connector charging in the Fox ESS house-load data.

The car isn't metered separately, so charging is estimated: a Wall Connector
draws a big, steady load (about 7 kW single-phase, 11 kW three-phase, less if
Amber or the car turns the current down), which stands out from normal house use.

Tune these if sessions are missed or something else is mistaken for the car.
"""

import pandas as pd

EV_MIN_KW = 3.0        # load at or above this (kW) might be the car
EV_MIN_MINUTES = 20    # ...if it lasts at least this long
EV_GAP_MINUTES = 10    # short dips shorter than this don't split a session
BASE_FALLBACK_KW = 0.8  # house load assumed under the car if it can't be measured


def detect_ev(fox, prices):
    """Returns (ev_kw series on fox's index, summary dict or None)."""
    if fox.empty or "loadsPower" not in fox:
        return None, None
    load = fox["loadsPower"].fillna(0).clip(lower=0)
    step = fox.index.to_series().diff().median()
    step_min = step.total_seconds() / 60 if pd.notna(step) else 5
    step_h = step_min / 60

    hot = load >= EV_MIN_KW
    # fill short dips so one session isn't split in two
    gap = max(1, int(EV_GAP_MINUTES // step_min))
    vals = list(hot.values)
    last = None
    for i, v in enumerate(vals):
        if v:
            if last is not None and 1 < i - last <= gap + 1:
                for j in range(last + 1, i):
                    vals[j] = True
            last = i
    filled = pd.Series(vals, index=hot.index)

    ev = pd.Series(0.0, index=fox.index)
    sessions = []
    groups = (filled != filled.shift()).cumsum()
    for _, idx in filled[filled].groupby(groups[filled]).groups.items():
        idx = list(idx)
        mins = len(idx) * step_min
        if mins < EV_MIN_MINUTES:
            continue
        start, end = idx[0], idx[-1]
        before = load[(load.index < start) & (load.index >= start - pd.Timedelta(hours=1))]
        base = float(before[before < EV_MIN_KW].median()) if len(before[before < EV_MIN_KW]) else BASE_FALLBACK_KW
        base = min(base, 2.0)
        car = (load.loc[idx] - base).clip(lower=0)
        ev.loc[idx] = car
        sessions.append({"start": start, "end": end + step, "kwh": float(car.sum() * step_h),
                         "avgKw": float(car.mean())})

    if not sessions:
        return ev, {"kwh": 0.0, "sessions": []}

    # where the car's power came from, shared in proportion to each source at that moment
    pv = fox.get("pvPower", pd.Series(0.0, index=fox.index)).fillna(0).clip(lower=0)
    dis = fox.get("batDischargePower", pd.Series(0.0, index=fox.index)).fillna(0).clip(lower=0)
    grid = fox.get("gridConsumptionPower", pd.Series(0.0, index=fox.index)).fillna(0).clip(lower=0)
    supply = (pv + dis + grid).replace(0, pd.NA)
    share = lambda s: (ev * (s / supply)).fillna(0)
    from_solar, from_batt, from_grid = share(pv), share(dis), share(grid)

    buy = None
    if prices is not None and not prices.empty:
        buy = prices[prices["channelType"] == "general"].set_index("time")["perKwh"].sort_index()

    out = []
    for s in sessions:
        win = (ev.index >= s["start"]) & (ev.index < s["end"])
        g = from_grid[win]
        grid_kwh = float(g.sum() * step_h)
        cost = None
        avg_price = None
        if buy is not None and len(buy):
            g30 = (g * step_h).resample("30min").sum()
            joined = pd.concat([g30.rename("kwh"), buy.rename("c")], axis=1).dropna()
            cost = float((joined["kwh"] * joined["c"]).sum() / 100)
            p = buy[(buy.index >= s["start"].floor("30min")) & (buy.index < s["end"])]
            avg_price = float(p.mean()) if len(p) else None
        out.append({
            "start": s["start"].strftime("%H:%M"), "end": s["end"].strftime("%H:%M"),
            "kwh": round(s["kwh"], 1), "avgKw": round(s["avgKw"], 1),
            "solar": round(float(from_solar[win].sum() * step_h), 1),
            "battery": round(float(from_batt[win].sum() * step_h), 1),
            "grid": round(grid_kwh, 1),
            "gridCost": None if cost is None else round(cost, 2),
            "avgBuy": None if avg_price is None else round(avg_price, 1),
        })
    total = round(sum(x["kwh"] for x in out), 1)
    summary = {
        "kwh": total,
        "solar": round(sum(x["solar"] for x in out), 1),
        "battery": round(sum(x["battery"] for x in out), 1),
        "grid": round(sum(x["grid"] for x in out), 1),
        "gridCost": None if any(x["gridCost"] is None for x in out) else round(sum(x["gridCost"] for x in out), 2),
        "sessions": out,
    }
    if buy is not None and len(buy):
        cheapest = buy.idxmin()
        summary["cheapestTime"] = cheapest.strftime("%H:%M")
        summary["cheapestPrice"] = round(float(buy.min()), 1)
    return ev, summary
