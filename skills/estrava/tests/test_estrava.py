"""Offline tests for scripts/estrava.py. Run: python3 -m unittest discover -s tests"""
import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ["ESTRAVA_DATA"] = tempfile.mkdtemp()  # history goes to a throwaway dir
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "estrava.py"
spec = importlib.util.spec_from_file_location("estrava", SCRIPT)
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)


def day(date, chosen, blocked=(), options=(1, 2), locked=False):
    """One day of `jidla` in the API's shape. chosen=0 means nothing ordered."""
    data = [{"hodnota": None, "typ": "before", "nazev": "Polévka /1/", "zakazany": locked}]
    data += [{"hodnota": n, "nazev": f"Jídlo {n} /1,7/", "objednano": chosen == n,
              "zakazany": locked or n in blocked} for n in options]
    data.append({"hodnota": 0, "typ": "unorder", "nazev": "", "objednano": chosen == 0,
                 "zakazany": locked})
    return {"datum": date, "den": int(date[-2:]), "obedy": {"data": data}}


class FakeApi:
    """Stands in for E.authed: serves fixture months, records any order sent."""

    def __init__(self, months):
        self.months, self.sent = months, []

    def __call__(self, action, body=None, **p):
        if action == "jidla":
            return {"hashcheck": "h", "jidla": self.months.get((p["r"], p["m"]), [])}
        if action == "selobd":
            return {"obdobi": [{"r": y, "m": m, "act": i == 0} for i, (y, m) in enumerate(self.months)]}
        if action == "jidelnicek":
            return {"weeks": []}
        if action == "objednat":
            self.sent.append((p, body))
            return {}
        raise AssertionError(action)


def run(fn, api, **args):
    out = io.StringIO()
    with mock.patch.object(E, "authed", api), contextlib.redirect_stdout(out):
        fn(SimpleNamespace(json=True, **args))
    return out.getvalue()


class Tests(unittest.TestCase):
    def test_today_reports_ordered_lunch(self):
        api = FakeApi({("27", "01"): [day("2027-01-05", chosen=2)]})
        with mock.patch.dict(os.environ, {"ESTRAVA_TODAY": "2027-01-05"}):
            r = json.loads(run(E.cmd_today, api))
        self.assertTrue(r["has_lunch"])
        self.assertEqual((r["option"], r["lunch"], r["soup"]), (2, "Jídlo 2", "Polévka"))

    def test_today_cancelled_day_has_no_lunch(self):
        api = FakeApi({("27", "01"): [day("2027-01-05", chosen=0)]})
        with mock.patch.dict(os.environ, {"ESTRAVA_TODAY": "2027-01-05"}):
            r = json.loads(run(E.cmd_today, api))
        self.assertFalse(r["has_lunch"])
        self.assertTrue(r["school_day"])

    def test_check_month_flags_only_empty_open_month(self):
        api = FakeApi({
            ("26", "12"): [day("2026-12-01", chosen=0, locked=True)],          # closed, empty
            ("27", "01"): [day("2027-01-04", chosen=0), day("2027-01-05", chosen=0)],  # open, empty
            ("27", "02"): [day("2027-02-01", chosen=1), day("2027-02-02", chosen=0)],  # one lunch
        })
        rows = {r["month"]: r for r in json.loads(run(E.cmd_check_month, api, period=None))}
        self.assertEqual((rows["2026-12"]["any_selected"], rows["2026-12"]["still_orderable"]), (False, False))
        self.assertEqual((rows["2027-01"]["any_selected"], rows["2027-01"]["still_orderable"]), (False, True))
        self.assertEqual((rows["2027-02"]["any_selected"], rows["2027-02"]["ordered_days"]), (True, 1))

    def test_order_preview_sends_nothing(self):
        api = FakeApi({("27", "01"): [day("2027-01-05", chosen=0)]})
        run(E.cmd_order, api, changes=["2027-01-05=1"], meal="obedy", yes=False)
        self.assertEqual(api.sent, [])

    def test_order_yes_sends_api_body(self):
        api = FakeApi({("27", "01"): [day("2027-01-05", chosen=1), day("2027-01-06", chosen=0)]})
        run(E.cmd_order, api, changes=["2027-01-05=0", "2027-01-06=2"], meal="obedy", yes=True)
        params, body = api.sent[0]
        self.assertEqual((params["r"], params["m"], body["hashcheck"]), ("27", "01", "h"))
        self.assertEqual(body["obedy"], [{"den": 5, "hodnota": 0, "puvodni": 1},
                                         {"den": 6, "hodnota": 2, "puvodni": 0}])

    def test_order_refuses_blocked_option(self):
        api = FakeApi({("27", "01"): [day("2027-01-05", chosen=0, blocked=(2,))]})
        with self.assertRaises(SystemExit):
            run(E.cmd_order, api, changes=["2027-01-05=2"], meal="obedy", yes=True)
        self.assertEqual(api.sent, [])

    def test_suggest_never_picks_blocked_option(self):
        api = FakeApi({("27", "01"): [day("2027-01-05", chosen=0, blocked=(1,))]})
        r = json.loads(run(E.cmd_suggest, api, period="2027-01"))
        self.assertEqual(r["months"][0]["picks"][0]["pick"], 2)
        self.assertEqual(api.sent, [])


if __name__ == "__main__":
    unittest.main()
