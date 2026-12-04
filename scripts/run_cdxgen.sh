#!/usr/bin/env bash
# Runs cdxgen for one SBOM of the action.
#
#   run_cdxgen.sh sources     # every detected source type, in one run
#   run_cdxgen.sh containers  # images referenced by Dockerfile / compose files
#
# Environment: CDXGEN_BIN, SCAN_DIR, SBOM_FILE, TYPES (sources),
# INSTALL_DEPS, RUNNER_TEMP.
set -euo pipefail

mode="$1"
export CDXGEN_TEMP_DIR="$RUNNER_TEMP/cdxgen-tmp"
mkdir -p "$CDXGEN_TEMP_DIR"

# In CI cdxgen would add a formulation section describing the build
# environment, which can hold e-mails or secrets: keep it out.
args=(-r -o "$SBOM_FILE" --spec-version 1.7 --json-pretty --no-include-formulation)

# Node.js permission model: read access limited to the scanned directory and
# the temp directories (where cdxgen is installed), write access limited to
# the temp directories (the SBOM is written to RUNNER_TEMP). A directory given
# without a wildcard is granted recursively. Under Node 26 cdxgen prints
# "DO NOT run cdxgen with FileSystemRead permission set to wildcard" as soon as
# any directory is granted: that message is a false positive.
perms=(--permission --allow-child-process
  "--allow-fs-read=$SCAN_DIR" "--allow-fs-read=$RUNNER_TEMP" --allow-fs-read=/tmp
  "--allow-fs-write=$RUNNER_TEMP" --allow-fs-write=/tmp)

case "$mode" in
  sources)
    if [[ -n "${TYPES:-}" ]]; then
      for t in $TYPES; do args+=(-t "$t"); done
    else
      echo "::warning::No known type found, cdxgen falls back to auto-detection."
    fi
    if [[ "$INSTALL_DEPS" == "true" ]]; then
      # Installing dependencies runs the project's own build code (setup.py,
      # Gradle scripts...), which no sandbox around cdxgen can contain, and
      # cdxgen 13.9 cannot run pip under the permission model (it adds -S and
      # pip is no longer found). So this mode runs without secure mode: keep it
      # for trusted code only.
      echo "::notice::install-deps=true: cdxgen runs without secure mode."
      args+=(--install-deps)
      perms=()
    else
      export CDXGEN_SECURE_MODE=true
      args+=(--no-install-deps)
    fi
    ;;
  containers)
    # cdxgen only scans container files when docker-compose is the sole type
    # of the run; it covers Dockerfile and Containerfile base images too.
    export CDXGEN_SECURE_MODE=true
    args+=(-t docker-compose --no-install-deps)
    # Pulling images needs the Docker socket and the network.
    perms+=(--allow-fs-read=/var/run/docker.sock --allow-net)
    ;;
  *)
    echo "::error::Unknown mode: $mode"
    exit 1
    ;;
esac

# Under the permission model cdxgen cannot walk PATH to find python3 and falls
# back to "python", which many systems lack: give it the path.
if [[ -z "${PYTHON_CMD:-}" ]] && command -v python3 > /dev/null; then
  PYTHON_CMD="$(command -v python3)"
  export PYTHON_CMD
fi

if [[ ${#perms[@]} -gt 0 ]]; then
  export NODE_OPTIONS="${perms[*]}"
fi
"$CDXGEN_BIN/cdxgen" "${args[@]}" "$SCAN_DIR"

test -s "$SBOM_FILE" || { echo "::error::cdxgen produced no SBOM ($mode)"; exit 1; }
