"""Context for local transcript review and atomic application of selected corrections."""

import math
import re
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_NUMBER = re.compile(
    r"\d"
    r"|[〇零一二三四五六七八九十百千万億亿兆兩两]+\s*"
    r"(?:円|ドル|元|塊|块|日|月|年|時|时|分|秒|人|階|层|パーセント|[%％])"
    r"|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion)\b",
    re.IGNORECASE,
)
_INFERRED = re.compile(r"［推定(?:[ 　・][^］]+)?］")
_UNCERTAIN = re.compile(r"［[^］]*(?:推定|不明瞭|要確認)[^］]*］")


class ReviewConflictError(ValueError):
    """The proposal no longer matches the stored utterance."""


class TextChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: int = Field(ge=1)
    before: str
    text: str | None = Field(default=None, max_length=6000)
    reason: str = Field(max_length=800)
    restore: bool = False

    @field_validator("text", "reason")
    @classmethod
    def single_line(cls, value, info):
        if value is None:
            return value
        if any(unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp"} for c in value):
            raise ValueError("本文と理由は1行で入力してください。")
        value = value.strip()
        if info.field_name == "reason" and not value:
            raise ValueError("修正理由を入力してください。")
        return value

    @model_validator(mode="after")
    def replacement_or_restore(self):
        if self.restore == (self.text is not None):
            raise ValueError("書き換える本文か、認識文に戻す操作のどちらかを指定してください。")
        return self


class ReviewPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    recording_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    changes: list[TextChange] = Field(min_length=1)


def _reasons(row):
    reasons = []
    if row.get("review") or row["speaker"] == "unknown":
        reasons.append("話者や発言の重なりを確認")
    if row.get("recognition_uncertain") and "text_correction" not in row:
        reasons.append("音声の認識が不確か")
    if _NUMBER.search(row["text"]):
        reasons.append("数値や単位を確認")
    if _UNCERTAIN.search(row["text"]):
        reasons.append("本文に聞き取りの注記あり")
    return reasons


def _snapshot(row, speakers):
    speaker = row["speaker"]
    snapshot = {key: row[key] for key in ("id", "start", "end", "speaker", "text")}
    snapshot["speaker_name"] = speakers.get(speaker, speaker)
    if "recognized_text" in row:
        snapshot["recognized_text"] = row["recognized_text"]
    return snapshot


def review_bundle(recording, *, segment_ids=None, start=None, end=None, limit=None):
    """Return ordered review entries, each with nearby utterances and stable IDs."""
    duration = recording["duration"]
    lo = 0 if start is None else start
    hi = duration if end is None else end
    if any(not math.isfinite(t) or t < 0 for t in (lo, hi)) or lo > hi:
        raise ValueError("秒数の範囲を確認してください。")
    if limit is not None and limit < 1:
        raise ValueError("件数は1件以上で指定してください。")
    rows, speakers = recording["segments"], recording["speakers"]
    requested = set(segment_ids or ())
    missing = requested - {row["id"] for row in rows}
    if missing:
        raise ValueError(f"指定した発言IDがありません。{min(missing)}")

    items = []
    count = 0
    for i, row in enumerate(rows):
        if (requested and row["id"] not in requested) or (
            (start is not None or end is not None)
            and (row["end"] <= lo or row["start"] >= hi or lo == hi)
        ):
            continue
        reasons = _reasons(row)
        if not requested and (not reasons or not row["text"]):
            continue
        count += 1
        if limit is not None and len(items) >= limit:
            continue
        nearby = [
            _snapshot(other, speakers)
            for other in rows[max(0, i - 3) : i + 4]
            if other["id"] != row["id"]
            and row["start"] - 12 < other["end"]
            and other["start"] < row["end"] + 12
            and other["text"]
        ]
        items.append(
            {
                "segment": _snapshot(row, speakers),
                "reasons": reasons or ["指定した発言"],
                "context": nearby,
            }
        )

    return {
        "schema_version": 1,
        "recording_id": recording["id"],
        "sha256": recording.get("sha256"),
        "filename": recording["filename"],
        "language": recording["language"],
        "model": recording["model"],
        "duration": duration,
        "candidate_count": count,
        "selected_count": len(items),
        "items": items,
    }


def apply_text_changes(result, changes):
    """Validate the whole batch before touching the result or any of its segments."""
    rows = {row["id"]: row for row in result["segments"]}
    replacements = {}
    for change in changes:
        if change.id in replacements:
            raise ReviewConflictError(f"発言ID {change.id} の補正が重複しています。")
        row = rows.get(change.id)
        if row is None or row["text"] != change.before:
            raise ReviewConflictError(
                f"発言ID {change.id} の本文が補正案の元の版と一致しません。"
                "最新の本文で補正案を作り直してください。"
            )
        if change.restore and "recognized_text" not in row:
            raise ReviewConflictError(f"発言ID {change.id} に復元する認識文がありません。")
        replacements[change.id] = row["recognized_text"] if change.restore else change.text
    for change in changes:
        row = rows[change.id]
        text = replacements[change.id]
        if row["text"] == text:
            continue
        original = row.setdefault("recognized_text", row["text"])
        row["text"] = text
        if original == text:
            del row["recognized_text"]
            row.pop("text_correction", None)
        else:
            row["text_correction"] = {
                "reason": change.reason,
                "inferred": bool(_INFERRED.search(text)),
            }
