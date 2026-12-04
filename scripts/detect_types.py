#!/usr/bin/env python3
"""Detect the cdxgen project types present in a source directory.

The mapping below follows https://cdxgen.github.io/cdxgen/#/PROJECT_TYPES
(docs/PROJECT_TYPES.md in CycloneDX/cdxgen). Only types that are driven by
files in a source tree are listed: host scans (os, hbom, agentic...), caches
and live installations are out of scope.

Usage: detect_types.py <scan-dir> [--container-images true|false]

Writes `types` (space separated source types), `containers` ("true" when
container files were found and container scanning is enabled) and `report`
(markdown file path) to $GITHUB_OUTPUT when it is set, and always prints a
readable report.
Standard library only, so it runs on any runner with Python 3.9+.
"""

import argparse
import fnmatch
import json
import os
import sys
import tempfile

# cdxgen type -> (label, patterns). A pattern without "/" matches the file
# name, a pattern with "/" matches the path relative to the scan directory.
TYPES = {
    "js": ("Node.js", ["package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock",
                       "bun.lock", "deno.lock", "package.json", "bower.json", "rush.json"]),
    "python": ("Python", ["requirements*.txt", "pyproject.toml", "setup.py", "Pipfile", "Pipfile.lock",
                          "poetry.lock", "pdm.lock", "uv.lock", "pylock.toml", "pylock.*.toml"]),
    "java": ("Java / JVM", ["pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle",
                            "settings.gradle.kts", "gradle.lockfile", "build.sbt", "build.mill",
                            "project.scala"]),
    "go": ("Go", ["go.mod", "go.sum", "Gopkg.lock"]),
    "rust": ("Rust", ["Cargo.toml", "Cargo.lock"]),
    "ruby": ("Ruby", ["Gemfile.lock", "*.gemspec"]),
    "php": ("PHP", ["composer.lock", "composer.json"]),
    "dotnet": (".NET", ["*.sln", "*.slnx", "*.csproj", "*.vbproj", "*.fsproj", "packages.config",
                        "packages.lock.json", "paket.lock", "Directory.Packages.props"]),
    "dart": ("Dart / Flutter", ["pubspec.yaml", "pubspec.lock"]),
    "haskell": ("Haskell", ["cabal.project.freeze", "stack.yaml", "stack.yaml.lock"]),
    "elixir": ("Elixir", ["mix.lock"]),
    "cpp": ("C / C++", ["conan.lock", "conanfile.txt", "conanfile.py", "CMakeLists.txt", "meson.build",
                        "vcpkg.json", "collider.lock", "xmake-requires.lock"]),
    "clojure": ("Clojure", ["deps.edn", "project.clj"]),
    "nix": ("Nix flakes", ["flake.nix", "flake.lock"]),
    "zig": ("Zig", ["build.zig.zon"]),
    "gleam": ("Gleam", ["gleam.toml"]),
    "julia": ("Julia", ["Project.toml", "Manifest.toml"]),
    "r": ("R (renv)", ["renv.lock"]),
    "erlang": ("Erlang (rebar3)", ["rebar.lock"]),
    "ocaml": ("OCaml (opam)", ["*.opam", "*.opam.locked"]),
    "elm": ("Elm", ["elm.json", "elm-package.json"]),
    "crystal": ("Crystal", ["shard.yml", "shard.lock"]),
    "nim": ("Nim", ["*.nimble", "nimble.lock"]),
    "lua": ("Lua (LuaRocks)", ["*.rockspec", "luarocks.lock"]),
    "perl": ("Perl (Carton)", ["cpanfile", "cpanfile.snapshot"]),
    "spack": ("Spack", ["spack.lock"]),
    "bazel": ("Bazel (bzlmod)", ["MODULE.bazel", "MODULE.bazel.lock", "WORKSPACE", "WORKSPACE.bazel"]),
    "cocoa": ("CocoaPods", ["Podfile", "Podfile.lock"]),
    "swift": ("Swift", ["Package.swift", "Package.resolved"]),
    "github": ("GitHub Actions", [".github/workflows/*.yml", ".github/workflows/*.yaml"]),
    "terraform": ("Terraform / OpenTofu", [".terraform.lock.hcl", "*.tf", "*.tf.json", "*.tofu",
                                           "*.tofu.json"]),
    "helm": ("Helm", ["Chart.yaml"]),
    "cloudbuild": ("Google Cloud Build", ["cloudbuild.yaml", "cloudbuild.yml"]),
    "android": ("Android packages", ["*.apk", "*.aab"]),
    "jar": ("Java archives", ["*.jar", "*.war", "*.ear"]),
    "jenkins": ("Jenkins plugins", ["*.hpi"]),
    "asar": ("Electron ASAR", ["*.asar"]),
}

