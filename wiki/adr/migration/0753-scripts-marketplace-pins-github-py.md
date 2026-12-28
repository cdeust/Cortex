# ADR-0753: scripts/marketplace_pins_github.py implementation decisions

Status: accepted; preserved from the existing implementation during issue #514.

Records here that describe `PENDING_PINS`, or a notice for the pin of another plugin, are superseded by ADR-1147; the others stand.

These are historical implementation records, not new algorithm or threshold choices.
Source: `scripts/marketplace_pins_github.py`; original SHA-256 `ecf8f6f6113a5c1e9a22d1452c1307e7e8a18f3b7a271211700ebf3a232a222f`.

## Original docstring, lines 1–11

````text
"""GitHub-source pin checks for the marketplace pin-staleness gate.

Split out of check_marketplace_pins.py (issue: that file crossed the
300-line §4.1 cap once REGISTRY_VERSION_STALE was added). Covers pins
shaped ``{"source": "github", "repo": ..., "version": ..., "sha": ...}``:
does a release matching the pinned version exist at all
(PIN_VERSION_UNPUBLISHED), is it the latest one (PIN_BEHIND_RELEASE), and
is the optional pinned ``sha`` reachable from the repo's default branch
(PIN_SHA_UNREACHABLE). See check_marketplace_pins.py's module docstring
for the full failure-class catalogue and the incidents each one closes.
"""
````

## Original comment, lines 28–34

````text
# Same contract as PENDING_REGISTRY (marketplace_pins_registry.py): an
# entry here degrades a real PIN_VERSION_UNPUBLISHED finding to a named
# NOTICE while a committed, tracked fix is in flight — never a
# placeholder, never silent. Empty here because the one entry this gate
# needed (cdeust/cortex-viz#130) resolved within the same change that
# introduced the mechanism — merged, tagged v3.1.0, published to PyPI,
# verified 2026-08-10.
````

## Original docstring, lines 39–46

````text
"""Raw tag_name of every published release (<=100); None if repo has none (404).

    The full list, not just "latest": PIN_VERSION_UNPUBLISHED needs to test
    set-membership (does a tag matching the pin exist AT ALL), which a
    latest-only fetch cannot answer — a pin can be simultaneously "not the
    latest" AND "not published either", and only the full list tells them
    apart from "published but superseded".
    """
````

## Original comment, lines 61–69

````text
# source: GitHub REST "Compare two commits" — `status` is exactly one of
# ahead / behind / identical / diverged.
# https://docs.github.com/rest/commits/commits#compare-two-commits
#
# compare/BASE...HEAD describes HEAD relative to BASE. With BASE = the default
# branch, `identical` means the pin IS the branch tip and `behind` means it is
# an ancestor of it — both reachable. `ahead` and `diverged` mean the pin
# carries commits the branch does not: an unmerged PR head, which stops being
# reachable the moment that PR is squash-merged.
````

## Original comment, lines 71–71

````text
# source: git's default core.abbrev floor for readable logs
````

## Original docstring, lines 142–145

````text
"""The PIN_VERSION_UNPUBLISHED branch of `check_github_pin`, split out to
    keep the caller under the §4.2 method-size cap. `pending` degrades this
    to a named NOTICE for a release genuinely in flight — never silence.
    """
````

