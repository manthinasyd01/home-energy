"""
Builds a web page (site/index.html) with your last 7 days of home energy:
Fox ESS solar, battery and house use, plus Amber prices and bills.

Runs anywhere energy_report.py runs. GitHub Actions runs it every 8 hours.
    python build_site.py
"""

import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from analysis import analyse, week_summary
from ev import detect_ev
from energy_report import (TZ, amber_get, get_fox_day, kwh, load_settings)

DAYS = 7
SITE = Path(__file__).parent / "site"


def amber_site_id(key):
    sites = amber_get("/sites", key)
    if not sites:
        sys.exit("No sites found on your Amber account.")
    active = [x for x in sites if x.get("status") == "active"]
    return (active or sites)[0]["id"]


def amber_day(site_id, key, day):
    params = {"startDate": day.isoformat(), "endDate": day.isoformat()}
    prices = pd.DataFrame(amber_get(f"/sites/{site_id}/prices", key,
                                    {**params, "resolution": 30}))
    usage = pd.DataFrame(amber_get(f"/sites/{site_id}/usage", key, params))
    for df in (prices, usage):
        if not df.empty:
            df["time"] = (pd.to_datetime(df["startTime"], utc=True)
                          .dt.tz_convert(TZ).dt.tz_localize(None))
    return prices, usage


def num(x, places=2):
    return None if x is None or pd.isna(x) else round(float(x), places)


def day_record(day, fox, prices, usage):
    rec = {"date": day.isoformat(), "totals": {}, "power": None, "prices": None}
    t = rec["totals"]

    if not fox.empty:
        step = fox.index.to_series().diff().median()
        step_h = step.total_seconds() / 3600 if pd.notna(step) else 5 / 60
        t["solar"] = num(kwh(fox.get("pvPower"), step_h), 1)
        t["house"] = num(kwh(fox.get("loadsPower"), step_h), 1)
        t["charged"] = num(kwh(fox.get("batChargePower"), step_h), 1)
        t["discharged"] = num(kwh(fox.get("batDischargePower"), step_h), 1)
        if "SoC" in fox:
            t["socMin"], t["socMax"] = num(fox["SoC"].min(), 0), num(fox["SoC"].max(), 0)

        def col(name):
            return [num(v) for v in fox[name]] if name in fox else None

        battery = None
        if "batChargePower" in fox or "batDischargePower" in fox:
            net = fox.get("batChargePower", 0) - fox.get("batDischargePower", 0)
            battery = [num(v) for v in net]
        rec["power"] = {
            "t": [ts.strftime("%H:%M") for ts in fox.index],
            "solar": col("pvPower"),
            "house": col("loadsPower"),
            "battery": battery,
            "soc": col("SoC"),
        }
    ev_kw, ev_sum = detect_ev(fox, prices)
    if ev_sum is not None:
        t["ev"] = ev_sum["kwh"]
        rec["ev"] = ev_sum
        if rec["power"] is not None:
            rec["power"]["ev"] = [num(v) for v in ev_kw]

    if not usage.empty:
        bought = usage[usage["channelType"] != "feedIn"]
        sold = usage[usage["channelType"] == "feedIn"]
        t["boughtKwh"] = num(bought["kwh"].sum(), 1)
        t["boughtCost"] = num(bought["cost"].sum() / 100)
        t["soldKwh"] = num(sold["kwh"].sum(), 1)
        t["soldEarn"] = num(-sold["cost"].sum() / 100)
        t["net"] = num(usage["cost"].sum() / 100)

    if not prices.empty:
        buy = prices[prices["channelType"] == "general"].sort_values("time")
        sell = prices[prices["channelType"] == "feedIn"].sort_values("time")
        rec["prices"] = {
            "t": [ts.strftime("%H:%M") for ts in buy["time"]],
            "buy": [num(v, 1) for v in buy["perKwh"]],
            "sell": [num(-v, 1) for v in sell["perKwh"]][:len(buy)],
        }
    rec["analysis"] = analyse(t, fox, prices, usage, rec.get("ev"))
    return rec


def main():
    s = load_settings()
    today = datetime.now(TZ).date()
    days = [today - timedelta(days=i) for i in range(DAYS, -1, -1)]  # 7 full days + today

    site_id = amber_site_id(s["AMBER_API_KEY"])
    records = []
    for day in days:
        print(f"Fetching {day}...")
        try:
            fox = get_fox_day(day, s)
        except Exception as e:  # keep going if one day fails
            print(f"  Fox ESS failed: {e}")
            fox = pd.DataFrame()
        try:
            prices, usage = amber_day(site_id, s["AMBER_API_KEY"], day)
        except Exception as e:
            print(f"  Amber failed: {e}")
            prices, usage = pd.DataFrame(), pd.DataFrame()
        records.append(day_record(day, fox, prices, usage))

    data = {
        "updated": datetime.now(TZ).strftime("%a %d %b %Y, %I:%M %p").replace(" 0", " "),
        "today": today.isoformat(),
        "days": records,
        "week": week_summary([d for d in records if d["date"] != today.isoformat()]),
    }
    template = (Path(__file__).parent / "template.html").read_text(encoding="utf-8")
    payload = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    SITE.mkdir(exist_ok=True)
    (SITE / "index.html").write_text(template.replace("__DATA__", payload), encoding="utf-8")
    print(f"Built {SITE / 'index.html'}")


if __name__ == "__main__":
    main()
