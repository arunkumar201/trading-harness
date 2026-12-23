from harness_api.runtime import Process, run
from harness_api.settings import Settings


async def work(process: Process) -> None:
    """Nothing yet: the API still places the paper orders. Issue #50 brings the account's writer."""
    process.ready()  # with orders to recover, only after that is done (issue #52)
    await process.stop.wait()


if __name__ == "__main__":
    settings = Settings()
    run("core", work, settings, settings.core_port)
