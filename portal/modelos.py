"""Parámetros de OpenAI compartidos por el portal y las pruebas de inferencia."""

MODELO_OPENAI = "gpt-6-luna"


def opciones_openai(modelo):
    # Luna solo admite herramientas en Chat Completions sin razonamiento.
    return {"reasoning_effort": "none"} if modelo == "gpt-6-luna" else {}
