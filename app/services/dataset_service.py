"""Loading the 1000 Genomes data (phase 3, chromosome 22) into the encrypted vault.

The file has 2,504 real, anonymous people and about 1.1 million variants. Each one
becomes a signed, encrypted record of about 50 KB, so all of them would need some
60 GB. GENESIS loads a few thousand instead: every well-known variant below, and
common ones spread evenly along the rest of the chromosome.
"""

import gzip
import random
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from app.core.config import PURPOSES
from app.services import audit_service as audit
from app.services.consent_service import GENOMIC_DATA, RESEARCHER

VCF_NAME = "ALL.chr22.phase3_shapeit2_mvncall_integrated_v5a.20130502.genotypes.vcf.gz"
VCF_URL = f"https://ftp-trace.ncbi.nih.gov/1000genomes/ftp/release/20130502/{VCF_NAME}"
VCF_BYTES = 214453750

START, END = 16_050_000, 51_250_000  # the part of chromosome 22 with data (build GRCh37)
COMMON = (0.05, 0.95)

WELL_KNOWN = {
    "rs4680": ("COMT", "Affects how fast the brain clears dopamine"),
    "rs5751876": ("ADORA2A", "Linked to how strongly caffeine is felt"),
    "rs738409": ("PNPLA3", "Linked to fat building up in the liver"),
    "rs855791": ("TMPRSS6", "Linked to iron levels in the blood"),
    "rs73885319": ("APOL1", "One of the two G1 changes linked to kidney disease"),
    "rs60910145": ("APOL1", "The other G1 change linked to kidney disease"),
    "rs3892097": ("CYP2D6", "Stops an enzyme that breaks down many medicines"),
    "rs1065852": ("CYP2D6", "Slows an enzyme that breaks down many medicines"),
}

ENROLLED = 2400  # everyone else is kept for people who join through the app


def choose_variants(path: Path, wanted: int) -> Iterator[dict]:
    """Read the file once and yield the well-known variants and about ``wanted`` others."""
    width = (END - START) / wanted
    filled = set()
    samples: list[str] = []
    with gzip.open(path, "rt", encoding="ascii") as lines:
        for line in lines:
            if line[0] == "#":
                if line.startswith("#CHROM"):
                    samples = line.rstrip("\n").split("\t")[9:]
                continue
            # Split only the start of the line: the genotypes are 10,000 characters.
            chromosome, position, name, reference, alternate, _, passed, info, _ = line.split("\t", 9)[:9]
            known = WELL_KNOWN.get(name)
            part = int((int(position) - START) / width)
            if known is None and (
                part in filled or passed != "PASS" or not name.startswith("rs") or ";" in name
                or len(reference) != 1 or len(alternate) != 1
            ):
                continue
            if known is None:
                frequency = float(next(f for f in info.split(";") if f.startswith("AF="))[3:])
                if not COMMON[0] <= frequency <= COMMON[1]:
                    continue
                filled.add(part)
            genotypes = [value.split(":", 1)[0] for value in line.rstrip("\n").split("\t")[9:]]
            gene, about = known or (None, None)
            yield {
                "record": {"chromosome": chromosome, "position": int(position), "variant_id": name,
                           "reference": reference, "alternate": alternate, "genotypes": dict(zip(samples, genotypes, strict=True))},
                "gene": gene, "about": about,
            }


def load(conn, repository, path: Path, wanted: int, report=print) -> int:
    """Store the chosen variants. Anything already stored is skipped, so this can be run again."""
    done = {row["variant_id"] for row in conn.execute("SELECT variant_id FROM variants")}
    samples, added = None, 0
    for chosen in choose_variants(path, wanted):
        record = chosen["record"]
        samples = samples or list(record["genotypes"])
        if record["variant_id"] in done:
            continue
        repository.store_record(record)
        conn.execute(
            "INSERT INTO variants VALUES (%(variant_id)s, %(chromosome)s, %(position)s, %(reference)s, %(alternate)s, %(gene)s, %(about)s)",
            {**record, "gene": chosen["gene"], "about": chosen["about"]},
        )
        done.add(record["variant_id"])
        added += 1
        if added % 100 == 0:
            conn.commit()
            report(f"  {added} variants stored")
    if added:
        audit.record(conn, "DATA_LOADED", variants=added, source=path.name)
    if samples:
        _enrol(conn, samples)
    return added


def _enrol(conn, samples: list[str]) -> None:
    """Give every sample a research ID, and most of them simulated permissions.

    The genotypes are real. The permissions are not: the 1000 Genomes volunteers
    agreed to open publication, not to anything in this app.
    """
    if conn.execute("SELECT 1 FROM participants LIMIT 1").fetchone():
        return
    chance = random.Random(22)  # the same people agree to the same things on every computer
    samples = sorted(samples)
    chance.shuffle(samples)     # so a research ID says nothing about the order of the dataset
    now = datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO participants VALUES (%s, %s, %s)",
            [(f"P-{n:04d}", sample, n <= ENROLLED) for n, sample in enumerate(samples, start=1)],
        )
        cur.executemany(
            """
            INSERT INTO consent_policies (policy_id, subject_id, data_scope, approved_purpose, recipient_role, expiry_date, created_by)
            VALUES (%s, %s, %s, %s, %s, %s, 'simulation')
            """,
            [(uuid4(), f"P-{n:04d}", GENOMIC_DATA, purpose, RESEARCHER, now + timedelta(days=chance.choice([365, 730, 1095])))
             for n in range(1, min(ENROLLED, len(samples)) + 1) for purpose in PURPOSES if chance.random() < 0.55],
        )
    audit.record(conn, "SIMULATED_CONSENT_LOADED", people=min(ENROLLED, len(samples)),
                 reason="Made-up choices for the public 1000 Genomes samples.")
