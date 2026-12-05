"""Écran « À valider » : l'utilisateur relit les propositions, corrige, valide puis télécharge (ZIP).

Chaque utilisateur ne voit que les documents de ses propres boîtes mail.
"""
from __future__ import annotations

from collections import defaultdict
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse, Response, StreamingResponse

from classifier.models import DocType
from classifier.router import dest_for
from db import Document
from mailsrc.base import MailboxAuthError, MessageUnavailable
from services.documents import DocFilter, Outcome, zip_filename

from ..deps import AppContext, CurrentUser, flash, get_ctx, page_user, render

router = APIRouter()

TABS = ("pending", "approved", "rejected")
PER_PAGE = 100


def _filter(request: Request) -> DocFilter:
    qp = request.query_params
    tab = qp.get("tab") if qp.get("tab") in TABS else "pending"
    return DocFilter(
        review=tab,
        status=qp.get("status") or None,
        chantier=(qp.get("chantier") or "").strip() or None,
        q=(qp.get("q") or "").strip() or None,
        not_downloaded=qp.get("new") == "1",
    )


def dest_of(doc: Document) -> str:
    chantier, doctype = doc.effective_chantier, doc.effective_doctype
    try:
        dt = DocType(doctype or DocType.AUTRE.value)
    except ValueError:
        return ""
    if not dt.is_compta and not chantier:
        return ""
    return dest_for(chantier or "", dt)


@router.get("/review")
def review_page(request: Request, page: int = 1, user: CurrentUser = Depends(page_user),
                ctx: AppContext = Depends(get_ctx)):
    flt = _filter(request)
    scope = ctx.scope(user)
    page = max(page, 1)
    docs, total = ctx.documents.search(scope, flt, page=page, per_page=PER_PAGE)
    query = {k: v for k, v in request.query_params.items() if k not in ("page", "lang") and v}
    return render(
        request, "review.html", user,
        docs=docs, total=total, page=page, per_page=PER_PAGE, flt=flt, query=query,
        counts=ctx.documents.counts(scope), chantiers=ctx.documents.chantier_names(),
        doctypes=[d.value for d in DocType], dest_of=dest_of, tab=flt.review,
    )


def _flash_outcome(request: Request, out: Outcome, ok_key: str) -> None:
    if out.done:
        flash(request, "success", ok_key, n=out.done)
    by_code: dict[str, list[str]] = defaultdict(list)
    for name, code in out.errors:
        by_code[code].append(name)
    for code, names in by_code.items():
        files = ", ".join(names[:5]) + ("…" if len(names) > 5 else "")
        flash(request, "error", f"review.err.{code}", n=len(names), files=files)


def _back(tab: str, request_query: str = "") -> RedirectResponse:
    return RedirectResponse(f"/review?tab={tab}" + (f"&{request_query}" if request_query else ""), status_code=303)


def _stream_zip(tmp, filename: str) -> StreamingResponse:
    def chunks():
        try:
            while block := tmp.read(1 << 16):
                yield block
        finally:
            tmp.close()

    return StreamingResponse(chunks(), media_type="application/zip",
                             headers={"Content-Disposition": f"attachment; filename=\"{filename}\""})


@router.post("/review/action")
async def review_action(request: Request, user: CurrentUser = Depends(page_user), ctx: AppContext = Depends(get_ctx)):
    form = await request.form()
    action = str(form.get("action", ""))
    tab = str(form.get("tab", "pending"))
    tab = tab if tab in TABS else "pending"
    ids = [int(v) for v in form.getlist("sel") if str(v).isdigit()]
    keep = urlencode({k: str(form.get(k)) for k in ("status", "chantier", "q") if form.get(k)})
    if not ids:
        flash(request, "error", "review.none_selected")
        return _back(tab, keep)
    scope = ctx.scope(user)
    docs = await run_in_threadpool(ctx.documents.owned, ids, scope)

    if action == "approve":
        edits = {d.id: (" ".join(str(form.get(f"chantier_{d.id}", d.chantier or "")).split()),
                        str(form.get(f"doctype_{d.id}", d.doctype or DocType.AUTRE.value))) for d in docs}
        out = await run_in_threadpool(ctx.documents.approve, docs, edits, user.email)
        _flash_outcome(request, out, "review.approved")
        return _back(tab, keep)
    if action in ("reject", "reset"):
        n = await run_in_threadpool(ctx.documents.set_review, docs, "rejected" if action == "reject" else "pending",
                                    user.email)
        flash(request, "success", f"review.{'rejected' if action == 'reject' else 'reset'}", n=n)
        return _back(tab, keep)
    if action == "download":
        tmp, out = await run_in_threadpool(ctx.documents.build_zip, docs)
        if not out.done:
            tmp.close()
            _flash_outcome(request, out, "review.downloaded")
            return _back(tab, keep)
        return _stream_zip(tmp, zip_filename())
    flash(request, "error", "review.none_selected")
    return _back(tab, keep)


@router.get("/review/download")
def review_download_all(request: Request, user: CurrentUser = Depends(page_user), ctx: AppContext = Depends(get_ctx)):
    """Tous les documents validés pas encore téléchargés."""
    scope = ctx.scope(user)
    docs, _ = ctx.documents.search(scope, DocFilter(review="approved", not_downloaded=True), per_page=5000)
    if not docs:
        flash(request, "error", "review.nothing_to_download")
        return _back("approved")
    tmp, out = ctx.documents.build_zip(docs)
    if not out.done:
        tmp.close()
        _flash_outcome(request, out, "review.downloaded")
        return _back("approved")
    return _stream_zip(tmp, zip_filename())


@router.get("/documents/{doc_id}/file")
def document_file(doc_id: int, request: Request, inline: int = 0, user: CurrentUser = Depends(page_user),
                  ctx: AppContext = Depends(get_ctx)):
    """Aperçu / téléchargement unitaire, relu depuis la boîte mail (rien n'est stocké sur le serveur)."""
    docs = ctx.documents.owned([doc_id], ctx.scope(user))
    if not docs:
        return Response(status_code=404)
    doc = docs[0]
    try:
        att = ctx.documents.fetch_one(doc)
    except MessageUnavailable:
        flash(request, "error", "review.err.message_unavailable", n=1, files=doc.filename)
        return _back(doc.review)
    except MailboxAuthError:
        flash(request, "error", "review.err.mailbox_reauth", n=1, files=doc.filename)
        return _back(doc.review)
    # Aperçu dans le navigateur seulement pour les PDF et images ; tout le reste est téléchargé, pour
    # qu'une pièce jointe (HTML, SVG…) ne puisse jamais exécuter de script dans le contexte de l'application.
    ext = doc.filename.lower().rsplit(".", 1)[-1] if "." in doc.filename else ""
    preview_types = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}
    if inline and ext in preview_types:
        disposition, media = "inline", preview_types[ext]
    else:
        disposition, media = "attachment", "application/octet-stream"
    return Response(att.data, media_type=media, headers={
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(doc.filename)}",
        "X-Content-Type-Options": "nosniff",
    })
