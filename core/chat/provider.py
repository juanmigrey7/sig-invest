"""LLM providers for the project chat, behind one small interface.

Zero-budget rule (CLAUDE.md 3.1): no paid API. Two providers exist:

* ``ClaudeCodeCLI`` runs the owner's local Claude Code (``claude -p``), which answers with the
  owner's own Claude subscription. API-key variables are removed from its environment so it
  can never bill an Anthropic API account. It gets no tools: everything it may use is in the
  prompt, and every map shape it asks for is computed afterwards by ``core.chat.visuals``.
* ``InboxProvider`` (assisted mode) writes the question as a JSON task in ``inbox/``; a Claude
  Code session opened by the owner answers it into ``inbox/done/``.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)

# Variables that would make the CLI bill an API account instead of the owner's subscription.
BILLING_ENV = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
)


class ProviderError(RuntimeError):
    """The provider could not produce an answer (message is shown to the owner)."""


@dataclass
class LLMRequest:
    system: str
    prompt: str
    schema: dict[str, Any]
    task_id: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResult:
    status: str  # "done" | "pending"
    data: dict[str, Any] | None = None
    method: str = ""
    model: str | None = None
    duration_s: float | None = None
    note: str | None = None


class LLMProvider(Protocol):
    """Anything that turns a request into a structured answer (or a pending task)."""

    name: str

    def available(self) -> bool: ...

    def ask(self, req: LLMRequest) -> LLMResult: ...


# ---------------------------------------------------------------------------- JSON parsing


def parse_json_answer(text: str) -> dict[str, Any]:
    """The first JSON object in a model's text answer (tolerates ``` fences and prose)."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    if start < 0:
        raise ProviderError("La respuesta de Claude no trae JSON.")
    try:
        obj, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError as exc:
        raise ProviderError(f"JSON ilegible en la respuesta de Claude: {exc}") from exc
    if not isinstance(obj, dict):
        raise ProviderError("La respuesta de Claude no es un objeto JSON.")
    return obj


# ---------------------------------------------------------------------------- Claude Code CLI


def _newest(pattern: str) -> list[Path]:
    """Files matching ``pattern``, most recently written first (the desktop app updates
    itself into a new versioned folder, so the newest copy is the one to use)."""
    return [Path(p) for p in sorted(glob.glob(pattern), key=os.path.getmtime, reverse=True)]


def find_claude_bin(configured: str = "") -> str | None:
    """Path of the ``claude`` executable: configured, on PATH, or a usual install folder.

    A configured path that no longer exists (e.g. an old versioned folder) is ignored with a
    warning and the normal search runs instead.
    """
    if configured:
        if Path(configured).is_file() or shutil.which(configured):
            return configured
        logger.warning("chat_claude_bin %r not found; searching the usual folders", configured)
    found = shutil.which("claude")
    if found:
        return found
    home = Path.home()
    cands = [home / ".local" / "bin" / "claude", home / ".claude" / "local" / "claude"]
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "")
        local = os.environ.get("LOCALAPPDATA", "")
        cands = [
            home / ".local" / "bin" / "claude.exe",
            Path(appdata) / "npm" / "claude.cmd",
            *_newest(f"{appdata}/Claude/claude-code/*/claude.exe"),
            *_newest(f"{local}/AnthropicClaude/*/claude.exe"),
            # Store (MSIX) build of the desktop app: Claude-Data/<pkg>/claude-code/<ver>/<hash>/
            *_newest(f"{local}/Claude-Data/*/claude-code/*/*/claude.exe"),
        ]
    return next((str(p) for p in cands if p.is_file()), None)


