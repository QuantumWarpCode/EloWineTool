"""Reusable prefix profiles: save, apply and clone managed prefix settings."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from .prefix_fields import prefix_config
from .settings import Settings
from .store import Store
from .utils import EWTError, expand, slugify
from .winetricks import describe_apply, normalize_verbs


def require_managed(prefix: dict[str, Any]) -> None:
    """Refuse prefixes owned by Steam or another launcher."""
    if prefix.get("external"):
        raise EWTError(
            f"Prefix {prefix['name']!r} is owned by Steam or a launcher; "
            "templates only apply to EloWineTool-managed prefixes"
        )


def template_from_prefix(
    store: Store,
    name: str,
    prefix: dict[str, Any],
    verbs: Iterable[str] = (),
    verb_set_id: str | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """Capture a managed prefix's settings as reusable metadata."""
    require_managed(prefix)
    clean_name = str(name).strip()
    if not clean_name:
        raise EWTError("Template needs a name")
    selected = list(normalize_verbs(verbs)) if verbs else []
    if verb_set_id:
        record = store.get_verb_set(verb_set_id)
        if not record:
            raise EWTError(f"Unknown verb set {verb_set_id!r}")
        for verb in record.get("verbs", []):
            if verb not in selected:
                selected.append(verb)
    template = {
        "name": clean_name,
        "arch": str(prefix.get("arch") or "win64"),
        "runner_id": prefix.get("runner_id") or None,
        "config": prefix_config(prefix),
        "verbs": selected,
        "verb_set_id": verb_set_id or None,
        "notes": str(notes or ""),
        "source_prefix_id": prefix.get("id"),
    }
    template_id = store.add_template(template)
    return dict(store.get_template(template_id) or template)


def template_verbs(store: Store, template: dict[str, Any]) -> list[str]:
    """Verbs attached to a template, including a referenced saved set."""
    selected = list(template.get("verbs") or [])
    verb_set_id = template.get("verb_set_id")
    if verb_set_id:
        record = store.get_verb_set(verb_set_id)
        if record:
            for verb in record.get("verbs", []):
                if verb not in selected:
                    selected.append(verb)
    return selected


def apply_template(
    store: Store,
    prefix_id: str,
    template_id: str,
) -> dict[str, Any]:
    """Apply a template's metadata to a managed prefix.

    Winetricks verbs are reported but never applied here; use the existing
    backed-up, dry-runnable ``verbs apply`` flow for those.
    """
    prefix = store.get_prefix(prefix_id)
    if not prefix:
        raise EWTError(f"Unknown prefix {prefix_id!r}")
    require_managed(prefix)
    template = store.get_template(template_id)
    if not template:
        raise EWTError(f"Unknown template {template_id!r}")
    changes = {
        "arch": str(template.get("arch") or "win64"),
        "runner_id": template.get("runner_id") or None,
        "config": dict(template.get("config") or prefix_config()),
    }
    updated = store.update_prefix(prefix_id, changes)
    return {
        "prefix": dict(updated),
        "template": dict(template),
        "verbs": template_verbs(store, template),
    }


def clone_prefix(
    store: Store,
    prefix_id: str,
    name: str,
    settings: Settings,
) -> dict[str, Any]:
    """Clone a managed prefix's metadata into a new local prefix record.

    The prefix directory is not copied; it is created on first use. Lutris- and
    Steam-owned prefixes are never cloned.
    """
    source = store.get_prefix(prefix_id)
    if not source:
        raise EWTError(f"Unknown prefix {prefix_id!r}")
    require_managed(source)
    clean_name = str(name).strip()
    if not clean_name:
        raise EWTError("Clone needs a name")
    if store.resolve_prefix(clean_name):
        raise EWTError(f"A prefix named {clean_name!r} already exists")
    base = slugify(clean_name) or "prefix"
    prefix_id_new = store.unique_id(base, store.prefixes())
    root = expand(settings.get("prefixes_dir"))
    path = _free_path(root, base)
    clone = {
        "id": prefix_id_new,
        "name": clean_name,
        "path": str(path),
        "arch": str(source.get("arch") or "win64"),
        "runner_id": source.get("runner_id") or None,
        "config": prefix_config(source),
        "notes": str(source.get("notes") or ""),
        "cloned_from": source["id"],
    }
    store.add_prefix(clone)
    return dict(store.get_prefix(prefix_id_new) or clone)


def _free_path(root: Path, base: str) -> Path:
    candidate = root / base
    counter = 2
    while candidate.exists():
        candidate = root / f"{base}-{counter}"
        counter += 1
    return candidate


def describe_template_apply(
    prefix: dict[str, Any],
    template: dict[str, Any],
    verbs: Iterable[str] = (),
    tool: str = "winetricks",
) -> str:
    """Show a template's effect without changing anything or installing verbs."""
    config = template.get("config") or {}
    details = [
        f"Prefix: {prefix['name']} ({prefix['path']})",
        f"Architecture: {prefix.get('arch', '-')} -> {template.get('arch', 'win64')}",
        f"Runner: {prefix.get('runner_id') or '-'} -> {template.get('runner_id') or '-'}",
    ]
    for key in ("windows_version", "dll_overrides", "renderer", "audio", "fsync",
                "dxvk", "vkd3d", "virtual_desktop"):
        details.append(f"{key}: {config.get(key, '-')}")
    selected = list(verbs)
    if selected:
        details.append("")
        details.append("Pending winetricks verbs (not applied by this action):")
        details.append(describe_apply(prefix, selected, tool))
    return "\n".join(details)
