"""Variant arithmetic: chromosome names, allele trimming, strand flips and SPDI matching.

Everything here is pure (no network), because these are the steps where a small slip
silently turns a report about one variant into a report about another.
"""
from __future__ import annotations

from dataclasses import dataclass

from shared.schemas import VariantInput


class VariantError(ValueError):
    """The variant itself is the problem; the message is written for the person who typed it."""


_COMPLEMENT = str.maketrans("ACGTN", "TGCAN")


def bare_chrom(chrom: str) -> str:
    """'chr7' -> '7'."""
    return chrom[3:] if chrom.lower().startswith("chr") else chrom


def reverse_complement(bases: str | None) -> str | None:
    if bases is None:
        return None
    return bases.upper().translate(_COMPLEMENT)[::-1]


@dataclass(frozen=True)
class Minimal:
    """A variant with the bases shared by ref and alt removed.

    `pos` is the 1-based position of the first changed base. For a pure insertion
    `ref` is empty and `pos` is the base immediately after the insertion point.
    """
    pos: int
    ref: str
    alt: str


def trim(pos: int, ref: str, alt: str) -> Minimal:
    while ref and alt and ref[-1] == alt[-1]:
        ref, alt = ref[:-1], alt[:-1]
    while ref and alt and ref[0] == alt[0]:
        ref, alt, pos = ref[1:], alt[1:], pos + 1
    return Minimal(pos, ref, alt)


def vep_region(v: VariantInput) -> tuple[str, str]:
    """Region and allele for Ensembl's `/vep/human/region/{region}/{allele}`.

    Ensembl writes an insertion as a region whose start is one more than its end, and
    a deletion as the deleted bases with allele '-'.
    """
    m = trim(v.pos, v.ref, v.alt)
    end = m.pos + len(m.ref) - 1
    return f"{bare_chrom(v.chrom)}:{m.pos}-{end}:1", m.alt or "-"


def left_align(v: VariantInput, upstream: str) -> VariantInput:
    """Shift an indel as far left as it will go, the form gnomAD and VCF files use.

    `upstream` is the reference sequence that ends at the base just before the first
    changed base. An unshifted indel is not found in gnomAD and would look absent.
    """
    m = trim(v.pos, v.ref, v.alt)
    if len(m.ref) == len(m.alt) or (m.ref and m.alt) or not upstream:
        return v
    pos, bases, left = m.pos, m.ref or m.alt, upstream.upper()
    while len(left) > 1 and left[-1] == bases[-1]:
        bases = left[-1] + bases[:-1]
        left = left[:-1]
        pos -= 1
    anchor = left[-1]
    ref, alt = (anchor + bases, anchor) if m.ref else (anchor, anchor + bases)
    return v.model_copy(update={"pos": pos - 1, "ref": ref, "alt": alt})


def matches_spdi(v: VariantInput, spdi: str | None) -> bool:
    """True when `spdi` (GRCh38, as ClinVar's canonical_spdi) is exactly this change.

    SPDI spells out the whole repeat an indel sits in, so the same deletion can be
    written with different bases. We apply our change inside the SPDI's deleted
    sequence and compare the result with its inserted sequence. The caller is
    responsible for having searched the right chromosome.
    """
    parts = (spdi or "").split(":")
    if len(parts) != 4 or not parts[1].isdigit():
        return False
    start, deleted, inserted = int(parts[1]), parts[2].upper(), parts[3].upper()
    m = trim(v.pos, v.ref, v.alt)
    offset = (m.pos - 1) - start
    if offset < 0 or offset + len(m.ref) > len(deleted):
        return False
    if deleted[offset:offset + len(m.ref)] != m.ref:
        return False
    return deleted[:offset] + m.alt + deleted[offset + len(m.ref):] == inserted


def check_reference(v: VariantInput, genome_ref: str | None) -> None:
    """Raise VariantError when the reference allele is not what the genome has there."""
    m = trim(v.pos, v.ref, v.alt)
    expected = (genome_ref or "").upper()
    if not m.ref or not expected or expected == "-" or expected == m.ref:
        return
    hint = "Check the position, the alleles and the genome build."
    if reverse_complement(m.ref) == expected:
        hint = (
            "Your alleles look like they were copied from the coding (c.) notation of a gene on the "
            f"reverse strand. On the genome this change is probably {expected}>{reverse_complement(m.alt) or '-'}."
        )
    raise VariantError(
        f"The reference allele does not match the {v.assembly} genome: at {v.chrom}:{m.pos} the genome "
        f"has {expected}, but you entered {m.ref}. {hint} No report was produced, because it would "
        "describe a different variant."
    )
