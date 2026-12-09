import logging
import os
import sys
import tempfile
from pathlib import Path

import httplib2
from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.errors import HttpError
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import Timeout as RequestsTimeout
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_random_exponential


def transient_google(error: BaseException) -> bool:
    if isinstance(error, RefreshError):
        return error.retryable
    if isinstance(error, HttpError):
        return error.resp.status in {429, 500, 502, 503, 504} or (
            error.resp.status == 403
            and any(
                reason in error.content
                for reason in (b"rateLimitExceeded", b"userRateLimitExceeded")
            )
        )
    return isinstance(
        error,
        (
            TimeoutError,
            ConnectionError,
            httplib2.ServerNotFoundError,
            TransportError,
            RequestsConnectionError,
            RequestsTimeout,
        ),
    )


google_retry = retry(
    retry=retry_if_exception(transient_google),
    stop=stop_after_attempt(4),
    wait=wait_random_exponential(max=20),
    reraise=True,
)


@google_retry
def execute(request):
    return request.execute(num_retries=0)


def secure_write(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".oauth-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
        os.chmod(name, 0o600)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def configure_logging(level: str):
    logging.basicConfig(level=level.upper(), format="%(asctime)s %(levelname)s %(message)s")
    # HTTP debug messages include URLs with Telegram tokens, so never enable them.
    for name in ("httpx", "httpcore", "openai", "googleapiclient", "google.auth", "urllib3"):
        logging.getLogger(name).setLevel(logging.CRITICAL)


def configure_stdio():
    """Keep reports containing emoji and accented labels printable on Windows."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
