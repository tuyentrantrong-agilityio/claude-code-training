import wave
from pathlib import Path

from app.providers.demo_script import (
    ACTION_RE,
    DEFAULT_VARIANT,
    SCRIPT,
    SCRIPT_HINT_SUFFIX,
    SCRIPTS,
    get_script,
)
from app.providers.fakes import FakeBatchStt


def make_wav(path: Path, seconds: int = 8) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(8000)
        w.writeframes(b"\x80" * 8000 * seconds)
    return path


def test_default_script_is_the_original_one() -> None:
    assert get_script(None) is SCRIPTS[DEFAULT_VARIANT]
    assert get_script("no-such-script") is SCRIPTS[DEFAULT_VARIANT]
    assert get_script(DEFAULT_VARIANT).lines == SCRIPT


def test_every_script_has_both_languages_with_actions_and_questions() -> None:
    assert len(SCRIPTS) >= 4
    for script in SCRIPTS.values():
        assert set(script.lines) == {"en", "vi"}
        for lines in script.lines.values():
            assert len(lines) == len(script.speakers)
            assert sum(1 for t in lines if ACTION_RE.search(t)) >= 3
            assert sum(1 for t in lines if t.rstrip().endswith("?")) >= 2


def test_scripts_are_different_from_each_other() -> None:
    for language in ("en", "vi"):
        firsts = {script.lines[language][0] for script in SCRIPTS.values()}
        assert len(firsts) == len(SCRIPTS)


async def test_fake_stt_uses_the_script_hint_next_to_the_audio(tmp_path: Path) -> None:
    audio = make_wav(tmp_path / "audio.wav")
    plain = await FakeBatchStt().transcribe(audio, "en")
    assert "I will send the release note today." in [s.text for s in plain.segments]
    audio.with_name(audio.name + SCRIPT_HINT_SUFFIX).write_text("planning\n", encoding="utf-8")
    hinted = await FakeBatchStt().transcribe(audio, "en")
    assert [s.text for s in hinted.segments] == list(SCRIPTS["planning"].lines["en"])
    assert [s.speaker_label for s in hinted.segments][:3] == [
        "Speaker 1",
        "Speaker 2",
        "Speaker 3",
    ]
    vietnamese = await FakeBatchStt().transcribe(audio, "vi")
    assert [s.text for s in vietnamese.segments] == list(SCRIPTS["planning"].lines["vi"])


async def test_unknown_hint_falls_back_to_the_default(tmp_path: Path) -> None:
    audio = make_wav(tmp_path / "audio.wav")
    audio.with_name(audio.name + SCRIPT_HINT_SUFFIX).write_text("nope", encoding="utf-8")
    result = await FakeBatchStt().transcribe(audio, "en")
    assert "I will send the release note today." in [s.text for s in result.segments]
