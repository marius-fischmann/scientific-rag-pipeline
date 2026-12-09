import shutil
import subprocess
from dataclasses import dataclass


class CopilotCliError(RuntimeError):
    pass


@dataclass(frozen=True)
class CopilotRun:
    stdout: str
    stderr: str
    returncode: int
    timed_out: bool = False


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
        try:
            result = subprocess.run(
                [
                    self.command,
                    "--silent",
                    "--model",
                    model,
                    "--no-ask-user",
                    "--no-auto-update",
                ],
                input=prompt,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            return CopilotRun(
                stdout=error.stdout or "",
                stderr=error.stderr or "",
                returncode=124,
                timed_out=True,
            )
        return CopilotRun(
            stdout=result.stdout,
            stderr=result.stderr,
            returncode=result.returncode,
        )

