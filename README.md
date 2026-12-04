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

The SBOM is uploaded as the `sbom` job artifact (**Actions** tab → run →
**Artifacts**), and the job summary lists the detected types and the SBOM
contents.

## Inputs

| Input | Default | Description |
|---|---|---|
| `path` | `.` | Directory to scan, relative to the repository root. |
| `output-file` | `bom.json` | Name of the generated SBOM. |
| `container-images` | `false` | Also scan the images referenced by `Dockerfile` and `docker-compose` files, in a second SBOM `<output-file>-containers.json`. |
| `install-deps` | `false` | Install dependencies (pip, npm, mvn…) to find transitive dependencies. **Runs project code**: do not enable it on pull requests. |
| `upload-artifact` | `true` | Upload the SBOMs as a job artifact. |
| `artifact-name` | `sbom` | Artifact name. |
| `retention-days` | `30` | Artifact retention, in days. |

## Outputs

| Output | Content |
|---|---|
| `types` | Detected cdxgen types, space separated. |
| `sbom-file` | Path of the source SBOM. |
| `containers-sbom-file` | Path of the container image SBOM (empty when `container-images` is `false`). |

Example reusing the SBOM in a later step:

```yaml
      - id: sbom
        uses: Kvara-77/cdxgen-sbom@<commit-sha>
      - env:
          SBOM: ${{ steps.sbom.outputs.sbom-file }}
        run: echo "Generated SBOM: $SBOM"
```

## Good to know

- cdxgen reads the files present in the repository: commit your lockfiles
  (`uv.lock`, `package-lock.json`, `gradle.lockfile`, `.terraform.lock.hcl`…)
  for a complete SBOM. Otherwise only direct dependencies show up, unless you
  run the ecosystem's command before the action (`npm install`,
  `dotnet restore`, `terraform init -backend=false`…) or enable
  `install-deps`.
