"""Entry point for running the API on a free Hugging Face ZeroGPU Space.

Free Hugging Face accounts can only create Gradio Spaces, and those run on
ZeroGPU hardware. The FastAPI app runs unchanged on the Space's CPU; the GPU is
never used. Two things make that work:

1. ZeroGPU only starts a Space that registers a ``@spaces.GPU`` function wired
   to a Gradio event, and the registration is sent from ``Blocks.launch()``.
   So a tiny status page with a hidden, never-clicked button is launched once
   on a loopback port purely to fire that hook.
2. The real server is uvicorn on port 7860 serving the project's FastAPI app,
   with the status page mounted at /ui. The API's own routes stay at the root,
   so the dashboard calls the same paths it calls locally.
"""

import os
import socket
import subprocess
import sys
from pathlib import Path

# `spaces` must be imported before anything initialises torch/CUDA.
import spaces

import gradio as gr
import uvicorn

ROOT = Path(__file__).resolve().parent

# Sensible defaults for this host; Space variables override them.
os.environ.setdefault("STORAGE_EPHEMERAL", "1")
# ColBERT JIT-compiles a C++ kernel on first use; the cross-encoder needs none.
os.environ.setdefault("RERANKER_BACKEND", "cross-encoder")


def build_index_if_missing() -> None:
    """The Space's disk is wiped on restart, so rebuild the sample index."""
    if (ROOT / "index" / "faiss.index").exists():
        return
    (ROOT / "index").mkdir(exist_ok=True)
    (ROOT / "logs").mkdir(exist_ok=True)
    for script in ("scripts/build_embeddings.py", "scripts/build_index.py"):
        print(f"[space] running {script}", flush=True)
        subprocess.run([sys.executable, script], cwd=ROOT, check=True)


build_index_if_missing()

from api.app import app as api_app  # noqa: E402  (index must exist first)


@spaces.GPU(duration=5)
def _gpu_noop() -> str:
    # Never called: it exists only so ZeroGPU sees a GPU function at startup.
    return "ok"


with gr.Blocks(title="RAG Search API") as demo:
    gr.Markdown(
        "# RAG Search API\n"
        "This Space serves the backend API. "
        "See [/health](/health) and the interactive docs at [/docs](/docs)."
    )
    _hidden = gr.Button("noop", visible=False)
    _out = gr.Textbox(visible=False)
    _hidden.click(_gpu_noop, outputs=_out)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# The platform may pre-set port variables; the throwaway launch must not use
# them, and the real server must own 7860 (the port Spaces proxies to).
for _var in ("GRADIO_SERVER_PORT", "PORT"):
    os.environ.pop(_var, None)

# Throwaway launch on loopback: fires the ZeroGPU startup hook only.
demo.launch(
    prevent_thread_lock=True,
    server_name="127.0.0.1",
    server_port=_free_port(),
    quiet=True,
    show_error=False,
    ssr_mode=False,
)

app = gr.mount_gradio_app(api_app, demo, path="/ui")

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=7860)
