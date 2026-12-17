"""Matriz prevista de capacidades de la serie. La comprobación de Vault usa la sesión activa."""
import json
import os
from pathlib import Path

from .idioma import actual

MODOS = {"legacy": {"read", "write", "reveal"}, "read": {"read"},
         "write": {"read", "write"}, "reveal": {"read", "reveal"}}
PERSONAS = {"alice": {"read", "write"}, "bob": {"read", "reveal"}}
OPERACIONES = {"read": ("Consultar", "Read"), "write": ("Crear solicitudes", "Create applications"),
               "reveal": ("Revelar datos", "Reveal data")}
NOMBRES = {"legacy": ("Estándar", "Standard"), "read": ("Consulta", "Read"),
           "write": ("Creación de solicitudes", "Create applications"), "reveal": ("Revelado de datos", "Reveal data")}


def permite(persona, modo, operacion):
    return operacion in PERSONAS.get(persona, ()) and operacion in MODOS.get(modo, ())


def preparados():
    serie = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "vault-agentic-serie"
    try:
        config = json.loads((serie / "agentes-tarea.json").read_text())
        return all(isinstance(config.get(mode), dict) and
                   all(isinstance(config[mode].get(k), str) and config[mode][k] for k in ("id", "secret"))
                   for mode in ("read", "write", "reveal"))
    except (OSError, ValueError, AttributeError):
        return False


def vista(p):
    def tr(es, en):
        return en if actual.get() == "en" else es

    def celda(nombre, modo):
        decisiones = []
        for op, etiquetas in OPERACIONES.items():
            persona, agente = op in PERSONAS[nombre], op in MODOS[modo]
            if persona and agente:
                razon = tr("Ambos lo permiten", "Both allow it")
            elif persona:
                razon = tr("Lo limita el agente", "Limited by the agent")
            elif agente:
                razon = tr("Lo limita la persona", "Limited by the user")
            else:
                razon = tr("Lo limitan la persona y el agente", "Limited by the user and agent")
            si = tr("Sí", "Yes")
            detalle = f"{tr('Persona', 'User')} · {si if persona else 'No'}   {tr('Agente', 'Agent')} · {si if agente else 'No'}"
            decisiones.append(dict(operation=op, label=tr(*etiquetas), expected=permite(nombre, modo, op),
                                   detail=detalle, reason=razon))

        etiqueta = tr(*NOMBRES[modo])
        combinacion = f"{nombre.capitalize()} × {etiqueta}"
        resumen = " · ".join(d["label"] for d in decisiones if d["expected"])
        return dict(mode=modo, summary=resumen, compare_label=f"{tr('Comparar', 'Compare')} {combinacion}",
                    preview_title=combinacion, decisions=decisiones)

    listo = preparados()
    agentes = [dict(mode=m, label=tr(*n), name="serie-agente" if m == "legacy" else f"serie-tarea-{m}")
               for m, n in NOMBRES.items()]
    perfiles = [dict(key=nombre, label=nombre.capitalize(), cells=[celda(nombre, m) for m in MODOS]) for nombre in PERSONAS]
    activo = getattr(p, "agente", "legacy")
    sesion = None
    if p and p.nombre in PERSONAS and activo in MODOS:
        combinacion = celda(p.nombre, activo)
        sesion = dict(profile=p.nombre, name=p.nombre.capitalize(), title=combinacion["preview_title"], summary=combinacion["summary"])
    return dict(ready=listo, authenticated=bool(p), busy=bool(p and p.lock.locked()), title=tr("Agentes por tarea", "Task agents"),
                active=activo, matrix_active=activo if p else None, current=sesion, profiles=perfiles, agents=agentes,
                choices=[dict(mode=a["mode"],label=a["label"]) for a in agentes if listo or a["mode"] == "legacy"])
