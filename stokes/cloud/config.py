"""Where the service is, and whose signature its machines carry.

The environment can name another service (the tests' stand-in, a test system);
`STOKES_CLOUD_API=off` hides it altogether, for an install that must not offer it.
"""

from __future__ import annotations

import os
import urllib.parse
from dataclasses import dataclass

from .model import CloudError

API = "https://api.stokescfd.com"
ACCOUNT = "https://account.stokescfd.com"
#: Every machine of the service has a name under this one. No other is connected to.
HOSTS = "hosts.stokescfd.com"
ABOUT = "https://stokescfd.com/cloud.html"
#: The public halves of the keys that sign the service's machines (``ssh-ed25519 AAAA...``), the
#: next one shipped before the last is retired. **Empty until the service has made its first**: a
#: version of Stokes without one refuses to start a machine, because it could not check it.
HOST_AUTHORITIES: tuple[str, ...] = ()
CLIENT_ID = "stokes-app"
#: Where the issuer answers. A sign-in provider with other paths is a change of these lines only.
AUTHORIZE, TOKEN, REVOKE = "/oauth/authorize", "/oauth/token", "/oauth/revoke"


@dataclass(frozen=True)
class Service:
    api: str = API
    account: str = ACCOUNT
    hosts: str = HOSTS
    authorities: tuple[str, ...] = HOST_AUTHORITIES
    #: Who signs the user in and gives the tokens: one address for the page, the tokens and their
    #: end, so that it can be a sign-in provider and not the service itself.
    issuer: str = ACCOUNT

    @property
    def offered(self) -> bool:
        return self.api != ""

    def owns(self, address: str) -> bool:
        """Whether a machine's address is one of the service's own."""
        return bool(self.hosts) and (address == self.hosts or address.endswith("." + self.hosts))


def check_base(url: str) -> str:
    """The address if it is HTTPS, or this computer (a stand-in service)."""
    parts = urllib.parse.urlsplit(url)
    local = parts.scheme == "http" and parts.hostname == "127.0.0.1"
    if (parts.scheme == "https" or local) and parts.hostname and "@" not in parts.netloc:
        return url.rstrip("/")
    raise CloudError("Stokes Cloud is only called over HTTPS")


def current() -> Service:
    """The service this installation talks to."""
    api = os.environ.get("STOKES_CLOUD_API", "").strip()
    if api.lower() == "off":
        return Service(api="", account="", hosts="", authorities=(), issuer="")
    if not api:
        return Service()
    signer = os.environ.get("STOKES_CLOUD_HOST_CA", "").strip()
    account = check_base(os.environ.get("STOKES_CLOUD_ACCOUNT", "").strip() or api)
    return Service(
        api=check_base(api),
        account=account,
        issuer=check_base(os.environ.get("STOKES_CLOUD_ISSUER", "").strip() or account),
        hosts=os.environ.get("STOKES_CLOUD_HOSTS", "").strip(),
        authorities=(signer,) if signer else (),
    )
