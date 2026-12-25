#!/usr/bin/env bash
# Run in a separate process. Publish the private prefix only after smoke checks.
set -euo pipefail
archives=$1
prefix=$(mktemp -d "$RUNNER_TEMP/xv6-tools.XXXXXXXX")
bin="$prefix/usr/bin"
lib="$prefix/usr/lib/x86_64-linux-gnu"
site="$prefix/usr/lib/python3/dist-packages"

# Only extract user-space payloads. Keep the runner's system tools and Perl.
for archive in "$archives"/*.deb; do
  case "${archive##*/}" in
    qemu-system-misc_*)
      dpkg-deb --fsys-tarfile "$archive" |
        tar -xf - -C "$prefix" ./usr/bin/qemu-system-riscv64 ;;
    libperl*|perl*|python3_*|make_*|build-essential_*) continue ;;
    *) dpkg-deb -x "$archive" "$prefix" ;;
  esac
done

export PATH="$bin:$PATH"
export LD_LIBRARY_PATH="$lib:$prefix/lib/x86_64-linux-gnu:$lib/blas:$lib/lapack${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
case "$PROFILE" in
  base|runtime|benchmark)
    make --version >/dev/null
    qemu-system-riscv64 --version
    python3 --version
    ;;
  lint)
    # Cppcheck searches next to its executable for the standard library model.
    if [[ -d "$lib/cppcheck/cfg" ]]; then
      ln -s "$lib/cppcheck/cfg" "$bin/cfg"
    fi
    clang-format --version
    shellcheck --version
    echo 'int main(void) { return 0; }' > "$prefix/probe.c"
    cppcheck --error-exitcode=1 "$prefix/probe.c"
    ;;
  *) exit 2 ;;
esac

if [[ "$PROFILE" == base ]]; then
  gcc --version >/dev/null
  perl -e 'exit 0'
  echo 'void _start(void) {}' | riscv64-unknown-elf-gcc -x c -nostdlib -o "$prefix/probe" -
  riscv64-unknown-elf-objdump -h "$prefix/probe" >/dev/null
fi
if [[ "$PROFILE" == benchmark || "$PROFILE" == lint ]]; then
  export PYTHONPATH="$site${PYTHONPATH:+:$PYTHONPATH}"
  if [[ "$PROFILE" == benchmark ]]; then
    if [[ -d "$site/matplotlib" && ! -e "$site/matplotlib/mpl-data" ]]; then
      ln -s "$prefix/usr/share/matplotlib/mpl-data" "$site/matplotlib/mpl-data"
    fi
    export MATPLOTLIBRC="$site/matplotlib/mpl-data/matplotlibrc"
    python3 -c 'import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt; plt.figure().savefig("/dev/null", format="png")'
    echo "MATPLOTLIBRC=$MATPLOTLIBRC" >> "$GITHUB_ENV"
  else
    python3 -c 'import yaml'
  fi
  echo "PYTHONPATH=$PYTHONPATH" >> "$GITHUB_ENV"
fi
echo "LD_LIBRARY_PATH=$LD_LIBRARY_PATH" >> "$GITHUB_ENV"
echo "$bin" >> "$GITHUB_PATH"
