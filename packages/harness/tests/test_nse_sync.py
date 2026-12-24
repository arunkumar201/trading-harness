from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest
from harness.market import BhavcopyProvider, ShareAction
from harness.nse_sync import has_session, load_session, save_actions
from oq_data.config import DataPaths

MONDAY, TUESDAY = date(2026, 12, 21), date(2026, 12, 22)
_COLUMNS = (
    "FinInstrmTp,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,PrvsClsgPric,"
    "TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd"
)


def nse_file(kind: str = "STK") -> Callable[[str], bytes]:
    def fetch(_: str) -> bytes:
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as archive:
            row = f"{kind},INE001A01036,ABC,EQ,10,12,9,11,10,100,1100,5"
            archive.writestr("prices.csv", f"{_COLUMNS}\n{row}\n")
        return packed.getvalue()

    return fetch


def test_a_session_is_added_to_the_ones_that_are_there(tmp_path: Path) -> None:
    paths = DataPaths(tmp_path)
    assert not has_session(MONDAY, paths)
    assert load_session(MONDAY, paths, nse_file()) == 1
    assert load_session(TUESDAY, paths, nse_file()) == 1
    assert load_session(TUESDAY, paths, nse_file()) == 1  # again changes nothing
    assert has_session(MONDAY, paths)
    bars, _ = BhavcopyProvider(paths).bars("ABC")
    assert [bar.date for bar in bars] == [MONDAY, TUESDAY]
    assert not list(tmp_path.glob("sync-*"))


@pytest.mark.parametrize("fetch", [nse_file("IDX"), lambda _: b"<html>Not found</html>"])
def test_a_file_that_is_no_use_leaves_the_store_as_it_was(
    tmp_path: Path, fetch: Callable[[str], bytes]
) -> None:
    paths = DataPaths(tmp_path)
    load_session(MONDAY, paths, nse_file())
    with pytest.raises((ValueError, KeyError)):
        load_session(TUESDAY, paths, fetch)
    assert has_session(MONDAY, paths)
    assert not has_session(TUESDAY, paths)
    assert not list(tmp_path.glob("sync-*"))


def test_splits_and_bonuses_are_added_corrected_and_started_again(tmp_path: Path) -> None:
    paths = DataPaths(tmp_path)
    load_session(MONDAY, paths, nse_file())
    split, bonus = (ShareAction(symbol="ABC", ex_date=TUESDAY, ratio=r) for r in (5, 2))
    provider = BhavcopyProvider(paths)

    def stored() -> list[float]:
        return sorted(a.ratio for a in provider.share_actions(["ABC"], MONDAY, TUESDAY))

    assert save_actions([(split, "split")], paths) == 1
    assert save_actions([(bonus, "bonus")], paths) == 2
    assert stored() == [2, 5]
    corrected = split.model_copy(update={"ratio": 10})
    assert save_actions([(corrected, "split")], paths) == 2
    assert stored() == [2, 10]
    assert save_actions([(split, "split")], paths, replace=True) == 1
    assert stored() == [5]
    assert not list(tmp_path.glob("sync-*"))
