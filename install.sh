#!/usr/bin/env bash
set -euo pipefail

src_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
install_dir="${HOME}/.local/bin"
target="${install_dir}/relay"

mkdir -p "${install_dir}"
ln -sfn "${src_dir}/relay.py" "${target}"
chmod +x "${src_dir}/relay.py"

echo "Installed ${target} -> ${src_dir}/relay.py"
