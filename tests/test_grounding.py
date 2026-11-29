"""Phase 2: grounding is word overlap, with its limits stated."""

from src.grounding import (
    grounding_ratio,
    is_grounded,
    is_summary_copy,
    ungrounded_points,
)

TRANSCRIPT = (
    "Preheat the oven to 180 degrees. Chop the onions finely and set "
    "them aside. Heat oil in a large pan over medium heat."
)


def test_grounded_point_shares_words():
    assert is_grounded("Chop the onions finely", TRANSCRIPT)


def test_ungrounded_point_shares_nothing():
    assert not is_grounded("The CEO announced a merger in Q3", TRANSCRIPT)


def test_ungrounded_points_lists_only_the_bad_ones():
    points = ["Chop the onions finely", "The CEO announced a merger"]
    assert ungrounded_points(points, TRANSCRIPT) == ["The CEO announced a merger"]


def test_empty_text_is_vacuously_grounded():
    assert grounding_ratio("", TRANSCRIPT) == 1.0


def test_copy_is_the_whole_transcript_pasted_back():
    long_transcript = " ".join([TRANSCRIPT] * 3)
    assert is_summary_copy(long_transcript, long_transcript)


def test_copy_does_not_apply_to_a_tiny_transcript():
    # below 30 words the summary cannot be meaningfully shorter
    assert not is_summary_copy(TRANSCRIPT, TRANSCRIPT)


def test_short_summary_of_a_long_transcript_is_not_a_copy():
    assert not is_summary_copy("Chop the onions finely.", TRANSCRIPT)


def test_paraphrase_with_new_words_is_missed():
    # honest limit: word overlap cannot see meaning. A paraphrase
    # that swaps every word looks ungrounded even when it is true.
    assert not is_grounded("Dice the bulbs thinly", TRANSCRIPT)
