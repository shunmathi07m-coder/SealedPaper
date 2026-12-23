"""PDF investigation report."""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .domain import ATTRIBUTION_NOTICE

WIDTH = A4[0] - 80


def render(path: Path, inv: dict, analysis: dict, history: list, chain_ok: bool,
           report_id: str, generated_at: str) -> None:
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    small = body.clone("small", fontSize=7.5, leading=9, wordWrap="CJK")

    def p(text, style=body):
        return Paragraph(escape(str(text if text not in (None, "") else "not available")), style)

    def table(rows, widths, header=True):
        t = Table([[p(c, small) for c in r] for r in rows],
                  colWidths=[WIDTH * w for w in widths], repeatRows=1 if header else 0)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")] +
                              ([("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke)]
                               if header else [])))
        return t

    a = analysis["assessment"]
    supported = inv.get("centre_id") is not None
    story = [Paragraph("Forensic Leak Investigation Report", styles["Title"]),
             p("CONFIDENTIAL: authorised investigators and auditors only."),
             table([["Investigation ID", inv["investigation_id"]],
                    ["Evidence ID", inv["evidence_id"]],
                    ["Report ID", report_id],
                    ["Investigator", inv["investigator_id"]],
                    ["Uploaded document SHA-256", inv["uploaded_file_hash"]],
                    ["Uploaded at (UTC)", inv["created_at"]],
                    ["Analysis timestamp (UTC)", analysis["completed_at"]],
                    ["Report generated (UTC)", generated_at]], [0.3, 0.7], False)]

    if analysis.get("banner"):
        story.insert(1, Paragraph(escape(analysis["banner"]), styles["Heading2"]))

    def section(title):
        story.extend([Spacer(1, 6), Paragraph(title, styles["Heading2"])])

    section("Conclusion")
    story.append(p(f"Outcome: {a['outcome']}. Evidence score: {a['score']} / 100."))
    story.extend(p(r) for r in a["reasons"])
    story.append(p(ATTRIBUTION_NOTICE))

    section("Detected fingerprint and attribution")
    if analysis["matches"]:
        story.append(table([["Fingerprint", "Method", "Quality", "Authenticated", "Registered paper",
                             "Registered centre"]] +
                           [[m["fingerprint_id"], m["method"], m["quality"], m["authenticated"],
                             m["paper_id"], m["centre_id"]] for m in analysis["matches"]],
                           [0.22, 0.18, 0.1, 0.14, 0.18, 0.18]))
    else:
        story.append(p("No registered fingerprint match."))
    story.append(p(f"Supported attribution: paper {inv['paper_id']}, centre {inv['centre_id']}, "
                   f"fingerprint {inv['fingerprint_id']}." if supported else
                   "The evidence does not support attributing this document to a centre."))

    section("Document integrity")
    story.append(table([["Check", "Performed", "Finding", "Sign of alteration"]] +
                       [[c["name"], "yes" if c["performed"] else "NO", c["detail"],
                         f"{c['flag']} ({c['strength']})" if c["flag"] else "-"]
                        for c in analysis["checks"]], [0.2, 0.1, 0.45, 0.25]))

    section("Blockchain verification")
    if analysis["blockchain"]:
        story.append(table([["Record / reference", "Status", "Hashes (local, chain)",
                             "Transaction, confirmations"]] +
                           [[f"{b['record_type']} {b['reference_id'] or ''}",
                             f"{b['status']}: {b['detail']}",
                             f"{b['expected_sha256'] or '-'}, {b['chain_sha256'] or '-'}",
                             f"{b['tx_hash'] or '-'}, {b['confirmations'] if b['confirmations'] is not None else '-'}"]
                            for b in analysis["blockchain"]], [0.22, 0.2, 0.29, 0.29]))
    else:
        story.append(p("Not performed: there is no registered assignment to verify."))

    section("Confidence assessment")
    story.append(table([["Component", "Points"]] +
                       [[k, v] for k, v in a["components"].items()], [0.6, 0.4]))
    story.append(p("This rule-based score has not been calibrated on real evaluation data "
                   "and is not a probability."))

    section("Evidence limitations")
    story.extend(p("- " + x) for x in analysis["limitations"])

    section("Evidence activity history")
    story.append(p("Hash chain verification: " + ("passed" if chain_ok else "FAILED")))
    story.append(table([["#", "Time (UTC)", "Action", "Actor", "Entry hash"]] +
                       [[e["seq"], e["timestamp"], e["action"], e["actor_id"], e["entry_hash"]]
                        for e in history], [0.05, 0.22, 0.2, 0.15, 0.38]))

    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=40, rightMargin=40,
                      title=f"Investigation {inv['investigation_id']}").build(story)