# Dockerfile, Containerfile and compose files are all handled by the
# docker-compose type, which pulls and unpacks every referenced image. cdxgen
# only scans them when it is the sole type of a run, so they get their own SBOM
# and are only enabled on request.
CONTAINER_TYPE = "docker-compose"
CONTAINER_PATTERNS = {
    CONTAINER_TYPE: ("Container images", ["docker-compose*.yml", "docker-compose*.yaml", "compose.yml",
                                          "compose.yaml", "*Dockerfile*", "*Containerfile*"]),
}

# Directories that hold installed or generated content rather than sources.
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".tox", ".terraform",
             ".gradle", ".idea", ".vscode"}

MAX_EXAMPLES = 5


def matches(rel_path, name, pattern):
    if "/" in pattern:
        return fnmatch.fnmatchcase(rel_path, pattern)
    return fnmatch.fnmatchcase(name, pattern)


def scan(root, table):
    found = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            if os.path.islink(full):
                continue
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            for cdx_type, (_, patterns) in table.items():
                if any(matches(rel, name, p) for p in patterns):
                    found.setdefault(cdx_type, []).append(rel)
    return found


def render(found, skipped, table):
    table = {**table, **CONTAINER_PATTERNS}
    lines = ["| cdxgen type | Ecosystem | Detected files |", "|---|---|---|"]
    for cdx_type in sorted(found):
        files = found[cdx_type]
        shown = ", ".join(f"`{f}`" for f in files[:MAX_EXAMPLES])
        if len(files) > MAX_EXAMPLES:
            shown += f" (+{len(files) - MAX_EXAMPLES})"
        lines.append(f"| `{cdx_type}` | {table[cdx_type][0]} | {shown} |")
    if not found:
        lines.append("| - | - | no known file |")
    if skipped:
        files = ", ".join(f"`{f}`" for f in skipped[:MAX_EXAMPLES])
        lines += ["", f"> Container files found ({files}) but skipped: "
                      "set `container-images: true` to scan the referenced images."]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    parser.add_argument("--container-images", default="false", choices=["true", "false"])
    args = parser.parse_args()

    root = os.path.realpath(args.path)
    if not os.path.isdir(root):
        print(f"::error::Directory to scan does not exist: {args.path}")
        return 1

    found = scan(root, TYPES)
    container_files = scan(root, CONTAINER_PATTERNS).get(CONTAINER_TYPE, [])
    containers = bool(container_files) and args.container_images == "true"
    shown = dict(found)
    if containers:
        shown[CONTAINER_TYPE] = container_files
    skipped = container_files if not containers else []

    report = render(shown, skipped, TYPES)
    print(report)
    print(json.dumps({"types": sorted(found), "containers": containers}, indent=2))

    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        fd, report_path = tempfile.mkstemp(prefix="cdxgen-detect-", suffix=".md",
                                           dir=os.environ.get("RUNNER_TEMP"))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(report)
        with open(output, "a", encoding="utf-8") as f:
            f.write(f"types={' '.join(sorted(found))}\n")
            f.write(f"containers={'true' if containers else 'false'}\n")
            f.write(f"report={report_path}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
