#!/usr/bin/env python3
"""eStrava (estrava.cz, Ulrich Software) school canteen API client. Stdlib only.

Credentials (never printed), first match wins:
  1. env ESTRAVA_KODZAR, ESTRAVA_USER, ESTRAVA_PASS
  2. file named by env ESTRAVA_CREDS, else ./creds, else ~/.config/estrava/creds
     Format: three lines: canteen code (kodzar), username, password.

The login token is cached in ~/.cache/estrava/token (mode 0600) and refreshed
automatically when the server rejects it.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://secure.ulrichsw.cz/estrava/api/"
VERSION = 1
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "estrava" / "token"


class ApiError(Exception):
    pass


def call(action, body=None, token=None, **params):
    q = urllib.parse.urlencode({"v": VERSION, "action": action, **params})
    headers = {"X-Device-ID": "WEB", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + "?" + q, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            out = json.load(r)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            out = json.loads(raw)
        except ValueError:
            raise ApiError(f"HTTP {e.code}: {raw[:200]!r}")
    if isinstance(out, dict) and "error" in out:
        err = out["error"]
        raise ApiError(f"{err.get('type')}: {err.get('code')}")
    return out


def load_creds():
    env = [os.environ.get(k) for k in ("ESTRAVA_KODZAR", "ESTRAVA_USER", "ESTRAVA_PASS")]
    if all(env):
        return env
    candidates = [os.environ.get("ESTRAVA_CREDS"), "creds",
                  str(Path.home() / ".config" / "estrava" / "creds")]
    for c in candidates:
        if c and Path(c).is_file():
            lines = [l.strip() for l in Path(c).read_text().splitlines() if l.strip()]
            if len(lines) >= 3:
                return lines[:3]
            sys.exit(f"creds file {c} must have 3 lines: kodzar, username, password")
    sys.exit("no credentials: set ESTRAVA_CREDS or ESTRAVA_KODZAR/USER/PASS")


def login():
    kodzar, user, pwd = load_creds()
    r = call("login", {"username": user, "pass": pwd, "kodzar": kodzar, "deviceName": "WEB"})
    tok = (r.get("data") or r).get("token")
    if not tok:
        raise ApiError("login returned no token")
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(tok)
    CACHE.chmod(0o600)
    return tok


def authed(action, body=None, **params):
    tok = CACHE.read_text().strip() if CACHE.is_file() else None
    if tok:
        try:
            return call(action, body, tok, **params)
        except ApiError as e:
            if "authentication_error" not in str(e):
                raise
    return call(action, body, login(), **params)


def period(s):
    """'2027-01' or '27-01' -> ('27', '01')."""
    y, m = s.split("-")
    return y[-2:], m.zfill(2)


def dump(x):
    print(json.dumps(x, ensure_ascii=False, indent=1))


# ---- commands ---------------------------------------------------------------

def cmd_canteens(a):
    r = call("jidelny", country=a.country)
    rows = r.get("jidelny", [])
    if a.search:
        s = a.search.lower()
        rows = [x for x in rows if s in (x["nazev"] + " " + x["mesto"]).lower()]
    if a.json:
        return dump(rows)
    for x in rows:
        print(f'{x["zarizeni"]}  {x["nazev"]} — {x["mesto"]}')


def cmd_info(a):
    d = authed("userinfo").get("data", {})
    if a.json:
        return dump(d)
    u, z = d.get("user", {}), d.get("zarizeni", {})
    print(f'Canteen: {z.get("nazev")} ({z.get("zarizeni")}), {z.get("mesto")}')
    print(f'Diner:   {u.get("jmeno")} {u.get("prijmeni")}')
    fin = u.get("finance") or {}
    if fin:
        print(f'Balance (zaloha): {fin.get("zaloha")} Kč')
    if z.get("info"):
        print("\n" + z["info"].strip())


def cmd_finance(a):
    print(authed("finance").get("data", ""))


def cmd_periods(a):
    r = authed("selobd")
    if a.json:
        return dump(r)
    for o in r.get("obdobi", []):
        print(f'20{o["r"]}-{o["m"]}' + ("  (active)" if o.get("act") else ""))


def cmd_menu(a):
    r = authed("jidelnicek")
    days = [d for w in r.get("weeks", []) for d in w.get("data", [])]
    days = [d for d in days if (not a.since or d["datum"] >= a.since)
            and (not a.until or d["datum"] <= a.until)]
    if a.json:
        return dump(days)
    for d in days:
        print(d["datum"])
        for i in d["data"]:
            print(f'   {i["nadpis"]}: {i["nazev"].strip()}')


def fetch_orders(per):
    y, m = period(per) if per else active_period()
    return y, m, authed("jidla", r=y, m=m)


def active_period():
    for o in authed("selobd").get("obdobi", []):
        if o.get("act"):
            return o["r"], o["m"]
    raise ApiError("no active period")


MEALS = {"obedy": "lunch", "snidane": "breakfast", "vecere": "dinner"}


def cmd_orders(a):
    y, m, r = fetch_orders(a.period)
    if a.json:
        return dump(r.get("jidla", []))
    print(f"Period 20{y}-{m}")
    for d in r.get("jidla", []):
        for key, label in MEALS.items():
            items = (d.get(key) or {}).get("data") or []
            if not items:
                continue
            soup = next((i["nazev"].strip() for i in items if i.get("typ") == "before"), "")
            ordered = next((i for i in items if i.get("objednano")), None)
            locked = all(i.get("zakazany") for i in items)
            if ordered is None:
                state = "?"
            elif ordered.get("typ") == "unorder" or ordered["hodnota"] == 0:
                state = "— not ordered"
            else:
                state = f'#{ordered["hodnota"]} {ordered["nazev"].strip()}'
            print(f'{d["datum"]} {label:<9} {"🔒" if locked else "  "} {state}')
            if a.verbose:
                if soup:
                    print(f"      soup: {soup}")
                for i in items:
                    if i.get("hodnota"):
                        print(f'      option {i["hodnota"]}: {i["nazev"].strip()}')


def cmd_order(a):
    """Change one or more days. Spec: DATE=CHOICE, CHOICE 0 cancels."""
    changes = {}
    for spec in a.changes:
        date, _, choice = spec.partition("=")
        if not choice.isdigit():
            sys.exit(f"bad spec {spec!r}; use YYYY-MM-DD=N (0 cancels)")
        changes[date] = int(choice)
    months = {d[:7] for d in changes}
    if len(months) != 1:
        sys.exit("all dates in one call must be in the same month")
    y, m, r = fetch_orders(months.pop())
    key = a.meal
    body = {"hashcheck": r["hashcheck"], "snidane": [], "obedy": [], "vecere": []}
    plan = []
    by_date = {d["datum"]: d for d in r.get("jidla", [])}
    for date, choice in sorted(changes.items()):
        d = by_date.get(date)
        if not d:
            sys.exit(f"{date}: no {MEALS[key]} offered that day")
        items = (d.get(key) or {}).get("data") or []
        options = {i["hodnota"]: i for i in items if i.get("hodnota") is not None}
        if choice not in options:
            sys.exit(f"{date}: choice {choice} not offered (have {sorted(options)})")
        cur = next((i for i in items if i.get("objednano")), None)
        if cur is None:
            sys.exit(f"{date}: cannot tell current order")
        if options[choice].get("zakazany"):
            sys.exit(f"{date}: option {choice} can't be ordered (locked or past the deadline)")
        if cur["hodnota"] == choice:
            plan.append(f"{date}: already #{choice}, skipped")
            continue
        body[key].append({"den": d["den"], "hodnota": choice, "puvodni": cur["hodnota"]})
        what = "cancel" if choice == 0 else f'#{choice} {options[choice]["nazev"].strip()}'
        plan.append(f'{date}: {cur["hodnota"]} -> {what}')
    print("\n".join(plan))
    if not body[key]:
        return print("nothing to change")
    if not a.yes:
        return print("\nPreview only. Re-run with --yes to submit.")
    res = authed("objednat", body, r=y, m=m)
    print("submitted")
    if a.json:
        dump(res)


# ---- history, daily check, month check, suggestions -------------------------

import datetime as _dt
import re as _re

DATA = Path(os.environ.get("ESTRAVA_DATA",
            Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "estrava"))
HISTORY = DATA / "history.json"


def today():
    return os.environ.get("ESTRAVA_TODAY") or _dt.date.today().isoformat()


def clean(name):
    """Drop the allergen list '/1,3,7/' and extra whitespace."""
    return " ".join(_re.sub(r"/[\d,\s]*/", "", name or "").split())


def lunch_state(day):
    """-> (ordered option dict or None, {n: option}, locked) for a day's lunch."""
    items = (day.get("obedy") or {}).get("data") or []
    options = {i["hodnota"]: i for i in items if i.get("hodnota")}
    cur = next((i for i in items if i.get("objednano")), None)
    ordered = cur if cur and cur.get("hodnota") else None
    locked = all(i.get("zakazany") for i in items) if items else True
    return ordered, options, locked


