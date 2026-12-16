#!/usr/bin/env bash
# Copyright 2026 Cloudsmith Ltd
set -euo pipefail

# The local reusable signer and the source must both come from this revision.
test -s Formula/cloudsmith-cli.rb
gh attestation verify Formula/cloudsmith-cli.rb --bundle proof/attestation.json \
  --repo "$GITHUB_REPOSITORY" --deny-self-hosted-runners \
  --signer-workflow "$GITHUB_REPOSITORY/.github/workflows/provenance.yml" \
  --signer-digest "$GITHUB_SHA" --source-digest "$GITHUB_SHA" --source-ref "$GITHUB_REF"
