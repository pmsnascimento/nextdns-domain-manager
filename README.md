Português: [README.pt.md](README.pt.md)

# nextDNS Domain Manager keeps NextDNS domain lists in text files

A command-line tool that merges domain lists on the computer and updates the allowlist and denylist of a NextDNS profile.

Command line · Dry run first · No telemetry

## Screenshots

![A dry run, with made-up domains](docs/screenshots/dry-run.png)

![The two files of domains, with made-up domains](docs/screenshots/input.png)

## What it solves

Adding domains one by one on the NextDNS web page is slow. Here they live in text files and public lists, and one run updates the profile.

## How it works

1. Own domains go in `00allowdomains.txt` and `00blockdomains.txt`, one per line.
2. Addresses of public lists go in `01allowlists.txt` and `01blocklists.txt`.
3. The lists are merged, lowercased and de-duplicated. A subdomain is dropped when its parent is already listed.
4. Each list is sent through the NextDNS API in a single request. Nothing is sent when the profile already matches.

## Features

- **Dry run** builds the merged files without changing the profile.
- **Common formats** include hosts, plain, adblock, dnsmasq and unbound.
- **Native blocklists** of NextDNS can be turned on for large lists.
- **Safe by default**, existing entries are kept unless `--replace` is used.
- **NextDNS limits** of 5,000 entries per list and 60 changes per minute are handled.
- **Exit code** 1 reports a change that was not applied.

## Privacy and data

The only connections are to the NextDNS API and the configured list addresses. The API key and profile id are read from environment variables. The key is never written to a file; the profile id can appear in local log files. No telemetry.

## Get it

The program is not distributed publicly. Manuals:

- [User manual (English)](docs/manual.md)
- [Manual em português](docs/manual.pt.md)

Quick start: `python main.py --dry-run` shows the result before anything is sent.

## Licence

Free for personal use. Commercial use, copying and reverse engineering are not allowed. See [LICENSE](LICENSE).

## Technical details

Python · Requests · NextDNS API · Command line
