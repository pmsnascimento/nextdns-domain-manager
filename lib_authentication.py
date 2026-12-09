"""
NextDNS credentials.

Do not put real values in this file: it is tracked by git and the repository is public.
Set them as environment variables instead:

    export NEXTDNS_API_KEY="your-api-key"
    export NEXTDNS_PROFILE_ID="your-profile-id"
"""
import os

NEXTDNS_API_KEY = os.environ.get('NEXTDNS_API_KEY', '')
NEXTDNS_PROFILE_ID = os.environ.get('NEXTDNS_PROFILE_ID', '')
