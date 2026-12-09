# 🌐 nextDNS Domain Manager 🌐

## Introduction
Welcome to the nextDNS Domain Manager! This tool simplifies the complexities of managing multiple allow and block domain lists for nextDNS. Designed to be both efficient and user-friendly, it automates key tasks so you can focus on what really matters. Here's what it does:

- Reads domains from source files, including those you explicitly want to allow or block.
- Retrieves additional domains from external sources for a comprehensive list.
- Compiles all these domains into a single, clean file, eliminating any irrelevant data.
- Seamlessly submits this well-crafted list to your nextDNS profile's allowlist or denylist.

It's an all-in-one solution for those looking to streamline their nextDNS domain management. 🌐

## Installation

Setting up the nextDNS Domain Manager is a breeze. Just follow these simple steps:

### Prerequisites
- Python 3.x
- An API key from nextDNS
- Your nextDNS Profile ID

### Where to Find API Key and Profile ID
- **API Key**: Can be retrieved from [your nextDNS account](https://my.nextdns.io/account).
- **Profile ID**: Found on the Setup Page of the profile you wish to manage. Also visible in the URL tab of your browser, like `https://my.nextdns.io/{profile_id}/setup`.

For more details on how the API works, refer to the [official NextDNS API documentation](https://docs.nextdns.io/).

### Steps

1. **Clone the Repository**
   ```bash
   git clone https://github.com/pmsnascimento/nextdns-domain-manager.git
   ```
   
2. **Navigate to the Project Directory**
   ```bash
   cd nextdns-domain-manager
   ```

3. **Install Required Libraries**
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure API Key and Profile ID**
   Set them as environment variables. Do not write them into any file in this repository: it is public.
   ```bash
   export NEXTDNS_API_KEY="your-api-key"
   export NEXTDNS_PROFILE_ID="your-profile-id"
   ```

5. **Check what would be sent, then run it**
   ```bash
   python main.py --dry-run   # builds merged_allowed_domains.txt / merged_blocked_domains.txt only
   python main.py             # also sends them to NextDNS
   ```
   Add `--debug` to log every API request. The script exits with code 1 if any change was not applied.

You're all set! Enjoy streamlined domain management with nextDNS.

## Usage

Using the nextDNS Domain Manager couldn't be easier. Here's how to make the most of it:

### For Allowlists

1. **Prepare Your Allowlist File**
   - Create a text file (`00allowdomains.txt`) and list the domains you want to allow, one per line.

2. **Prepare Your External Allowlist Sources**
   - Create another text file (`01allowlists.txt`) and list the URLs of external domain lists you'd like to include, one per line.
   - ⚠️ Allowlist entries override **all** NextDNS blocking, including the security features. The third-party allowlists in this file are commented out by default; review a list before enabling it.

### Notes for all lists
- Only lines starting with `https://` are used, so comment a URL out with `#` to disable it.
- Use raw file URLs (`https://raw.githubusercontent.com/...`), not GitHub page URLs (`https://github.com/.../blob/...`). Page URLs return HTML and are skipped.
- Domains are kept exactly as written (`www.example.com` stays `www.example.com`), lowercased and de-duplicated. Hosts, plain, adblock (`||domain^`), dnsmasq and unbound formats are understood; adblock exception rules (`@@`) and IP addresses are ignored.

### NextDNS limits and how lists are sent
- NextDNS allows at most **5,000 entries** in the allowlist and in the denylist, inactive entries included, and at most **60 changes per minute** per profile.
- Each list is therefore sent with **one request** (`PUT`), not one request per domain. Nothing is sent when the profile already matches.
- An entry also covers every subdomain, so `ads.example.com` is dropped when `example.com` is in the list.
- Domains are used in priority order until the limit is reached: the `00*domains.txt` file first, then each list in the order of the `01*lists.txt` file. The log says how many were left out.
- By default, entries already in the profile (including ones added by hand in the NextDNS app) are kept. Run with `--replace` to make the lists exactly match the sources, which also removes domains that are no longer in them.

### Native NextDNS blocklists
Large lists do not fit in the denylist. NextDNS hosts many of them as native blocklists with no size limit.
1. Run `python main.py --list-native-blocklists` to see their ids.
2. Add the ids to `02nativeblocklists.txt`, one per line. The script enables them; it never disables a blocklist.

### For Blocklists

1. **Prepare Your Blocklist File**
   - Create a text file (`00blockdomains.txt`) and list the domains you want to block, one per line.

2. **Prepare Your External Blocklist Sources**
   - Create another text file (`01blocklists.txt`) and list the URLs of external domain lists you'd like to include, one per line.

### Running the Script

To process both allowlists and blocklists and enable the native blocklists, run:

```bash
python main.py
```

## Tests

```bash
python -m unittest discover -s tests
```

## TODO 📋

Exciting updates are on the way:

1. **Implement Command-Line Options**
   - `--allow [allowlists_source] [allowdomains_source]`: Process `allowlists` and `allowdomains` from the specified or default source files.
   - `--allowlists [source_file]`: Process only the `allowlists` from the specified or default source files.
   - `--allowdomains [source_file]`: Process only the `allowdomains` from the specified or default source files.
   - `--removeallow "domain"`: Remove a specific domain from the allowlist.
   - `--clearallow`: Remove all domains from the allowlist.
   - `--block [blocklists_source] [blockdomains_source]`: Process `blocklists` and `blockdomains` from the specified or default source files.
   - `--blocklists [source_file]`: Process only the `blocklists` from the specified or default source files.
   - `--blockdomains [source_file]`: Process only the `blockdomains` from the specified or default source files.
   - `--removeblock "domain"`: Remove a specific domain from the blocklist.
   - `--clearblock`: Remove all domains from the blocklist.
   - `--submit yes/no/true/false/1/0`: Enable or disable nextDNS submission.

2. **User Interface**
   - Develop a graphical user interface for an enhanced user experience.

3. **Documentation**
   - Comprehensive user manual and developer documentation.