"""
Energy report: pulls one day of data from your Fox ESS system and Amber Electric,
saves it as CSV files and draws a chart.

Usage:
    python energy_report.py              # yesterday
    python energy_report.py 2026-12-05   # a specific day
"""

import hashlib
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
import requests
from dotenv import load_dotenv

TZ = ZoneInfo("Australia/Sydney")
HERE = Path(__file__).parent
OUT = HERE / "output"

FOX_BASE = "https://www.foxesscloud.com"
FOX_VARS = [
    "pvPower",               # solar generation (kW)
    "loadsPower",            # house consumption (kW)
    "SoC",                   # battery state of charge (%)
    "batChargePower",        # battery charging (kW)
    "batDischargePower",     # battery discharging (kW)
    "gridConsumptionPower",  # buying from the grid (kW)
    "feedinPower",           # exporting to the grid (kW)
]
AMBER_BASE = "https://api.amber.com.au/v1"


# ---------------------------------------------------------------- settings

def load_settings():
    load_dotenv(HERE / ".env")
    names = ("FOX_API_KEY", "FOX_INVERTER_SN", "AMBER_API_KEY")
    settings = {n: os.getenv(n, "").strip() for n in names}
    missing = [n for n, v in settings.items() if not v]
    if missing:
        sys.exit(f"Missing in .env: {', '.join(missing)}\n"
                 "Copy env.example to .env and fill in your keys.")
    return settings


# ---------------------------------------------------------------- Fox ESS

