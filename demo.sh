#!/usr/bin/env bash
# Punto de entrada de la serie.
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")" && pwd -P)
state="${XDG_STATE_HOME:-$HOME/.local/state}/vault-agentic-serie"
# La ayuda, el estado y la vista previa de inicio no necesitan cargar secretos.
for arg in "$@"; do
    case "$arg" in -h|--help) exec python3 -B "$root/scripts/demo/serie.py" "$@" ;; esac
    if [[ "$arg" = --dry-run && ( "${1:-start}" = start || "${1:-start}" = up ) ]]; then
        exec python3 -B "$root/scripts/demo/serie.py" "$@"
    fi
done
case "${1:-start}" in
    status) exec python3 -B "$root/scripts/demo/serie.py" "$@" ;;
    -h|--help|help) exec python3 -B "$root/scripts/demo/serie.py" --help ;;
esac
for config in "$state/.env" "$root/.env"; do
    [[ -e "$config" || -L "$config" ]] || continue
    [[ -f "$config" && ! -L "$config" && -O "$config" ]] || { echo "Comprueba el propietario de $config" >&2; exit 1; }
    case "$(stat -f '%Lp' "$config")" in 400|600) ;; *) echo "Usa chmod 600 en $config" >&2; exit 1;; esac
done
config="$root/.env"
[[ -f "$config" ]] || config="$state/.env"
if [[ -f "$config" ]]; then
    set -a
    # shellcheck disable=SC1091
    source "$config"
    set +a
fi
exec python3 -B "$root/scripts/demo/serie.py" "$@"
