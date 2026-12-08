#!/usr/bin/env python3
"""Turn the SBOM cdxgen writes for one container image into a SBOM *of* that
image.

cdxgen scans the image through a one-line Dockerfile, so its BOM describes
that Dockerfile: no metadata.component, a container entry without a purl when
the reference holds a digest, the temporary Dockerfile as source, an empty
dependency graph. This script:

- moves the image into metadata.component, with an OCI purl (digest as the
  version when the reference has one) and the files that reference it;
- gives every component a bom-ref;
- makes the image depend on every component (cdxgen does not resolve the
  dependencies between OS packages, so the graph has one level);
- drops the file and cryptographic-asset entries (unpackaged files,
  certificates of the trust store), several thousand per image, unless
  --keep-files is given.

Usage: finalize_image_bom.py <bom.json> <image> [--source FILE]... [--digest sha256:...]
                             [--keep-files]

--digest gives the digest of an image referenced by tag only (RepoDigests of
`docker image inspect`). The purl only carries a repository_url when the
reference names its registry: a short name such as shide-opensearch:3.8.0 may
just as well be an image built by the workflow as one of Docker Hub.
"""

import argparse
import json
import sys
from urllib.parse import quote

DROPPED_TYPES = {"file", "cryptographic-asset"}


def parse_reference(image):
    """Split an image reference into registry, repository, tag and digest."""
    rest, _, digest = image.partition("@")
    tag = ""
    last_slash = rest.rfind("/")
    colon = rest.rfind(":")
    if colon > last_slash:
        rest, tag = rest[:colon], rest[colon + 1:]
    first, sep, remainder = rest.partition("/")
    if sep and ("." in first or ":" in first or first == "localhost"):
        registry, repository = first, remainder
    else:
        registry, repository = "", rest
    return registry, repository, tag, digest


def oci_purl(registry, repository, tag, digest):
    name = repository.rsplit("/", 1)[-1]
    version = digest or tag or "latest"
    qualifiers = {}
    if registry:
        qualifiers["repository_url"] = f"{registry}/{repository}"
    if tag:
        qualifiers["tag"] = tag
    # Escaping as the purl parser of cdxgen wants it: ":" stays literal (the
    # digest), "/" is escaped inside a qualifier value (repository_url).
    purl = f"pkg:oci/{quote(name, safe='')}@{quote(version, safe=':')}"
    if qualifiers:
        purl += "?" + "&".join(f"{k}={quote(v, safe=':')}" for k, v in sorted(qualifiers.items()))
    return purl


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bom")
    parser.add_argument("image")
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument("--digest", default="")
    parser.add_argument("--keep-files", action="store_true")
    args = parser.parse_args()

    with open(args.bom, encoding="utf-8") as f:
        bom = json.load(f)

    registry, repository, tag, digest = parse_reference(args.image)
    digest = digest or args.digest
    purl = oci_purl(registry, repository, tag, digest)
    group, _, name = repository.rpartition("/")

    root = {
        "type": "container",
        "bom-ref": purl,
        "group": group,
        "name": name,
        "version": tag or digest or "latest",
        "purl": purl,
        "properties": [{"name": "oci:SrcImage", "value": args.image}]
        + [{"name": "internal:SrcFile", "value": s} for s in args.source],
    }
    if digest.startswith("sha256:"):
        root["hashes"] = [{"alg": "SHA-256", "content": digest.split(":", 1)[1]}]

    components = []
    dropped = set()
    files_dropped = 0
    for component in bom.get("components", []):
        # cdxgen's own entry for the image, read from the temporary Dockerfile.
        is_image = component.get("type") == "container"
        is_file = not args.keep_files and component.get("type") in DROPPED_TYPES
        if is_image or is_file:
            files_dropped += is_file
            if component.get("bom-ref"):
                dropped.add(component["bom-ref"])
            continue
        components.append(component)

    refs = {purl}
    for component in components:
        ref = component.get("bom-ref") or component.get("purl")
        if not ref or ref in refs:
            base = ref or "urn:cdxgen-sbom:{}:{}@{}".format(
                component.get("type", "component"), component.get("name", ""),
                component.get("version", ""))
            ref, n = base, 2
            while ref in refs:
                ref, n = f"{base}#{n}", n + 1
        component["bom-ref"] = ref
        refs.add(ref)

    dependencies = []
    for dep in bom.get("dependencies", []):
        if dep.get("ref") in dropped or dep.get("ref") not in refs:
            continue
        depends_on = [d for d in dep.get("dependsOn", []) if d in refs]
        dependencies.append({**dep, "dependsOn": depends_on} if "dependsOn" in dep else dep)
    dependencies = [d for d in dependencies if d.get("ref") != purl]
    dependencies.insert(0, {"ref": purl, "dependsOn": sorted(refs - {purl})})

    metadata = bom.setdefault("metadata", {})
    metadata["component"] = root
    # The image is a built artifact, not the Dockerfile read before a build.
    metadata["lifecycles"] = [{"phase": "post-build"}]
    bom["components"] = components
    bom["dependencies"] = dependencies

    with open(args.bom, "w", encoding="utf-8") as f:
        json.dump(bom, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"{args.image}: {len(components)} components"
          + ("" if args.keep_files else f", {files_dropped} file/certificate entries dropped"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
