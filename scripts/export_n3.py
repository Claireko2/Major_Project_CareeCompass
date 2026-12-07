
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

NOTEBOOK_PATH = ROOT / "notebooks" / "22_N3_nGram_with_Setence_V2.ipynb"
OUTPUT_PATH = ROOT / "extraction" / "n3_v2.py"

with NOTEBOOK_PATH.open("r", encoding="utf-8") as file:
    notebook = json.load(file)

# Notebook cells 1–12 contain the initialization,
# extraction functions and consolidation.
# Cell 0 is pip install; cell 13 is batch execution;
# cell 14 is optional alias audit export.
selected_cells = range(1, 13)

parts = [
    "# N3 V2 - extracted from the original notebook",
    "# Do not edit matching rules until parity is verified.",
    "",
]

for index in selected_cells:
    cell = notebook["cells"][index]

    if cell["cell_type"] != "code":
        continue

    source = "".join(cell["source"])

    parts.append(f"\n# ORIGINAL NOTEBOOK CELL {index}\n")
    parts.append(source)
    parts.append("\n")

OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
OUTPUT_PATH.write_text(
    "\n".join(parts),
    encoding="utf-8"
)

print(f"Created: {OUTPUT_PATH}")
