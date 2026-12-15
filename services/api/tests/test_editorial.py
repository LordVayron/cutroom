from app.domain import Candidate, TimedText
from app.editorial import episode_map, personalize, review_notes
from app.taste import FeedbackSignal


def test_context_spans_episode_and_keeps_quote_grounded():
    segments = [TimedText(i, i+1, f"Subject {i} examples") for i in range(1000)]
    overview = episode_map(segments)
    assert len(overview) <= 24
    assert overview[-1]["at"] > 900
    assert all(block["quote"] in {s.text for s in segments} for block in overview)


def test_quotes_cuts_and_visual_cues_remain_inside_selection():
    segments = [TimedText(0, 4, "Unrelated."), TimedText(10, 14, "Well, some context."),
                TimedText(16, 22, "Why did revenue double to $300?"),
                TimedText(22, 30, "A new product helped.")]
    result = review_notes(segments, 10, 30)
    assert result["openings"][0]["at"] == 16
    assert result["visuals"][0]["at"] == 16
    assert len(result["notes"]) == 2


def test_repeated_preferences_have_bounded_effect():
    clips = [Candidate("Garden", 0, 15, 0.7, "Opening")]
    cues = [TimedText(0, 15, "Growing orchids")]
    feedback = [FeedbackSignal("approved", "topic", "Growing orchids")] * 30
    assert 0.7 < personalize(clips, cues, feedback)[0].score <= 0.755
    assert personalize(clips, cues, [])[0].score == 0.7


def test_automatic_caption_height_follows_stack_after_silence_cut(tmp_path):
    from app.media import _write_dynamic_captions

    path = tmp_path / "clip.ass"
    cues = [TimedText(10, 11, "First"), TimedText(15, 16, "Next")]
    for position, margin in [("auto", 1000), ("lower", 0)]:
        _write_dynamic_captions(path, cues, 10, 16, position=position,
                                keep_ranges=[(0, 1), (5, 6)], stacks=[(5, 6)])
        first, second = [s for s in path.read_text().splitlines() if s.startswith("Dialogue")]
        assert ",Dynamic,,0,0,0,," in first
        assert f",Dynamic,,0,0,{margin},," in second


def test_rubric_separates_curiosity_from_practical_value():
    from app.editorial import potential

    question = potential("Why did I fail?")
    guide = potential("How to avoid 3 mistakes.")
    assert question["curiosity"] > guide["curiosity"]
    assert guide["shareability"] > question["shareability"]
    assert potential("I lost everything and cried!")["emotion"] > guide["emotion"]
    assert potential("Well, how to avoid 3 mistakes.")["hook"] < guide["hook"]


def test_later_correction_changes_ranking_and_review():
    from app.editorial import story_context

    cues = [TimedText(0, 8, "Orchid flowers need water every day."),
            TimedText(24, 29, "Correction, orchid flowers need water weekly.")]
    item = Candidate("Orchids", 0, 8, 0.8, "Advice")
    assert story_context(cues, 0, 8, cues[0].text)[0]["kind"] == "correction"
    assert personalize([item], cues, [])[0].score < 0.8
    assert "24.0s" in review_notes(cues, 0, 8)["notes"][0]


def test_engagement_breaks_ties_without_boosting_unrelated_topics():
    clips = [Candidate("A", 0, 10, 0.7, "Opening"), Candidate("B", 20, 30, 0.7, "Opening")]
    cues = [TimedText(0, 10, "Planting tomatoes"), TimedText(20, 30, "Growing orchids")]
    feedback = [FeedbackSignal("approved", "relative engagement", "Orchids")]
    boosted, neutral = personalize(clips, cues, feedback)
    assert boosted.title == "B" and boosted.score > neutral.score == 0.7
    feedback = [FeedbackSignal("rejected", "relative engagement", "Orchids")]
    neutral, lowered = personalize(clips, cues, feedback)
    assert lowered.title == "B" and lowered.score < neutral.score == 0.7


def test_openings_use_distinct_source_lines_and_skip_dependent_phrases():
    cues = [TimedText(i*3, i*3+3, text) for i, text in enumerate([
        "The topic is savings.", "As I said earlier.", "Why did it fail?",
        "We lost 50 percent.", "Why did it fail?", "Here is the explanation.",
    ])]
    choices = review_notes(cues, 0, 34)["openings"]
    assert {c["style"] for c in choices} >= {"Question", "Specific figure"}
    assert all(c["quote"] == cues[int(c["at"]/3)].text for c in choices)
    assert len({c["quote"] for c in choices}) == len(choices)
    assert all(c["at"] != 3 for c in choices)


def test_factory_prefers_standalone_ideas_and_retains_a_fallback():
    from app.editorial import shortlist_stories

    cues = [TimedText(0, 12, "Sponsored by a gardening store."),
            TimedText(12, 25, "As I said, the problem is..."),
            TimedText(25, 39, "These flowers bloom every spring.")]
    clips = [Candidate(str(i), c.start_seconds, c.end_seconds, .8, "Garden")
             for i, c in enumerate(cues)]
    assert shortlist_stories(clips, cues) == clips[2:]
    assert shortlist_stories(clips[:2], cues) == clips[:1]


def test_recent_decisions_survive_large_metric_histories():
    from app.editorial import balanced_feedback

    result = balanced_feedback(["manual"]*70, ["completed"]*100, ["engaged"]*100)
    assert len(result) == 100
    assert result.count("manual") == 50
    assert result.count("completed") == result.count("engaged") == 25
