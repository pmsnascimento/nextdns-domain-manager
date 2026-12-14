"""Checking which built-in NextDNS protections against ads and telemetry are switched off."""
import logging
from dataclasses import dataclass, field

from nextdns_manager.sync import enable_collection_items

log = logging.getLogger(__name__)

# Security settings worth having on. Names from https://docs.nextdns.io/api-reference/profiles/settings
RECOMMENDED_SECURITY = (
    'threatIntelligenceFeeds', 'googleSafeBrowsing', 'cryptojacking', 'dnsRebinding',
    'nrd', 'ddns', 'parking',
)

# Privacy settings that block ads and trackers NextDNS can detect itself
RECOMMENDED_PRIVACY = ('disguisedTrackers', 'rotatingAdDomains')


@dataclass
class PrivacyAudit:
    """What the profile could block but does not."""

    enabled_natives: list = field(default_factory=list)
    missing_natives: list = field(default_factory=list)          # [{'id', 'name'}] from the NextDNS catalog
    enabled_blocklists: list = field(default_factory=list)
    privacy_off: list = field(default_factory=list)
    security_off: list = field(default_factory=list)


def audit_profile(client):
    """Reads the profile's privacy and security settings. Returns a PrivacyAudit, or None on failure."""
    privacy = client.get_settings('privacy')
    catalog = client.get_catalog('natives')
    security = client.get_settings('security')
    if privacy is None or catalog is None or security is None:
        return None

    enabled_natives = sorted(n['id'] for n in privacy.get('natives') or [])
    return PrivacyAudit(
        enabled_natives=enabled_natives,
        missing_natives=sorted((n for n in catalog if n.get('id') not in enabled_natives), key=lambda n: n['id']),
        enabled_blocklists=sorted(b['id'] for b in privacy.get('blocklists') or []),
        privacy_off=[name for name in RECOMMENDED_PRIVACY if name in privacy and not privacy[name]],
        security_off=[name for name in RECOMMENDED_SECURITY if name in security and not security[name]],
    )


def print_audit(audit):
    print(f"Native blocklists enabled: {', '.join(audit.enabled_blocklists) or 'none'}")
    print(f"Native tracking protection enabled: {', '.join(audit.enabled_natives) or 'none'}")
    if audit.missing_natives:
        print('\nNative tracking protection you can enable (blocks the telemetry of these brands/systems):')
        for native in audit.missing_natives:
            print(f"  {native['id']:20} {native.get('name', '')}".rstrip())
        print('  Enable with: nextdns-manager privacy --enable-native ID [ID ...]')
    if audit.privacy_off:
        print(f"\nPrivacy settings off: {', '.join(audit.privacy_off)}")
        print('  Turn on with: nextdns-manager privacy --enable-setting NAME [NAME ...]')
    if audit.security_off:
        print(f"\nSecurity settings off (change them in the NextDNS app): {', '.join(audit.security_off)}")
    if not (audit.missing_natives or audit.privacy_off or audit.security_off):
        print('\nEvery recommended protection is on.')


def enable_privacy(client, natives=(), settings=()):
    """Enables native tracking protections and privacy settings. Never disables anything."""
    ok = enable_collection_items(client, 'privacy/natives', list(natives))
    unknown = [name for name in settings if name not in RECOMMENDED_PRIVACY]
    if unknown:
        log.error('Unknown privacy setting(s): %s. Known: %s', ', '.join(unknown), ', '.join(RECOMMENDED_PRIVACY))
        return False
    if settings:
        log.info('Turning on privacy settings: %s', ', '.join(settings))
        ok = client.update_settings('privacy', {name: True for name in settings}) and ok
    return ok
