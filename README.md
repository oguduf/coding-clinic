# Code Clinic Problem 17: SSH Key Rotation with Ansible

## Overview

This code-only lab builds a reusable Ansible role for staged SSH host-key rotation and managed-user `authorized_keys` rotation across Linux servers. It includes protected target-side backups, out-of-band fingerprint approval, strict SSH validation, controller-side inventory output, local owner reports, offline tests, and CI.

**No real servers were contacted, no SSH keys or accounts were changed, no SSH service was reloaded, and no email was sent.** Live rotation is disabled by default.

## Problem statement

> Create an Ansible role that rotates SSH host keys and authorized_keys across a fleet, updates a central key inventory, and notifies server owners.

Manual fleet rotation is slow and risks lockout. Automation must preserve access, verify each change, and stop safely after failure.

## Architecture

```mermaid
flowchart LR
  I[Sample inventory] --> P[Local preflight]
  P --> R[Reusable role, serial one]
  R --> B[Protected target backups]
  B --> S[Stage replacement host keys]
  S --> A[Out-of-band fingerprint approval]
  A --> U[Add new user keys]
  U --> H[Validate sshd and activate host keys]
  H --> V[Independent SSH test with strict known_hosts]
  V --> X[Retire explicitly selected old keys]
  X --> C[Controller JSON inventory and local reports]
```

## Structure

```text
.github/workflows/ci.yml
README.md
ansible-ssh-key-rotation/
├── ansible.cfg
├── inventory/hosts.yml
├── inventory/group_vars/all.yml
├── roles/ssh_rotation/{defaults,tasks,handlers}/
├── templates/{key-inventory.json.j2,notification.txt.j2}
├── examples/key-inventory.example.json
├── tests/test_rotation.py
├── rotate-ssh.yml
├── requirements.txt
└── requirements.yml
```

There is one root README and one repository-level workflow.

## Prerequisites and setup

Use Python 3.12 and a supported Linux Ansible control node. Use WSL on Windows. From the repository root:

```bash
cd ansible-ssh-key-rotation
python -m pip install -r requirements.txt
ansible-galaxy collection install -r requirements.yml
```

The inventory uses RFC 5737 documentation IPs (`192.0.2.0/24`); they are examples, not reachable hosts.

## Safe validation and usage

```bash
cd ansible-ssh-key-rotation
yamllint -c .yamllint . ../.github/workflows/ci.yml
ansible-lint
ansible-playbook -i inventory/hosts.yml rotate-ssh.yml --syntax-check
python -m unittest discover -s tests -v
```

Syntax checking does not execute rotation. A normal run with checked-in defaults is a local simulation: `ssh_rotation_enabled: false`, `ssh_rotation_dry_run: true`, no remote fact gathering, and no role execution. Do not enable live mode in this lab.

## Configuration and rotation workflow

The sample inventory defines synthetic hosts and owners. Variables provide a synthetic public key and safe defaults. A real operation needs a unique rotation ID, valid replacement public keys, an externally managed validation identity, a strict `known_hosts` file, explicit recovery access, and approved host fingerprints. Keep private keys in a vault or protected secret store; never commit or log them.

Host keys authenticate the server to SSH clients. User keys in `authorized_keys` authorize users on the server. The role reads effective host-key paths from `sshd -T`, backs up SSH configuration and key files on the target, and stages keys matching the configured RSA, ECDSA, or Ed25519 path. It then waits for independent fingerprint review and client trust-store updates. It never disables host-key verification or calls `ssh-keyscan`.

After approval, the role adds replacement user keys as one batch with `exclusive: false`, preserving unrelated entries. It validates `sshd -t`, activates the staged host keys, reloads the OS-specific service, and tests access with `StrictHostKeyChecking=yes` and the explicit known-hosts file. It removes only explicitly listed retired keys after access passes, then validates access again.

## Backups, rollback, and idempotency

Backups remain on each target under `/var/backups/ssh-key-rotation/<rotation-id>` with root-only permissions. Private host keys are never copied to the controller. On a role failure after backups complete, rescue tasks attempt to restore SSH configuration, host keys, and the original `authorized_keys`, validate configuration, and reload SSH. The fleet runs one server at a time and stops after a failure. Recovery still requires an independent access path. Static tests do not prove live rollback; validate in disposable VMs for each supported OS before production.

Completion markers are written only after validations and bind the rotation ID to a configuration digest. Reusing a completed ID with changed settings fails. Staged key generation and backup creation are guarded against unnecessary repeat work; authorized-key additions are idempotent.

## Inventory and owner reports

`ansible-ssh-key-rotation/examples/key-inventory.example.json` shows hostname, owner, rotation ID, public fingerprints, status, and timestamp. The controller template preserves records for non-target hosts and writes one record per target. Owner notifications are rendered as local text under ignored `reports/`; SMTP is not configured. Statuses distinguish simulated, pending, success, skipped, and failed rotations.

## Security and production considerations

- Use least privilege; elevate only operations requiring root access.
- Protect backup/state directories and set production encryption and retention controls.
- Verify fingerprints through an independent trusted channel before updating client trust.
- Coordinate a maintenance window, owners, monitoring, and serial rollout.
- Validate service names, OpenSSH paths, FIPS policy, SELinux, and rollback on each supported distribution.
- Inventory automation dependencies before retiring keys. Keep an independent console/recovery route.
- CI uses `contents: read`, has no SSH credentials, and never runs live rotation.

## Limitations

Offline tests validate YAML structure, sequencing contracts, and template output. They do not prove connectivity, daemon behavior, or real rollback. Production adoption requires disposable-host integration tests and operational security review.