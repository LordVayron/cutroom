import re
from dataclasses import dataclass
from html import unescape


class InvalidTransition(ValueError):
    pass


PROJECT_TRANSITIONS: dict[str, set[str]] = {
    "queued": {"ingesting", "scoring", "failed"},
    "ingesting": {"transcribing", "failed"},
    "transcribing": {"scoring", "failed"},
    "scoring": {"ready", "failed"},
    "ready": {"rendering", "review", "scoring", "failed"},
    "rendering": {"review", "ready", "failed"},
    "review": {"approved", "rendering", "scoring", "failed"},
    "approved": {"rendering", "scoring"},
    "failed": {"queued", "ready"},
}


def require_transition(current: str, target: str) -> None:
    if target not in PROJECT_TRANSITIONS.get(current, set()):
        raise InvalidTransition(f"Project cannot move from {current!r} to {target!r}")


def project_status_after_clip_approval(current: str) -> str:
    """Approve a completed clip without interrupting other active renders."""
    if current == "rendering":
        return current
    if current != "approved":
        require_transition(current, "approved")
    return "approved"


@dataclass(frozen=True)
class TimedWord:
    start_seconds: float
    end_seconds: float
    text: str


@dataclass(frozen=True)
class TimedText:
    start_seconds: float
    end_seconds: float
    text: str
    words: tuple[TimedWord, ...] = ()


def clean_caption_text(text: str) -> str:
    """Remove caption-provider control marks without changing spoken punctuation."""
    cleaned = unescape(text).replace("\u200b", "").replace("\ufeff", "")
    cleaned = re.sub(r"(?:^|\s)>>+(?=\s|$)", " ", cleaned)
    cleaned = cleaned.replace("♪", " ")
    return re.sub(r"\s+", " ", cleaned).strip()


@dataclass(frozen=True)
class Candidate:
    title: str
    start_seconds: float
    end_seconds: float
    score: float
    rationale: str
    series_id: str | None = None
    series_index: int | None = None
    series_count: int | None = None
    series_eligible: bool = False
    long_clip_eligible: bool = False


STANDARD_CLIP_MAX_SECONDS = 55
MAX_CLIP_SECONDS = 120


HOOK_WORDS = {
    "cambio", "error", "verdad", "problema", "nunca", "cómo", "aprendí", "porque",
    "actually",
    "because",
    "but",
    "change",
    "changed",
    "difference",
    "exactly",
    "first",
    "hardest",
    "how",
    "important",
    "learned",
    "mistake",
    "never",
    "problem",
    "realized",
    "reason",
    "secret",
    "surprise",
    "truth",
    "what",
    "why",
    "without",
}

PROMO_PHRASES = {
    "sponsored by", "use code ", "patrocinado por", "código de descuento",
    "brought to you",
    "check out",
    "discount code",
    "follow us",
    "promo code",
    "show notes",
    "subscribe",
    "today's sponsor",
}

STRONG_PHRASES = {
    "me di cuenta", "el problema es", "la verdad es", "por qué",
    "changed my life",
    "here's the thing",
    "i learned",
    "i realized",
    "most people",
    "the problem is",
    "the reason",
    "the truth is",
    "what happens",
    "you have to",
}


def _title_for(text: str, start: float) -> str:
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", text) if part.strip()]
    if not sentences:
        return f"Moment at {int(start)}s"

    def sentence_value(sentence: str) -> tuple[int, int]:
        words = [word.strip(".,!?—:;\"'").lower() for word in sentence.split()]
        signals = len(set(words) & HOOK_WORDS) + int("?" in sentence) + int("!" in sentence)
        useful_length = int(6 <= len(words) <= 20)
        return signals + useful_length, -abs(12 - len(words))

    sentence = max(sentences, key=sentence_value)
    words = sentence.replace("?", "").replace("!", "").split()
    title = " ".join(words[:10]).strip(".,:;—\"'")
    return title[:160] or f"Moment at {int(start)}s"


def ranges_overlap(
    start: float, end: float, ranges: list[tuple[float, float]], padding: float = 0
) -> bool:
    return any(
        start < range_end + padding and end > range_start - padding
        for range_start, range_end in ranges
    )


PAYOFF = re.compile(
    r"\b(?:that.s why|the result|turned out|finally|the lesson|we learned|it worked|"
    r"so we|instead we|al final|por eso|aprend[ií]mos|la lecci[oó]n|result[oó] que|"
    r"el resultado|funcion[oó])\b", re.I,
)
STAKES = re.compile(
    r"\b(?:lost|risked|failed|afraid|fired|cost us|mistake|nearly|wrong|"
    r"perd[ií]|perdimos|riesgo|miedo|error|fracaso|equivoqu[eé])\b", re.I,
)
DEPENDENT = re.compile(
    r"^(?:as i said|like i said|that thing|and then|you know|como dije|y entonces)\b", re.I,
)


