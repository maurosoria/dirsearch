# -*- coding: utf-8 -*-
#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software
#  Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston,
#  MA 02110-1301, USA.
#
#  Author: Mauro Soria

import hashlib
import logging
import re
from typing import TYPE_CHECKING
from logging.handlers import RotatingFileHandler
from urllib.parse import urlsplit, urlunsplit

from lib.core.log_config import LogConfig
from lib.utils.command import REDACTED_VALUE

if TYPE_CHECKING:
    from lib.connection.response import BaseResponse


MAX_LOG_DIGEST_BYTES = 64 * 1024
LOG_HTTP_VERSIONS = frozenset({"HTTP/0.9", "HTTP/1.0", "HTTP/1.1", "HTTP/2", "HTTP/3"})
LOG_CONTENT_CODINGS = frozenset({"identity", "gzip", "x-gzip", "deflate", "br", "zstd"})


URL_USERINFO_PATTERN = re.compile(
    r"(?P<scheme>\b[a-zA-Z][a-zA-Z0-9+.-]*://)"
    r"(?P<userinfo>[^/\s?#\"'<>]+)@"
)
QUERY_VALUE_PATTERN = re.compile(
    r"(?P<prefix>[?&;])"
    r"(?P<key>[^=&;#\s\"'<>]*)="
    r"(?P<value>[^&;#\s\"'<>]*)"
)
BARE_QUERY_COMPONENT_PATTERN = re.compile(
    r"(?P<prefix>[?&;])"
    r"(?P<component>[^=&;#\s\"'<>]+)"
    r"(?=[&;#\s\"'<>]|$)"
)


def redact_log_text(text: str, *, proxy_auth: str | None = None) -> str:
    """Remove credentials and query values from rendered log output."""
    if proxy_auth:
        text = re.sub(
            rf"(?P<scheme>\b[a-zA-Z][a-zA-Z0-9+.-]*://)?"
            rf"{re.escape(str(proxy_auth))}(?=@)",
            lambda match: f'{match.group("scheme") or ""}{REDACTED_VALUE}',
            text,
        )

    text = URL_USERINFO_PATTERN.sub(
        lambda match: f'{match.group("scheme")}{REDACTED_VALUE}@',
        text,
    )
    text = QUERY_VALUE_PATTERN.sub(
        lambda match: (
            f'{match.group("prefix")}{match.group("key")}={REDACTED_VALUE}'
        ),
        text,
    )
    return BARE_QUERY_COMPONENT_PATTERN.sub(
        lambda match: f'{match.group("prefix")}{REDACTED_VALUE}',
        text,
    )


def _diagnostic_url(url: str) -> str:
    """Keep the host and path needed for correlation, excluding URL secrets."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "unavailable"
    return urlunsplit((parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path, "", ""))


class RedactingFormatter(logging.Formatter):
    def __init__(self, *, proxy_auth: str | None = None) -> None:
        super().__init__('%(asctime)s [%(levelname)s] %(message)s')
        self._proxy_auth = proxy_auth

    def format(self, record: logging.LogRecord) -> str:
        return redact_log_text(super().format(record), proxy_auth=self._proxy_auth)


class _RunFileHandler(RotatingFileHandler):
    def emit(self, record: logging.LogRecord) -> None:
        # Handler.handle() and FileHandler.close() share the handler lock.
        # A record dispatched before close may acquire it afterwards. Append
        # mode would otherwise reopen the file, including during rollover.
        if not self._closed:
            super().emit(record)


class RunLogger(logging.Logger):
    """One invocation's file handler, borrowed by its runtime components.

    Construct directly instead of registering a process-global named logger.
    No file means disabled logging, with no fallback to the host/root logger.
    The controller closes this resource after its borrowers have cleaned up.
    Standalone components may use their own disabled, resource-free instance.
    """

    def __init__(self, config: LogConfig = LogConfig()) -> None:
        super().__init__(__name__, level=logging.DEBUG)
        self.propagate = False
        self.disabled = True
        self._file_handler: _RunFileHandler | None = None
        if config.file_path:
            handler = _RunFileHandler(
                config.file_path, maxBytes=config.max_bytes, backupCount=1,
            )
            handler.setLevel(logging.DEBUG)
            handler.setFormatter(RedactingFormatter(proxy_auth=config.proxy_auth))
            self._file_handler = handler
            self.addHandler(handler)
            self.disabled = False

    def response(
        self, method: str, response: "BaseResponse", *, backend: str,
        filter_reason: str | None = None,
    ) -> None:
        """Log comparable capture metadata, never bodies or arbitrary headers.

        Hash only the retained decoded bytes and only when file logging is on.
        A partial capture is not evidence that complete responses are identical.
        Native prefilters discard their body before crossing the Python boundary;
        do not misrepresent that omission as the digest of an empty response.
        """
        if not self.isEnabledFor(logging.INFO):
            return
        encoding = response.headers.get("content-encoding", "identity").lower()
        codings = [part.strip() for part in encoding.split(",", 4)]
        safe_encoding = ",".join(codings) if all(
            part in LOG_CONTENT_CODINGS for part in codings
        ) else "other"
        retained_length = len(response.body)
        retained_digest = prefix_digest = "unavailable"
        hashed_length = 0
        if filter_reason is None:
            hashed_length = min(retained_length, MAX_LOG_DIGEST_BYTES)
            digest = hashlib.sha256(memoryview(response.body)[:hashed_length]).hexdigest()
            if retained_length <= MAX_LOG_DIGEST_BYTES:
                retained_digest = digest
            else:
                prefix_digest = digest
        try:
            reported_length = int(response.headers.get("content-length", ""))
        except ValueError:
            reported_length = -1
        version = response.http_version
        self.info(
            'RESPONSE method=%s url=%r status=%s backend=%s http_version=%s '
            'content_encoding=%s reported_length=%s display_length=%s retained_length=%s '
            'body_complete=%s retained_sha256=%s prefix_sha256=%s hashed_length=%s '
            'redirect_hops=%s final_url=%r location=%r native_filter=%s',
            method, _diagnostic_url(response.url), response.status, backend,
            version if version in LOG_HTTP_VERSIONS else "unknown", safe_encoding,
            reported_length if reported_length >= 0 else "unavailable", response.length, retained_length,
            str(response.body_complete).lower(), retained_digest, prefix_digest, hashed_length,
            len(response.history), _diagnostic_url(response.final_url), _diagnostic_url(response.redirect),
            filter_reason or "none",
        )

    def response_decision(self, response: "BaseResponse", decision: str) -> None:
        if self.isEnabledFor(logging.DEBUG):
            self.debug("RESPONSE_DECISION url=%r decision=%s", _diagnostic_url(response.url), decision)

    def close(self) -> None:
        """Stop intake and drain the handler's active write; safe to repeat.

        The standard logging lock covers local file I/O only, never network or
        worker joins. Removing the handler also releases the formatter's policy.
        """
        self.disabled = True
        handler = self._file_handler
        if handler is not None:
            self.removeHandler(handler)
            try:
                handler.close()
            finally:
                self._file_handler = None
