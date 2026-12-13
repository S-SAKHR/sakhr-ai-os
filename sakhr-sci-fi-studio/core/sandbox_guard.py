"""Strict filesystem & subprocess sandbox guard for autonomous engineering actions."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from memory.repository import atomic_write_text

ALLOWED_EXECUTABLES = frozenset({"pytest"})

_DENY_FILENAMES = frozenset({".env", "id_rsa", "id_ed25519", "credentials.json"})
_DENY_SUFFIXES = (".db", ".sqlite", ".sqlite3", ".key", ".pem", ".p12", ".pfx")
_DENY_DIRS = frozenset({".git", ".venv", "venv", "__pycache__"})
_SECRET_ENV_MARKERS = ("KEY", "SECRET", "TOKEN", "PASSWORD", "CREDENTIAL", "DSN")


class SandboxViolationError(PermissionError):
    """Raised whenever an engineering operation violates path, secret, or command boundaries."""


class SandboxGuard:
    """Enforces canonical root containment, secret/DB denylists, and allow-listed subprocesses."""

    def __init__(self, repo_root: Path | str) -> None:
        self.repo_root = Path(repo_root).resolve()
        if not self.repo_root.exists() or not self.repo_root.is_dir():
            raise ValueError(f"Sandbox repo_root does not exist: '{self.repo_root}'")

    def _check_denylist(self, resolved: Path) -> None:
        rel = resolved.relative_to(self.repo_root)
        for part in rel.parts:
            lower = part.lower()
            if lower in _DENY_DIRS:
                raise SandboxViolationError(f"Access to protected directory '{part}' is forbidden.")
            if lower == ".env" or lower.startswith(".env."):
                raise SandboxViolationError(f"Access to environment secret file '{part}' is forbidden.")
            if lower in _DENY_FILENAMES:
                raise SandboxViolationError(f"Access to sensitive file '{part}' is forbidden.")
            if "secret" in lower and lower.endswith((".json", ".yaml", ".yml", ".toml", ".txt")):
                raise SandboxViolationError(f"Access to secret file '{part}' is forbidden.")
        name_lower = resolved.name.lower()
        if any(name_lower.endswith(suffix) for suffix in _DENY_SUFFIXES):
            raise SandboxViolationError(
                f"Access to database/key file '{resolved.name}' is forbidden."
            )

    def validate_path(self, rel_path: str | Path) -> Path:
        """Resolve rel_path canonically inside repo_root and enforce hard denylist."""
        candidate = Path(rel_path)
        if candidate.is_absolute():
            resolved = candidate.resolve()
        else:
            resolved = (self.repo_root / candidate).resolve()

        try:
            resolved.relative_to(self.repo_root)
        except ValueError as exc:
            raise SandboxViolationError(
                f"Path traversal outside sandbox root rejected: '{rel_path}'"
            ) from exc

        if resolved != self.repo_root:
            self._check_denylist(resolved)
        return resolved

    def safe_list_tree(self, rel_dir: str = ".") -> list[str]:
        """List allow-listed relative file paths inside the repository."""
        base = self.validate_path(rel_dir)
        if not base.is_dir():
            raise SandboxViolationError(f"Target is not a directory: '{rel_dir}'")

        files: list[str] = []
        for item in sorted(base.rglob("*")):
            if not item.is_file():
                continue
            try:
                resolved = item.resolve()
                resolved.relative_to(self.repo_root)
                self._check_denylist(resolved)
                files.append(str(resolved.relative_to(self.repo_root)))
            except SandboxViolationError:
                continue
        return files

    def safe_read_file(self, rel_path: str) -> str:
        """Read a UTF-8 source file after strict containment and denylist verification."""
        target = self.validate_path(rel_path)
        if not target.is_file():
            raise FileNotFoundError(f"Source file not found: '{rel_path}'")
        return target.read_text(encoding="utf-8")

    def safe_write_file(self, rel_path: str, content: str) -> Path:
        """Atomically write an allow-listed file inside repo_root."""
        target = self.validate_path(rel_path)
        return atomic_write_text(target, content)

    @staticmethod
    def _sanitized_env() -> dict[str, str]:
        clean: dict[str, str] = {}
        for k, v in os.environ.items():
            upper = k.upper()
            if any(marker in upper for marker in _SECRET_ENV_MARKERS):
                continue
            clean[k] = v
        clean["PYTHONDONTWRITEBYTECODE"] = "1"
        return clean

    def run_allowed_command(
        self,
        executable: str,
        args: list[str] | None = None,
        *,
        timeout_seconds: float = 30.0,
    ) -> subprocess.CompletedProcess[str]:
        """Run an allow-listed test executable with shell=False and stripped secrets."""
        if executable not in ALLOWED_EXECUTABLES:
            raise SandboxViolationError(
                f"Executable '{executable}' is not in allow-list {sorted(ALLOWED_EXECUTABLES)}."
            )

        safe_args: list[str] = []
        for arg in args or []:
            if any(ch in arg for ch in (";", "|", "&", "`", "$", "\n", "\r")):
                raise SandboxViolationError(f"Unsafe shell character in argument: '{arg}'")
            if arg.startswith("--rootdir"):
                raise SandboxViolationError("Overriding --rootdir outside sandbox is forbidden.")
            if not arg.startswith("-"):
                self.validate_path(arg)
            safe_args.append(arg)

        cmd = [sys.executable, "-m", "pytest", *safe_args]
        return subprocess.run(
            cmd,
            cwd=str(self.repo_root),
            env=self._sanitized_env(),
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
