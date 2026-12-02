"""Rules 9 and 11 — frames are named (WCAG 4.1.2) and videos are captioned (1.2.2)."""

from __future__ import annotations

from collections.abc import Iterator

from bs4 import BeautifulSoup, Tag

from accessscan.models import Issue, Severity
from accessscan.rules.registry import (
    is_decorative,
    is_hidden_from_assistive_tech,
    labelledby_text,
    normalise,
    rule,
    snippet_of,
)

FRAME_RULE_ID = "frame-title"
FRAME_WCAG = "4.1.2"
FRAME_FIX = (
    "Add a title attribute that says what the frame contains, such as "
    '<iframe title="Map of the office location">. Screen readers announce it when a user '
    "reaches the frame and use it to list the frames on the page."
)

CAPTION_RULE_ID = "video-caption"
CAPTION_WCAG = "1.2.2"
CAPTION_FIX = (
    'Add a captions track inside the video: <track kind="captions" src="captions.vtt" '
    'srclang="en">. Captions carry the speech and meaningful sounds for people who cannot '
    "hear the audio."
)


@rule
def frames_have_a_title(soup: BeautifulSoup) -> Iterator[Issue]:
    for frame in soup.find_all("iframe"):
        if is_hidden_from_assistive_tech(frame) or is_decorative(frame):
            continue
        # Only these three name a frame. Markup inside <iframe> is fallback content for
        # browsers without frames, never its name, so `accessible_name` (which falls back
        # to text) would be wrong here.
        if (
            labelledby_text(frame, soup)
            or normalise(frame.get("aria-label"))
            or normalise(frame.get("title"))
        ):
            continue

        yield Issue(
            rule_id=FRAME_RULE_ID,
            wcag=FRAME_WCAG,
            severity=Severity.SERIOUS,
            message="Frame has no title, so screen readers cannot say what it contains.",
            snippet=snippet_of(frame),
            fix=FRAME_FIX,
        )


def _has_captions(video: Tag) -> bool:
    """True if the video has a captions track that points at a file.

    lxml predates HTML5 and does not know `<source>` is a void element, so a `<track>`
    after a `<source>` lands *inside* it. Searching only direct children would miss every
    track written in the usual order; all descendants are searched instead, minus any that
    belong to a nested video.
    """
    for track in video.find_all("track"):
        if track.find_parent("video") is not video:
            continue
        # A missing kind defaults to "subtitles", which assumes the viewer can hear: it
        # translates speech but omits sounds. A track with no src has no cues at all.
        if (track.get("kind") or "").strip().lower() == "captions" and normalise(track.get("src")):
            return True
    return False


@rule
def videos_have_captions(soup: BeautifulSoup) -> Iterator[Issue]:
    for video in soup.find_all("video"):
        # aria-hidden does NOT exempt a video: captions are for people who cannot hear it,
        # and they still see it whatever the accessibility tree says. `hidden` does, because
        # a hidden video is not rendered at all.
        if video.has_attr("hidden"):
            continue
        # Muted with no controls means the sound can never be turned on, so there is no
        # audio to caption: a background loop. With controls the user can unmute it (D25).
        if video.has_attr("muted") and not video.has_attr("controls"):
            continue
        if _has_captions(video):
            continue

        yield Issue(
            rule_id=CAPTION_RULE_ID,
            wcag=CAPTION_WCAG,
            severity=Severity.SERIOUS,
            message="Video has no captions track, so its audio is lost to people who are "
            "deaf or hard of hearing.",
            snippet=snippet_of(video),
            fix=CAPTION_FIX,
        )
