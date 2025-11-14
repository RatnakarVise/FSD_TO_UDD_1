import re
import logging
from typing import Dict, List
from .section_mapper import SectionMapper

logger = logging.getLogger("SECTION_EXTRACTOR")

# Matches:
#   SECTION 3: Purpose
#   SECTION 6.5: Selection Screen
SECTION_HEADER_REGEX = re.compile(
    r"(?m)^\s*SECTION\s+(\d+(?:\.\d+)*)\s*[:\-]\s*(.*)$",
    re.IGNORECASE
)


# ============================================================
# PARSE FSD SECTION HEADERS
# ============================================================

def parse_fsd_sections(fsd_text: str) -> Dict[str, str]:
    logger.info("🔎 Parsing FSD sections from raw text...")

    sections = {}
    matches = list(SECTION_HEADER_REGEX.finditer(fsd_text))
    logger.debug(f"📌 Total SECTION headers detected: {len(matches)}")

    for i, match in enumerate(matches):
        section_number = match.group(1).strip()  # e.g., "3", "6.5"
        section_title = match.group(2).strip()

        logger.info(f"➡ Extracting FSD SECTION {section_number} — {section_title}")

        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(fsd_text)

        content = fsd_text[start:end].strip()
        sections[section_number] = content

        logger.debug(
            f"   ✔ SECTION {section_number} extracted "
            f"(chars: {len(content)})"
        )

    logger.info(f"✔ Completed FSD section parsing. Total sections: {len(sections)}")
    return sections


# ============================================================
# APPLY MAPPING (FSD → UDD)
# ============================================================

def extract_relevant_fsd_slice(
    fsd_text: str,
    udd_section: str,
    mapper: SectionMapper
) -> str:

    logger.info(f"📘 Extracting FSD content for UDD section: '{udd_section}'")

    fs_sections = parse_fsd_sections(fsd_text)
    mapped_keys: List[str] = mapper.keywords_for(udd_section)

    logger.debug(f"🔗 Mapping keys for '{udd_section}': {mapped_keys}")

    combined = []

    for key in mapped_keys:
        k = key.strip()
        if k in fs_sections:
            logger.info(f"   ✔ Mapped FSD SECTION {k} → Included in UDD.{udd_section}")
            combined.append(fs_sections[k])
        else:
            logger.warning(f"   ⚠ Mapping key '{k}' NOT FOUND in FSD.")

    if combined:
        logger.info(
            f"✔ Final combined FSD slice length for '{udd_section}': "
            f"{sum(len(c) for c in combined)} characters"
        )
        return "\n\n".join(combined)

    logger.warning(
        f"⚠ No mapped FSD sections found for '{udd_section}'. "
        f"Falling back to FULL FSD text."
    )
    return fsd_text
