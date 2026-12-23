"""Writes the recorded day and its fault list again: ``python -m harness.sample``."""

from harness.sample.day import RECORDED_DAY, RECORDED_FAULTS, fault_list, recorded_day, to_lines

trades, faults = recorded_day()
RECORDED_DAY.write_bytes(to_lines(trades))
RECORDED_FAULTS.write_bytes(fault_list(faults))
