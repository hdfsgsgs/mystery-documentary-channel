# Mystery Documentary Channel

A documentary-style YouTube channel exploring unresolved mysteries, historical enigmas, and carefully examined evidence.

## Format
- Long-form episodes, target length 20–30 minutes.
- English narration.
- One still image per episode.
- No montage, transitions, extra footage, or animation.
- Original scripts; distinguish documented facts from theories and uncertainty.

## Episode 001
**The Mary Celeste: The Ship That Sailed Without Its Crew**

The episode examines the ship's voyage, discovery, surviving evidence, and the main explanations without presenting an unproven theory as fact.

## Render Episode 001 from a phone (GitHub Actions)
1. Create a Speechma TTS API key from the [Speechma API dashboard](https://speechma.com/api/).
2. In this GitHub repository, open **Settings → Secrets and variables → Actions → New repository secret**.
3. Name the secret exactly `SPEECHMA_API_KEY` and paste the API key as its value. Never put the key in a source file or commit it to GitHub.
4. Open **Actions → Render Documentary Episode 001 → Run workflow**.
5. When the run finishes, open its summary and download the `mary-celeste-episode-001` artifact. It contains the MP4, narration MP3, and render report.

The workflow uses the official Speechma API, discovers the English Rowan High voice ID from the API, splits narration according to the account's request limit, generates MP3 chunks, joins them, downloads the selected public-domain historical image, and renders a single-image 1080p video with a slow Ken Burns zoom.

## API requirements
- Speechma Starter: 5,000 characters per request; the renderer splits the episode into smaller chunks.
- Speechma Pro: 10,000 characters per request.
- The API key must be stored as the GitHub Actions secret `SPEECHMA_API_KEY`.
- API usage and account quota are checked before generating audio.
- Speechma's published API documentation states that commercial use is included.

## Image note
The still image is **Mary Celeste as Amazon in 1861**, before the vessel was renamed. It is not a photograph or depiction of the ship at the 1872 discovery. Wikimedia Commons lists the file as public domain. The workflow retains this distinction in its render report.

## Editorial standards
- Separate established facts from hypotheses.
- Attribute disputed claims and identify uncertainty.
- Do not invent dialogue, private thoughts, or evidence.
- Do not imply that the mystery has been solved when the evidence does not support that conclusion.

## Local rendering
The same renderer can run locally on Python 3.11+ with `requests` and FFmpeg installed, after setting `SPEECHMA_API_KEY`.
