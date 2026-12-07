
from pathlib import Path
import os

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

# Reuse the existing normalization rules.
# NOTE: This currently imports n3_v2, which also initializes
# the library and matcher. We should later move normalization
# into a lightweight standalone module.
from extraction.n3_v2 import normalize_text, compact_normalize

SOURCE_PATH = Path(os.environ["N3_LIBRARY_CSV"]).expanduser()
OUTPUT_PATH = SOURCE_PATH.with_name(
    SOURCE_PATH.stem + "_preprocessed.csv"
)

def preprocess_library():
    print("Loading original skill library...")
    df = pd.read_csv(SOURCE_PATH)

    print(f"Skills loaded: {len(df):,}")

    df["normalized_skill_name"] = (
        df["skill_name"]
        .apply(normalize_text)
    )

    df["compact_skill_name"] = (
        df["skill_name"]
        .apply(compact_normalize)
    )

    df.to_csv(OUTPUT_PATH, index=False)

    print(f"Saved preprocessed library: {OUTPUT_PATH}")

if __name__ == "__main__":
    preprocess_library()