class ClaudeCodeCLI:
    """Ask the owner's local Claude Code in print mode, with no tools."""

    name = "claude_cli"

    def __init__(self, binary: str | None, model: str = "", timeout_s: int = 300) -> None:
        self.binary = binary
        self.model = model
        self.timeout_s = timeout_s

    def available(self) -> bool:
        return bool(self.binary)

    def _structured_flag_ok(self) -> bool:
        # .cmd shims go through cmd.exe, which mangles a JSON argument: use the prompt instead.
        return not (self.binary or "").lower().endswith((".cmd", ".bat"))

    def command(self, system_file: Path, schema: dict[str, Any]) -> list[str]:
        cmd = [
            self.binary or "claude",
            "-p",
            "--output-format",
            "json",
            "--tools",
            "",
            "--no-session-persistence",
            "--strict-mcp-config",
            "--system-prompt-file",
            str(system_file),
        ]
        if self._structured_flag_ok():
            cmd += ["--json-schema", json.dumps(schema, separators=(",", ":"))]
        if self.model:
            cmd += ["--model", self.model]
        return cmd

    def ask(self, req: LLMRequest) -> LLMResult:
        if not self.binary:
            raise ProviderError("No se encontró Claude Code (comando 'claude') en este equipo.")
        env = {k: v for k, v in os.environ.items() if k not in BILLING_ENV}
        prompt = req.prompt
        if not self._structured_flag_ok():
            prompt += "\n\nReply with ONE JSON object that matches this JSON Schema:\n"
            prompt += json.dumps(req.schema, ensure_ascii=False)
        with tempfile.TemporaryDirectory(prefix="sig_chat_") as tmp:
            sysf = Path(tmp) / "system.md"
            sysf.write_text(req.system, encoding="utf-8")
            try:
                proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
                    self.command(sysf, req.schema),
                    input=prompt,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=tmp,  # empty folder: no project CLAUDE.md or files are read
                    env=env,
                    timeout=self.timeout_s,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise ProviderError(
                    f"Claude tardó más de {self.timeout_s} s. Intente una pregunta más corta."
                ) from exc
            except OSError as exc:
                raise ProviderError(f"No se pudo ejecutar Claude Code: {exc}") from exc
        return self._parse(proc.stdout, proc.stderr, proc.returncode)

    def _parse(self, stdout: str, stderr: str, code: int) -> LLMResult:
        try:
            env = json.loads(stdout)
        except json.JSONDecodeError:
            tail = (stderr or stdout or "").strip()[-400:]
            raise ProviderError(f"Claude Code falló (código {code}): {tail}") from None
        if env.get("is_error"):
            if "not logged in" in str(env.get("result")).lower():
                raise ProviderError(
                    "Claude Code no tiene sesión iniciada en este equipo. Haga doble clic una "
                    "vez en scripts\\windows\\claude_login.cmd (carpeta del proyecto) e ingrese "
                    "con su cuenta de Claude."
                )
            raise ProviderError(f"Claude Code devolvió un error: {str(env.get('result'))[:400]}")
        data = env.get("structured_output")
        if not isinstance(data, dict):
            data = parse_json_answer(str(env.get("result") or ""))
        models = list((env.get("modelUsage") or {}).keys())
        return LLMResult(
            status="done",
            data=data,
            method="Claude Code local (suscripción del propietario, sin API de pago)",
            model=models[0] if models else (self.model or None),
            duration_s=round((env.get("duration_ms") or 0) / 1000, 1),
        )


# ---------------------------------------------------------------------------- assisted mode


class InboxProvider:
    """Write the request as an inbox task; the owner's Claude Code session answers it."""

    name = "inbox"

    def __init__(self, inbox: Path) -> None:
        self.inbox = inbox

    def available(self) -> bool:
        return True

    def paths(self, task_id: str) -> tuple[Path, Path]:
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", task_id)[:120]
        return self.inbox / f"chat_{safe}.json", self.inbox / "done" / f"chat_{safe}.json"

    def ask(self, req: LLMRequest) -> LLMResult:
        task_path, done_path = self.paths(req.task_id)
        task = {
            "task": "project_chat",
            "task_id": req.task_id,
            **req.meta,
            "instructions": (
                "Answer the owner's question about this project evaluation following the "
                "'system' guide. Write ONLY one JSON object matching 'output_schema' to: "
                f"{done_path.as_posix()}"
            ),
            "system": req.system,
            "output_schema": req.schema,
            "prompt": req.prompt,
        }
        self.inbox.mkdir(parents=True, exist_ok=True)
        task_path.write_text(json.dumps(task, ensure_ascii=False, indent=1), encoding="utf-8")
        return LLMResult(
            status="pending",
            method="modo asistido (inbox/)",
            note=(
                "Pregunta guardada en inbox/. Abra Claude Code en la carpeta del proyecto y "
                "escriba: 'procesa las tareas de inbox'. La respuesta aparecerá aquí sola."
            ),
        )

    def poll(self, task_id: str) -> dict[str, Any] | None:
        """The answer written by Claude for ``task_id``, if any."""
        _, done = self.paths(task_id)
        if not done.is_file():
            return None
        return parse_json_answer(done.read_text(encoding="utf-8"))


def get_provider(
    kind: str, inbox: Path, claude_bin: str = "", model: str = "", timeout_s: int = 300
) -> LLMProvider | None:
    """``auto`` = local Claude Code when installed, else assisted mode. ``off`` = None."""
    if kind == "off":
        return None
    if kind == "inbox":
        return InboxProvider(inbox)
    cli = ClaudeCodeCLI(find_claude_bin(claude_bin), model, timeout_s)
    if kind == "claude_cli" or cli.available():
        return cli
    return InboxProvider(inbox)


# ---------------------------------------------------------------------------- command line


def main(argv: list[str] | None = None) -> int:
    """``python -m core.chat.provider --which|--status|--login``: locate or sign in the CLI."""
    import argparse

    from core.config import get_settings

    ap = argparse.ArgumentParser(description="Locate the Claude Code CLI used by the chat.")
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--which", action="store_true", help="print the claude executable path")
    grp.add_argument("--status", action="store_true", help="run 'claude auth status'")
    grp.add_argument("--login", action="store_true", help="run 'claude auth login', then status")
    args = ap.parse_args(argv)
    binary = find_claude_bin(get_settings().chat_claude_bin)
    if not binary:
        print("Claude Code (claude.exe) not found on this computer.", file=sys.stderr)
        return 1
    if args.which:
        print(binary)
        return 0
    env = {k: v for k, v in os.environ.items() if k not in BILLING_ENV}
    print(f"Claude Code: {binary}", flush=True)
    if args.login:
        code = subprocess.call([binary, "auth", "login"], env=env)  # noqa: S603 - fixed argv
        if code:
            return code
    return subprocess.call([binary, "auth", "status"], env=env)  # noqa: S603 - fixed argv


if __name__ == "__main__":
    sys.exit(main())
