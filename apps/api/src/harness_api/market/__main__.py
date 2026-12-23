from harness_api.runtime import Process, run
from harness_api.settings import Settings


async def work(process: Process) -> None:
    """Nothing yet. The price feed moves here from the API with issue #67."""
    process.ready()
    await process.stop.wait()


if __name__ == "__main__":
    settings = Settings()
    run("market", work, settings, settings.market_port)
