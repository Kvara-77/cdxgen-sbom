#!/usr/bin/env bash
# Runs cdxgen for one SBOM of the action.
#
#   run_cdxgen.sh sources     # every detected source type, to SBOM_FILE
#   run_cdxgen.sh containers  # one SBOM per image referenced by Dockerfile /
#                             # compose files, in SBOM_DIR
#
# Environment: CDXGEN_BIN, SCAN_DIR, RUNNER_TEMP;
#   sources: SBOM_FILE, TYPES, INSTALL_DEPS, PROJECT_NAME, PROJECT_VERSION;
#   containers: SBOM_DIR, EXTRA_IMAGES (whitespace separated), IMAGE_FILES.
set -euo pipefail

mode="$1"
export CDXGEN_TEMP_DIR="$RUNNER_TEMP/cdxgen-tmp"
mkdir -p "$CDXGEN_TEMP_DIR"

# In CI cdxgen would add a formulation section describing the build
# environment, which can hold e-mails or secrets: keep it out.
args=(-r --spec-version 1.7 --json-pretty --no-include-formulation)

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
    # Without a name cdxgen takes the one of the first manifest it reads (the
    # package.json of some tooling, say).
    args+=(--project-name "${PROJECT_NAME:-$(basename "$SCAN_DIR")}")
    [[ -n "${PROJECT_VERSION:-}" ]] && args+=(--project-version "$PROJECT_VERSION")
    if [[ -z "${TYPES:-}" ]]; then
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
    export CDXGEN_SECURE_MODE=true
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

if [[ "$mode" == "sources" ]]; then
  # A run with several types goes through the multi-ecosystem scan of cdxgen,
  # whose list of builders (cdxgen 13.9, createMultiXBom) lacks these types:
  # mixed with any other, they are silently dropped. Each one gets a run of its
  # own, and the SBOMs are merged.
  solo_types=" helm zig gleam julia r erlang ocaml elm crystal nim lua perl spack jenkins android "
  multi=()
  solo=()
  for t in ${TYPES:-}; do
    if [[ "$solo_types" == *" $t "* ]]; then solo+=("$t"); else multi+=(-t "$t"); fi
  done
  parts=()
  if [[ ${#multi[@]} -gt 0 || ${#solo[@]} -eq 0 ]]; then
    part="$RUNNER_TEMP/cdxgen-part-multi.json"
    "$CDXGEN_BIN/cdxgen" "${args[@]}" "${multi[@]}" -o "$part" "$SCAN_DIR"
    parts+=("$part")
  fi
  for t in "${solo[@]}"; do
    part="$RUNNER_TEMP/cdxgen-part-$t.json"
    "$CDXGEN_BIN/cdxgen" "${args[@]}" -t "$t" -o "$part" "$SCAN_DIR"
    parts+=("$part")
  done
  for part in "${parts[@]}"; do
    test -s "$part" || { echo "::error::cdxgen produced no SBOM ($(basename "$part"))"; exit 1; }
  done
  python3 -I "$(dirname "$0")/merge_boms.py" "$SBOM_FILE" "${parts[@]}"
  rm -f "${parts[@]}"
  exit 0
fi

# Containers: one cdxgen run per image. Scanning a whole compose project in one
# run tags the components of an image with the images of every other one that
# shares a package (cdxgen 13.9 gives all the components of an image the same
# properties array and merges duplicates into it in place), so the image a
# component comes from can no longer be trusted. In secure mode cdxgen only
# takes an absolute path, not an image name: each image gets a directory
# holding a one-line Dockerfile.
mkdir -p "$SBOM_DIR"
images_json="$RUNNER_TEMP/cdxgen-images.json"
# NODE_OPTIONS keeps the listing in the same sandbox as cdxgen.
node "$(dirname "$0")/list_images.mjs" "$SCAN_DIR" "$CDXGEN_BIN/../@cdxgen/cdxgen" > "$images_json"
# One line per image: the reference, then the files naming it, tab separated.
# EXTRA_IMAGES (images built by the workflow, say) come with "extra-images".
mapfile -t lines < <(python3 -I -c 'import json, sys
images = {e["image"]: e["sources"] for e in json.load(open(sys.argv[1]))}
for image in sys.argv[2].split():
    images.setdefault(image, []).append("extra-images")
for image in sorted(images):
    print("\t".join([image, *images[image]]))' "$images_json" "${EXTRA_IMAGES:-}")
if [[ ${#lines[@]} -eq 0 ]]; then
  echo "::warning::No image reference found in the container files."
  exit 0
fi
finalize_args=()
[[ "${IMAGE_FILES:-false}" == "true" ]] && finalize_args+=(--keep-files)

declare -A used_names=()
missing=()
for line in "${lines[@]}"; do
  IFS=$'\t' read -r -a fields <<< "$line"
  image="${fields[0]}"
  sources=()
  for src in "${fields[@]:1}"; do sources+=(--source "$src"); done
  # File name: the reference without its digest, / and : turned into _.
  name="${image%%@*}"
  name="${name//[\/:]/_}"
  name="${name//[^A-Za-z0-9._-]/_}"
  if [[ -n "${used_names[$name]:-}" ]]; then
    n=2
    while [[ -n "${used_names[${name}_$n]:-}" ]]; do n=$((n + 1)); done
    name="${name}_$n"
  fi
  used_names[$name]=1
  out="$SBOM_DIR/$name.json"

  echo "::group::Image $image"
  # Pulled here, out of the sandbox, by the docker CLI of the runner: it uses
  # the logins made before the action (docker/login-action), which cdxgen
  # cannot read from ~/.docker. cdxgen then finds the image locally.
  if ! docker image inspect "$image" > /dev/null 2>&1 && ! docker pull --quiet "$image"; then
    echo "::endgroup::"
    missing+=("$image")
    continue
  fi
  image_dir="$RUNNER_TEMP/cdxgen-image/$name"
  mkdir -p "$image_dir"
  printf 'FROM %s\n' "$image" > "$image_dir/Dockerfile"
  "$CDXGEN_BIN/cdxgen" "${args[@]}" -t docker-compose --no-install-deps -o "$out" "$image_dir" \
    || echo "::warning::cdxgen failed on $image"
  # Every image leaves its unpacked layers behind (more than 1 GB for
  # OpenSearch): drop them before the next one.
  rm -rf "${CDXGEN_TEMP_DIR:?}"/* "$image_dir"
  echo "::endgroup::"

  # An image cdxgen could not export only yields the container entry itself:
  # do not ship that as its SBOM.
  count=0
  [[ -s "$out" ]] && count="$(python3 -I -c 'import json, sys
print(len(json.load(open(sys.argv[1])).get("components", [])))' "$out")"
  if [[ "$count" -le 1 ]]; then
    rm -f "$out"
    missing+=("$image")
    continue
  fi
  # The digest of an image referenced by tag only, for its purl.
  digest="$(docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$image" 2> /dev/null \
    | sed -n '1s/^[^@]*@//p')" || digest=""
  python3 -I "$(dirname "$0")/finalize_image_bom.py" "$out" "$image" --digest "$digest" \
    "${sources[@]}" "${finalize_args[@]}"
done

if [[ ${#missing[@]} -gt 0 ]]; then
  echo "::warning::${#missing[@]} image(s) could not be scanned: ${missing[*]}. Log in to their registry or build them before the action."
fi
compgen -G "$SBOM_DIR/*.json" > /dev/null || { echo "::error::No image could be scanned"; exit 1; }
