"""Process-state conditions of E1 level L1: ASLR, environment size (and, via plain environment
variables, PYTHONHASHSEED and the locale).

ASLR off: Docker's default seccomp profile only allows a few `personality()` values, not
ADDR_NO_RANDOMIZE, so `setarch -R` fails inside the container (and the LibreLane image has no
`setarch`). The condition therefore runs with Docker's default profile plus one rule allowing
`personality(ADDR_NO_RANDOMIZE)`, and prefixes the command with a small Python wrapper (Python
is in both images) that sets the persona and execs the flow; the persona is inherited by every
child process. Every other syscall filter is unchanged.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ADDR_NO_RANDOMIZE = 0x0040000
DEFAULT_SECCOMP = (
    Path(__file__).resolve().parents[2] / "configs" / "seccomp" / "docker-default.json"
)
PADDING_VARIABLE = "EDA_REPRO_ENV_PADDING"

_WRAPPER = (
    "import ctypes, os, sys\n"
    "libc = ctypes.CDLL(None, use_errno=True)\n"
    f"if libc.personality({ADDR_NO_RANDOMIZE}) == -1:\n"
    "    sys.exit('eda-repro: personality(ADDR_NO_RANDOMIZE) failed: '"
    " + os.strerror(ctypes.get_errno()))\n"
    "with open('/proc/self/personality') as f:\n"
    "    print('eda-repro: personality', f.read().strip(), file=sys.stderr, flush=True)\n"
    "os.execvp(sys.argv[1], sys.argv[1:])\n"
)


class ProcessStateError(ValueError):
    pass


@dataclass(frozen=True)
class ProcessState:
    aslr: bool = True
    env_padding: int = 0  # bytes added to the environment by one dummy variable

    def __post_init__(self):
        if self.env_padding < 0:
            raise ProcessStateError("env_padding must be >= 0")

    @property
    def is_default(self) -> bool:
        return self.aslr and not self.env_padding

    def command(self, command: list[str]) -> list[str]:
        return command if self.aslr else ["python3", "-c", _WRAPPER, *command]

    def env(self) -> dict[str, str]:
        return {PADDING_VARIABLE: "x" * self.env_padding} if self.env_padding else {}

    def security_opts(self, out_dir: Path) -> list[str]:
        """Docker `--security-opt` values; writes the seccomp profile into the run directory."""
        if self.aslr:
            return []
        path = out_dir / "seccomp-aslr-off.json"
        path.write_text(json.dumps(aslr_off_profile(), indent=1))
        return [f"seccomp={path.resolve()}"]

    def to_dict(self) -> dict[str, Any]:
        record: dict[str, Any] = {"aslr": self.aslr, "env_padding": self.env_padding}
        if not self.aslr:
            record["seccomp"] = "docker default (moby/profiles seccomp/v0.1.0) + ADDR_NO_RANDOMIZE"
            record["seccomp_default_sha256"] = hashlib.sha256(
                DEFAULT_SECCOMP.read_bytes()
            ).hexdigest()
        return record


def aslr_off_profile(default: Path = DEFAULT_SECCOMP) -> dict[str, Any]:
    """Docker's default profile plus one rule allowing personality(ADDR_NO_RANDOMIZE)."""
    profile = copy.deepcopy(json.loads(default.read_text()))
    profile["syscalls"].append(
        {
            "names": ["personality"],
            "action": "SCMP_ACT_ALLOW",
            "args": [{"index": 0, "value": ADDR_NO_RANDOMIZE, "op": "SCMP_CMP_EQ"}],
        }
    )
    return profile
