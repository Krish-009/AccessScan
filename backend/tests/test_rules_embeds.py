"""Rules 9 and 11 — frame titles (WCAG 4.1.2) and video captions (WCAG 1.2.2)."""

import pytest

from accessscan.models import Severity
from accessscan.rules.embeds import CAPTION_RULE_ID, FRAME_RULE_ID
from accessscan.rules.embeds import frames_have_a_title as frame_rule
from accessscan.rules.embeds import videos_have_captions as caption_rule

# --- Rule 9: iframe title ----------------------------------------------------------------


@pytest.mark.parametrize(
    "html",
    [
        '<iframe src="/map" title="Office location map"></iframe>',
        '<iframe src="/map" aria-label="Office location map"></iframe>',
        '<iframe src="/map" aria-labelledby="cap"></iframe><p id="cap">Office map</p>',
        # Not in the accessibility tree, or explicitly presentational (e.g. a tracking frame).
        '<iframe src="/pixel" aria-hidden="true"></iframe>',
        '<iframe src="/pixel" hidden></iframe>',
        '<iframe src="/pixel" role="presentation"></iframe>',
        "<p>No frames</p>",
    ],
)
def test_frame_passes(run_rule, html):
    assert run_rule(frame_rule, html) == []


@pytest.mark.parametrize(
    "html",
    [
        '<iframe src="/widget"></iframe>',
        '<iframe src="/widget" title=""></iframe>',
        '<iframe src="/widget" title="   "></iframe>',
        '<IFRAME SRC="/widget"></IFRAME>',
        # Fallback content is for browsers without frames; it does not name the frame.
        '<iframe src="/widget">Your browser does not support frames.</iframe>',
        # Points at an id that is not on the page, so it produces no name.
        '<iframe src="/widget" aria-labelledby="missing"></iframe>',
    ],
)
def test_frame_fails(run_rule, html):
    issues = run_rule(frame_rule, html)
    assert len(issues) == 1
    assert issues[0].rule_id == FRAME_RULE_ID
    assert issues[0].severity == Severity.SERIOUS
    assert issues[0].wcag == "4.1.2"
    assert issues[0].fix


def test_frame_reports_every_untitled_frame(run_rule):
    html = '<iframe src="/a"></iframe><iframe src="/b" title="B"></iframe><iframe src="/c">'
    issues = run_rule(frame_rule, html)
    assert len(issues) == 2
    assert "/a" in issues[0].snippet
    assert "/c" in issues[1].snippet


# --- Rule 11: video captions -------------------------------------------------------------

CAPTIONS = '<track kind="captions" src="/intro.en.vtt" srclang="en">'


@pytest.mark.parametrize(
    "html",
    [
        f'<video controls src="/intro.mp4">{CAPTIONS}</video>',
        # The usual order: <source> first. lxml nests the <track> inside the <source>.
        f'<video controls><source src="/intro.mp4" type="video/mp4">{CAPTIONS}</video>',
        f'<video controls><source src="/a.mp4"><source src="/a.webm">{CAPTIONS}</video>',
        # Captions among other tracks still count.
        f'<video controls><track kind="subtitles" src="/fr.vtt" srclang="fr">{CAPTIONS}</video>',
        '<video controls><track KIND="CAPTIONS" src="/intro.en.vtt"></video>',
        # Muted with no controls can never play sound: a background loop has nothing to caption.
        '<video autoplay muted loop src="/background.mp4"></video>',
        # Not rendered at all.
        '<video hidden src="/intro.mp4"></video>',
        "<p>No video</p>",
    ],
)
def test_caption_passes(run_rule, html):
    assert run_rule(caption_rule, html) == []


@pytest.mark.parametrize(
    "html",
    [
        '<video controls src="/intro.mp4"></video>',
        '<video controls><source src="/intro.mp4" type="video/mp4"></video>',
        # Subtitles assume the viewer can hear; they omit sounds. kind defaults to subtitles.
        '<video controls><track kind="subtitles" src="/en.vtt" srclang="en"></video>',
        '<video controls><track src="/en.vtt" srclang="en"></video>',
        '<video controls><track kind="descriptions" src="/ad.vtt"></video>',
        # A captions track with no file has no captions in it.
        '<video controls><track kind="captions"></video>',
        '<video controls><track kind="captions" src=""></video>',
        # Muted but with controls: the user can turn the sound on.
        '<video controls muted src="/intro.mp4"></video>',
        # aria-hidden hides it from screen readers, not from deaf users watching it.
        '<video controls aria-hidden="true" src="/intro.mp4"></video>',
        # Autoplaying with sound and no controls still has audio to caption.
        '<video autoplay src="/intro.mp4"></video>',
    ],
)
def test_caption_fails(run_rule, html):
    issues = run_rule(caption_rule, html)
    assert len(issues) == 1
    assert issues[0].rule_id == CAPTION_RULE_ID
    assert issues[0].severity == Severity.SERIOUS
    assert issues[0].wcag == "1.2.2"
    assert issues[0].fix


def test_a_nested_videos_captions_do_not_count_for_its_parent(run_rule):
    html = f'<video controls src="/a.mp4"><video controls src="/b.mp4">{CAPTIONS}</video></video>'
    issues = run_rule(caption_rule, html)
    assert len(issues) == 1
    assert "/a.mp4" in issues[0].snippet
