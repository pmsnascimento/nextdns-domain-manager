# NextDNS Manager

Manage a [NextDNS](https://nextdns.io) profile as code, and find the ad and telemetry domains it still lets through.

| Command | What it does |
|---|---|
| `nextdns-manager sync` | Builds the allowlist and denylist from your own files and third-party lists, sends each with **one** request, and enables the native NextDNS blocklists you chose. |
| `nextdns-manager discover` | Reads the profile's analytics and scores every allowed domain as a possible ad or telemetry domain. Reports by default; `--apply` adds the best ones to the denylist. |
| `nextdns-manager privacy` | Shows which NextDNS protections against trackers and telemetry are off (native tracking protection per brand, disguised trackers…) and turns them on. |
| `nextdns-manager blocklists` | Lists the native blocklists NextDNS offers, with the ids to use in `config/native-blocklists.txt`. |

## Install

Requires Python 3.10 or newer.

```bash
git clone https://github.com/pmsnascimento/nextdns-domain-manager.git
cd nextdns-domain-manager
pip install -e .
```

Then set your credentials as environment variables. Never write them into a file in this repository: it is public.

```bash
export NEXTDNS_API_KEY="your-api-key"        # https://my.nextdns.io/account
export NEXTDNS_PROFILE_ID="your-profile-id"  # the id in https://my.nextdns.io/<id>/setup
```

On Windows (PowerShell): `setx NEXTDNS_API_KEY "your-api-key"` and `setx NEXTDNS_PROFILE_ID "your-profile-id"`, then open a new terminal.

Run every command from the repository folder, or pass `--config-dir` and `--output-dir`.

## Configuration (`config/`)

| File | Used by | Content |
|---|---|---|
| `allow-domains.txt` | sync, discover | Domains to allow, one per line. Highest priority. Never suggested by `discover`. |
| `deny-domains.txt` | sync | Domains to block, one per line. Highest priority. |
| `allow-sources.txt` | sync | URLs of third-party allowlists. ⚠️ An allowlist entry overrides **all** NextDNS blocking, including security; they are commented out by default. |
| `deny-sources.txt` | sync, discover | URLs of third-party blocklists, in priority order. |
| `native-blocklists.txt` | sync | Ids of native NextDNS blocklists to enable (see `nextdns-manager blocklists`). |
| `reference-sources.txt` | discover | Extra lists used only to recognise ad/telemetry domains. Never sent to NextDNS, so size does not matter. |
| `discover-ignore.txt` | discover | Domains `discover` must never suggest. |

List files understand hosts, plain, adblock (`||domain^`), dnsmasq and unbound formats. Only lines starting with `https://` count in the `*-sources.txt` files, so `#` disables a URL. Use raw file URLs (`raw.githubusercontent.com`), not GitHub pages.

Results, downloads, the discovery report and logs go to `output/` (ignored by git).

## sync

```bash
nextdns-manager sync --dry-run   # builds output/allowlist.txt and output/denylist.txt only
nextdns-manager sync             # also sends them
nextdns-manager sync --replace   # makes each list exactly match the sources
```

NextDNS allows at most **5,000 entries** per allowlist/denylist (inactive ones included), a body of at most 1 MiB, and **60 writes per minute** per profile. So:

- each list is sent with one `PUT`, and nothing is sent when the profile already matches;
- a subdomain is dropped when its parent is in the list, since an entry also covers its subdomains;
- domains are used in priority order (your `*-domains.txt` first, then each list in file order) until the limit, and the log says how many were left out;
- entries already in the profile, including ones added by hand in the NextDNS app, are kept unless you use `--replace`.

Large lists belong in **native NextDNS blocklists**, which have no size limit: run `nextdns-manager blocklists` and put the ids you want in `config/native-blocklists.txt`. Blocklists are only ever added, never removed.

## discover

```bash
nextdns-manager discover                       # last 7 days, report only
nextdns-manager discover --since -30d --device <id>
nextdns-manager discover --apply --min-score 5 # add the best candidates to the denylist
```

It reads `analytics/domains` for the queries NextDNS **allowed** and for the roots that already have **blocked** subdomains, and scores each allowed domain:

| Signal | Points |
|---|---|
| A strong word in its name (`ads`, `telemetry`, `metrics`, `tracking`, `analytics`, `pixel`, `beacon`…) | 3 each |
| A weak word (`stats`, `log`, `events`, `crash`, `collect`, `insights`…) | 1 each |
| (name points are capped at 6) | |
| Other subdomains of the same root are already blocked | 2 |
| The domain or a parent is in a reference list (`reference-sources.txt` + `deny-sources.txt`) | 4 |

Domains scoring 3 or more are written to `output/discover-candidates.csv`, best first, with the reasons, and the top 50 are printed. Domains in the profile's allowlist, in `allow-domains.txt` or in `discover-ignore.txt` (and their subdomains) are never suggested.

Review the report before using `--apply`: a name such as `events.example.com` can be telemetry or a real feature. `--apply` keeps the existing denylist entries and only adds candidates at or above `--min-score` (default 5, meaning at least two independent signals or a reference-list match).

### About YouTube ads

DNS cannot block YouTube ads: YouTube serves ads and videos from the same `googlevideo.com` servers, so blocking those servers blocks videos too ([NextDNS help](https://help.nextdns.io/t/g9hmvcq/why-cant-youtube-ads-be-blocked)). `discover` does not try to: none of its signals match those servers. Use an ad-blocking client instead (for example uBlock Origin in Firefox, or SmartTube on Android TV).

## privacy

```bash
nextdns-manager privacy                                   # what is off
nextdns-manager privacy --enable-native samsung windows   # native tracking protection
nextdns-manager privacy --enable-setting disguisedTrackers rotatingAdDomains
```

Native tracking protection blocks the telemetry of specific brands and systems (smart TVs, phones, Windows…), maintained by NextDNS. Enable only the ones for devices you own, and check that they still work. Nothing is ever disabled.

## Run it on a schedule

Windows Task Scheduler: action `nextdns-manager`, arguments `sync`, "Start in" the repository folder. Linux/macOS cron:

```cron
0 4 * * * cd /path/to/nextdns-domain-manager && nextdns-manager sync
```

Every command exits with code 1 if anything was not applied.

## Code layout

```
nextdns_manager/
  cli.py        command line, one run_<command> function per command
  config.py     Credentials (environment) and Paths (config/ and output/ files)
  api.py        NextDnsClient: retries, pagination, collections, settings, analytics
  domains.py    parsing list lines, parent/covering domains, compaction
  sources.py    reading config files, downloading lists
  sync.py       building entries within the NextDNS limits and sending them
  discover.py   scoring allowed domains as ad/telemetry candidates
  privacy.py    auditing and enabling native tracking protection and privacy settings
  logs.py       console and file logging
tests/          unittest suite, no network needed
```

The API reference is at [docs.nextdns.io](https://docs.nextdns.io/).

## Tests

```bash
python -m unittest discover -s tests -t .
```
