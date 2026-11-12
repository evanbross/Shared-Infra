# =============================================================================
# Copyright (c) 2026 ZombieTech LLC. All rights reserved.
#
# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# See LICENSE in the project root for the full terms.
#
# Licensing inquiries: license@zombietech.biz
# =============================================================================

"""Shared local-dev helpers for the apps behind the ../infra dev stack.

- caddy_registry: register/deregister routes with the shared dev Caddy.
- devrun: helpers for dev-runner scripts (ports, child processes, .env, npm).

Installed into each app as an editable uv path dependency in its `dev` group,
so it is never part of a production image or a shipped installer:

    [dependency-groups]
    dev = ["zt-devkit"]

    [tool.uv.sources]
    zt-devkit = { path = "../infra/devkit", editable = true }
"""
