# =============================================================================
# Copyright (c) 2026 ZombieTech LLC. All rights reserved.
#
# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# See LICENSE in the project root for the full terms.
#
# Licensing inquiries: license@zombietech.biz
# =============================================================================
# ai: claude-opus-5-5 | 2026-11-19

"""Shared code for ZombieTech apps, kept in one place so a fix reaches every app.

- caddy_registry: register/deregister routes with a Caddy admin API.
- devrun: helpers for dev-runner scripts (ports, child processes, .env, npm).
- smtp: send plain-text email through an SMTP relay.

Installed into each app as a uv path dependency. Apps whose production build can
reach ../infra (local runs, a Docker build given `--build-context
zt-common=../infra/zt-common`) list it as a normal runtime dependency:

    [project]
    dependencies = ["zt-common"]

    [tool.uv.sources]
    zt-common = { path = "../infra/zt-common", editable = true }

An app shipped somewhere ../infra can't be (e.g. an installer built from a
`--no-dev` requirements export) keeps it in its `dev` group instead.
"""
