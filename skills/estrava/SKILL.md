---
name: estrava
description: Read and manage school canteen meals on eStrava (estrava.cz, Ulrich Software). Use when the user asks about the school lunch menu ("jídelníček", "co je k obědu"), what meals are ordered, ordering or cancelling ("objednat", "odhlásit oběd"), the canteen account balance or payments, or anything on estrava.cz.
---

# eStrava

eStrava is a Czech school-canteen ordering portal. `estrava.cz` redirects to the
React app at `https://secure.ulrichsw.cz/estrava/`, which uses a JSON API at
`https://secure.ulrichsw.cz/estrava/api/?v=1&action=<action>`. The API has no
public documentation; everything here was worked out from the app's JS bundle.

Use the bundled CLI, which needs only the Python standard library:

```bash
python3 scripts/estrava.py <command> [--json]
```

(The path is relative to this skill's directory.)

## Credentials

Never print, echo, or cat the credentials. The script looks for them in this order:

1. env `ESTRAVA_KODZAR`, `ESTRAVA_USER`, `ESTRAVA_PASS`
2. the file named in `ESTRAVA_CREDS`, else `./creds`, else `~/.config/estrava/creds`.
   The file has three lines: canteen code (`kodzar`, 4 digits, e.g. `0238`), username, password.

If none of these is found, ask the user where their creds file is. Don't ask them
to paste the password into the chat. The token is cached in
`~/.cache/estrava/token` and the script logs in again when it expires.

## Commands

| Command | What it does |
|---|---|
| `canteens [search]` | List canteens and their codes; needs no login. |
| `info` | Diner, canteen, balance and the canteen's rules (e.g. the cancel deadline). |
| `finance` | Payment recap as plain text. |
| `periods` | Ordering months; the one marked active is the default. |
| `menu [--since D] [--until D]` | Menu: snack, soup, lunch options and afternoon snack per day. |
| `orders [YYYY-MM] [-v]` | What is ordered each day. 🔒 marks days that can no longer change. `-v` shows the options. |
| `order YYYY-MM-DD=N … [--meal obedy] [--yes]` | Order option N; `0` cancels. Without `--yes` it only previews. |
| `today` | Whether a lunch is ordered for today, and which one. |
| `check-month [YYYY-MM]` | For each open month (default: all): how many days are ordered and whether **any** lunch is selected. |
| `suggest [YYYY-MM]` | A suggested option for each unfilled day, plus the ready `order … --yes` command. It **never orders**. |

Every command prints its result and exits 0; on an error it exits 1 with the message on stderr.
Use `--json` (before the command) when another program reads the output.

## Output for automations

The skill only returns data. The caller (e.g. a Hermes cron job) decides whether to email, send a chat message, or do nothing.

- `--json today` → `{date, has_lunch, school_day, option, lunch, soup}`
- `--json check-month` → `[{month, school_days, ordered_days, any_selected, still_orderable}]`. An empty month that still needs attention has `any_selected: false` and `still_orderable: true`.
- `--json suggest` → `{history_days, months: [{month, picks: [{date, pick, lunch, score, alternatives}], order_command}]}`

Ordering stays the user's decision: an automation must never run `order --yes`.
The canteen's deadline is 13:30 the day before, per `info`.

## Order history and suggestions

The API only returns the open months, so there is no history to download. Each
`today`, `check-month` and `suggest` run saves the final order of past or locked days to
`~/.local/share/estrava/history.json` (override with `ESTRAVA_DATA`).
- History grows over time, so a daily `today` run keeps it up to date.
- `suggest` scores each orderable option by the words of dishes chosen before (+1) and passed over (-0.5). Ties go to the lower option number.
- With little history, suggestions are rough; mention that, and use your own judgment on the alternatives listed.
- Some options are blocked for this diner (`zakazany`). `suggest` and `order` skip them.

Set `ESTRAVA_TODAY=YYYY-MM-DD` to test `today` on another date.

## Ordering rules

`order` changes real meal orders and the money spent on them.
- Run it without `--yes` first and show the user the preview.
- Submit with `--yes` only after the user confirms that exact change.
- All dates in one call must be in the same month.
- Locked days (past the deadline) are refused. Rules differ by canteen, so check `info` for them.

## API reference (for things the CLI doesn't cover)

Send `X-Device-ID: WEB` on every request, plus `Authorization: Bearer <token>`
after login. Errors come back as `{"error":{"type":…,"code":…}}`, e.g.
`authentication_error/wrong_token`, `wrong_credentials`, `entity_error/missing_parameters`.

- `POST login` `{username, pass, kodzar, deviceName:"WEB"}` → `data.token`, `data.user`, `data.zarizeni`
- `GET jidelny&country=CZ`, `GET jidelna&zarizeni=<code>`: public canteen data
- `GET jidelnicek`: `weeks[].data[] {datum, data[] {nadpis, nazev, hodnoceni}}`
- `GET selobd`: `obdobi[] {r:"26", m:"12", act}`
- `GET jidla&r=YY&m=MM`: returns `hashcheck` and `jidla[] {datum, den, obedy|snidane|vecere: {data[]}}`.
  Items have `hodnota` (option number; `null` with `typ:"before"` is the soup; `0` with `typ:"unorder"` means no meal), `objednano` and `zakazany` (locked).
- `POST objednat&r=YY&m=MM` `{hashcheck, obedy:[{den, hodnota, puvodni}], snidane:[], vecere:[]}`: `den` is the day of the month and `puvodni` is the option ordered now.
- Other actions: `userinfo`, `finance`, `financesend`, `logout`, `sett`, `eml`, `pswd`, `lostpwd`, `publicjidelna`, `publicjidelnicek`, `gdprremove`.
  Never call `gdprremove`, `pswd` or `eml` unless the user explicitly asks: they delete the account or change its login.

Tests (offline, no account needed): `python3 -m unittest discover -s tests`
