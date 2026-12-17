# skills/new-product-backlog/scripts/factory_stages.py
"""The front half's stages and jobs: the registries the tick runs from, which
of them are switched on, and the run settings they share. Pure stdlib.

The registries are empty in this release's engine work; the prioritise job
and the groom and triage handlers are added here by later tasks. This module
must not import factory.py: factory.py imports it.
"""
from __future__ import annotations

FRONT_HALF_TOOLS = "Read,Grep,Glob"     # every front-half run is read-only
RUN_SETTINGS = ("model", "maxTurns", "maxBudgetUsd", "timeoutSeconds")

STAGES: dict = {}
"""Stage name -> handler, as factory.STAGES describes it (spec, validate,
next, and the optional result, input and shortcut)."""

JOBS: dict = {}
"""Job name -> job, as factory_jobs describes it (due, spec, input,
validate, finish, and the optional result)."""


def switched_on(cfg: dict, registry: dict) -> dict:
    """The entries of `registry` whose mode in cfg["stages"] is not off. A
    name with no entry there (a test's handler, a later sub-project's stage)
    is always on."""
    modes = cfg.get("stages") or {}
    return {name: entry for name, entry in registry.items()
            if (modes.get(name) or {}).get("mode", "on") != "off"}


def stage_spec(cfg: dict, name: str, prompt: str, **extra) -> dict:
    """The run for stage or job `name`: its model and limits from
    cfg["stages"][name], read-only tools and no skills, plus `extra`
    (jsonSchema, say). `extra` may not name tools or noSkills: a front-half
    run never gets more than reading."""
    fixed = {"tools", "noSkills"} & set(extra)
    if fixed:
        raise ValueError("a front-half run may not change " + ", ".join(sorted(fixed)))
    settings = cfg["stages"][name]
    spec = {"prompt": prompt}
    spec.update({key: settings[key] for key in RUN_SETTINGS})
    spec.update(extra)
    spec.update(tools=FRONT_HALF_TOOLS, noSkills=True)
    return spec
