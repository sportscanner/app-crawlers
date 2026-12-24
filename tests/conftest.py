"""Settings for the test run.

`sportscanner.variables` has no defaults for these and is imported by nearly
every module, so they must exist before collection. They are set rather than
defaulted so a test can never reach the real database, the cache the live API reads, or send
email and analytics, whatever the shell or
a local .env file holds.
"""

import os

os.environ.update(
    ENV="test",
    DB_CONNECTION_STRING="postgresql://test:test@127.0.0.1:1/test",
    HTTPX_CLIENT_MAX_CONNECTIONS="4",
    HTTPX_CLIENT_MAX_KEEPALIVE_CONNECTIONS="2",
    HTTPX_CLIENT_TIMEOUT="20",
    CLOUD_FIRESTORE_CREDENTIALS_PATH="",
    CLOUD_FIRESTORE_PROJECT_ID="",
    JWT_SECRET="test",
    JWT_ALGORITHM="HS256",
    KINDE_DOMAIN="https://kinde.invalid",
    KINDE_CLIENT_ID="test",
    CRAWL_SKIP_PROVIDERS="",
    VALKEY_URL="",
    RESEND_API_KEY="",
    MIXPANEL_TOKEN="",
)
