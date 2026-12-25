"""Company accounts: profit and loss, balance sheet and cash flow, as known at one moment.

    accounts = read_accounts(SampleAccounts(), InstrumentId("NSE:ZELQORA"))
    accounts.rejected, accounts.mismatches  # what is wrong with the source's rows
    known = accounts.known(at)              # a figure corrected after `at` shows its old value
    growth(known, known[-1], "revenue")     # against the same period a year earlier, or None

No source of real figures is chosen yet, so the only one here is made up.
"""

from harness_market.company_accounts.ratios import debt_to_equity, growth, net_margin
from harness_market.company_accounts.reader import AccountsSource, CompanyAccounts, read_accounts
from harness_market.company_accounts.records import (
    Amount,
    BalanceSheet,
    Basis,
    CashFlow,
    Period,
    ProfitAndLoss,
    Statement,
    Unit,
)
from harness_market.company_accounts.sample import SampleAccounts

__all__ = [
    "AccountsSource",
    "Amount",
    "BalanceSheet",
    "Basis",
    "CashFlow",
    "CompanyAccounts",
    "Period",
    "ProfitAndLoss",
    "SampleAccounts",
    "Statement",
    "Unit",
    "debt_to_equity",
    "growth",
    "net_margin",
    "read_accounts",
]
