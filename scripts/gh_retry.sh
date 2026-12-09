# Releases and uploads that survive GitHub's limits (v0.0.3).
#
# GitHub answers too many "content-creating" requests (about 80 a minute,
# 500 an hour per token) with HTTP 403 "secondary rate limit" — and, for
# release creation, sometimes with "Resource not accessible by integration".
# v0.0.1 / v0.0.2 lost whole editions that way. Every call here is retried
# with a growing pause, and the uploads go one at a time with a gap.
#
# Sourced by .github/workflows/build.yml (bash, GH_TOKEN and GITHUB_* set).

retry() {
  local n
  for n in $(seq 1 25); do
    "$@" && return 0
    local wait=$((60 + n * 30))
    echo "::warning::try $n failed, again in ${wait}s: $*" >&2
    sleep "$wait"
  done
  return 1
}

# ensure_release TAG TITLE NOTES — a prerelease (never "latest") if missing
_create_release() {
  gh release view "$1" -R "$GITHUB_REPOSITORY" >/dev/null 2>&1 && return 0
  gh release create "$1" -R "$GITHUB_REPOSITORY" --target "$GITHUB_SHA" --prerelease --latest=false \
    --title "$2" --notes "$3"
}

ensure_release() {
  retry _create_release "$1" "$2" "$3"
}

# upload_all TAG FILE… — one by one, a few seconds apart
upload_all() {
  local tag="$1" f i=0
  shift
  for f in "$@"; do
    retry gh release upload "$tag" -R "$GITHUB_REPOSITORY" "$f" --clobber || return 1
    i=$((i + 1))
    sleep 4
  done
  echo "$i files uploaded to $tag"
}
