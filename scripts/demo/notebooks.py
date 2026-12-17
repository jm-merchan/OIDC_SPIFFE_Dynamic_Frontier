"""Plan de instalación generado a partir de las celdas educativas del proyecto."""
import json
import re
import subprocess
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def plan():
    stages = []
    for path in sorted(ROOT.glob("[0-9][0-9]-*.ipynb")):
        if int(path.name[:2]) > 10:
            continue
        notebook = json.loads(path.read_text())
        cells = []
        for cell in notebook["cells"]:
            tag = cell.get("metadata", {}).get("serie_install")
            if not tag:
                continue
            code = "".join(cell["source"])
            if tag == "bash-fence":
                blocks = re.findall(r"^\x60{3}bash\n(.*?)^\x60{3}$", code, re.M | re.S)
                if len(blocks) != 1:
                    raise ValueError(f"{path.name} · {cell['id']}: se esperaba un único bloque Bash")
                code = blocks[0]
            elif tag == "bash" and cell["cell_type"] == "code":
                magic, _, body = code.partition("\n")
                if notebook["metadata"]["kernelspec"].get("language") == "python" and magic in {
                    "%%bash", "%%bash_lab", "%%bash_lab publicar",
                }:
                    code = body
                elif notebook["metadata"]["kernelspec"]["name"] != "bash":
                    raise ValueError(f"{path.name} · {cell['id']}: se esperaba una celda Bash")
            else:
                raise ValueError(f"Celda de instalación inválida: {path.name} · {cell['id']}")
            cells.append((cell["id"], code))
        if not cells:
            raise ValueError(f"Sin celdas de instalación: {path.name}")
        stages.append((path, cells))
    if [p.name[:2] for p, _ in stages] != [f"{i:02}" for i in range(1, 11)]:
        raise ValueError("Se necesitan los diez cuadernos de la entrega")
    return stages


def stage_portal(destination):
    ignore = shutil.ignore_patterns("node_modules", ".astro", "dist", "__pycache__", ".DS_Store")
    for source in (ROOT/"portal", ROOT/"frontier/portal"):
        shutil.copytree(source, destination/"portal", ignore=ignore, dirs_exist_ok=True)


def execute(cells, env, log, *, dynamic=False):
    if dynamic and any(ident == "build" for ident, _ in cells):
        with tempfile.TemporaryDirectory(prefix="lumen-build-") as directory:
            stage_portal(Path(directory))
            return run_cells(cells, env, log, Path(directory))
    return run_cells(cells, env, log, ROOT)


def run_cells(cells, env, log, cwd):
    # Cada cuaderno dispone de una sesión Bash. Solo se borra su directorio mktemp.
    lines = ['set -euo pipefail', 'umask 077', 'unset RUN',
             r'''cleanup() {
  local rc=$?
  if [[ -n "${RUN:-}" && -n "${SERIE_DIR:-}" && "$RUN" == "$SERIE_DIR/"* && -d "$RUN" &&
        "${RUN##*/}" =~ ^(sesion|registro|rar|run|ciba)\.[[:alnum:]]{6}$ ]]; then
    rm -rf -- "$RUN"
  fi
  return "$rc"
}''', 'trap cleanup EXIT']
    for ident, code in cells:
        lines.extend([f"echo 'Celda {ident}'", code])
    subprocess.run(["bash", "-c", "\n".join(lines)+"\n"], stdin=subprocess.DEVNULL, cwd=cwd, text=True, env=env,
                   stdout=log, stderr=subprocess.STDOUT, check=True)
