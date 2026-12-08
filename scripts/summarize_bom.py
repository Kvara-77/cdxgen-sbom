#!/usr/bin/env python3
"""Print a markdown summary of a CycloneDX BOM: component counts per purl
type and the gaps that usually make a BOM less useful (no purl, no version).
Given several BOMs (one per container image), print one row per BOM instead.

Usage: summarize_bom.py <bom.json> [<bom.json>...]
"""

import collections
import json
import os
import sys

MAX_TYPES = 4


def purl_type(component):
    purl = component.get("purl") or ""
    if not purl.startswith("pkg:"):
        return "(no purl)"
    return purl[4:].split("/", 1)[0].split("@", 1)[0]


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def summarize_one(bom):
    components = bom.get("components", [])
    by_type = collections.Counter(purl_type(c) for c in components)
    no_version = sum(1 for c in components if not c.get("version"))
    dependencies = bom.get("dependencies", [])
    edges = sum(len(d.get("dependsOn", [])) for d in dependencies)
    tools = bom.get("metadata", {}).get("tools", {})
    tool_list = tools.get("components", []) if isinstance(tools, dict) else tools
    generator = ", ".join(f"{t.get('name')} {t.get('version')}" for t in tool_list) or "?"

    print(f"**Format:** {bom.get('bomFormat')} {bom.get('specVersion')} · **Generator:** {generator}\n")
    print("| purl type | Components |")
    print("|---|---|")
    for name, count in sorted(by_type.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"| `{name}` | {count} |")
    print(f"| **Total** | **{len(components)}** |\n")
    print(f"- Components without a version: {no_version}")
    print(f"- Dependency graph: {len(dependencies)} entries, {edges} edges")


def summarize_many(paths):
    print("| SBOM | Components | Main purl types |")
    print("|---|---|---|")
    for path in paths:
        components = load(path).get("components", [])
        by_type = collections.Counter(purl_type(c) for c in components)
        main = ", ".join(f"`{name}` {count}" for name, count in
                         sorted(by_type.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_TYPES])
        print(f"| `{os.path.basename(path)}` | {len(components)} | {main} |")
    print()


def main():
    paths = sys.argv[1:]
    if len(paths) == 1:
        summarize_one(load(paths[0]))
    else:
        summarize_many(paths)


if __name__ == "__main__":
    main()