def soup_of(day):
    items = (day.get("obedy") or {}).get("data") or []
    return next((clean(i["nazev"]) for i in items if i.get("typ") == "before"), "")


def open_months():
    return [(o["r"], o["m"]) for o in authed("selobd").get("obdobi", [])]


def month_days(y, m):
    return authed("jidla", r=y, m=m).get("jidla", [])


def load_history():
    return json.loads(HISTORY.read_text()) if HISTORY.is_file() else {}


def sync_history(months_data):
    """Record what was ordered on days that are past or locked (final)."""
    hist, t, changed = load_history(), today(), False
    for days in months_data:
        for d in days:
            ordered, options, locked = lunch_state(d)
            if not options or not (locked or d["datum"] <= t):
                continue
            rec = {"chosen": ordered["hodnota"] if ordered else 0,
                   "options": {str(n): clean(o["nazev"]) for n, o in options.items()}}
            if hist.get(d["datum"]) != rec:
                hist[d["datum"]], changed = rec, True
    if changed:
        DATA.mkdir(parents=True, exist_ok=True)
        HISTORY.write_text(json.dumps(hist, ensure_ascii=False, indent=1, sort_keys=True))
    return hist


def cmd_today(a):
    t = today()
    y, m = t[2:4], t[5:7]
    days = month_days(y, m)
    try:
        sync_history([days])
    except OSError:
        pass  # history is best effort; never block the daily answer
    d = next((x for x in days if x["datum"] == t), None)
    ordered = lunch_state(d)[0] if d else None
    res = {"date": t, "has_lunch": bool(ordered), "school_day": bool(d and lunch_state(d)[1]),
           "option": ordered["hodnota"] if ordered else None,
           "lunch": clean(ordered["nazev"]) if ordered else None,
           "soup": soup_of(d) if d else None}
    if a.json:
        return dump(res)
    if not ordered:
        return print(f"No lunch today ({t})" + ("" if res["school_day"] else ", no menu for this day"))
    print(f"Lunch today ({t}): option {ordered['hodnota']}: {res['lunch']}")
    if res["soup"]:
        print(f"Soup: {res['soup']}")


