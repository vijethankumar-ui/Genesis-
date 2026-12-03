"""Is the data in the vault the same as in the original file?

    python -m security_testing.check_data

Reads your real vault (it changes no data) and compares every stored genotype of every
well-known variant, and of 200 others chosen at random, with the 1000 Genomes file.
It reads the file in its own way, so a mistake in the code that loaded it would show.
"""

import gzip
import random
import sys

from app.core import config
from app.db.database import get_connection
from app.services import dataset_service as dataset
from app.services import question_service


def main() -> int:
    with get_connection() as conn:
        stored = {row["variant_id"] for row in conn.execute("SELECT variant_id FROM variants")}
    others = sorted(stored - set(dataset.WELL_KNOWN))
    wanted = (stored & set(dataset.WELL_KNOWN)) | set(random.sample(others, min(200, len(others))))
    looking_for, checked, wrong, samples = set(wanted), 0, 0, []

    with gzip.open(config.RAW_DIR / dataset.VCF_NAME, "rb") as file:
        for line in file:
            start = line[:80].split(b"\t")
            if start[0] == b"#CHROM":
                samples = line.decode().split()[9:]
            if len(start) < 3 or start[2].decode() not in looking_for:
                continue
            fields = line.decode().split()
            for record in question_service.vault().get_variant_records(fields[2]):
                if record["position"] != int(fields[1]):
                    continue
                looking_for.discard(fields[2])
                for sample, genotype in zip(samples, fields[9:], strict=True):
                    checked += 1
                    wrong += record["genotypes"][sample] != genotype
            if not looking_for:
                break

    print(f"{checked:,} genotypes in {len(wanted)} variants compared: {wrong:,} different, {len(looking_for)} variants not found.")
    return 1 if wrong or looking_for or not checked else 0


if __name__ == "__main__":
    sys.exit(main())
