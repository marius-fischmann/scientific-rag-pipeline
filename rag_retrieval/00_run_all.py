import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
PIPELINE_DIR = Path(__file__).resolve().parent
STEPS = [
    "01_chunk_corpus.py",
    "02_build_index.py",
]


def main():
    for step in STEPS:
        print(f"== running {step}")
        subprocess.run(
            [sys.executable, str(PIPELINE_DIR / step)],
            cwd=REPO_ROOT,
            check=True,
        )
    print("Retrieval index finished")


if __name__ == "__main__":
    main()
