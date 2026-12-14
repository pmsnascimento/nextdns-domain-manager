"""Credentials and file locations."""
import os
from dataclasses import dataclass

API_KEY_VARIABLE = 'NEXTDNS_API_KEY'
PROFILE_ID_VARIABLE = 'NEXTDNS_PROFILE_ID'


@dataclass(frozen=True)
class Credentials:
    """NextDNS API key and profile id. Always read from the environment, never from a tracked file."""

    api_key: str
    profile_id: str

    @classmethod
    def from_environment(cls, environ=None):
        environ = os.environ if environ is None else environ
        return cls(environ.get(API_KEY_VARIABLE, '').strip(), environ.get(PROFILE_ID_VARIABLE, '').strip())

    @property
    def is_complete(self):
        return bool(self.api_key and self.profile_id)


@dataclass(frozen=True)
class ListSpec:
    """One NextDNS domain list (allowlist or denylist) and the files that feed it."""

    name: str            # NextDNS collection name: 'allowlist' or 'denylist'
    domains_file: str    # Domains written by hand, highest priority
    sources_file: str    # URLs of downloaded lists, in priority order
    output_file: str     # The merged result, for inspection
    cache_dir: str       # Where downloaded lists are stored during a run


@dataclass(frozen=True)
class Paths:
    """Where configuration is read from and where results, downloads and logs are written."""

    config_dir: str = 'config'
    output_dir: str = 'output'

    def config(self, name):
        return os.path.join(self.config_dir, name)

    def output(self, *names):
        return os.path.join(self.output_dir, *names)

    @property
    def native_blocklists_file(self):
        return self.config('native-blocklists.txt')

    @property
    def reference_sources_file(self):
        return self.config('reference-sources.txt')

    @property
    def discover_ignore_file(self):
        return self.config('discover-ignore.txt')

    @property
    def log_dir(self):
        return self.output('logs')

    def list_spec(self, name):
        prefix = {'allowlist': 'allow', 'denylist': 'deny'}[name]
        return ListSpec(
            name=name,
            domains_file=self.config(f'{prefix}-domains.txt'),
            sources_file=self.config(f'{prefix}-sources.txt'),
            output_file=self.output(f'{name}.txt'),
            cache_dir=self.output('cache', name),
        )

    @property
    def list_specs(self):
        return [self.list_spec('allowlist'), self.list_spec('denylist')]
