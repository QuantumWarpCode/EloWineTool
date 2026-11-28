"""Read-only dependency and fix suggestions from local metadata.

Suggestions are advisory only. Installing a verb or applying a fix still goes
through the existing dry-run, backup and confirmation paths.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .fixes import load_recipes
from .models import FixRecipe
from .paths import Paths
from .prefixes import prefix_paths
from .store import Store


@dataclass(frozen=True)
class SuggestionRule:
    id: str
    kind: str  # "verb" or "fix"
    target_id: str
    keywords: tuple[str, ...]
    reason: str


VERB_RULES: tuple[SuggestionRule, ...] = (
    SuggestionRule("verb-d3dx9", "verb", "d3dx9",
                   ("d3dx9", "directx 9", "dx9", "d3d9"),
                   "Game metadata mentions DirectX 9"),
    SuggestionRule("verb-vcrun", "verb", "vcrun2022",
                   ("visual c++", "msvcp140", "vcrun", "vc redist"),
                   "Game metadata mentions Visual C++ runtime"),
    SuggestionRule("verb-dotnet", "verb", "dotnet48",
                   (".net", "dotnet", "framework 4"),
                   "Game metadata mentions .NET Framework"),
    SuggestionRule("verb-xna", "verb", "xna40",
                   ("xna",), "Game metadata mentions XNA"),
    SuggestionRule("verb-corefonts", "verb", "corefonts",
                   ("corefonts", "times new roman", "arial"),
                   "Game metadata mentions Microsoft core fonts"),
)

FIX_RULES: tuple[SuggestionRule, ...] = (
    SuggestionRule("fix-rpgmaker", "fix", "rpgmaker-installers",
                   ("rpg maker", "rpgmaker", "rmxp", "vx ace"),
                   "Game metadata mentions RPG Maker"),
    SuggestionRule("fix-dgvoodoo", "fix", "dgvoodoo",
                   ("dgvoodoo", "glide", "ddraw", "directdraw"),
                   "Game metadata mentions a legacy DirectX/Glide wrapper"),
    SuggestionRule("fix-dsoal", "fix", "dsoal",
                   ("dsoal", "directsound3d", "openal"),
                   "Game metadata mentions DirectSound3D/OpenAL"),
    SuggestionRule("fix-xna", "fix", "xna-installer",
                   ("xna",), "Game metadata mentions XNA"),
)

# DLLs whose absence is a useful hint, not proof that a verb is needed. Wine
# can provide builtin versions or the game may ship its own copy.
DLL_HINTS: tuple[tuple[str, str, str], ...] = (
    ("d3dx9_43.dll", "d3dx9", "d3dx9_43.dll is not present in system32"),
    ("msvcp140.dll", "vcrun2022", "msvcp140.dll is not present in system32"),
    ("xaudio2_7.dll", "xaudio27", "xaudio2_7.dll is not present in system32"),
)


def _needle(*values: Any) -> str:
    return " ".join(str(value or "") for value in values).lower()


def _recipe_status(recipes: Iterable[FixRecipe], fix_id: str) -> str:
    recipe = next((item for item in recipes if item.id == fix_id), None)
    if not recipe:
        return "recipe-unavailable"
    if not recipe.enabled:
        return "recipe-disabled"
    if not recipe.reviewed:
        return "needs-review"
    return "ready" if recipe.ready else "not-ready"


def suggest(
    store: Store,
    paths: Paths,
    prefix_id: str | None = None,
    game_id: str | None = None,
) -> dict[str, Any]:
    """Build an advisory list; no state is changed."""
    prefix = store.resolve_prefix(prefix_id) if prefix_id else None
    if prefix_id and not prefix:
        prefix = store.get_prefix(prefix_id)
    game = store.get_game(game_id) if game_id else None
    if game_id and not game:
        game = next((item for item in store.games().values() if item["id"] == game_id), None)
    recipes = load_recipes(paths)
    text = _needle(
        (game or {}).get("name"), (game or {}).get("notes"),
        (prefix or {}).get("name"), (prefix or {}).get("notes"),
    )
    suggestions: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(rule: SuggestionRule, reason: str, status: str = "suggested") -> None:
        key = (rule.kind, rule.target_id)
        if key in seen:
            return
        seen.add(key)
        suggestions.append({
            "id": rule.id, "kind": rule.kind, "target": rule.target_id,
            "reason": reason, "status": status,
        })

    for rule in VERB_RULES:
        if any(keyword in text for keyword in rule.keywords):
            add(rule, rule.reason)
    for rule in FIX_RULES:
        if any(keyword in text for keyword in rule.keywords):
            add(rule, rule.reason, _recipe_status(recipes, rule.target_id))

    if prefix:
        system32: Path = prefix_paths(prefix)["system32"]
        if system32.is_dir():
            for dll, verb, reason in DLL_HINTS:
                if not (system32 / dll).exists():
                    rule = SuggestionRule(
                        f"dll-{verb}", "verb", verb, (), reason,
                    )
                    add(rule, reason)

    return {
        "prefix_id": prefix["id"] if prefix else None,
        "game_id": game["id"] if game else None,
        "suggestions": suggestions,
        "note": "Advisory only; nothing was installed or applied.",
    }


def describe_suggestions(report: dict[str, Any]) -> str:
    """Render suggestions for CLI output."""
    lines = ["Dependency and fix suggestions (read-only):"]
    items = report.get("suggestions", [])
    if not items:
        lines.append("  No suggestions from local metadata.")
    for item in items:
        lines.append(
            f"  [{item['kind']}] {item['target']} ({item['status']}): {item['reason']}"
        )
    lines.append(report.get("note", ""))
    return "\n".join(lines)
