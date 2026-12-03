# Seccomp profiles

`docker-default.json` is Docker's default seccomp profile, copied verbatim from
`github.com/moby/profiles`, tag `seccomp/v0.1.0`, file `seccomp/default.json` (Apache-2.0),
SHA-256 `01536f1d1df938ae611eba20d6349e0de7a99b6ecdee1549427a0b01b8301e28`. It is the
version used by the server's Docker 29.1.3 (`moby/moby` `docker-v29.1.3` `go.mod`).

It is used only by the E1 L1 condition "ASLR off" (`src/eda_repro/process_state.py`): the
condition runs with this profile plus one rule allowing `personality(ADDR_NO_RANDOMIZE)`, so
that ASLR can be disabled inside the container while every other syscall filter stays the
default. Regular runs use Docker's built-in default profile and never this file.
