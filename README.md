# cdxgen-sbom

GitHub Action that detects every project type supported by
[cdxgen](https://cdxgen.github.io/cdxgen/) in a directory (Python, Node.js,
Java, Go, Rust, .NET, Terraform, Helm, Docker…) and generates a CycloneDX SBOM.

## Usage

```yaml
name: SBOM

on:
  push:
    branches: [main, develop]
  pull_request:
    branches: [main, develop]

permissions:
  contents: read

jobs:
  sbom:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: Kvara-77/cdxgen-sbom@<commit-sha>
```

With `container-images: true` the artifact looks like this:

```
bom.json                                    # sources (lockfiles, workflows...)
containers/
  nginx_1.27.5-alpine.json                  # one SBOM per image, named after
  opensearchproject_opensearch_3.8.0.json   # the reference without its digest
  ...
```

The SBOM is uploaded as the `sbom` job artifact (**Actions** tab → run →
**Artifacts**), and the job summary lists the detected types and the SBOM
contents.

## Private registries

The action pulls each image with the `docker` CLI of the runner, so it uses
the logins made before it. Log in to each private registry first, with the
official action of the registry when there is one (OIDC for ECR, GCR...):

```yaml
      - uses: docker/login-action@<commit-sha>
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - uses: Kvara-77/cdxgen-sbom@<commit-sha>
        with:
          container-images: "true"
```

No credential goes through the inputs of the action nor reaches cdxgen: it
runs in a sandbox that cannot read `~/.docker`, and finds the images already
pulled. A job that reads a GHCR package needs `packages: read`.

## Inputs

| Input | Default | Description |
|---|---|---|
| `path` | `.` | Directory to scan, relative to the repository root. |
| `output-file` | `bom.json` | Name of the generated SBOM. |
| `container-images` | `false` | Also scan the images referenced by `Dockerfile` and `docker-compose` files: one SBOM per image, in a `containers/` directory next to the source SBOM. |
| `extra-images` | `""` | More images to scan, whitespace separated: typically the images the workflow builds itself (`docker compose build`), which no file names in a pullable form. Needs `container-images: true`. |
| `image-files` | `false` | Keep the `file` and `cryptographic-asset` entries in the image SBOMs (unpackaged files, trust store certificates): several thousand per image. |
| `project-name` | repository name | Name of the project (`metadata.component`) in the source SBOM. |
| `project-version` | tag or commit SHA | Version of the project in the source SBOM: the tag on a tag push, else the first 12 characters of the commit SHA. |
| `install-deps` | `false` | Install dependencies (pip, npm, mvn…) to find transitive dependencies. **Runs project code**: do not enable it on pull requests. |
| `upload-artifact` | `true` | Upload the SBOMs as a job artifact. |
| `artifact-name` | `sbom` | Artifact name. |
| `retention-days` | `30` | Artifact retention, in days. |

## Outputs

| Output | Content |
|---|---|
| `types` | Detected cdxgen types, space separated. |
| `sbom-file` | Path of the source SBOM. |
| `containers-sbom-dir` | Directory holding one SBOM per container image (empty when `container-images` is `false`). |

Example reusing the SBOM in a later step:

```yaml
      - id: sbom
        uses: Kvara-77/cdxgen-sbom@<commit-sha>
      - env:
          SBOM: ${{ steps.sbom.outputs.sbom-file }}
        run: echo "Generated SBOM: $SBOM"
```

## Good to know

- The detected types are passed to cdxgen explicitly. Its own auto-detection
  (no `-t`) skips Helm, Zig, Gleam, Julia, R, Erlang, OCaml, Elm, Crystal,
  Nim, Lua, Perl, Spack, Jenkins and Android, and so does a run given several
  types. Those types are each scanned in a run of their own, and the runs are
  merged into the one source SBOM.
- Each image is scanned in a cdxgen run of its own. In a single run over a
  whole compose project, cdxgen 13.9 tags the components of an image with
  every other image that shares one of its packages, so the `oci:SrcImage` of
  a component could not be trusted.
- An image SBOM describes the image itself: `metadata.component` is the image
  (OCI purl, with its digest when known), and the files naming it are listed
  as `internal:SrcFile`. cdxgen does not resolve the dependencies between OS
  packages, so the image directly depends on each of its components.
- Images that cannot be pulled (private registry without login, image built
  by the workflow but not built yet) are listed in a warning and get no SBOM.
  To cover the images your project ships, build them before the action and
  pass them in `extra-images`:

  ```yaml
      - run: |
          docker compose build
          echo "images=$(docker compose config --images | sort -u | tr '\n' ' ')" >> "$GITHUB_OUTPUT"
        id: build
      - uses: Kvara-77/cdxgen-sbom@<commit-sha>
        with:
          container-images: "true"
          extra-images: ${{ steps.build.outputs.images }}
  ```

- Scanning images is slow and needs disk space: each image is pulled and
  unpacked (several GB for OpenSearch). The unpacked layers are removed after
  each image, but on a standard runner keep the image list to what you ship.
- cdxgen reads the files present in the repository: commit your lockfiles
  (`uv.lock`, `package-lock.json`, `gradle.lockfile`, `.terraform.lock.hcl`…)
  for a complete SBOM. Otherwise only direct dependencies show up, unless you
  run the ecosystem's command before the action (`npm install`,
  `dotnet restore`, `terraform init -backend=false`…) or enable
  `install-deps`.

## License

[Apache-2.0](LICENSE), like cdxgen. Copyright 2026 Pablo Le Meur.
