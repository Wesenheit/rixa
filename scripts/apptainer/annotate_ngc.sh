#!/usr/bin/env bash
set -euo pipefail

SIF="${1:?usage: publish.sh file.sif [test-tag]}"
REPO="registry.mrkap.eu/wesenheit/rixa_ngc"

ANNOTATIONS=$(mktemp)
trap 'rm -f "$ANNOTATIONS"' EXIT

apptainer inspect --json --labels "$SIF" \
  | jq '{"$manifest": (.data.attributes.labels | with_entries(select(
      (.key | startswith("rixa."))
      or ((.key | test("^com\\.nvidia\\..*\\.version$")) and .value != "")
    )))}' > "$ANNOTATIONS"

TAG=$(jq -r '
  def need($k): .[$k] // error("Missing label \($k), rebuild the SIF");
  .["$manifest"]
  | "\(need("rixa.version"))-pytorch\(need("rixa.pytorch.base") | rtrimstr("-py3"))-pmix\(need("rixa.pmix.version"))"
  | gsub("\\+"; "_")' "$ANNOTATIONS")
TAG="${2:-$TAG}"

cd "$(dirname "$SIF")"
oras push "$REPO:$TAG" \
  --image-spec v1.0 \
  --artifact-type application/vnd.sylabs.sif.config.v1+json \
  --annotation-file "$ANNOTATIONS" \
  "$(basename "$SIF"):application/vnd.sylabs.sif.layer.v1.sif"

[[ -n "${2:-}" ]] || oras tag "$REPO:$TAG" latest
echo "Published $REPO:$TAG"
