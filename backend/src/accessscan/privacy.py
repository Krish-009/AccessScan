"""What a report leaves out, because reports are public (D55).

A URL's query string can hold a secret, such as a password-reset token, so it is never saved,
shown or logged. A page can repeat its own URL in its HTML, and fill in form fields for the
person it was meant for, so the HTML snippets in a report are cleaned too.

A secret in the path (`/reset/abc123`) looks like any other path, so it can't be detected. The
front end warns about that.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from html import escape
from urllib.parse import unquote, unquote_plus

HIDDEN = "[hidden]"

# A shorter value is more likely to be an ordinary word or number, and hiding every "1" because
# the URL had `?id=1` would make snippets unreadable.
SECRET_MIN_CHARS = 8
# A redirect can have thousands, to make each snippet slow to clean.
MAX_SECRETS = 40
# Far more than is shown. A snippet can start out as most of a 2 MB page.
MARKUP_MAX_CHARS = 10_000

# Attributes that hold one URL. Everything after its "?" is hidden, even a space or a quote.
_URL_ATTRIBUTES = frozenset(
    {"action", "background", "cite", "data", "formaction", "href", "longdesc", "poster", "src"}
    | {"xlink:href"}
)
# A query string anywhere else: in text, a script, a style or a list of URLs. The "?" of a
# question isn't one, because it is followed by a space, more punctuation or the end.
_QUERY = re.compile(r"""\?(?![?!.,;:)\]])[^\s"'<>]+""")


# --------------------------------------------------------------------------------------
# URLs
# --------------------------------------------------------------------------------------


def public_url(url: str, secrets: Iterable[str] = ()) -> str:
    """`url` with no login, query string or fragment, and with `secrets` hidden in its path."""
    address = re.split(r"[?#]", url.strip(), maxsplit=1)[0]
    scheme, _, rest = address.partition("://")
    host, slash, path = rest.partition("/")
    return f"{scheme}://{host.rpartition('@')[2]}{slash}{hide(path, secrets)}"


def has_query(url: str) -> bool:
    return bool(_query_of(url))


def secrets_in(urls: Iterable[str]) -> list[str]:
    """The values in the query strings of `urls`, to hide wherever the page repeats them.

    Each is in every form a page may spell it: as in the URL, decoded, and escaped for HTML.
    A value with a "/" is left out: it is the address of a page, as in `?next=/account`.
    """
    found: dict[str, None] = {}  # a set that keeps its order
    for url in urls:
        fragment = url.partition("#")[2]
        parts = _query_of(url).split("&")
        # A fragment is usually a place on the page, but a login can put a token in one.
        parts += [part for part in fragment.split("&") if "=" in part]
        for part in parts:
            name, _, value = part.partition("=")
            raw = value if value.strip("=") else name
            for spelling in (raw, unquote(raw), unquote_plus(raw)):
                found[spelling] = found[escape(spelling)] = None
    secrets = [text for text in found if len(text) >= SECRET_MIN_CHARS and "/" not in text]
    # Longest first, so that one inside another doesn't leave the rest of it showing.
    return sorted(secrets[:MAX_SECRETS], key=len, reverse=True)


def hide(text: str, secrets: Iterable[str]) -> str:
    for secret in secrets:
        text = text.replace(secret, HIDDEN)
    return text


def _query_of(url: str) -> str:
    return url.partition("#")[0].partition("?")[2]


# --------------------------------------------------------------------------------------
# HTML snippets
# --------------------------------------------------------------------------------------

_secrets_of_this_page: ContextVar[tuple[str, ...]] = ContextVar("secrets", default=())


@contextmanager
def hiding(secrets: Iterable[str]) -> Iterator[None]:
    """Hide `secrets` in every snippet made inside the `with` block.

    A rule makes its own snippets, so otherwise every rule would have to pass the secrets on. It
    can't be done afterwards, because a snippet is cut to 200 characters, maybe mid-secret.
    """
    previous = _secrets_of_this_page.set(tuple(secrets))
    try:
        yield
    finally:
        _secrets_of_this_page.reset(previous)


def public_attribute(name: str, value: object) -> object:
    """What a snippet shows for the value of an attribute."""
    if not isinstance(value, str):  # a list, such as the names in `class`
        return value
    if name == "value":
        # An empty one stays, because it can be the problem: a button with no name.
        return HIDDEN if value.strip() else value
    if name in _URL_ATTRIBUTES:
        if has_query(value):
            return f"{value.partition('?')[0]}?{HIDDEN}"
        address, _, fragment = value.partition("#")
        if "=" in fragment:
            return f"{address}#{HIDDEN}"
    return value


def public_markup(markup: str) -> str:
    """What a snippet shows of `markup`, whose attributes are already public."""
    return _QUERY.sub(f"?{HIDDEN}", hide(markup[:MARKUP_MAX_CHARS], _secrets_of_this_page.get()))
