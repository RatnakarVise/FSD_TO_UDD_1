from __future__ import annotations

import os
import io
import json
import datetime
import threading
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple

from fastapi import FastAPI, HTTPException, BackgroundTasks, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .rag_loader import load_rag_sections
from .section_mapper import SectionMapper
from .llm_orchestrator import generate_udd_sections
from .docx_builder import build_document
from .config import DEFAULT_RAG_PATH, DEFAULT_MAPPING_PATH


# ============================================================
# FASTAPI APP
# ============================================================

app = FastAPI(
    title="FSD → UDD Generator (BackgroundTasks style)",
    version="4.0"
)

# ============================================================
# Request Model
# ============================================================

class GenerateRequest(BaseModel):
    fsd_text: str = Field(..., description="Full FSD plain text")
    rag_path: Optional[str] = None
    mapping_path: Optional[str] = None
    document_title: Optional[str] = Field(default="Functional Specification Document")


# ============================================================
# Job management
# ============================================================

_JOBS_LOCK = threading.Lock()
_JOBS: Dict[str, Dict[str, Any]] = {}

def _today_iso() -> str:
    return datetime.date.today().isoformat()


# ============================================================
# Utility — Convert generate_udd_sections → builder format
# ============================================================

def _pairs_to_builder_structures(
    pairs: List[Tuple[str, str]]
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """
    generate_udd_sections returns:
        [("Purpose", "text..."), ("Scope", "text...")]

    build_document requires:
        content_list = [{"section_name": title, "content": text}]
        sections     = [{"title": title}]
    """
    content_list = []
    sections = []

    for title, text in pairs:
        sections.append({"title": title})
        content_list.append({"section_name": title, "content": text})

    return content_list, sections


# ============================================================
# Core DOCX Generator
# ============================================================

def _generate_docx_bytes(
    fsd_text: str,
    rag_path: str,
    mapping_path: str,
    title: str
) -> bytes:

    # Load RAG knowledge
    rag_sections = load_rag_sections(rag_path)

    # Section mapper
    mapper = SectionMapper(mapping_path)

    # Generate UDD content pairs
    pairs: List[Tuple[str, str]] = generate_udd_sections(
        fsd_text,
        rag_sections,
        mapper
    )

    # Convert pairs → structures expected by builder
    content_list, section_list = _pairs_to_builder_structures(pairs)

    # Build DOCX document
    doc = build_document(
        content=content_list,
        sections=section_list,
        flow_diagram_agent=None,
        diagram_dir="diagrams"
    )

    # Return raw bytes
    buff = io.BytesIO()
    doc.save(buff)
    buff.seek(0)

    return buff.read()


# ============================================================
# Background Job Runner
# ============================================================

def _run_job(job_id: str, req: GenerateRequest) -> None:
    with _JOBS_LOCK:
        _JOBS[job_id]["status"] = "running"
        _JOBS[job_id]["attempts"] = 1

    rag_path = req.rag_path or DEFAULT_RAG_PATH
    mapping_path = req.mapping_path or DEFAULT_MAPPING_PATH

    try:
        docx_bytes = _generate_docx_bytes(
            req.fsd_text,
            rag_path,
            mapping_path,
            req.document_title or "Functional Specification Document"
        )

        out_dir = Path("jobs") / job_id
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / "UDD.docx"

        with open(out_path, "wb") as f:
            f.write(docx_bytes)

        with _JOBS_LOCK:
            _JOBS[job_id]["status"] = "done"
            _JOBS[job_id]["result_path"] = str(out_path)
            _JOBS[job_id]["error"] = None

    except Exception as e:
        with _JOBS_LOCK:
            _JOBS[job_id]["status"] = "done"
            _JOBS[job_id]["result_path"] = None
            _JOBS[job_id]["error"] = str(e)


# ============================================================
# Endpoints
# ============================================================

@app.get("/healthz")
def healthz():
    return {"ok": True, "date": _today_iso()}


# ------------------ DIRECT GENERATION ------------------------

@app.post("/generate_direct")
def generate_direct(req: GenerateRequest):

    rag_path = req.rag_path or DEFAULT_RAG_PATH
    mapping_path = req.mapping_path or DEFAULT_MAPPING_PATH

    docx_bytes = _generate_docx_bytes(
        req.fsd_text,
        rag_path,
        mapping_path,
        req.document_title or "Functional Specification Document"
    )

    tmp_dir = Path("jobs") / "direct"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    out_path = tmp_dir / f"UDD_{_today_iso()}.docx"

    with open(out_path, "wb") as f:
        f.write(docx_bytes)

    return FileResponse(
        str(out_path),
        media_type=(
            "application/vnd.openxmlformats-"
            "officedocument.wordprocessingml.document"
        ),
        filename=out_path.name,
    )


# ------------------ ASYNC/BACKGROUND -------------------------

@app.post("/generate")
def generate(req: GenerateRequest, background_tasks: BackgroundTasks):
    job_id = os.urandom(8).hex()

    with _JOBS_LOCK:
        _JOBS[job_id] = {
            "status": "pending",
            "attempts": 0,
            "result_path": None,
            "error": None,
        }

    background_tasks.add_task(_run_job, job_id, req)

    return {"job_id": job_id}


@app.get("/generate/{job_id}")
def get_job(job_id: str, response: Response):
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)

    if not job:
        raise HTTPException(status_code=404, detail="job_id not found")

    if job["status"] == "done":
        if job.get("result_path") and os.path.exists(job["result_path"]):
            p = Path(job["result_path"])
            return FileResponse(
                str(p),
                media_type=(
                    "application/vnd.openxmlformats-"
                    "officedocument.wordprocessingml.document"
                ),
                filename=p.name,
            )
        return {"status": "done", "error": job.get("error")}

    # Still processing → return 202
    response.status_code = status.HTTP_202_ACCEPTED
    return {"status": job["status"], "attempts": job.get("attempts", 0)}
