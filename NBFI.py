import requests
import pandas as pd
import math
import re
import time

# =========================================================
# FRED SETTINGS
# =========================================================
API_KEY = "ef8c3af7f7bebd62ffff5b460d66375a"
BASE = "https://api.stlouisfed.org"
RELEASE_ID = 52  # Z.1 on FRED

# Main NBFI tables (REITs TOTAL removed)
TABLES = {
    "L.121 Money Market Funds": 804973,
    "L.122 Mutual Funds": 804989,
    "L.123 Closed-End Funds": 805010,
    "L.124 ETFs": 805025,
    "L.127 ABS Issuers": 805082,
    "L.128 Finance Companies": 805106,
    "L.130 Brokers & Dealers": 805201,
    "L.131 Holding Companies": 805227,
    "L.132 Funding Corporations": 805252,
}

EID_EQUITY_REITS = 805158  # L.129.e Equity REITs
EID_MORTGAGE_REITS = 805175  # L.129.m Mortgage REITs


# =========================================================
# HELPERS
# =========================================================
def fred_get(path, params, timeout=60):
    url = f"{BASE}{path}"
    p = dict(params)
    p["api_key"] = API_KEY
    p["file_type"] = "json"
    r = requests.get(url, params=p, timeout=timeout)
    r.raise_for_status()
    return r.json()

def normalize(s):
    return re.sub(r"\s+", " ", str(s).strip())

def clean_num(x):
    if x is None:
        return math.nan
    s = str(x).strip()
    if s in ("", "."):
        return math.nan
    try:
        return float(s.replace(",", ""))
    except:
        return math.nan

def to_period_label(x):
    if x is None:
        return None
    s = str(x).strip()
    if not s or s == ".":
        return None
    if re.fullmatch(r"Q[1-4]\s+\d{4}", s):
        return s
    d = pd.to_datetime(s, errors="coerce")
    if pd.isna(d):
        return None
    q = (d.month - 1) // 3 + 1
    return f"Q{q} {d.year}"

def fred_obs_latest(series_id, max_retries=6, base_sleep=0.8):
    for i in range(max_retries):
        r = requests.get(
            f"{BASE}/fred/series/observations",
            params={
                "series_id": series_id,
                "api_key": API_KEY,
                "file_type": "json",
                "limit": 1,
                "sort_order": "desc",
            },
            timeout=30
        )
        if r.status_code == 429:
            time.sleep(base_sleep * (2 ** i))
            continue
        r.raise_for_status()
        obs = r.json().get("observations", [])
        if not obs:
            return None, math.nan
        o = obs[0]
        return o.get("date"), clean_num(o.get("value"))
    return None, math.nan

# =========================================================
# 1) MAIN EXTRACTION (release/tables)
# =========================================================
def fetch_main_tables():
    rows = []
    for table_name, eid in TABLES.items():
        js = fred_get(
            "/fred/release/tables",
            {
                "release_id": RELEASE_ID,
                "element_id": eid,
                "include_observation_values": "true",
            },
            timeout=60
        )
        elements = js.get("elements", {})
        elements = elements.values() if isinstance(elements, dict) else elements

        line_no = 0
        for el in elements:
            if el.get("type") != "series":
                continue
            line_no += 1
            rows.append({
                "table": table_name,
                "line_no": line_no,
                "series_id": el.get("series_id"),
                "name": normalize(el.get("name")),
                "value": clean_num(el.get("observation_value")),
                "latest_date": el.get("observation_date"),
                "period": to_period_label(el.get("observation_date")),
                "source": "release/tables",
            })

    return (pd.DataFrame(rows)
              .sort_values(["table", "line_no"])
              .reset_index(drop=True))

# =========================================================
# 2) AUTO Equity REITs (eid=805158): get series list from release/tables, values from observations
# =========================================================
def fetch_equity_reits_auto():
    js = fred_get(
        "/fred/release/tables",
        {
            "release_id": RELEASE_ID,
            "element_id": EID_EQUITY_REITS,
            "include_observation_values": "true",
        },
        timeout=60
    )
    elements = js.get("elements", {})
    elements = elements.values() if isinstance(elements, dict) else elements

    series_rows = []
    for el in elements:
        if el.get("type") != "series":
            continue
        series_rows.append({
            "series_id": el.get("series_id"),
            "name": normalize(el.get("name")),
        })

    if not series_rows:
        raise RuntimeError("No series found under eid=805158 via release/tables.")

    # preserve the order returned by FRED UI
    rows = []
    for i, s in enumerate(series_rows, start=1):
        sid = s["series_id"]
        nm  = s["name"]
        date, value = fred_obs_latest(sid)

        rows.append({
            "table": "L.129.e Equity REITs",
            "line_no": i,
            "series_id": sid,
            "name": nm,
            "value": value,
            "latest_date": date,
            "period": to_period_label(date),
            "source": "series/observations (auto from eid=805158)",
        })

        time.sleep(0.15)  # gentle pacing to avoid 429

    return pd.DataFrame(rows)




def fetch_mortgage_reits_auto():
    js = fred_get(
        "/fred/release/tables",
        {
            "release_id": RELEASE_ID,
            "element_id": EID_MORTGAGE_REITS,
            "include_observation_values": "true",
        },
        timeout=60
    )

    elements = js.get("elements", {})
    elements = elements.values() if isinstance(elements, dict) else elements

    series_rows = []
    for el in elements:
        if el.get("type") != "series":
            continue
        series_rows.append({
            "series_id": el.get("series_id"),
            "name": normalize(el.get("name")),
        })

    if not series_rows:
        raise RuntimeError("No series found under eid=805175 (Mortgage REITs).")

    rows = []
    for i, s in enumerate(series_rows, start=1):
        sid = s["series_id"]
        nm  = s["name"]

        date, value = fred_obs_latest(sid)

        rows.append({
            "table": "L.129.m Mortgage REITs",
            "line_no": i,
            "series_id": sid,
            "name": nm,
            "value": value,
            "latest_date": date,
            "period": to_period_label(date),
            "source": "series/observations (auto from eid=805175)",
        })

        time.sleep(0.15)  # rate-limit safety

    return pd.DataFrame(rows)




# =========================================================
# 3) BUILD FINAL DATASET
# =========================================================
df_main     = fetch_main_tables()
df_equity   = fetch_equity_reits_auto()
df_mortgage = fetch_mortgage_reits_auto()

df_all = (
    pd.concat([df_main, df_equity, df_mortgage], ignore_index=True)
      .sort_values(["table", "line_no"])
      .reset_index(drop=True)
)


# =========================================================
# 4) DISPLAY: BALANCE SHEETS TABLE-BY-TABLE
# =========================================================
def make_block_view(df):
    cols = ["table", "line_no", "name", "value", "period", "series_id", "source"]
    out = []
    for table, g in df.groupby("table", sort=False):
        header = pd.DataFrame([{
            "table": f"▶ {table}",
            "line_no": "",
            "name": "",
            "value": "",
            "period": "",
            "series_id": "",
            "source": "",
        }])
        out.append(header)
        out.append(g.sort_values("line_no")[cols])
        out.append(pd.DataFrame([dict.fromkeys(cols, "")]))
    return pd.concat(out, ignore_index=True)

df_blocks = make_block_view(df_all)

pd.set_option("display.max_rows", 1000)
print(df_blocks.to_string(index=False))
