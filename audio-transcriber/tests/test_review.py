import pytest


def recording():
    return {
        "id": "b" * 32,
        "sha256": "7" * 64,
        "filename": "会議.wav",
        "duration": 102,
        "language": "ja",
        "model": "large-v3",
        "speakers": {"s0": "話者A", "s1": "話者B"},
        "segments": [
            dict(id=1, start=0, end=2, speaker="s0", text="質問です。", review=False),
            dict(id=2, start=3, end=5, speaker="s1", text="五、六百万円です。", review=False),
            dict(
                id=3,
                start=6,
                end=9,
                speaker="s0",
                text="どうでしょう。",
                review=False,
                recognition_uncertain=True,
            ),
            dict(id=4, start=100, end=102, speaker="s1", text="次回です。", review=True),
        ],
    }


def test_review_lists_suspect_text_and_its_neighbors_from_legacy_recording():
    from audio_transcriber.review import review_bundle

    data = recording()
    bundle = review_bundle(data, limit=2)
    assert bundle["recording_id"] == data["id"]
    assert bundle["sha256"] == data["sha256"]
    assert bundle["candidate_count"] == 3 and bundle["selected_count"] == 2
    first, second = bundle["items"]
    assert [first["segment"]["id"], second["segment"]["id"]] == [2, 3]
    assert first["segment"]["speaker_name"] == "話者B"
    assert [s["id"] for s in first["context"]] == [1, 3]
    assert first["reasons"] and second["reasons"]
    assert first["reasons"] != second["reasons"]


def test_review_accepts_unflagged_ids_and_matches_interval_overlap():
    from audio_transcriber.review import review_bundle

    data = recording()
    chosen = review_bundle(data, segment_ids=[1])
    assert chosen["items"][0]["segment"]["id"] == 1
    assert [s["segment"]["id"] for s in review_bundle(data, start=4, end=6)["items"]] == [2]
    with pytest.raises(ValueError, match="発言ID"):
        review_bundle(data, segment_ids=[999])
    with pytest.raises(ValueError, match="範囲"):
        review_bundle(data, start=6, end=4)


def test_apply_can_remove_noise_and_restore_the_recognized_text():
    from audio_transcriber.review import TextChange, apply_text_changes

    data = recording()
    original = data["segments"][0].copy()
    for before, after in [("質問です。", ""), ("", "［推定 質問です］。")]:
        apply_text_changes(data, [TextChange(id=1, before=before, text=after, reason="見直し")])
        row = data["segments"][0]
        assert row["text"] == after and row["recognized_text"] == original["text"]
        assert row["text_correction"]["inferred"] == bool(after)
        assert {k: row[k] for k in ("id", "speaker", "start", "end", "review")} == {
            k: original[k] for k in ("id", "speaker", "start", "end", "review")
        }
    apply_text_changes(
        data, [TextChange(id=1, before=after, text=original["text"], reason="認識文に戻す")]
    )
    assert data["segments"][0] == original


def test_stale_or_duplicate_proposals_have_no_partial_effect():
    from audio_transcriber.review import ReviewConflictError, TextChange, apply_text_changes

    data = recording()
    first = TextChange(id=1, before="質問です。", text="質問があります。", reason="原音照合")
    stale = TextChange(id=2, before="古い版", text="五百万円です。", reason="確認")
    for batch in ([first, stale], [first, first]):
        with pytest.raises(ReviewConflictError):
            apply_text_changes(data, batch)
        assert data == recording()


def test_invalid_replacement_cannot_insert_subtitle_lines():
    from audio_transcriber.review import TextChange
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        TextChange(id=1, before="発言", text="本文\n字幕の別行", reason="確認")


def test_undo_restores_multiline_or_long_legacy_original_verbatim():
    from audio_transcriber.review import TextChange, apply_text_changes

    data = recording()
    original = "最初の行\n" + "後" * 6100
    data["segments"][0]["text"] = original
    apply_text_changes(data, [TextChange(id=1, before=original, text="本文", reason="認識確認")])
    apply_text_changes(
        data, [TextChange(id=1, before="本文", restore=True, reason="元の認識文に戻す")]
    )
    assert data["segments"][0]["text"] == original
    assert "recognized_text" not in data["segments"][0]
