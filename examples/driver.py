"""Example external driver contract; synthetic only, no commercial solver."""
import csv
import json
import sys
from pathlib import Path

def main():
    input_file, output_file = map(Path, sys.argv[1:])
    spec = json.loads(input_file.read_text(encoding="utf-8"))
    with output_file.open("x", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["time", "response"])
        for i in range(spec["time"]["count"]):
            t = spec["time"]["start"] + i * spec["time"]["step"]
            writer.writerow([t, spec["parameters"]["amplitude"] / (1 + t)])
if __name__ == "__main__":
    main()
