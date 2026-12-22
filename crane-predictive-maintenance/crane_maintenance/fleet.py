"""The fleet map: one place that translates names, types and telemetry ids."""

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .config import FLEET_MAP_FILE

CRANE = "crane"
SPREADER = "spreader"
REQUIRED_COLUMNS = ("name", "entity_type", "system_id", "crane_class")


@dataclass(frozen=True)
class Entity:
    name: str          # What people call it, e.g. "CRANE-01"
    entity_type: str   # "crane" or "spreader"
    system_id: str     # Id used in telemetry and in the database
    crane_class: str = ""


class Fleet:
    def __init__(self, entities: list[Entity]):
        self._by_name: dict[str, Entity] = {}
        self._by_id: dict[tuple[str, str], Entity] = {}
        for entity in entities:
            if entity.entity_type not in (CRANE, SPREADER):
                raise ValueError(f"{entity.name}: unknown entity type '{entity.entity_type}'")
            if entity.entity_type == SPREADER and not entity.system_id.isdigit():
                raise ValueError(f"{entity.name}: a spreader system_id must be a whole number")
            key = (entity.entity_type, entity.system_id)
            # A repeated id would silently merge two machines' histories.
            if entity.name in self._by_name:
                raise ValueError(f"Duplicate name in fleet map: {entity.name}")
            if key in self._by_id:
                raise ValueError(f"{entity.name} and {self._by_id[key].name} share system_id {entity.system_id}")
            self._by_name[entity.name] = entity
            self._by_id[key] = entity

    @property
    def cranes(self) -> list[Entity]:
        return [e for e in self if e.entity_type == CRANE]

    @property
    def spreaders(self) -> list[Entity]:
        return [e for e in self if e.entity_type == SPREADER]

    @property
    def names(self) -> list[str]:
        return [e.name for e in self.cranes + self.spreaders]

    def __iter__(self):
        return iter(sorted(self._by_name.values(), key=lambda e: e.name))

    def get(self, name: str) -> Entity | None:
        return self._by_name.get(name)

    def name_of(self, entity_type: str, system_id) -> str:
        """Display name, or the raw id when the machine is not in the fleet map."""
        entity = self._by_id.get((entity_type, str(system_id)))
        return entity.name if entity else str(system_id)


def load_fleet(path: Path = FLEET_MAP_FILE) -> Fleet:
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Fleet map is missing columns: {', '.join(missing)}")
    return Fleet([
        Entity(r.name.strip(), r.entity_type.strip(), r.system_id.strip(), r.crane_class.strip())
        for r in df[list(REQUIRED_COLUMNS)].itertuples(index=False)
    ])