def story_strength(text: str) -> tuple[float, list[str]]:
    words = text.split()
    opening = " ".join(words[:18])
    closing = " ".join(words[len(words) // 2:])
    complete = text.endswith((".", "!", "。", "！"))
    stakes = bool(STAKES.search(opening))
    payoff = complete and bool(PAYOFF.search(closing))
    evidence = bool(re.search(r"\d+[%$]?|\b(?:doubled|halved|duplicamos)\b", closing))
    delta = 0.04 * stakes - 0.06 * bool(DEPENDENT.match(text))
    reasons = []
    if payoff:
        delta += 0.055 + 0.045 * stakes + 0.025 * evidence
        reasons.append("stakes and resolution" if stakes else "explicit takeaway")
    if "?" in opening and complete and len(text.split("?", 1)[1].split()) >= 10:
        delta += 0.04
        reasons.append("opening question with follow-through")
    if "?" in text and len(text.rsplit("?", 1)[1].split()) < 5:
        delta -= 0.085
    trigrams = list(zip(words, words[1:], words[2:], strict=False))
    if trigrams and len(set(trigrams)) < 0.65 * len(trigrams):
        delta -= 0.09
    return delta, reasons


def rank_candidates(
    segments: list[TimedText],
    limit: int = 10,
    excluded_ranges: list[tuple[float, float]] | None = None,
) -> list[Candidate]:
    """Rank non-overlapping transcript windows with a deterministic, explainable heuristic."""
    if not segments:
        return []

    scored: list[Candidate] = []
    excluded_ranges = excluded_ranges or []
    for index, segment in enumerate(segments):
        start = segment.start_seconds
        # Caption providers split speech at different intervals. Prefer a sentence
        # or breath near 35 seconds, without crossing a break or a previous cut.
        endings = []
        for stop in range(index, len(segments)):
            item = segments[stop]
            span = item.end_seconds - start
            if span > STANDARD_CLIP_MAX_SECONDS:
                break
            if stop > index and item.start_seconds - segments[stop - 1].end_seconds > 4:
                break
            if ranges_overlap(start, item.end_seconds, excluded_ranges, padding=3):
                break
            if span < 18:
                continue
            pause = (stop + 1 == len(segments)
                     or segments[stop + 1].start_seconds - item.end_seconds >= 0.5)
            line = item.text.rstrip()
            boundary = 14 if line.endswith((".", "!", "。", "！")) else 0
            if line.endswith(("?", "？")) and stop + 1 < len(segments):
                boundary -= 15
            if line.endswith((",", ":", "—", "…")):
                boundary -= 12
            if boundary > 0 and PAYOFF.search(line):
                boundary += 12
            elif boundary > 0 and stop + 1 < len(segments):
                following = segments[stop + 1]
                if (following.end_seconds - start <= STANDARD_CLIP_MAX_SECONDS
                        and following.start_seconds - item.end_seconds < 2
                        and PAYOFF.search(following.text)):
                    boundary -= 8
            endings.append((boundary + 6 * pause - abs(span - 35), stop))
        if not endings:
            continue
        _, last = max(endings)
        window = segments[index : last + 1]
        end = window[-1].end_seconds
        text = " ".join(item.text for item in window)
        normalized = re.sub(r"\s+", " ", text).strip()
        lowered = normalized.lower()
        word_list = [word.strip(".,!?—:;\"'").lower() for word in normalized.split()]
        words = set(word_list)
        if len(word_list) < 16:
            continue
        hook_hits = len(words & HOOK_WORDS)
        strong_hits = sum(phrase in lowered for phrase in STRONG_PHRASES)
        promo_hits = sum(phrase in lowered for phrase in PROMO_PHRASES)
        if any(marker in lowered for marker in (
            "sponsored by", "brought to you by", "promo code", "discount code",
            "patrocinado por", "código de descuento",
        )):
            continue
        opening = " ".join(word_list[:12]).strip("¿¡")
        early_hook = bool(set(opening.split()) & HOOK_WORDS or "?" in normalized[:75])
        answered = "?" in normalized and len(normalized.split("?", 1)[1].split()) >= 10
        clean_start = (index == 0 or segments[index - 1].text.rstrip().endswith((".", "!", "?"))
                       or start - segments[index - 1].end_seconds >= 0.5)
        punctuation = int("?" in normalized) + int("!" in normalized)
        duration = end - start
        words_per_second = len(word_list) / duration
        pace_score = max(0.0, 1 - abs(words_per_second - 2.3) / 2.3)
        diversity = len(words) / len(word_list)
        score = (
            0.35
            + min(hook_hits, 6) * 0.035
            + min(strong_hits, 3) * 0.055
            + min(punctuation, 2) * 0.035
            + int(any(character.isdigit() for character in normalized)) * 0.025
            + early_hook * 0.045 + answered * 0.05 + clean_start * 0.04
            + normalized.endswith((".", "!")) * 0.035
            - normalized.endswith(("?", ",", "…")) * 0.09
            + pace_score * 0.07
            + diversity * 0.08
            - promo_hits * 0.32
        )
        delta, signals = story_strength(normalized)
        # Retain headroom for personalization even on keyword-heavy passages.
        raw = score + delta
        score = round(max(0.05, min(0.96, raw - 0.65 * max(0, raw - 0.8))), 3)
        if answered:
            signals.append("question followed by an explanation")
        elif early_hook:
            signals.append("early hook")
        if strong_hits:
            signals.append(f"{strong_hits} strong phrase{'s' if strong_hits != 1 else ''}")
        if hook_hits:
            signals.append(f"{hook_hits} hook term{'s' if hook_hits != 1 else ''}")
        if normalized.endswith((".", "!")):
            signals.append("complete thought")
        rationale = "; ".join(signals[:3]) or "clear, self-contained passage"
        title = _title_for(normalized, start)
        scored.append(Candidate(title, start, end, score, rationale))

    selected: list[Candidate] = []
    for candidate in sorted(scored, key=lambda item: (-item.score, item.start_seconds)):
        overlaps = any(
            candidate.start_seconds < existing.end_seconds
            and candidate.end_seconds > existing.start_seconds
            for existing in selected
        )
        if not overlaps:
            selected.append(candidate)
        if len(selected) == limit:
            break

    return sorted(selected, key=lambda item: (-item.score, item.start_seconds))
