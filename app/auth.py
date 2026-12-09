import argparse
import time

import google_auth_httplib2
import httplib2
from filelock import FileLock
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from app.config import Account, Settings
from app.database import Database
from app.utils import execute, google_retry, secure_write

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]


def build_service(credentials):
    transport = google_auth_httplib2.AuthorizedHttp(credentials, http=httplib2.Http(timeout=45))
    return build("gmail", "v1", http=transport, cache_discovery=False)


def verify_identity(service, account: Account):
    profile = execute(service.users().getProfile(userId="me"))
    if profile["emailAddress"].casefold() != account.email.casefold():
        raise ValueError(f"Wrong Google account authorized for {account.id}")


@google_retry
def refresh(credentials):
    credentials.refresh(Request())


def service_for(account: Account):
    if not account.token_file.exists():
        raise FileNotFoundError(f"Authorize {account.id} with python -m app.auth")
    credentials = Credentials.from_authorized_user_file(str(account.token_file), SCOPES)
    if not credentials.valid:
        if not credentials.refresh_token:
            raise ValueError(f"Reauthorize {account.id}")
        refresh(credentials)
        secure_write(account.token_file, credentials.to_json())
    service = build_service(credentials)
    verify_identity(service, account)
    return service


def authorize(settings: Settings, account: Account, *, open_browser: bool = True):
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    flow = InstalledAppFlow.from_client_secrets_file(
        str(settings.google_client_secret_file), SCOPES
    )
    credentials = flow.run_local_server(
        port=0,
        open_browser=open_browser,
        prompt="consent select_account",
        access_type="offline",
        login_hint=account.email,
    )
    service = build_service(credentials)
    try:
        verify_identity(service, account)
    finally:
        service.close()
    # Hold the run lock only while replacing credentials and initializing state.
    with FileLock(str(settings.database_path.resolve()) + ".lock", timeout=0):
        secure_write(account.token_file, credentials.to_json())
        db = Database(settings.database_path)
        try:
            db.ensure_account(account, time.time())
        finally:
            db.close()


def main():
    parser = argparse.ArgumentParser(description="Authorize one Gmail account")
    parser.add_argument("--account", required=True, choices=("account_a", "account_b"))
    parser.add_argument("--no-browser", action="store_true", help="Print the authorization URL")
    args = parser.parse_args()
    try:
        settings = Settings()
        account = next(a for a in settings.accounts if a.id == args.account)
        authorize(settings, account, open_browser=not args.no_browser)
        print(f"Authorized {account.id}; new-mail checkpoint initialized.")
    except Exception as error:
        parser.exit(1, f"Authorization failed ({type(error).__name__}); check account and setup.\n")


if __name__ == "__main__":
    main()
