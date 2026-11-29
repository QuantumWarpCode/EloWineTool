"""Persistent library state: games, prefixes and fix applications."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from .paths import Paths
from .utils import now_iso, read_json, slugify, write_json


class Store:
    def __init__(self, paths: Paths):
        self.paths = paths
        self.paths.ensure()
        data = read_json(paths.state_file, None, strict=True)
        if not isinstance(data, dict):
            data = {}
        self.data: dict[str, Any] = {
            "version": 1,
            "games": data.get("games", {}) or {},
            "prefixes": data.get("prefixes", {}) or {},
            "applications": data.get("applications", []) or [],
            "verb_sets": data.get("verb_sets", {}) or {},
            "templates": data.get("templates", {}) or {},
            "known_configs": data.get("known_configs", {}) or {},
            "created_at": data.get("created_at") or now_iso(),
            "updated_at": data.get("updated_at"),
        }
        self._save_suppressed = 0

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Batch many state changes into one final save."""
        self._save_suppressed += 1
        try:
            yield
        finally:
            self._save_suppressed -= 1
            if self._save_suppressed == 0:
                self.save()

    def save(self) -> None:
        self.data["updated_at"] = now_iso()
        write_json(self.paths.state_file, self.data)

    def _maybe_save(self) -> None:
        if self._save_suppressed == 0:
            self.save()

    # -- games ---------------------------------------------------------
    def games(self) -> dict[str, dict[str, Any]]:
        return self.data["games"]

    def get_game(self, game_id: str) -> dict[str, Any] | None:
        return self.games().get(game_id)

    def resolve_game(self, needle: str) -> dict[str, Any] | None:
        games = self.games()
        if needle in games:
            return games[needle]
        matches = [
            game for game in games.values()
            if game.get("name", "").lower() == needle.lower()
            or game.get("name", "").lower().startswith(needle.lower())
        ]
        return matches[0] if len(matches) == 1 else None

    def add_game(self, game: dict[str, Any]) -> str:
        games = self.games()
        base = str(game.get("id") or slugify(game["name"]))
        game_id = self.unique_id(base, games)
        game["id"] = game_id
        game.setdefault("created_at", now_iso())
        game.setdefault("fixes", [])
        games[game_id] = game
        self._maybe_save()
        return game_id

    def update_game(self, game_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        game = self.games()[game_id]
        game.update(changes)
        game["id"] = game_id
        self._maybe_save()
        return game

    def remove_game(self, game_id: str) -> None:
        self.games().pop(game_id, None)
        self.data["applications"] = [
            item for item in self.applications() if item.get("game_id") != game_id
        ]
        (self.paths.desktop_dir / f"ewt-{game_id}.desktop").unlink(missing_ok=True)
        self._maybe_save()

    # -- prefixes ------------------------------------------------------
    def prefixes(self) -> dict[str, dict[str, Any]]:
        return self.data["prefixes"]

    def get_prefix(self, prefix_id: str) -> dict[str, Any] | None:
        return self.prefixes().get(prefix_id)

    def resolve_prefix(self, needle: str) -> dict[str, Any] | None:
        prefixes = self.prefixes()
        if needle in prefixes:
            return prefixes[needle]
        matches = [
            item for item in prefixes.values()
            if item.get("name", "").lower() == needle.lower()
            or str(item.get("path", "")) == needle
        ]
        return matches[0] if len(matches) == 1 else None

    def add_prefix(self, prefix: dict[str, Any]) -> str:
        prefixes = self.prefixes()
        base = str(prefix.get("id") or slugify(prefix["name"]))
        prefix_id = self.unique_id(base, prefixes)
        prefix["id"] = prefix_id
        prefix.setdefault("created_at", now_iso())
        prefixes[prefix_id] = prefix
        self._maybe_save()
        return prefix_id

    def update_prefix(self, prefix_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        prefix = self.prefixes()[prefix_id]
        prefix.update(changes)
        prefix["id"] = prefix_id
        self._maybe_save()
        return prefix

    def remove_prefix(self, prefix_id: str) -> None:
        self.prefixes().pop(prefix_id, None)
        for game in self.games().values():
            if game.get("prefix_id") == prefix_id:
                game["prefix_id"] = None
        self.data["applications"] = [
            item for item in self.applications() if item.get("prefix_id") != prefix_id
        ]
        self._maybe_save()

    # -- fix applications ----------------------------------------------
    def applications(self) -> list[dict[str, Any]]:
        return self.data["applications"]

    def record_application(self, record: dict[str, Any]) -> None:
        record.setdefault("applied_at", now_iso())
        self.applications().append(record)
        self._maybe_save()

    def remove_application(self, index: int) -> dict[str, Any]:
        record = self.applications().pop(index)
        self._maybe_save()
        return record

    # -- saved winetricks verb sets -------------------------------------
    def verb_sets(self) -> dict[str, dict[str, Any]]:
        return self.data["verb_sets"]

    def get_verb_set(self, set_id: str) -> dict[str, Any] | None:
        return self.verb_sets().get(set_id)

    def add_verb_set(self, record: dict[str, Any]) -> str:
        verb_sets = self.verb_sets()
        base = str(record.get("id") or slugify(record["name"]))
        set_id = self.unique_id(base, verb_sets)
        record["id"] = set_id
        record.setdefault("created_at", now_iso())
        verb_sets[set_id] = record
        self._maybe_save()
        return set_id

    def update_verb_set(self, set_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        record = self.verb_sets()[set_id]
        record.update(changes)
        record["id"] = set_id
        self._maybe_save()
        return record

    def remove_verb_set(self, set_id: str) -> None:
        self.verb_sets().pop(set_id, None)
        self._maybe_save()

    # -- prefix templates ------------------------------------------------
    def templates(self) -> dict[str, dict[str, Any]]:
        return self.data["templates"]

    def get_template(self, template_id: str) -> dict[str, Any] | None:
        return self.templates().get(template_id)

    def add_template(self, record: dict[str, Any]) -> str:
        templates = self.templates()
        base = str(record.get("id") or slugify(record["name"]))
        template_id = self.unique_id(base, templates)
        record["id"] = template_id
        record.setdefault("created_at", now_iso())
        templates[template_id] = record
        self._maybe_save()
        return template_id

    def update_template(self, template_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        record = self.templates()[template_id]
        record.update(changes)
        record["id"] = template_id
        self._maybe_save()
        return record

    def remove_template(self, template_id: str) -> None:
        self.templates().pop(template_id, None)
        self._maybe_save()

    # -- imported known configs -----------------------------------------
    def known_configs(self) -> dict[str, dict[str, Any]]:
        return self.data["known_configs"]

    def get_known_config(self, config_id: str) -> dict[str, Any] | None:
        return self.known_configs().get(config_id)

    def add_known_config(self, record: dict[str, Any]) -> str:
        configs = self.known_configs()
        base = str(record.get("id") or slugify(record["name"]))
        config_id = self.unique_id(base, configs)
        record["id"] = config_id
        configs[config_id] = record
        self._maybe_save()
        return config_id

    def remove_known_config(self, config_id: str) -> None:
        self.known_configs().pop(config_id, None)
        self._maybe_save()

    @staticmethod
    def unique_id(base: str, existing: dict[str, Any]) -> str:
        if base not in existing:
            return base
        counter = 2
        while f"{base}-{counter}" in existing:
            counter += 1
        return f"{base}-{counter}"
