[English](features.md) | [한국어](features.ko.md) | [日本語](features.ja.md)

# Analysis features

Inspect the connected server's capabilities and plan readiness before execution. The same input type does not imply support for every model or condition.

## Representative tasks

| Request | Processing | Interpretation |
|---|---|---|
| Count people in this image | Detection and counting | Counts detected people; missed people remain possible. |
| Find vehicles with a 7 in the plate | Vehicle/plate detection, OCR, text condition | Unreadable plates remain unknown. |
| Find a person with a red beanie and black leather jacket | Person detection, regional attributes, same-object conditions | Requires supported vocabulary and model preparation. |
| Count distinct dog tracks in a video | Sampling, detection, basic IoU tracking | Track IDs are not verified unique animals. |
| Find a pink tumbler | Open-vocabulary search and color checking | Similar-looking objects can be false positives; quality evidence may be absent. |

## Inputs and time

- Images and a live session's current frame support prepared image-analysis chains. The live frame is close to execution start, has a capture timestamp, and is rejected if stale.
- A current-frame count, distinct track count and appearance-interval count are different quantities. Occlusion and reappearance can split or merge tracks.
- Supported video attributes, OCR, intervals and selected-target tracking depend on the server's advertised capabilities. Check actual sampling and processed time range; do not confuse source FPS with analysis sampling.
- Clear printed-text reading reports text lines and unreadable cases separately. Small or decorative text can fail. General full-video text reading and semantic extraction of dates or prices are not promised.
- Legacy real-time device search is a separate execution path with separate models and records.

## Camera and screen sessions

Choose the app PC's camera/screen/window or a device provided by the server. App-PC preview does not send frames to the analysis server. A server-direct preview returns a preview image from the server to the app; this is separate from continuous analysis transmission. After explicit consent, app-fed sessions send JPEG frames to the selected server; a remote server receives those frames. Ingest tokens remain in memory rather than profiles or logs.

Server-direct screen capture currently requires X11. Server coordinates and app-PC coordinates are different. Physical camera resolution, frame age and capture permissions depend on the actual input path.

## Results and changes

`ready` reports preparation, and `succeeded` reports completed processing. Neither proves accuracy. Preserve `true`, `false` and `unknown`; never silently omit a required unsupported condition.

Image improvements and quick external answers are separate records. They disclose provider/model, transmitted input and expected cost before consent; they do not rewrite the original result. User labels alone do not train a new model. If a command response is lost, inspect its receipt instead of automatically resubmitting it.

Closing the desktop does not automatically cancel processing, capture or external charges on a separate server. Request stopping and verify the confirmed final state.


[Documentation](README.md) | [Project home](../README.md)
