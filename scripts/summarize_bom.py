#!/usr/bin/env python3
"""Print a markdown summary of a CycloneDX BOM: component counts per purl
type and the gaps that usually make a BOM less useful (no purl, no version).

Usage: summarize_bom.py <bom.json>
"""

import collections
import json
import sys


def purl_type(component):
    purl = component.get("purl") or ""
    if not purl.startswith("pkg:"):
        return "(no purl)"
    return purl[4:].split("/", 1)[0].split("@", 1)[0]


def main():
    with open(sys.argv[1], encoding="utf-8") as f:
        bom = json.load(f)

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


if __name__ == "__main__":
    main()
