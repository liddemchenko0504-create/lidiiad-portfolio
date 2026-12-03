"""Check registry.

A page check:   @check("name")            def fn(page: PageData, params: dict, ctx: Context) -> Result
A site check:   @check("name", site=True) def fn(params: dict, ctx: Context) -> Result

Page checks only run on pages that loaded (HTTP < 400, allowed by robots.txt); other pages get "na".
Pass handles_errors=True for a check that should also judge pages that failed to load (R02).

Return gate.models.PASS/WARN/FAIL/NA(evidence). Evidence is one human-readable line.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

REGISTRY: dict[str, "CheckFn"] = {}


@dataclass(frozen=True)
class CheckFn:
    name: str
    fn: Callable
    site: bool
    handles_errors: bool = False


def check(name: str, site: bool = False, handles_errors: bool = False):
    def deco(fn):
        if name in REGISTRY:
            raise ValueError(f"check '{name}' registered twice")
        REGISTRY[name] = CheckFn(name, fn, site, handles_errors)
        return fn
    return deco


# Importing the modules registers their checks.
from gate.checks import page, site  # noqa: E402,F401
