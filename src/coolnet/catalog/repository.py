"""Dwuwarstwowe repozytorium katalogowe (Warstwa 1 fabryczna + Warstwa 2 użytkownika)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from coolnet.catalog.factory_data import (
    get_factory_fittings,
    get_factory_materials,
    get_factory_pipes,
)
from coolnet.catalog.models import (
    CatalogError,
    CatalogSource,
    FittingSnapshotSI,
    FittingSpecSI,
    LossModelType,
    MaterialSpecSI,
    PipeSnapshotSI,
    PipeSpecSI,
    create_fitting_snapshot,
    create_pipe_snapshot,
)

USER_CATALOG_SCHEMA_VERSION: Final[int] = 1


class FactoryRecordProtectedError(CatalogError):
    """Próba modyfikacji, nadpisania lub usunięcia niemodyfikowalnego rekordu fabrycznego."""


def _normalize_id(identifier: str, entity_name: str) -> str:
    if not isinstance(identifier, str):
        msg = f"Identyfikator ({entity_name}) musi być napisem."
        raise CatalogError(msg)
    cleaned = identifier.strip()
    if not cleaned:
        msg = f"Identyfikator ({entity_name}) nie może być pusty."
        raise CatalogError(msg)
    return cleaned


def _validate_source_filter(source: CatalogSource | None) -> None:
    if source is not None and not isinstance(source, CatalogSource):
        msg = "Filtr źródła musi być wartością CatalogSource lub None."
        raise CatalogError(msg)


def _require_list_section(payload: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    section = payload.get(key)
    if not isinstance(section, list) or not all(isinstance(item, Mapping) for item in section):
        msg = f"Sekcja '{key}' w katalogu użytkownika musi być listą obiektów."
        raise CatalogError(msg)
    return section


def _material_from_dict(item: Mapping[str, Any]) -> MaterialSpecSI:
    raw_incomp = item.get("incompatible_fluids", [])
    if not isinstance(raw_incomp, list) or not all(isinstance(f, str) for f in raw_incomp):
        msg = "Pole 'incompatible_fluids' musi być listą napisów."
        raise CatalogError(msg)
    return MaterialSpecSI(
        material_id=item["material_id"],
        name=item["name"],
        standard=item["standard"],
        roughness_m=item["roughness_m"],
        density_kg_m3=item["density_kg_m3"],
        incompatible_fluids=tuple(raw_incomp),
        source=CatalogSource.USER,
    )


def _pipe_from_dict(item: Mapping[str, Any]) -> PipeSpecSI:
    return PipeSpecSI(
        pipe_id=item["pipe_id"],
        material_id=item["material_id"],
        label=item["label"],
        outer_diameter_m=item["outer_diameter_m"],
        wall_thickness_m=item["wall_thickness_m"],
        max_pressure_pa=item["max_pressure_pa"],
        source=CatalogSource.USER,
    )


def _fitting_from_dict(item: Mapping[str, Any]) -> FittingSpecSI:
    raw_model = item["model_type"]
    if not isinstance(raw_model, str):
        msg = "Pole 'model_type' musi być napisem."
        raise CatalogError(msg)
    return FittingSpecSI(
        fitting_id=item["fitting_id"],
        name=item["name"],
        category=item["category"],
        model_type=LossModelType(raw_model),
        parameter_value=item["parameter_value"],
        source=CatalogSource.USER,
    )


class CatalogRepository:
    """Łączy niemodyfikowalną bazę fabryczną z edytowalną bazą użytkownika."""

    def __init__(
        self,
        *,
        user_materials: Sequence[MaterialSpecSI] = (),
        user_pipes: Sequence[PipeSpecSI] = (),
        user_fittings: Sequence[FittingSpecSI] = (),
    ) -> None:
        self._factory_materials: dict[str, MaterialSpecSI] = {
            m.material_id: m for m in get_factory_materials()
        }
        self._factory_pipes: dict[str, PipeSpecSI] = {p.pipe_id: p for p in get_factory_pipes()}
        self._factory_fittings: dict[str, FittingSpecSI] = {
            f.fitting_id: f for f in get_factory_fittings()
        }

        self._user_materials: dict[str, MaterialSpecSI] = {}
        self._user_pipes: dict[str, PipeSpecSI] = {}
        self._user_fittings: dict[str, FittingSpecSI] = {}

        for mat in user_materials:
            if not isinstance(mat, MaterialSpecSI) or mat.source is not CatalogSource.USER:
                msg = "Materiał użytkownika musi być MaterialSpecSI z source=CatalogSource.USER."
                raise CatalogError(msg)
            if mat.material_id in self._user_materials:
                msg = f"Zduplikowany identyfikator materiału użytkownika: '{mat.material_id}'."
                raise CatalogError(msg)
            self.upsert_user_material(mat)

        for pipe in user_pipes:
            if not isinstance(pipe, PipeSpecSI) or pipe.source is not CatalogSource.USER:
                msg = "Rura użytkownika musi być PipeSpecSI z source=CatalogSource.USER."
                raise CatalogError(msg)
            if pipe.pipe_id in self._user_pipes:
                msg = f"Zduplikowany identyfikator rury użytkownika: '{pipe.pipe_id}'."
                raise CatalogError(msg)
            self.upsert_user_pipe(pipe)

        for fitting in user_fittings:
            if not isinstance(fitting, FittingSpecSI) or fitting.source is not CatalogSource.USER:
                msg = "Armatura użytkownika musi być FittingSpecSI z source=CatalogSource.USER."
                raise CatalogError(msg)
            if fitting.fitting_id in self._user_fittings:
                msg = f"Zduplikowany identyfikator armatury użytkownika: '{fitting.fitting_id}'."
                raise CatalogError(msg)
            self.upsert_user_fitting(fitting)

    def _has_material(self, material_id: str) -> bool:
        return material_id in self._factory_materials or material_id in self._user_materials

    def list_materials(self, source: CatalogSource | None = None) -> tuple[MaterialSpecSI, ...]:
        """Zwraca materiały z połączonego katalogu (najpierw fabryczne, potem użytkownika)."""
        _validate_source_filter(source)
        items: list[MaterialSpecSI] = []
        if source in (None, CatalogSource.FACTORY):
            items.extend(self._factory_materials.values())
        if source in (None, CatalogSource.USER):
            items.extend(self._user_materials.values())
        return tuple(items)

    def list_pipes(
        self,
        *,
        material_id: str | None = None,
        source: CatalogSource | None = None,
    ) -> tuple[PipeSpecSI, ...]:
        """Zwraca rury posortowane rosnąco po (inner_diameter_m, max_pressure_pa, pipe_id)."""
        _validate_source_filter(source)
        mat_filter: str | None = None
        if material_id is not None:
            mat_filter = _normalize_id(material_id, "materiału")
            if not self._has_material(mat_filter):
                msg = f"Nie znaleziono materiału o ID '{mat_filter}'."
                raise CatalogError(msg)

        items: list[PipeSpecSI] = []
        if source in (None, CatalogSource.FACTORY):
            items.extend(self._factory_pipes.values())
        if source in (None, CatalogSource.USER):
            items.extend(self._user_pipes.values())
        if mat_filter is not None:
            items = [p for p in items if p.material_id == mat_filter]
        items.sort(key=lambda p: (p.inner_diameter_m, p.max_pressure_pa, p.pipe_id))
        return tuple(items)

    def list_fittings(
        self,
        *,
        category: str | None = None,
        source: CatalogSource | None = None,
    ) -> tuple[FittingSpecSI, ...]:
        """Zwraca armaturę (najpierw fabryczną, potem użytkownika) z opcjonalnym filtrowaniem."""
        _validate_source_filter(source)
        cat_filter: str | None = None
        if category is not None:
            if not isinstance(category, str):
                msg = "Filtr kategorii armatury musi być napisem."
                raise CatalogError(msg)
            cat_filter = category.strip()

        items: list[FittingSpecSI] = []
        if source in (None, CatalogSource.FACTORY):
            items.extend(self._factory_fittings.values())
        if source in (None, CatalogSource.USER):
            items.extend(self._user_fittings.values())
        if cat_filter is not None:
            items = [f for f in items if f.category == cat_filter]
        return tuple(items)

    def get_material(self, material_id: str) -> MaterialSpecSI:
        """Zwraca materiał z bazy fabrycznej lub użytkownika."""
        cleaned = _normalize_id(material_id, "materiału")
        mat = self._factory_materials.get(cleaned) or self._user_materials.get(cleaned)
        if mat is None:
            msg = f"Nie znaleziono materiału o ID '{cleaned}'."
            raise CatalogError(msg)
        return mat

    def get_pipe(self, pipe_id: str) -> PipeSpecSI:
        """Zwraca rurę z bazy fabrycznej lub użytkownika."""
        cleaned = _normalize_id(pipe_id, "rury")
        pipe = self._factory_pipes.get(cleaned) or self._user_pipes.get(cleaned)
        if pipe is None:
            msg = f"Nie znaleziono rury o ID '{cleaned}'."
            raise CatalogError(msg)
        return pipe

    def get_fitting(self, fitting_id: str) -> FittingSpecSI:
        """Zwraca armaturę z bazy fabrycznej lub użytkownika."""
        cleaned = _normalize_id(fitting_id, "armatury")
        fitting = self._factory_fittings.get(cleaned) or self._user_fittings.get(cleaned)
        if fitting is None:
            msg = f"Nie znaleziono elementu armatury o ID '{cleaned}'."
            raise CatalogError(msg)
        return fitting

    def upsert_user_material(self, material: MaterialSpecSI) -> None:
        """Dodaje lub aktualizuje materiał w Warstwie 2 (blokując ID fabryczne)."""
        if not isinstance(material, MaterialSpecSI) or material.source is not CatalogSource.USER:
            msg = "Materiał użytkownika musi być MaterialSpecSI z source=CatalogSource.USER."
            raise CatalogError(msg)
        if material.material_id in self._factory_materials:
            msg = f"Materiał fabryczny '{material.material_id}' jest chroniony przed edycją."
            raise FactoryRecordProtectedError(msg)
        self._user_materials[material.material_id] = material

    def delete_material(self, material_id: str) -> None:
        """Usuwa materiał użytkownika (blokuje fabryczne oraz materiały używane przez rury)."""
        cleaned = _normalize_id(material_id, "materiału")
        if cleaned in self._factory_materials:
            msg = f"Materiał fabryczny '{cleaned}' nie może zostać usunięty."
            raise FactoryRecordProtectedError(msg)
        if cleaned not in self._user_materials:
            msg = f"Nie znaleziono materiału użytkownika o ID '{cleaned}'."
            raise CatalogError(msg)
        if any(p.material_id == cleaned for p in self._user_pipes.values()):
            msg = f"Nie można usunąć materiału '{cleaned}', ponieważ używają go rury użytkownika."
            raise CatalogError(msg)
        del self._user_materials[cleaned]

    def upsert_user_pipe(self, pipe: PipeSpecSI) -> None:
        """Dodaje lub aktualizuje rurę w Warstwie 2 (blokując ID fabryczne)."""
        if not isinstance(pipe, PipeSpecSI) or pipe.source is not CatalogSource.USER:
            msg = "Rura użytkownika musi być PipeSpecSI z source=CatalogSource.USER."
            raise CatalogError(msg)
        if pipe.pipe_id in self._factory_pipes:
            msg = f"Rura fabryczna '{pipe.pipe_id}' jest chroniona przed edycją."
            raise FactoryRecordProtectedError(msg)
        if not self._has_material(pipe.material_id):
            msg = (
                f"Rura '{pipe.pipe_id}' odwołuje się do "
                f"nieistniejącego materiału '{pipe.material_id}'."
            )
            raise CatalogError(msg)
        self._user_pipes[pipe.pipe_id] = pipe

    def delete_pipe(self, pipe_id: str) -> None:
        """Usuwa rurę użytkownika (blokuje rekordy fabryczne)."""
        cleaned = _normalize_id(pipe_id, "rury")
        if cleaned in self._factory_pipes:
            msg = f"Rura fabryczna '{cleaned}' nie może zostać usunięta."
            raise FactoryRecordProtectedError(msg)
        if cleaned not in self._user_pipes:
            msg = f"Nie znaleziono rury użytkownika o ID '{cleaned}'."
            raise CatalogError(msg)
        del self._user_pipes[cleaned]

    def upsert_user_fitting(self, fitting: FittingSpecSI) -> None:
        """Dodaje lub aktualizuje armaturę w Warstwie 2 (blokując ID fabryczne)."""
        if not isinstance(fitting, FittingSpecSI) or fitting.source is not CatalogSource.USER:
            msg = "Armatura użytkownika musi być FittingSpecSI z source=CatalogSource.USER."
            raise CatalogError(msg)
        if fitting.fitting_id in self._factory_fittings:
            msg = f"Armatura fabryczna '{fitting.fitting_id}' jest chroniona przed edycją."
            raise FactoryRecordProtectedError(msg)
        self._user_fittings[fitting.fitting_id] = fitting

    def delete_fitting(self, fitting_id: str) -> None:
        """Usuwa armaturę użytkownika (blokuje rekordy fabryczne)."""
        cleaned = _normalize_id(fitting_id, "armatury")
        if cleaned in self._factory_fittings:
            msg = f"Armatura fabryczna '{cleaned}' nie może zostać usunięta."
            raise FactoryRecordProtectedError(msg)
        if cleaned not in self._user_fittings:
            msg = f"Nie znaleziono armatury użytkownika o ID '{cleaned}'."
            raise CatalogError(msg)
        del self._user_fittings[cleaned]

    def clone_pipe_to_user(
        self,
        source_pipe_id: str,
        new_pipe_id: str,
        *,
        label: str | None = None,
        outer_diameter_m: float | None = None,
        wall_thickness_m: float | None = None,
        max_pressure_pa: float | None = None,
    ) -> PipeSpecSI:
        """Klonuje rurę (fabryczną lub użytkownika) do Warstwy 2 pod nowym ID."""
        src = self.get_pipe(source_pipe_id)
        target_id = _normalize_id(new_pipe_id, "rury")
        if target_id in self._factory_pipes:
            msg = f"Nie można użyć ID rury fabrycznej '{target_id}' dla klona użytkownika."
            raise FactoryRecordProtectedError(msg)
        if target_id in self._user_pipes:
            msg = f"Rura użytkownika o ID '{target_id}' już istnieje."
            raise CatalogError(msg)
        cloned = PipeSpecSI(
            pipe_id=target_id,
            material_id=src.material_id,
            label=src.label if label is None else label,
            outer_diameter_m=src.outer_diameter_m if outer_diameter_m is None else outer_diameter_m,
            wall_thickness_m=src.wall_thickness_m if wall_thickness_m is None else wall_thickness_m,
            max_pressure_pa=src.max_pressure_pa if max_pressure_pa is None else max_pressure_pa,
            source=CatalogSource.USER,
        )
        self._user_pipes[target_id] = cloned
        return cloned

    def clone_fitting_to_user(
        self,
        source_fitting_id: str,
        new_fitting_id: str,
        *,
        name: str | None = None,
        category: str | None = None,
        model_type: LossModelType | None = None,
        parameter_value: float | None = None,
    ) -> FittingSpecSI:
        """Klonuje armaturę (fabryczną lub użytkownika) do Warstwy 2 pod nowym ID."""
        src = self.get_fitting(source_fitting_id)
        target_id = _normalize_id(new_fitting_id, "armatury")
        if target_id in self._factory_fittings:
            msg = f"Nie można użyć ID armatury fabrycznej '{target_id}' dla klona użytkownika."
            raise FactoryRecordProtectedError(msg)
        if target_id in self._user_fittings:
            msg = f"Armatura użytkownika o ID '{target_id}' już istnieje."
            raise CatalogError(msg)
        cloned = FittingSpecSI(
            fitting_id=target_id,
            name=src.name if name is None else name,
            category=src.category if category is None else category,
            model_type=src.model_type if model_type is None else model_type,
            parameter_value=src.parameter_value if parameter_value is None else parameter_value,
            source=CatalogSource.USER,
        )
        self._user_fittings[target_id] = cloned
        return cloned

    def snapshot_pipe(self, pipe_id: str) -> PipeSnapshotSI:
        """Tworzy samowystarczalną migawkę fizyczną rury i jej materiału."""
        pipe = self.get_pipe(pipe_id)
        material = self.get_material(pipe.material_id)
        return create_pipe_snapshot(pipe, material)

    def snapshot_fitting(self, fitting_id: str) -> FittingSnapshotSI:
        """Tworzy samowystarczalną migawkę fizyczną armatury."""
        return create_fitting_snapshot(self.get_fitting(fitting_id))

    def user_layer_to_dict(self) -> dict[str, Any]:
        """Serializuje wyłącznie Warstwę 2 (elementy użytkownika) do słownika JSON."""
        return {
            "schema_version": USER_CATALOG_SCHEMA_VERSION,
            "materials": [
                {
                    "material_id": m.material_id,
                    "name": m.name,
                    "standard": m.standard,
                    "roughness_m": m.roughness_m,
                    "density_kg_m3": m.density_kg_m3,
                    "incompatible_fluids": list(m.incompatible_fluids),
                }
                for m in self._user_materials.values()
            ],
            "pipes": [
                {
                    "pipe_id": p.pipe_id,
                    "material_id": p.material_id,
                    "label": p.label,
                    "outer_diameter_m": p.outer_diameter_m,
                    "wall_thickness_m": p.wall_thickness_m,
                    "max_pressure_pa": p.max_pressure_pa,
                }
                for p in self._user_pipes.values()
            ],
            "fittings": [
                {
                    "fitting_id": f.fitting_id,
                    "name": f.name,
                    "category": f.category,
                    "model_type": f.model_type.value,
                    "parameter_value": f.parameter_value,
                }
                for f in self._user_fittings.values()
            ],
        }

    @classmethod
    def from_user_layer_dict(cls, payload: Mapping[str, Any]) -> CatalogRepository:
        """Odtwarza repozytorium z deserializowanego słownika Warstwy 2 użytkownika."""
        if not isinstance(payload, Mapping):
            msg = "Dane katalogu użytkownika muszą być słownikiem."
            raise CatalogError(msg)
        version = payload.get("schema_version")
        if (
            isinstance(version, bool)
            or not isinstance(version, int)
            or version != USER_CATALOG_SCHEMA_VERSION
        ):
            msg = f"Nieobsługiwana wersja schematu katalogu użytkownika: {version!r}."
            raise CatalogError(msg)

        raw_materials = _require_list_section(payload, "materials")
        raw_pipes = _require_list_section(payload, "pipes")
        raw_fittings = _require_list_section(payload, "fittings")

        try:
            materials = tuple(_material_from_dict(item) for item in raw_materials)
            pipes = tuple(_pipe_from_dict(item) for item in raw_pipes)
            fittings = tuple(_fitting_from_dict(item) for item in raw_fittings)
        except CatalogError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            msg = f"Błąd deserializacji katalogu użytkownika: {exc}"
            raise CatalogError(msg) from exc

        return cls(user_materials=materials, user_pipes=pipes, user_fittings=fittings)

    def save_user_layer_json(self, path: Path | str) -> None:
        """Zapisuje Warstwę 2 użytkownika do pliku JSON w kodowaniu UTF-8."""
        target = Path(path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            serialized = json.dumps(self.user_layer_to_dict(), indent=2, ensure_ascii=False)
            target.write_text(serialized, encoding="utf-8")
        except OSError as exc:
            msg = f"Nie udało się zapisać katalogu użytkownika do '{target}': {exc}"
            raise CatalogError(msg) from exc

    @classmethod
    def load_user_layer_json(
        cls,
        path: Path | str,
        *,
        missing_ok: bool = True,
    ) -> CatalogRepository:
        """Wczytuje Warstwę 2 użytkownika z pliku JSON i łączy ją z bazą fabryczną."""
        target = Path(path)
        if not target.exists():
            if missing_ok:
                return cls()
            msg = f"Plik katalogu użytkownika nie istnieje: '{target}'."
            raise CatalogError(msg)
        try:
            raw_text = target.read_text(encoding="utf-8")
            payload = json.loads(raw_text)
        except (OSError, json.JSONDecodeError) as exc:
            msg = f"Nie udało się odczytać katalogu użytkownika z '{target}': {exc}"
            raise CatalogError(msg) from exc
        return cls.from_user_layer_dict(payload)