"""The API process: ``python -m harness_api``, with the options of the ``uvicorn`` command."""

import signal
import sys

import uvicorn

if __name__ == "__main__":
    # After its clean stop uvicorn raises the signal again, which would end this with code 143.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    uvicorn.main(["harness_api.main:app", *sys.argv[1:]])