def gaps_in(days):
    """School days still open for ordering that have no lunch ordered."""
    out = []
    for d in days:
        ordered, options, locked = lunch_state(d)
        if not ordered and any(not o.get("zakazany") for o in options.values()):
            out.append(d)
    return out


def cmd_check_month(a):
    months = [period(a.period)] if a.period else open_months()
    data = {(y, m): month_days(y, m) for y, m in months}
    sync_history(data.values())
    rows = []
    for (y, m), days in data.items():
        ordered = [d["datum"] for d in days if lunch_state(d)[0]]
        rows.append({"month": f"20{y}-{m}",
                     "school_days": sum(1 for d in days if lunch_state(d)[1]),
                     "ordered_days": len(ordered),
                     "any_selected": bool(ordered),
                     "still_orderable": bool(gaps_in(days)) or any(
                         not o.get("zakazany") for d in days for o in lunch_state(d)[1].values())})
    if a.json:
        return dump(rows)
    for r in rows:
        state = f'{r["ordered_days"]} of {r["school_days"]} days ordered' if r["any_selected"] \
            else f'NO lunch selected ({r["school_days"]} school days)'
        print(f'{r["month"]}: {state}' + ("" if r["still_orderable"] else "  [closed]"))


def tokens(name):
    return {w for w in _re.findall(r"\w+", clean(name).lower()) if len(w) >= 4}


def learn(hist):
    """Word weights: + when part of a chosen dish, - when passed over."""
    w = {}
    for rec in hist.values():
        for n, name in rec["options"].items():
            delta = 1.0 if int(n) == rec["chosen"] else -0.5
            for t in tokens(name):
                w[t] = w.get(t, 0.0) + delta
    return w


