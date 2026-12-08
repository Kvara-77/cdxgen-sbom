#!/usr/bin/env python3
"""Merge the source SBOMs of several cdxgen runs into the first one.

cdxgen only scans some ecosystems when they are the sole type of a run (see
run_cdxgen.sh), so a repository mixing them gets one SBOM per run. Each run is
given the same project name and version, hence the same root bom-ref: the
merged SBOM keeps the metadata of the first one, the union of the components
(first one wins on a bom-ref seen twice) and of the dependency edges.

Usage: merge_boms.py <output.json> <bom.json> [<bom.json>...]
"""

import json
import sys


def ref_of(component):
    return component.get("bom-ref") or component.get("purl")


def merge_components(target, extra):
    seen = {ref_of(c) for c in target}
    for component in extra:
        ref = ref_of(component)
        if ref and ref in seen:
            continue
        seen.add(ref)
        target.append(component)


def main():
    output, first, *others = sys.argv[1:]
    with open(first, encoding="utf-8") as f:
        bom = json.load(f)
    components = bom.setdefault("components", [])
    deps = {d["ref"]: d for d in bom.get("dependencies", [])}
    root = bom.get("metadata", {}).get("component")

    for path in others:
        with open(path, encoding="utf-8") as f:
            other = json.load(f)
        merge_components(components, other.get("components", []))
        other_root = other.get("metadata", {}).get("component") or {}
        if root is not None and other_root.get("components"):
            merge_components(root.setdefault("components", []), other_root["components"])
        # The direct dependencies of the other root become the merged root's.
        other_root_ref = other_root.get("bom-ref")
        root_ref = (root or {}).get("bom-ref")
        for dep in other.get("dependencies", []):
            if root_ref and dep["ref"] == other_root_ref:
                dep = {**dep, "ref": root_ref}
            if dep["ref"] not in deps:
                deps[dep["ref"]] = dep
                continue
            known = deps[dep["ref"]].setdefault("dependsOn", [])
            known.extend(d for d in dep.get("dependsOn", []) if d not in known)

    bom["dependencies"] = list(deps.values())
    with open(output, "w", encoding="utf-8") as f:
        json.dump(bom, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
