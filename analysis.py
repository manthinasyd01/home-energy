"""
Scores a day out of 10, works out efficiency numbers, and writes plain-English tips.

Assumes Amber SmartShift controls the battery, so tips are about SmartShift and
Fox ESS settings, or about when to run big appliances, never about manual trading.
"""

import pandas as pd

# How much each part counts towards the score (they add up to 1).
WEIGHTS = {"bill": 0.40, "selfSufficiency": 0.25, "sellTiming": 0.20, "buyTiming": 0.15}
EXPENSIVE_CENTS = 35  # buying above this (c/kWh) counts as expensive


def clip01(x):
    return max(0.0, min(1.0, x))


def r(x, places=1):
    return None if x is None or pd.isna(x) else round(float(x), places)


def clock(ts):
    return ts.strftime("%I:%M %p").lstrip("0").lower()


def analyse(totals, fox, prices, usage, ev=None):
    """Returns {"score", "rating", "parts", "metrics", "tips"} for one day."""
    m = {}
    parts = {}
    tips = []

    solar, house = totals.get("solar"), totals.get("house")
    bought, sold = totals.get("boughtKwh"), totals.get("soldKwh")
    discharged = totals.get("discharged") or 0
    have_bill = totals.get("net") is not None

    buy = sell = None
    if not prices.empty:
        buy = prices[prices["channelType"] == "general"].set_index("time")["perKwh"].sort_index()
        sell = -prices[prices["channelType"] == "feedIn"].set_index("time")["perKwh"].sort_index()

    # ---- self-sufficiency: share of the house's power that didn't come from the grid
    if house and bought is not None:
        m["selfSufficiency"] = r(100 * clip01(1 - bought / house), 0)
        parts["selfSufficiency"] = clip01(1 - bought / house)

    # ---- solar self-use: share of solar used at home or stored, not exported straight away.
    # Battery exports also show up as feed-in, so solar exported is estimated as feed-in minus discharge.
    if solar and sold is not None:
        solar_exported = max(0.0, sold - discharged)
        m["solarSelfUse"] = r(100 * clip01(1 - solar_exported / solar), 0)

    # ---- savings versus a house with no solar and no battery, paying Amber's buy price for every kWh
    if have_bill and buy is not None and not fox.empty and "loadsPower" in fox:
        house_30 = fox["loadsPower"].clip(lower=0).resample("30min").mean() * 0.5  # kWh per half hour
        joined = pd.concat([house_30.rename("kwh"), buy.rename("c")], axis=1).dropna()
        if not joined.empty:
            baseline = float((joined["kwh"] * joined["c"]).sum() / 100)
            m["baselineBill"] = r(baseline, 2)
            m["saved"] = r(baseline - totals["net"], 2)
            if baseline > 0:
                # Paying nothing scores 1.0; getting paid back as much as the baseline maxes it out.
                parts["bill"] = clip01((baseline - totals["net"]) / (baseline * 1.5))

    # ---- sell timing: did exports happen at the good prices?
    if sold and totals.get("soldEarn") is not None and sell is not None and len(sell):
        avg_sell = 100 * totals["soldEarn"] / sold
        m["avgSell"] = r(avg_sell)
        m["daySellMean"], m["daySellMax"] = r(sell.mean()), r(sell.max())
        spread = sell.max() - sell.mean()
        if spread > 0.5:
            parts["sellTiming"] = clip01(0.5 + 0.5 * (avg_sell - sell.mean()) / spread)

    # ---- buy timing: did grid buying happen at the cheap prices?
    if bought and totals.get("boughtCost") is not None and buy is not None and len(buy):
        avg_buy = 100 * totals["boughtCost"] / bought
        m["avgBuy"] = r(avg_buy)
        m["dayBuyMean"], m["dayBuyMin"] = r(buy.mean()), r(buy.min())
        spread = buy.mean() - buy.min()
        if spread > 0.5:
            parts["buyTiming"] = clip01(0.5 + 0.5 * (buy.mean() - avg_buy) / spread)
    elif bought == 0:
        parts["buyTiming"] = 1.0

    # ---- overall score, re-weighted over whatever parts we could work out
    score = None
    if parts:
        w = sum(WEIGHTS[k] for k in parts)
        score = round(float(10 * sum(WEIGHTS[k] * v for k, v in parts.items()) / w), 1)
    rating = (None if score is None else "Excellent" if score >= 8.5 else "Good" if score >= 7
              else "Fair" if score >= 5 else "Needs attention")

    # ---------------------------------------------------------------- tips
    # 1. Battery hit its floor in the evening, then the house bought from the grid.
    if not fox.empty and "SoC" in fox and not usage.empty:
        soc = fox["SoC"].dropna()
        floor = soc.min()
        evening = soc[soc.index.hour >= 15]
        hit = evening[evening <= floor + 1]
        if len(hit) and hit.index[0].hour < 23:
            t0 = hit.index[0]
            after = usage[(usage["channelType"] != "feedIn") & (usage["time"] >= t0.floor("30min"))]
            kwh_after = float(after["kwh"].sum())
            if kwh_after >= 1:
                cost_after = float(after["cost"].sum()) / 100
                tips.append({
                    "level": "warn",
                    "title": f"Battery ran down to {floor:.0f}% at {clock(t0)}",
                    "text": (f"After that the house bought {kwh_after:.1f} kWh from the grid for "
                             f"${cost_after:.2f}. If this keeps happening on evenings with high prices, "
                             "SmartShift may be selling too much earlier. Check the Minimum Reserve Level "
                             "in Amber's SmartShift settings matches your Fox ESS reserve."),
                })

    # 2. Expensive grid buying, with the times.
    if not usage.empty:
        g = usage[(usage["channelType"] != "feedIn") & (usage["kwh"] > 0.05)]
        pricey = g[g["perKwh"] >= EXPENSIVE_CENTS]
        if pricey["kwh"].sum() >= 0.5:
            first, last = pricey["time"].min(), pricey["time"].max() + pd.Timedelta(minutes=30)
            cheapest = buy.idxmin() if buy is not None and len(buy) else None
            when = f" Prices were lowest around {clock(cheapest)}." if cheapest is not None else ""
            tips.append({
                "level": "warn",
                "title": f"{pricey['kwh'].sum():.1f} kWh bought above {EXPENSIVE_CENTS}c",
                "text": (f"Between {clock(first)} and {clock(last)} you paid an average of "
                         f"{pricey['cost'].sum() / pricey['kwh'].sum():.0f}c/kWh.{when} "
                         "Moving big loads like the dishwasher, washing, pool pump or EV charging into "
                         "the sunny middle of the day would cut this."),
            })

    # 3. Exporting when feed-in was negative (paying to export).
    if not usage.empty:
        f = usage[(usage["channelType"] == "feedIn") & (usage["kwh"] > 0.05)]
        neg = f[f["perKwh"] > 0]  # feed-in cost above zero means you paid to export
        if neg["kwh"].sum() >= 0.5:
            tips.append({
                "level": "warn",
                "title": f"Paid to export {neg['kwh'].sum():.1f} kWh",
                "text": ("Feed-in prices went negative while solar was exporting. Soaking it up with "
                         "big loads helps, and so does Amber's solar export curtailment, if your system "
                         "supports it (check SmartShift settings)."),
            })

    # 4. Battery didn't fill on a decent solar day.
    if totals.get("socMax") is not None and totals["socMax"] < 90 and solar and house and solar > house:
        tips.append({
            "level": "info",
            "title": f"Battery only reached {totals['socMax']:.0f}%",
            "text": ("There was more solar than the house needed, but the battery didn't fill, so "
                     "solar was probably exported instead. That's fine if feed-in prices were good; "
                     "otherwise check no 'export priority' or timed schedule is on in the Fox ESS app."),
        })

    # EV charging (estimated from the house load)
    if ev and ev.get("kwh", 0) >= 2:
        own = (ev.get("solar") or 0) + (ev.get("battery") or 0)
        share_own = own / ev["kwh"]
        pricey = [s for s in ev["sessions"] if s["grid"] >= 1 and s["avgBuy"] is not None and ev.get("cheapestPrice") is not None
                  and s["avgBuy"] - ev["cheapestPrice"] >= 10]
        if pricey:
            s0 = max(pricey, key=lambda s: s["grid"])
            cost = f" for about ${s0['gridCost']:.2f}" if s0.get("gridCost") is not None else ""
            tips.append({
                "level": "warn",
                "title": f"Car charged {s0['start']}–{s0['end']} at about {s0['avgBuy']:.0f}c",
                "text": (f"It took {s0['grid']:.1f} kWh from the grid{cost}. Prices were lowest around "
                         f"{ev['cheapestTime']} ({ev['cheapestPrice']:.0f}c). Letting Amber's EV smart charging "
                         "control the Tesla, or setting the car's scheduled charging for that window, would be cheaper."),
            })
        if (ev.get("battery") or 0) >= 3:
            tips.append({
                "level": "info",
                "title": f"The home battery put {ev['battery']:.1f} kWh into the car",
                "text": ("That's energy SmartShift could have sold at the evening peak. If the car charges in the "
                         "evening, Amber's Preserve Charge override stops the home battery emptying into it."),
            })
        if share_own >= 0.7:
            tips.append({
                "level": "good",
                "title": f"The car ran on sunshine: {own:.1f} of {ev['kwh']:.1f} kWh",
                "text": "Most of today's car charging came from your solar and battery instead of the grid.",
            })

    # 5. Good news worth saying.
    if parts.get("sellTiming", 0) >= 0.75 and m.get("avgSell") is not None:
        tips.append({
            "level": "good",
            "title": f"Sold at {m['avgSell']:.0f}c on average",
            "text": (f"That's well above the day's average feed-in of {m['daySellMean']:.0f}c, "
                     "so SmartShift timed the exports well."),
        })
    if m.get("saved") is not None and m["saved"] > 0:
        tips.append({
            "level": "good",
            "title": f"Saved ${m['saved']:.2f} today",
            "text": (f"Without solar and the battery, the same usage would have cost about "
                     f"${m['baselineBill']:.2f}."),
        })

    return {"score": score, "rating": rating,
            "parts": {k: round(v * 10, 1) for k, v in parts.items()},
            "metrics": m, "tips": tips}


