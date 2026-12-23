# Mystery Documentary Channel

A documentary-style YouTube channel exploring unresolved mysteries, historical enigmas, and carefully examined evidence.

## Format
- Long-form episodes, target length 20–30 minutes.
- English narration.
- One still image per episode with a slow Ken Burns zoom.
- Original scripts; distinguish documented facts from theories and uncertainty.

## Episode 001
**The Mary Celeste: The Ship That Sailed Without Its Crew**

## Free rendering from a phone
No Speechma subscription, paid TTS API, API key, or credit card is required by this workflow.

1. Open the [Actions workflow](https://github.com/hdfsgsgs/mystery-documentary-channel/actions/workflows/render-episode-001.yml).
2. Tap **Run workflow**.
3. Wait for the GitHub Actions job to finish.
4. Open the completed run and download the `mary-celeste-episode-001` artifact. It contains the MP4, narration MP3, and render report.

The workflow uses the open-source `edge-tts` Python package to access Microsoft Edge's online neural voices, splits the narration into chunks, joins the MP3 files, downloads the selected historical image, and renders a single-image 1080p video using FFmpeg.

## Voice and limitations
- Current free voice: `en-US-ChristopherNeural` (American English male).
- This is **not** Speechma Rowan High. Rowan High remains unavailable without a legitimate Speechma export or an authorized free API route.
- `edge-tts` is an unofficial integration with Microsoft's online TTS service, not a supported developer API. It can stop working if the service changes. Check Microsoft's applicable terms before using generated audio in monetized/commercial publishing; free access is not a blanket commercial-use license.

## Image note
The still image is **Mary Celeste as Amazon in 1861**, before the vessel was renamed. It is not a photograph or depiction of the ship at the 1872 discovery. Verify the current Wikimedia Commons file page and license before publication.

## Editorial standards
- Separate established facts from hypotheses.
- Attribute disputed claims and identify uncertainty.
- Do not invent dialogue, private thoughts, or evidence.
- Do not imply that the mystery has been solved when the evidence does not support that conclusion.

## Local requirements
Python 3.11+, FFmpeg, and ffprobe. The GitHub Actions workflow installs Python dependencies and FFmpeg automatically.
