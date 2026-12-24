"""One line of the Roles screen. Light, so that a file of the catalogue may import it: the ``auth``
package loads the database and the tracing."""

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
