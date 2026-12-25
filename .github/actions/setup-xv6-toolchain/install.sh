#!/usr/bin/env bash
# For the ephemeral ubuntu-24.04 runner. Do not change its global APT sources.
set -euo pipefail
cache="${RUNNER_TEMP:?}/xv6-apt"
mkdir -p "$cache"
packages=(make qemu-system-misc python3)
case "$PROFILE" in
  base) packages+=(build-essential gcc-riscv64-unknown-elf binutils-riscv64-unknown-elf perl) ;;
  runtime) ;;
  benchmark) packages+=(python3-matplotlib) ;;
  lint) packages=(clang-format cppcheck shellcheck python3 python3-yaml) ;;
  *) echo "Unknown package profile $PROFILE" >&2; exit 2 ;;
esac

# Some hosted runners preinstall the PMEM and RDMA libraries while others
# with the same image version lack them. Cache all four for either variant.
download_flags=()
if [[ "$PROFILE" != lint ]]; then
  packages+=(libpmem1 libndctl6 libdaxctl1 librdmacm1t64)
  # This flag applies only to fetching archives, never to installation.
  download_flags+=(--reinstall)
fi

# Compare the complete file set, including unexpected extra archives. Disable all
# remote sources during a hit so APT must resolve dependencies from local files.
checksums() {
  (cd "$cache" && sha256sum ./*.deb)
}

stage_tools() {
  [[ -n "${GITHUB_ENV:-}" && -n "${GITHUB_PATH:-}" && -s "$cache/SHA256SUMS" ]] || return 1
  if bash "$(dirname "$0")/stage.sh" "$cache"; then
    return 0
  fi
  echo "::warning::Private toolchain check failed. Using the system package manager."
  return 1
}

install_cached() {
  [[ -s "$cache/SHA256SUMS" ]] || return 1
  checksums | cmp -s - "$cache/SHA256SUMS" || return 1
  if stage_tools; then
    mode=offline-staged
    return 0
  fi
  local empty
  empty=$(mktemp -d)
  touch "$empty/empty.list"
  mode=offline
  sudo apt-get -o "Dir::Etc::sourcelist=$empty/empty.list" -o "Dir::Etc::sourceparts=$empty" \
    install --no-remove --no-install-recommends -y "$cache"/*.deb "${packages[@]}"
}

if [[ "$CACHE_HIT" != true ]] || ! install_cached; then
  mode=refresh
  if [[ "$CACHE_HIT" == true ]]; then
    echo "::warning::Cached packages unusable. Refreshing from Ubuntu."
  fi
  # Use a clean staging directory so a partial cache cannot enter the refresh.
  stage=$(mktemp -d)
  mkdir -p "$stage/partial" "$stage/sources"
  # Keep the default Ubuntu source list on older runner images.
  if [[ -f /etc/apt/sources.list.d/ubuntu.sources ]]; then
    cp /etc/apt/sources.list.d/ubuntu.sources "$stage/sources/"
  fi
  chmod 755 "$stage"
  opts=(-o "Dir::Etc::sourceparts=$stage/sources" -o "Dir::Cache::Archives=$stage"
        -o Acquire::Retries=2 -o Acquire::Languages=none -o Acquire::ForceIPv4=true
        -o Acquire::http::Timeout=15 -o Acquire::https::Timeout=15)
  download() {
    sudo apt-get "${opts[@]}" update --error-on=any &&
      timeout 180 sudo apt-get "${opts[@]}" install -y --download-only "${download_flags[@]}" --no-install-recommends "${packages[@]}"
  }
  if ! download; then
    echo "::warning::Retrying with archive.ubuntu.com"
    if [[ -f "$stage/sources/ubuntu.sources" ]]; then
      sed -i -E \
        -e 's|mirror\+file:/etc/apt/apt-mirrors\.txt|http://archive.ubuntu.com/ubuntu|g' \
        -e 's|https?://[^[:space:]]*\.archive\.ubuntu\.com/ubuntu|http://archive.ubuntu.com/ubuntu|g' \
        "$stage/sources/ubuntu.sources"
    fi
    download
  fi
  # Never mix a rejected cache with a fresh download.
  if [[ "$CACHE_HIT" == true ]]; then
    cache=$(mktemp -d)
  fi
  if compgen -G "$stage/*.deb" >/dev/null; then
    cp "$stage"/*.deb "$cache/"
    checksums > "$cache/SHA256SUMS"
  fi
  if stage_tools; then
    mode=refresh-staged
  else
    sudo apt-get "${opts[@]}" install -y --no-download --no-install-recommends "${packages[@]}"
  fi
fi

echo "APT $PROFILE · $mode · ${SECONDS}s" | tee -a "$GITHUB_STEP_SUMMARY"
