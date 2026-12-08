// Lists the container images referenced by Dockerfile, Containerfile and
// compose (any YAML) files, with the parsers cdxgen itself uses, so that each
// image can be scanned in a run of its own.
//
//   node list_images.mjs <scan-dir> <cdxgen-package-dir>
//
// Prints a JSON array of {image, sources} sorted by image. Images built by a
// Dockerfile stage (FROM <stage>) and references holding variables are left
// out: there is nothing to pull for them.
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { pathToFileURL } from "node:url";

const [scanDir, cdxgenDir] = process.argv.slice(2);
if (!scanDir || !cdxgenDir) {
  console.error("Usage: list_images.mjs <scan-dir> <cdxgen-package-dir>");
  process.exit(2);
}
const { parseContainerFile, parseContainerSpecData } = await import(
  pathToFileURL(join(cdxgenDir, "lib/ecosystems/parsers-misc.js")).href
);

// Same list as detect_types.py: installed or generated content, not sources.
const SKIP_DIRS = new Set([".git", "node_modules", ".venv", "venv", "__pycache__", ".tox",
  ".terraform", ".gradle", ".idea", ".vscode"]);

function* walk(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    if (entry.isDirectory()) {
      if (!SKIP_DIRS.has(entry.name)) {
        yield* walk(join(dir, entry.name));
      }
    } else if (entry.isFile()) {
      yield join(dir, entry.name);
    }
  }
}

const images = new Map();
for (const file of walk(scanDir)) {
  const name = file.split(sep).pop();
  let parse;
  if (/Dockerfile|Containerfile/.test(name)) {
    parse = parseContainerFile;
  } else if (/\.ya?ml$/.test(name)) {
    parse = parseContainerSpecData;
  } else {
    continue;
  }
  let found;
  try {
    found = parse(readFileSync(file, "utf-8"));
  } catch {
    // Not a container manifest (any YAML file is tried).
    continue;
  }
  const src = relative(scanDir, file).split(sep).join("/");
  for (const { image } of found || []) {
    if (!image || image.includes("$")) {
      continue;
    }
    if (!images.has(image)) {
      images.set(image, new Set());
    }
    images.get(image).add(src);
  }
}

const list = [...images.keys()].sort().map((image) => ({
  image,
  sources: [...images.get(image)].sort(),
}));
console.log(JSON.stringify(list, null, 2));
