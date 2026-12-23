"""Creates a dummy exam paper used only as a TEST FIXTURE (paper generation is out of scope)."""
from __future__ import annotations

import sys
from pathlib import Path

import pymupdf

QUESTIONS = [
    "Explain the difference between a process and a thread with one example of each.",
    "Derive the time complexity of binary search and state its precondition.",
    "A train 150 m long crosses a pole in 12 seconds. Find its speed in km/h.",
    "State Ohm's law. A 12 ohm resistor carries 0.5 A; find the voltage across it.",
    "Define normalisation and describe third normal form in your own words.",
    "Solve 3x + 7 = 2x - 5 and verify your answer by substitution.",
]


def build(pages: int = 3, figure: bool = False) -> bytes:
    doc = pymupdf.open()
    for n in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_text((180, 50), "SAMPLE EXAMINATION PAPER (DUMMY)", fontsize=12, fontname="hebo")
        page.insert_text((60, 68), f"Page {n + 1} of {pages}. Answer all questions.", fontsize=9)
        y = 100
        for i in range(6):
            number = n * 6 + i + 1
            page.insert_textbox(pymupdf.Rect(60, y, 535, y + 50),
                                f"Q{number}. {QUESTIONS[(n * 2 + i) % 6]}  [{2 + (i % 4)} marks]", fontsize=11)
            y += 56 if figure else 112
        if figure:
            page.draw_rect(pymupdf.Rect(80, 470, 515, 620), fill=(0.8, 0.8, 0.8))
            page.draw_circle((300, 545), 55, fill=(0.3, 0.3, 0.3))
            page.insert_text((250, 640), "Figure 1. Study the diagram.", fontsize=10)
    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "sample_original.pdf")
    out.write_bytes(build())
    print(out)