def fox_post(path, body, api_key):
    """Call the Fox ESS Open API. Every request is signed with your key."""
    timestamp = str(round(time.time() * 1000))
    # Fox wants the literal characters \r\n (backslash r backslash n) here,
    # hence the raw string.
    signature = hashlib.md5(
        rf"{path}\r\n{api_key}\r\n{timestamp}".encode()
    ).hexdigest()
    headers = {
        "token": api_key,
        "timestamp": timestamp,
        "signature": signature,
        "lang": "en",
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 energy-report",
    }
    resp = requests.post(FOX_BASE + path, json=body, headers=headers, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    if data.get("errno") != 0:
        raise RuntimeError(f"Fox ESS error {data.get('errno')}: {data.get('msg')}")
    return data["result"]


def get_fox_day(day, s):
    start = datetime.combine(day, datetime.min.time(), TZ)
    end = start + timedelta(days=1)
    result = fox_post(
        "/op/v0/device/history/query",
        {
            "sn": s["FOX_INVERTER_SN"],
            "variables": FOX_VARS,
            "begin": int(start.timestamp() * 1000),
            "end": int(end.timestamp() * 1000) - 1,
        },
        s["FOX_API_KEY"],
    )
    series = {}
    for item in result[0].get("datas", []):
        points = item.get("data") or []
        if not points:
            continue
        # Times look like "2026-12-08 14:05:00 AEDT+1100"; the first 19
        # characters are the local date and time.
        index = pd.to_datetime([p["time"][:19] for p in points])
        series[item["variable"]] = pd.Series([p["value"] for p in points], index=index)
    df = pd.DataFrame(series).sort_index()
    df.index.name = "time"
    return df


# ---------------------------------------------------------------- Amber

def amber_get(path, api_key, params=None):
    resp = requests.get(
        AMBER_BASE + path,
        headers={"Authorization": f"Bearer {api_key}"},
        params=params,
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def get_amber_day(day, s):
    key = s["AMBER_API_KEY"]
    sites = amber_get("/sites", key)
    if not sites:
        sys.exit("No sites found on your Amber account.")
    active = [x for x in sites if x.get("status") == "active"]
    site_id = (active or sites)[0]["id"]

    params = {"startDate": day.isoformat(), "endDate": day.isoformat()}
    prices = pd.DataFrame(amber_get(f"/sites/{site_id}/prices", key,
                                    {**params, "resolution": 30}))
    usage = pd.DataFrame(amber_get(f"/sites/{site_id}/usage", key, params))
    for df in (prices, usage):
        if not df.empty:
            df["time"] = (pd.to_datetime(df["startTime"], utc=True)
                          .dt.tz_convert(TZ).dt.tz_localize(None))
    return prices, usage


# ---------------------------------------------------------------- summary

def kwh(series, step_hours):
    """Turn a power series (kW) into energy (kWh)."""
    return 0.0 if series is None else float(series.clip(lower=0).sum() * step_hours)


def summarise(fox, usage):
    lines = []
    if not fox.empty:
        step = fox.index.to_series().diff().median()
        step_h = step.total_seconds() / 3600 if pd.notna(step) else 5 / 60
        lines += [
            f"Solar generated:     {kwh(fox.get('pvPower'), step_h):6.1f} kWh",
            f"House used:          {kwh(fox.get('loadsPower'), step_h):6.1f} kWh",
            f"Battery charged:     {kwh(fox.get('batChargePower'), step_h):6.1f} kWh",
            f"Battery discharged:  {kwh(fox.get('batDischargePower'), step_h):6.1f} kWh",
        ]
        if "SoC" in fox:
            lines.append(f"Battery range:       {fox['SoC'].min():.0f}% to {fox['SoC'].max():.0f}%")

    if usage.empty:
        lines.append("Amber usage:         not available yet (Amber can lag by a day)")
    else:
        bought = usage[usage["channelType"] != "feedIn"]
        sold = usage[usage["channelType"] == "feedIn"]
        # Amber reports cost in cents; feed-in shows as a negative cost
        # when you're being paid.
        lines += [
            f"Bought from grid:    {bought['kwh'].sum():6.1f} kWh  costing ${bought['cost'].sum() / 100:.2f}",
            f"Sold to grid:        {sold['kwh'].sum():6.1f} kWh  earning ${-sold['cost'].sum() / 100:.2f}",
            f"Net bill for the day:                ${usage['cost'].sum() / 100:.2f}",
        ]
    return "\n".join(lines)


# ---------------------------------------------------------------- chart

def draw_chart(day, fox, prices, summary, path):
    fig, axes = plt.subplots(3, 1, figsize=(12, 10), sharex=True)
    fig.suptitle(f"Home energy - {day:%A %d %B %Y}", fontsize=14)

    ax = axes[0]
    for col, label in [("pvPower", "Solar"), ("loadsPower", "House"),
                       ("gridConsumptionPower", "From grid"),
                       ("feedinPower", "To grid")]:
        if col in fox:
            ax.plot(fox.index, fox[col], label=label)
    ax.set_ylabel("kW")
    ax.set_title("Power flows", loc="left")
    ax.legend(loc="upper left")
    ax.grid(alpha=0.3)

    ax = axes[1]
    if "batChargePower" in fox or "batDischargePower" in fox:
        net = fox.get("batChargePower", 0) - fox.get("batDischargePower", 0)
        ax.fill_between(fox.index, net, 0, where=net >= 0, color="tab:green",
                        alpha=0.5, label="Charging")
        ax.fill_between(fox.index, net, 0, where=net < 0, color="tab:red",
                        alpha=0.5, label="Discharging")
    ax.set_ylabel("kW")
    ax.set_title("Battery", loc="left")
    ax.legend(loc="upper left")
    ax.grid(alpha=0.3)
    if "SoC" in fox:
        soc_ax = ax.twinx()
        soc_ax.plot(fox.index, fox["SoC"], color="black", lw=1.5, label="Charge level")
        soc_ax.set_ylabel("%")
        soc_ax.set_ylim(0, 100)
        soc_ax.legend(loc="upper right")

    ax = axes[2]
    if not prices.empty:
        for channel, label in [("general", "Buy price"), ("feedIn", "Sell price")]:
            p = prices[prices["channelType"] == channel].sort_values("time")
            if p.empty:
                continue
            # Flip feed-in so that "getting paid" shows as a positive number.
            values = -p["perKwh"] if channel == "feedIn" else p["perKwh"]
            ax.step(p["time"], values, where="post", label=label)
    ax.axhline(0, color="grey", lw=0.8)
    ax.set_ylabel("c/kWh")
    ax.set_title("Amber prices", loc="left")
    ax.legend(loc="upper left")
    ax.grid(alpha=0.3)

    axes[2].xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    fig.text(0.01, 0.005, summary, family="monospace", fontsize=9, va="bottom")
    fig.tight_layout(rect=(0, 0.13, 1, 0.97))
    fig.savefig(path, dpi=120)
    plt.close(fig)


# ---------------------------------------------------------------- main

def main():
    day = (date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1
           else date.today() - timedelta(days=1))
    s = load_settings()
    OUT.mkdir(exist_ok=True)

    print(f"Fetching Fox ESS data for {day}...")
    fox = get_fox_day(day, s)
    print(f"Fetching Amber data for {day}...")
    prices, usage = get_amber_day(day, s)

    fox.to_csv(OUT / f"fox_{day}.csv")
    prices.to_csv(OUT / f"amber_prices_{day}.csv", index=False)
    usage.to_csv(OUT / f"amber_usage_{day}.csv", index=False)

    summary = summarise(fox, usage)
    chart = OUT / f"energy_{day}.png"
    draw_chart(day, fox, prices, summary, chart)

    print("\n" + summary)
    print(f"\nChart saved to {chart}")


if __name__ == "__main__":
    main()
