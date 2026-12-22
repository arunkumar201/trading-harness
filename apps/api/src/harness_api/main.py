"""What the server runs: ``uvicorn harness_api.main:app``."""

from harness_api.app import create_app
from harness_api.settings import Settings

app = create_app(Settings())
