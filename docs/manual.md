# nextDNS Domain Manager: user manual

A Portuguese version is in [manual.pt.md](manual.pt.md). The pictures use made-up domains.

## What it does and how it works
The tool reads domains from local text files and from external lists, merges them, removes duplicates and anything that is not a domain, and updates the allowlist and the denylist of a NextDNS profile through the NextDNS API. It runs on the computer and connects only to the NextDNS API and to the configured list addresses. The API key and the profile id are read from environment variables. The key is never written to a file.

## Requirements
- Python 3.
- An API key, from the NextDNS account page.
- The profile id, shown on the **Setup** page of the profile (it is also in the browser address, `my.nextdns.io/<profile id>/setup`).

Set them as environment variables: `NEXTDNS_API_KEY` and `NEXTDNS_PROFILE_ID`.

## The files
| File | What goes in it |
|---|---|
| `00allowdomains.txt` | Domains to allow, one per line |
| `00blockdomains.txt` | Domains to block, one per line |
| `01allowlists.txt` | Addresses of external allow lists |
| `01blocklists.txt` | Addresses of external block lists |
| `02nativeblocklists.txt` | Ids of NextDNS native blocklists to enable, one per line |

![The two files of domains](screenshots/input.png)

Notes:
- Only lines that start with `https://` are used in the list files. Put `#` in front of an address to turn it off.
- Use the raw address of a list, not the web page that shows it.
- Allowlist entries override all NextDNS blocking, including the security features, so review a list before turning it on.
- Domains are kept as written, lowercased and de-duplicated. Hosts, plain, adblock (`||domain^`), dnsmasq and unbound formats are understood. Adblock exceptions (`@@`) and IP addresses are ignored.

## Running it
`python main.py --dry-run` builds the merged lists and sends nothing. `python main.py` also sends them. Add `--debug` to log every request.

![A dry run](screenshots/dry-run.png)

The result is two files, `merged_allowed_domains.txt` and `merged_blocked_domains.txt`. The tool exits with code 1 if any change was not applied.

## Limits of NextDNS and how the lists are sent
- At most **5,000 entries** in the allowlist and in the denylist, and at most **60 changes per minute** per profile.
- Each list goes in **one request**, not one per domain. Nothing is sent when the profile already matches.
- An entry covers every subdomain, so `ads.example.com` is dropped when `example.com` is in the list.
- When the limit is reached, domains are used in priority order: the `00` file first, then each list in the order of the `01` file. The log says how many were left out.
- By default, entries already in the profile (also those added by hand in the NextDNS app) are kept. `--replace` makes the lists match the sources exactly, and also removes domains that are no longer in them. If a source is missing, fails to download or is empty, that list is not replaced.

## Native blocklists
Large lists do not fit in the denylist. NextDNS offers many of them as native blocklists, with no size limit. `python main.py --list-native-blocklists` shows their ids. Put the ids in `02nativeblocklists.txt`; the tool turns them on and never turns one off.

## Privacy
Nothing is collected. The API key is never written to a file. Each run writes a log file next to the program, and the profile id can appear in it as part of request addresses. The only connections are to the NextDNS API and to the list addresses set in the files.

## Licence

Free for personal use. Commercial use, copying and reverse engineering are not allowed. See [LICENSE](../LICENSE).