def week_summary(days):
    """Summary across days that have a score, plus tips about patterns."""
    scored = [d for d in days if d.get("analysis", {}).get("score") is not None]
    if not scored:
        return None
    best = max(scored, key=lambda d: d["analysis"]["score"])
    worst = min(scored, key=lambda d: d["analysis"]["score"])
    avg = round(float(sum(d["analysis"]["score"] for d in scored)) / len(scored), 1)
    saved = [d["analysis"]["metrics"].get("saved") for d in scored]
    saved = round(sum(s for s in saved if s is not None), 2)

    tips = []
    floor_nights = sum(1 for d in scored if any(t["title"].startswith("Battery ran down")
                                                for t in d["analysis"]["tips"]))
    if floor_nights >= 3:
        tips.append({
            "level": "warn",
            "title": f"Battery ran out in the evening on {floor_nights} of {len(scored)} days",
            "text": ("That's a pattern, not a one-off. Raising the Battery Reserve Capacity in the Fox "
                     "ESS app (and matching it in Amber's SmartShift settings) keeps more for the "
                     "evening, at the cost of a little less to sell."),
        })
    pricey_days = sum(1 for d in scored if any("bought above" in t["title"] for t in d["analysis"]["tips"]))
    if pricey_days >= 3:
        tips.append({
            "level": "info",
            "title": f"Expensive grid buying on {pricey_days} days",
            "text": "Look at the price chart for those days: shifting even one big load to midday adds up.",
        })
    evs = [d.get("ev") for d in scored if d.get("ev") and d["ev"].get("kwh")]
    ev_week = None
    if evs:
        kwh_ = sum(e["kwh"] for e in evs)
        own_ = sum((e.get("solar") or 0) + (e.get("battery") or 0) for e in evs)
        cost_ = sum(e.get("gridCost") or 0 for e in evs)
        ev_week = {"kwh": round(kwh_, 1), "own": round(own_, 1), "cost": round(cost_, 2), "days": len(evs)}
    return {"avg": avg, "days": len(scored), "saved": saved, "ev": ev_week,
            "best": {"date": best["date"], "score": float(best["analysis"]["score"])},
            "worst": {"date": worst["date"], "score": float(worst["analysis"]["score"])},
            "tips": tips}
