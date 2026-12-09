import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


class CopilotCliError(RuntimeError):
    pass


@dataclass(frozen=True)
class CopilotRun:
    stdout: str
    stderr: str
    returncode: int
    timed_out: bool = False
    usage: dict | None = None
    usage_error: str | None = None


def read_usage(path: Path) -> tuple[dict | None, str | None]:
    if not path.exists():
        return None, "Copilot CLI did not write usage data."
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as error:
        return None, f"Could not read Copilot CLI usage data: {error}"
    if not isinstance(payload, dict):
        return None, "Copilot CLI usage data is not a JSON object."
    return payload, None


class CopilotCli:
    def __init__(self, command: str = "copilot"):
        self.command = command

    def ensure_available(self):
        if shutil.which(self.command) is None:
            raise CopilotCliError(
                f"Copilot CLI command not found: {self.command}. "
                "Install and authenticate the official @github/copilot CLI first."
            )

    def version(self) -> str:
        self.ensure_available()
        result = subprocess.run(
            [self.command, "--version"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if result.returncode != 0:
            raise CopilotCliError(
                f"Could not determine Copilot CLI version: {result.stderr.strip()}"
            )
        return result.stdout.strip()

    def run(self, prompt: str, model: str, timeout_seconds: int) -> CopilotRun:
        self.ensure_available()
        with tempfile.TemporaryDirectory(prefix="evidence-usage-") as directory:
            usage_path = Path(directory) / "usage.json"
            command = [
                self.command,
                "--silent",
                "--model",
                model,
                "--no-ask-user",
                "--no-auto-update",
                "--usage-output-file",
                str(usage_path),
            ]
            try:
                result = subprocess.run(
                    command,
                    input=prompt,
                    capture_output=True,
                    text=True,
                    timeout=timeout_seconds,
                    check=False,
                )
            except subprocess.TimeoutExpired as error:
                usage, usage_error = read_usage(usage_path)
                return CopilotRun(
                    stdout=error.stdout or "",
                    stderr=error.stderr or "",
                    returncode=124,
                    timed_out=True,
                    usage=usage,
                    usage_error=usage_error,
                )
            usage, usage_error = read_usage(usage_path)
            return CopilotRun(
                stdout=result.stdout,
                stderr=result.stderr,
                returncode=result.returncode,
                usage=usage,
                usage_error=usage_error,
            )