def ratings():
    """{(date, option n): avg rating} from the menu's hodnoceni."""
    out = {}
    try:
        for wk in authed("jidelnicek").get("weeks", []):
            for d in wk.get("data", []):
                for i in d.get("data", []):
                    mt = _re.match(r"Oběd (\d+)", i.get("nadpis", ""))
                    if mt and i.get("hodnoceni"):
                        out[(d["datum"], int(mt.group(1)))] = i["hodnoceni"].get("hodnoceni")
    except ApiError:
        pass
    return out


def cmd_suggest(a):
    if a.period:
        months = [period(a.period)]
    else:
        months = open_months()
    data = {(y, m): month_days(y, m) for y, m in months}
    hist = sync_history(data.values())
    weights, rates = learn(hist), ratings()
    out = []
    for (y, m), days in data.items():
        picks = []
        for d in gaps_in(days):
            _, options, _ = lunch_state(d)
            scored = []
            for n, o in sorted(options.items()):
                if o.get("zakazany"):
                    continue  # not orderable for this diner / past deadline
                tk = tokens(o["nazev"])
                s = sum(weights.get(t, 0) for t in tk) / (len(tk) or 1)
                scored.append((s, n, clean(o["nazev"]), rates.get((d["datum"], n))))
            best = max(scored, key=lambda x: (x[0], -x[1]))
            picks.append({"date": d["datum"], "pick": best[1], "lunch": best[2], "score": round(best[0], 2),
                          "alternatives": [{"option": n, "lunch": nm, "score": round(s, 2), "rating": r}
                                           for s, n, nm, r in scored if n != best[1]]})
        if picks:
            out.append({"month": f"20{y}-{m}", "picks": picks,
                        "order_command": "order " + " ".join(f'{p["date"]}={p["pick"]}' for p in picks)})
    result = {"history_days": len(hist), "months": out}
    if a.json:
        return dump(result)
    if not out:
        return print("Nothing to suggest: every open school day already has a lunch.")
    if len(hist) < 10:
        print(f"Note: only {len(hist)} days of order history so far, so suggestions are rough "
              "(ties go to option 1).\n")
    for mo in out:
        print(f'{mo["month"]}: {len(mo["picks"])} days to fill')
        for p in mo["picks"]:
            alt = "; ".join(f'{x["option"]}: {x["lunch"]}' for x in p["alternatives"])
            print(f'   {p["date"]}  #{p["pick"]} {p["lunch"]}' + (f"   (or {alt})" if alt else ""))
        print(f'\n   To apply: estrava.py {mo["order_command"]} --yes\n')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--json", action="store_true", help="raw JSON output")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("canteens", help="list canteens (no login)")
    s.add_argument("--country", default="CZ")
    s.add_argument("search", nargs="?")
    s.set_defaults(f=cmd_canteens)

    sub.add_parser("info", help="account and canteen info").set_defaults(f=cmd_info)
    sub.add_parser("finance", help="payment recap").set_defaults(f=cmd_finance)
    sub.add_parser("periods", help="ordering periods").set_defaults(f=cmd_periods)

    s = sub.add_parser("menu", help="menu (jidelnicek)")
    s.add_argument("--since", help="YYYY-MM-DD")
    s.add_argument("--until", help="YYYY-MM-DD")
    s.set_defaults(f=cmd_menu)

    s = sub.add_parser("orders", help="what is ordered in a month")
    s.add_argument("period", nargs="?", help="YYYY-MM (default: active period)")
    s.add_argument("-v", "--verbose", action="store_true", help="show options")
    s.set_defaults(f=cmd_orders)

    s = sub.add_parser("order", help="order/cancel meals (preview unless --yes)")
    s.add_argument("changes", nargs="+", help="YYYY-MM-DD=N, N=0 cancels")
    s.add_argument("--meal", choices=list(MEALS), default="obedy")
    s.add_argument("--yes", action="store_true", help="actually submit")
    s.set_defaults(f=cmd_order)

    sub.add_parser("today", help="today's ordered lunch, if any").set_defaults(f=cmd_today)

    s = sub.add_parser("check-month", help="per open month: is any lunch selected")
    s.add_argument("period", nargs="?", help="YYYY-MM (default: all open months)")
    s.set_defaults(f=cmd_check_month)

    s = sub.add_parser("suggest", help="suggest lunches for unfilled days (never orders)")
    s.add_argument("period", nargs="?", help="YYYY-MM (default: all open months)")
    s.set_defaults(f=cmd_suggest)

    a = p.parse_args()
    try:
        a.f(a)
    except ApiError as e:
        sys.exit(f"API error: {e}")


if __name__ == "__main__":
    main()
