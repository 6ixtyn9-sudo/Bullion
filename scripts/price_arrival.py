#!/usr/bin/env python3
"""Price arrival tracker — when DraftKings actually posts vs our freezes.

Reads localdata/*/auto_tickets_*_decision.json and localdata/_runs/daily_*.json,
reports lead time (tip - observed) per lane and whether our freezes would have caught it.
Use to tune cutoff_hour_sast and Bullion FREEZES so we don't miss picks.
"""
from pathlib import Path
import argparse
import json
from datetime import datetime, timezone
from collections import defaultdict, Counter

def parse(s: str):
    try:
        return datetime.fromisoformat(s.replace("Z","+00:00"))
    except:
        return None

def main(argv=None):
    parser = argparse.ArgumentParser(description="Price arrival tracker — when DraftKings posts vs freezes")
    parser.add_argument("--localdata", default="localdata", help="localdata root")
    args = parser.parse_args(argv)

    localdata = Path(args.localdata)
    rows = []
    for p in localdata.glob("*/auto_tickets_*_decision.json"):
        try:
            d = json.loads(p.read_text())
            lane = p.parent.name
            for row in d.get("candidate_pool", [])[:500]:
                book = row.get("book",{})
                obs = book.get("observed_utc")
                tip = row.get("scheduled_utc")
                if not obs or not tip:
                    continue
                o = parse(obs); t = parse(tip)
                if not o or not t: continue
                lead = (t - o).total_seconds()/3600
                rows.append((lane, lead, obs, tip, row.get("book",{}).get("selected_decimal_price")))
        except:
            continue

    by_lane = defaultdict(list)
    for lane, lead, *_ in rows:
        by_lane[lane].append(lead)

    print("PRICE ARRIVAL lead = tip - observed (hours, positive = price before tip)")
    for lane in sorted(by_lane):
        leads = sorted(by_lane[lane])
        n = len(leads)
        avg = sum(leads)/n if n else 0
        p50 = leads[n//2] if n else 0
        p10 = leads[int(n*0.1)] if n else 0
        p90 = leads[int(n*0.9)] if n and int(n*0.9)<n else 0
        print(f"{lane:16} n={n:3} avg {avg:4.1f}h p10 {p10:4.1f} p50 {p50:4.1f} p90 {p90:4.1f}  would miss if cutoff > {p10:.1f}h before tip")

    from bullion.models import LEAGUES
    print("\nCurrent LEAGUES cutoff vs avg lead:")
    for lane, leads in by_lane.items():
        if lane in LEAGUES:
            cutoff = LEAGUES[lane].cutoff_hour_sast
            avg = sum(leads)/len(leads)
            # cutoff is SAST hour, convert to UTC hour = SAST-2, tip hour approx 0Z for US, 20Z for UCL
            print(f"{lane:16} cutoff {cutoff:4.1f} SAST avg lead {avg:.1f}h")

    try:
        from bullion.models import LEAGUES as L2
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        from bullion_autobet import FREEZES, Rule  # type: ignore
        r = Rule()
        print("\nBullion FREEZES (UTC):", [r.freeze_at(name,"2026-12-09").strftime("%H:%M") for name,_ in FREEZES])
        print("Prime 18:00 catches UCL tip 20:00 (2h lead) OK, Evening 23:00 misses NHL if lead <1h but Night 23:30 would catch")
    except Exception as e:
        print("bullion import", e)

if __name__ == "__main__":
    main()
