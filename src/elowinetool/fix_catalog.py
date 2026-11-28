"""Curated, external-source fix definitions.

These recipes describe files the user supplies outside the repository. No fix
binaries, installers or archives are bundled with EloWineTool.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def _copy(source: str, destination: str, note: str, arch: str | None = None) -> dict[str, Any]:
    action: dict[str, Any] = {
        "type": "copy",
        "source": source,
        "destination": destination,
        "note": note,
    }
    if arch:
        action["arch"] = arch
    return action


def _install(source: str, note: str) -> dict[str, Any]:
    return {"type": "install", "file": source, "args": "", "note": note}


@dataclass(frozen=True)
class BuiltinFix:
    id: str
    name: str
    folder: str
    description: str
    target: str
    kind: str
    actions: tuple[dict[str, Any], ...]
    tags: tuple[str, ...]
    notes: str = ""
    enabled: bool = True


GENERAL_FIXES: tuple[BuiltinFix, ...] = (
    BuiltinFix(
        id="dgvoodoo",
        name="dgVoodoo",
        folder="dgVoodoo",
        description="DirectX and Glide wrapper for older Windows games.",
        target="game",
        kind="dll",
        notes=(
            "Copies the game-local dgVoodoo DLL set. Architecture-tagged files are "
            "skipped when the selected prefix has the wrong architecture. Edit "
            "dgVoodoo.conf in the game directory if the wrapper needs tuning."
        ),
        tags=("dll", "config"),
        actions=(
            _copy("D3DCompiler_43.dll", "{game_dir}/d3dcompiler_43.dll", "Game-local DLL override"),
            _copy("d3dcompiler_47.dll", "{game_dir}/d3dcompiler_47.dll", "Game-local DLL override"),
            _copy("d3drm.dll", "{game_dir}/d3drm.dll", "Game-local DLL override"),
            _copy("MS/x64/D3D9.dll", "{game_dir}/d3d9.dll", "Game-local DLL override", "win64"),
            _copy("MS/x86/D3D9.dll", "{game_dir}/d3d9.dll", "Game-local DLL override", "win32"),
            _copy("MS/x86/D3D8.dll", "{game_dir}/d3d8.dll", "Game-local DLL override"),
            _copy("MS/x86/D3DImm.dll", "{game_dir}/d3dimm.dll", "Game-local DLL override"),
            _copy("MS/x86/DDraw.dll", "{game_dir}/ddraw.dll", "Game-local DLL override"),
            _copy("3Dfx/x64/Glide.dll", "{game_dir}/glide.dll", "Game-local DLL override", "win64"),
            _copy("3Dfx/x86/Glide.dll", "{game_dir}/glide.dll", "Game-local DLL override", "win32"),
            _copy("3Dfx/x64/Glide2x.dll", "{game_dir}/glide2x.dll", "Game-local DLL override", "win64"),
            _copy("3Dfx/x86/Glide2x.dll", "{game_dir}/glide2x.dll", "Game-local DLL override", "win32"),
            _copy("3Dfx/x64/Glide3x.dll", "{game_dir}/glide3x.dll", "Game-local DLL override", "win64"),
            _copy("3Dfx/x86/Glide3x.dll", "{game_dir}/glide3x.dll", "Game-local DLL override", "win32"),
            _copy("3dfxspl2.dll", "{game_dir}/3dfxspl2.dll", "Game-local DLL override"),
            _copy("3dfxspl3.dll", "{game_dir}/3dfxspl3.dll", "Game-local DLL override"),
            _copy("dgVoodoo.conf", "{game_dir}/dgVoodoo.conf", "Configuration file - edit if needed"),
        ),
    ),
    BuiltinFix(
        id="dsoal",
        name="DSOAL",
        folder="DSOAL",
        description="DirectSound3D to OpenAL Soft wrapper for older Windows games.",
        target="game",
        kind="dll",
        notes=(
            "Installs dsound.dll, dsoal-aldrv.dll and alsoft.ini beside the game. "
            "Edit alsoft.ini to match your speaker setup."
        ),
        tags=("dll", "config"),
        actions=(
            _copy("dsound.dll", "{game_dir}/dsound.dll", "Game-local DLL override"),
            _copy("dsoal-aldrv.dll", "{game_dir}/dsoal-aldrv.dll", "Game-local DLL override"),
            _copy("alsoft.ini", "{game_dir}/alsoft.ini", "Configuration file - edit if needed"),
        ),
    ),
    BuiltinFix(
        id="gldirect",
        name="GLDirect",
        folder="GLDirect",
        description="Windows OpenGL32 wrapper for older OpenGL games.",
        target="game",
        kind="dll",
        notes="Use only when a Windows game needs its own opengl32.dll beside the executable.",
        tags=("dll",),
        actions=(
            _copy("opengl32.dll", "{game_dir}/opengl32.dll", "Game-local DLL override"),
        ),
    ),
    BuiltinFix(
        id="mesaforwin",
        name="MesaforWin",
        folder="MesaforWin",
        description="Software OpenGL fallback for old Windows OpenGL games.",
        target="game",
        kind="dll",
        notes=(
            "Last-resort software renderer. Wine normally uses the host OpenGL/Mesa "
            "stack already, so remove this fix if it breaks rendering."
        ),
        tags=("dll",),
        actions=(
            _copy("opengl32.dll", "{game_dir}/opengl32.dll", "Game-local DLL override"),
        ),
    ),
    BuiltinFix(
        id="rpgmaker-installers",
        name="RPGMaker Installers",
        folder="RPGMaker Installers",
        description="RPG Maker runtime packages for Windows RPG Maker games.",
        target="prefix",
        kind="installer",
        notes=(
            "Installs the selected RTP/run-time packages into the Wine prefix. "
            "Windows installers have no automatic uninstall; review before enabling."
        ),
        enabled=False,
        tags=("installer",),
        actions=(
            _install("2003RTPｾｯﾄｱｯﾌﾟ/RPG2003RTP.exe", "Windows installer - no automated uninstall is provided."),
            _install("RPGMaker VX/Setup.exe", "Windows installer - no automated uninstall is provided."),
            _install("RPGMaker VX Ace/Setup.exe", "Windows installer - no automated uninstall is provided."),
            _install("RPGMaker XP/xp_rtp104e.exe", "Windows installer - no automated uninstall is provided."),
        ),
    ),
    BuiltinFix(
        id="xna-installer",
        name="XNA Installer",
        folder="XNA Installer",
        description="XNA Game Studio 4.0 runtime for Windows XNA games.",
        target="prefix",
        kind="installer",
        notes=(
            "Runs the XNA 4.0 setup in the Wine prefix. Windows installers have no "
            "automatic uninstall; review before enabling."
        ),
        enabled=False,
        tags=("installer",),
        actions=(
            _install("XNAGS40_setup.exe", "Windows installer - no automated uninstall is provided."),
        ),
    ),
)

SUPPORTED_FIXES: tuple[BuiltinFix, ...] = GENERAL_FIXES
SUPPORTED_FIX_IDS = frozenset(fix.id for fix in SUPPORTED_FIXES)
FIX_BY_ID = {fix.id: fix for fix in SUPPORTED_FIXES}
FIX_BY_FOLDER = {fix.folder: fix for fix in SUPPORTED_FIXES}
