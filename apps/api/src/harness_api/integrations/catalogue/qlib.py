"""Qlib's Alpha158 inputs, copied in ``vendor/vibe-factors``, as a challenger for our own.

Only the formulas. Qlib itself is not installed, and none of its own results are shown.
"""

from __future__ import annotations

from harness_api.integrations.spec import IntegrationSpec, NoSettings
from harness_api.training.settings import QLIB

SPEC = IntegrationSpec(
    id=QLIB,
    title="Qlib Alpha158 inputs",
    summary="154 more price and volume inputs for a forecast model, tested against our own on the "
    "same sessions.",
    category="research",
    licence="The formulas are Apache-2.0 and MIT code, copied with their notice. Qlib's own data "
    "is not used.",
    adds=(
        "Training a challenger with these inputs, on the Models screen of the admin. It can be "
        "promoted only if it earns more after costs than our own inputs. A promoted one stays",
    ),
    settings=NoSettings,
    setup="It is trained by LightGBM, so that must be on too.",
)
