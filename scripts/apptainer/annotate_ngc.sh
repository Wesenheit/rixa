#!/usr/bin/env bash
set -euo pipefail

SIF="${1:?usage: publish.sh file.sif}"
REPO="registry.mrkap.eu/wesenheit/rixa_ngc"

LABELS=$(apptainer inspect --labels "$SIF" \
  | jq -Rn '[inputs | select(startswith("rixa.")) | split(": ") | {(.[0]): .[1]}] | add // {}')

get() {
  jq -er --arg k "$1" '.[$k] // empty' <<<"$LABELS" \
    || { echo "Missing label $1, rebuild the SIF" >&2; return 1; }
}

VERSION=$(get rixa.version)
BASE=$(get rixa.pytorch.base)
PMIX=$(get rixa.pmix.version)
TAG="${VERSION}-pytorch${BASE%-py3}-pmix${PMIX}"
TAG="${TAG//+/_}"

apptainer push "$SIF" "oras://$REPO:$TAG"

MANIFEST=$(mktemp)
trap 'rm -f "$MANIFEST"' EXIT
oras manifest fetch "$REPO:$TAG" \
  | jq --argjson l "$LABELS" '.annotations += $l' > "$MANIFEST"
oras manifest push \
  --media-type application/vnd.oci.image.manifest.v1+json \
  "$REPO:$TAG" - < "$MANIFEST"

oras tag "$REPO:$TAG" latest
echo "Published $REPO:$TAG"
