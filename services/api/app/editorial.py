"""Episode context and transcript-grounded editorial evidence."""

import re
from collections import Counter
from dataclasses import replace
from math import log

from app.domain import TimedText
from app.taste import _tokens, candidate_text

TURN = re.compile(
    r"\b(?:instead|until|but then|turned out|actually|wrong|lost|failed|surprised|"
    r"unexpected|result|finally|pero|hasta que|perdí|fracasé|resultado|al final)\b", re.I
)
QUANTITY = re.compile(r"(?<!\w)[$€£]?\d[\d,.]*%?")
FILLER = re.compile(r"^(?:um|uh|well|okay|basically|eh|bueno|este|pues)\b", re.I)


def episode_map(segments, maximum=24):
    """Summarize all passages into chronological topic blocks with source quotes."""
    if not segments:
        return []
    size = max(6, (len(segments) + maximum - 1) // maximum)
    blocks = [segments[i:i + size] for i in range(0, len(segments), size)]
    counts = [Counter(_tokens(" ".join(s.text for s in block))) for block in blocks]
    frequency = Counter(word for count in counts for word in count)
    result = []
    for block, count in zip(blocks, counts, strict=True):
        weights = {w: log(1+n) * log(1+len(blocks)/frequency[w]) for w, n in count.items()}
        terms = sorted(weights, key=weights.get, reverse=True)[:6]
        key = max(block, key=lambda s: sum(weights[t] for t in set(_tokens(s.text)) & set(terms)))
        result.append({"at": block[0].start_seconds, "topics": terms, "quote": key.text[:220]})
    return result


def signals(text):
    items = []
    if "?" in text[:100] and len(text.split("?", 1)[-1].split()) >= 8:
        items.append("question and answer")
    if TURN.search(text):
        items.append("turning point")
    if QUANTITY.search(text):
        items.append("specific figure")
    if re.search(r"\b(?:terrified|shocked|regret|afraid|cried|miedo|lloré|sorprendió)\b",
                 text, re.I):
        items.append("emotional stakes")
    return items


QUESTION = re.compile(r"\b(?:why|what if|how come|secret|nobody|por qué|secreto|nadie)\b", re.I)
UTILITY = re.compile(
    r"\b(?:how to|steps?|tips?|avoid|mistakes?|try|cómo|pasos?|evita|error)\b", re.I)
CONFLICT = re.compile(
    r"\b(?:disagree|myth|lie|controversial|never|impossible|mito|mentira|nunca|imposible)\b", re.I
)
EMOTION = re.compile(
    r"\b(?:terrified|shocked|regret|afraid|cried|panic|love|hate|proud|lost|failed|"
    r"miedo|lloré|sorprendió|pánico|amor|odio|orgullo|perdí|fracasé)\b", re.I
)
CORRECTION = re.compile(
    r"\b(?:correction|i was wrong|i misspoke|to clarify|let me correct|"
    r"me equivoqué|para aclarar|rectifico|corrección)\b", re.I
)


def potential(text):
    """Transparent editorial rubric. Values are points out of 100."""
    opening = " ".join(text.split()[:15])
    question = "?" in opening or "¿" in opening or bool(QUESTION.search(opening))
    contrast = bool(CONFLICT.search(text))
    turn = bool(TURN.search(text))
    utility = bool(UTILITY.search(text))
    number = bool(QUANTITY.search(text))
    emotional = len(set(w.casefold() for w in EMOTION.findall(text)))
    complete = text.rstrip().endswith((".", "!", "?", "。", "！", "？"))
    fast = not FILLER.match(opening) and bool(opening)
    scores = {
        "hook": 25*fast + 30*question + 20*bool(QUANTITY.search(opening))
                + 25*bool(TURN.search(opening) or EMOTION.search(opening)
                          or UTILITY.search(opening) or CONFLICT.search(opening)),
        "curiosity": 40*question + 30*turn + 30*contrast,
        "emotion": min(60, 30*emotional) + 20*turn + 10*contrast + 10*("!" in text),
        "shareability": 30*utility + 20*number + 20*complete + 15*contrast + 15*turn,
    }
    return scores


def story_context(segments, start, end, text):
    """Retrieve related passages outside a candidate, prioritizing later corrections."""
    terms = set(_tokens(text))
    related = []
    for i, segment in enumerate(segments):
        before = segment.end_seconds <= start
        if not before and segment.start_seconds < end:
            continue
        correction = not before and bool(CORRECTION.search(segment.text))
        quote = segment.text
        if correction and i+1 < len(segments):
            quote += " " + segments[i+1].text
        overlap = terms.intersection(_tokens(quote))
        if len(overlap) < 2:
            continue
        kind = "correction" if correction else "setup" if before else "follow-up"
        related.append((len(overlap), kind, segment.start_seconds, quote[:260]))
    evidence = {}
    for _, kind, at, quote in sorted(related, reverse=True):
        evidence.setdefault(kind, {"at": at, "quote": quote, "kind": kind})
    return list(evidence.values())


CONTEXT_START = re.compile(
    r"^(?:as i said|like i said|as we discussed|that's why|as mentioned|"
    r"como dije|como te decía|por eso|como mencioné)\b", re.I
)
PROMO = re.compile(
    r"\b(?:sponsored by|promo code|use code|link in the description|"
    r"patrocinado por|código de descuento|enlace en la descripción)\b", re.I
)


def opening_style(text):
    if "?" in text or "¿" in text:
        return "Question"
    if QUANTITY.search(text):
        return "Specific figure"
    if TURN.search(text) or CONFLICT.search(text):
        return "Contrast"
    if UTILITY.search(text):
        return "Practical tip"
    if EMOTION.search(text):
        return "Emotion"
    return "Direct"


def shortlist_stories(candidates, segments):
    """Prefer independent stories over ads, repeated lines and unresolved fragments."""
    clean, reserve = [], []
    for item in candidates:
        if item.series_id:
            clean.append(item)
            continue
        text = candidate_text(item, segments).strip()
        phrases = [s.text.strip().casefold() for s in segments
                   if s.start_seconds < item.end_seconds and s.end_seconds > item.start_seconds]
        repeated = len(phrases) >= 4 and len(set(phrases)) <= len(phrases) / 2
        unfinished = text.endswith((",", ":", "—", "…", "..."))
        dependent = CONTEXT_START.search(text) and (
            unfinished or not text.endswith((".", "!", "。", "！"))
        )
        if repeated or dependent or PROMO.search(text[:180]):
            reserve.append(item)
        elif unfinished or CONTEXT_START.search(text):
            clean.append(replace(item, score=max(0.01, round(item.score - 0.08, 3))))
        else:
            clean.append(item)
    if any(c.series_id for c in clean):
        return clean
    return sorted(clean, key=lambda c: -c.score) or reserve[:1]


def balanced_feedback(manual, completion, engagement):
    """Reserve recent editor decisions even for brands with many published cuts."""
    return completion[-25:] + engagement[-25:] + manual[-50:]


def personalize(candidates, segments, feedback):
    """Bound historical influence so weak passages cannot dominate a new topic."""
    votes = Counter()
    for item in feedback[-100:]:
        for word in set(_tokens(item.title)):
            weight = 2 if item.reason in {"relative completion", "relative engagement"} else 1
            votes[word] += weight if item.decision == "approved" else -weight
    ranked = []
    for item in candidates:
        text = candidate_text(item, segments)
        cues = signals(text)
        match = sum(votes[t] for t in set(_tokens(text)) if abs(votes[t]) >= 2)
        bonus = max(-0.055, min(0.055, match * 0.008))
        scores = potential(text)
        context = story_context(segments, item.start_seconds, item.end_seconds, text)
        correction = any(s["kind"] == "correction" for s in context)
        impact = sum(scores.values()) / 400 if cues or max(scores.values()) >= 50 else 0
        adjustment = bonus + impact*0.09 - 0.04*bool(FILLER.match(text)) - 0.16*correction
        score = round(max(0.01, min(0.99, item.score + adjustment)), 3)
        reason = "; ".join([item.rationale, *cues][:3])
        ranked.append(replace(item, score=score, rationale=reason))
    # Keep alternate topics ahead of near-verbatim repeats without deleting them.
    seen = []
    varied = []
    for item in sorted(ranked, key=lambda item: -item.score):
        words = _tokens(candidate_text(item, segments))
        phrases = set(zip(words, words[1:], strict=False))
        duplicate = len(phrases) >= 6 and any(
            len(phrases & prior) / len(phrases | prior) >= 0.55 for prior in seen
        )
        if duplicate:
            item = replace(item, score=round(max(0.01, item.score - 0.15), 3),
                           rationale=item.rationale + "; similar passage")
        else:
            seen.append(phrases)
        varied.append(item)
    return sorted(varied, key=lambda item: -item.score)


def review_notes(segments, start, end, overrides=None):
    cues = sorted((s for s in segments if s.start_seconds < end and s.end_seconds > start),
                  key=lambda s: s.start_seconds)
    if overrides:
        cues = [TimedText(s.start_seconds, s.end_seconds, overrides.get(s.id, s.text))
                for s in cues]
    text = " ".join(s.text for s in cues)
    notes, openings, visuals = [], [], []
    if not cues:
        return dict(notes=[], openings=[], visuals=[], signals=[], potential={})
    for s in segments:
        if s.start_seconds >= end and CORRECTION.search(s.text):
            if len(set(_tokens(s.text)).intersection(_tokens(text))) >= 2:
                notes.append(f"Check a possible later correction at {s.start_seconds:.1f}s.")
                break
    if FILLER.match(text) or cues[0].start_seconds - start > 0.8:
        notes.append("Try a faster opening. The first beat contains a pause or filler.")
    if not text.rstrip().endswith((".", "!", "?", "。", "！")) or cues[-1].end_seconds > end+0.1:
        notes.append("Check the last sentence for an unfinished thought.")
    for i, cue in enumerate(cues):
        offset = max(start, cue.start_seconds)
        if i and cue.start_seconds - cues[i-1].end_seconds > 1.2 and len(notes) < 4:
            notes.append(f"Pause of {cue.start_seconds - cues[i-1].end_seconds:.1f}s "
                         f"at +{offset-start:.1f}s before silence tightening.")
        if (i and offset-start <= min(15, (end-start)*0.45) and end-offset >= 5
                and (cues[i-1].text.rstrip().endswith((".", "?", "!"))
                     or cue.start_seconds-cues[i-1].end_seconds >= 0.4)):
            quote = cue.text.strip()
            if (quote and not FILLER.match(quote) and not CONTEXT_START.search(quote)
                    and not PROMO.search(quote) and cue.end_seconds <= end + 0.1):
                openings.append({"at": offset, "quote": quote[:110],
                                 "style": opening_style(quote)})
        number = QUANTITY.search(cue.text)
        if number:
            label = f"Show {number.group()} as a callout"
        elif TURN.search(cue.text):
            label = "Show a before-and-after comparison"
        elif re.search(r"\b(?:steps?|how to|pasos?|cómo)\b", cue.text, re.I):
            label = "Cut to a demonstration"
        else:
            continue
        visuals.append(dict(at=offset, label=label, quote=cue.text[:110]))
    openings.sort(key=lambda option: -potential(option["quote"])["hook"])
    choices = []
    for option in openings:
        if any(abs(other["at"] - option["at"]) < 1.5 or
               other["quote"].casefold() == option["quote"].casefold() for other in choices):
            continue
        if not any(other["style"] == option["style"] for other in choices):
            choices.append(option)
    if CONTEXT_START.search(text):
        notes.append("The opening refers to an earlier exchange. Check the setup.")
    if PROMO.search(text[:180]):
        notes.append("Possible sponsor read. Check before publishing.")
    return dict(notes=notes, openings=choices[:3], visuals=visuals[:3], signals=signals(text),
                potential=potential(text))
