import re


def without_key_moments(text: str) -> str:
    """Omit the retired final section and agent file notices from generated and saved call analyses."""
    # The hosted agent sometimes reports a sandbox file ("Saved the analysis to [x.md](/workspace/...)"); users must not see it.
    text = re.sub(r"(?im)^[ \t]*(?:Saved|Salv[ao]|Salvei)\b[^\n]*\]\((?:sandbox:)?/(?:workspace|mnt)/[^)]*\)[^\n]*\n*", "", text)
    return re.split(
        r"(?im)^[ \t]*(?:#{1,6}[ \t]+)?(?:\*\*)?5\.[ \t]+(?:Key moments|Momentos principais)\b",
        text, maxsplit=1,
    )[0].rstrip()


# Page furniture that transcript archives print above the call (quote, chart links, the site's own summary).
_PAGE_LINE = re.compile(
    r"(?i)^(?:[-+]?[\d.,]+%?|[-+]?[\d.,]+\s*\([-+]?[\d.,]+%\)|at close:?|after-hours:?|pre-market:?|real-time price.*|"
    r"(?:nasdaq|nyse|bvmf)\s*:.*|full chart|watchlist|alerts|compare|slides|earnings release|play audio|"
    r"download transcript|.*view all transcripts|[a-z]{3}\s+\d{1,2},\s+\d{4},\s+\d{1,2}:\d{2}\s*[ap]m.*)$")


def transcript_for_model(text: str) -> str:
    """Drop the archive page's quote lines and its own summary, so the model reads only what was said on the call."""
    lines = (text or "").splitlines()
    head, rest = lines[:40], lines[40:]
    kept, skip_summary = [], False
    for line in head:
        stripped = line.strip()
        if skip_summary:
            skip_summary = False
            continue
        if stripped.lower() == "summary":
            skip_summary = True  # the next line is the site's summary, not the company's words
            continue
        if _PAGE_LINE.match(stripped):
            continue
        kept.append(line)
    return "\n".join(kept + rest).strip()


def previous_period(ano, trimestre):
    """The quarter before (ano, trimestre) as ('2026', '4T'), in the same fiscal calendar."""
    match = re.fullmatch(r"(?:([1-4])[TQ]?|[TQ]([1-4]))", str(trimestre).strip().upper())
    if not match or not re.fullmatch(r"\d{4}", str(ano).strip()):
        return None
    year, quarter = int(ano), int(match[1] or match[2])
    return (str(year - 1), "4T") if quarter == 1 else (str(year), f"{quarter - 1}T")


SOURCE_LIMITS = {"release": 60000, "previous_release": 40000, "previous_call": 50000}
SOURCE_TITLES = {
    "release": "EARNINGS RELEASE FOR THIS QUARTER",
    "previous_release": "EARNINGS RELEASE OF THE PREVIOUS QUARTER (includes the guidance given for this quarter)",
    "previous_call": "TRANSCRIPT OF THE PREVIOUS QUARTER'S CALL",
}


def call_sources(release="", previous_release="", previous_call=""):
    """Reference material placed before the transcript: the quarter's numbers and what was said a quarter ago."""
    parts = []
    for key, text in (("release", release), ("previous_release", previous_release), ("previous_call", previous_call)):
        if text and text.strip():
            parts.append(f"--- {SOURCE_TITLES[key]} ---\n{text.strip()[:SOURCE_LIMITS[key]]}")
    return "\n\n".join(parts)
