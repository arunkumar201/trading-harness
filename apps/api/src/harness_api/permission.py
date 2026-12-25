"""What one line of the Roles screen says. Apart from ``auth``, which every process would have to
load for it: the files in ``integrations/catalogue`` name their permissions too."""

from __future__ import annotations

from dataclasses import dataclass

from harness_api.context import Role


@dataclass(frozen=True, slots=True)
class Permission:
    key: str
    area: str
    label: str
    needs: Role
    routes: tuple[str, ...]
    recent_login: bool = False
