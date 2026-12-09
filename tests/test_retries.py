import httplib2
from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.errors import HttpError

from app.utils import transient_google


def test_transient_and_permanent_google_failures():
    assert transient_google(TransportError("network"))
    assert transient_google(RefreshError("temporarily unavailable", retryable=True))
    assert not transient_google(RefreshError("invalid grant"))
    for status in [429, 500, 503]:
        assert transient_google(HttpError(httplib2.Response({"status": status}), b"{}"))
    assert not transient_google(HttpError(httplib2.Response({"status": 401}), b"{}"))
