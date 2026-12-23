import asyncio
import sys

from harness_api.core.service import main

sys.exit(asyncio.run(main()))
