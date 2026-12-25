"""The tools of the analysis, for as long as an admin has it on."""

from __future__ import annotations

from harness_analysis import AnalysisConnector


class SwitchedAnalysis(AnalysisConnector):
    async def close(self) -> None:
        self._service.switch(False)
