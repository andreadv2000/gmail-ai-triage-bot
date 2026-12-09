from unittest.mock import MagicMock

import pytest

from app.auth import SCOPES, verify_identity
from app.config import Settings


def test_wrong_google_account_rejected():
    service = MagicMock()
    service.users.return_value.getProfile.return_value.execute.return_value = {
        "emailAddress": "wrong@example.com",
    }
    with pytest.raises(ValueError, match="Wrong Google account"):
        verify_identity(service, Settings(_env_file=None).accounts[0])
    assert SCOPES == ["https://www.googleapis.com/auth/gmail.modify"]
