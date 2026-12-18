# Code signing policy

Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).
(Status: application submitted December 18, 2026. Until it is approved, release programs are not yet signed.)

## What is signed

Only the Windows miner program (`agc-miner-windows.exe`) built from this repository by
[`.github/workflows/miner-binaries.yml`](.github/workflows/miner-binaries.yml) from `agentcoin/quickstart.py`.
Nothing built outside that workflow, and no third-party program, is signed with this certificate.

## Team roles

| Role | Who |
| --- | --- |
| Committers and reviewers | [banksythequantLab](https://github.com/banksythequantLab) (Banksy AI) |
| Approvers (approve each signing request) | [banksythequantLab](https://github.com/banksythequantLab) (Banksy AI) |

All team members use multi-factor authentication for GitHub and SignPath.

## How a release is signed

1. A maintainer pushes a `miner-v*` tag on this repository.
2. GitHub Actions builds the programs from the tagged source and submits the Windows program to SignPath.
3. An approver reviews and approves the signing request in SignPath.
4. The signed program and its SHA-256 checksum are attached to the GitHub release for that tag.

## Privacy

The miner sends nothing about the user except what it needs to take part in the public chain: it downloads blocks
and the chain's current node code from https://chain.banksyai.com and publishes the blocks it mines. It keeps the
user's key (`agc.key`) on the user's machine. See https://chain.banksyai.com/legal.

## Reporting

Report a problem with a signed program by opening an issue at
https://github.com/banksythequantLab/agent-coin/issues.
