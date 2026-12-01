"""Import one cited paper and link it to its bibliography entry."""
import json

from ..pdf import sources
from ..library.paperdata import translation_state


def handle(handler, ws, action, query):
    lib = handler.app.lib
    if action == "citation-import-pdf":
        data, name, meta = handler._body(), query.get("name", "paper.pdf"), None
        translate = query.get("translate") == "1"
        ref_id = query.get("ref_id", "")
        fingerprint = query.get("fingerprint", "")
    else:
        body = json.loads(handler._body() or b"{}")
        translate = body.get("translate") is True
        ref_id = str(body.get("ref_id", ""))
        fingerprint = str(body.get("fingerprint", ""))
        if body.get("ref") or not body.get("citation_text"):
            data, name, meta = lib.fetch(body.get("ref", ""))
        else:
            data, name, meta = sources.fetch_cited_text(body["citation_text"][:2000])
    imported, fresh = lib.create_from_pdf(data, name, meta)
    return handler._import_result(imported, fresh, translate, None, citation=(ws, ref_id, fingerprint))
