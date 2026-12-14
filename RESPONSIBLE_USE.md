# Responsible use

[English](RESPONSIBLE_USE.md) | [한국어](RESPONSIBLE_USE.ko.md) | [日本語](RESPONSIBLE_USE.ja.md)

Treat Efantas results as evidence to review, not established facts about people or objects. This guidance adds no use-purpose restriction to the code license. Consult the distributed `LICENSE` for code permissions.

## Start with a bounded task

- Count objects or people in photos you are authorized to process.
- Research attribute conditions, OCR and model replacement with appropriately disclosed and consented experimental data.
- Review number-plate or combined-clothing results alongside the evidence images.
- Test MCP connections and execution plans with synthetic or de-identified inputs.

Ask before changing an unsupported request. Silently replacing “red beanie” with “red hat” changes the user's requirement.

## Read results correctly

| Display | Meaning |
|---|---|
| Match | Satisfies the condition under the current observations and rules; not verified identity or fact. |
| No match | The condition was evaluated and did not match. |
| Unknown | Blur, occlusion, missing regions, low confidence or insufficient evidence prevented judgment. |
| Completed | The requested processing range finished; this does not guarantee complete detection or accuracy. |
| No accuracy evidence | Quality has not been sufficiently established for that configuration and condition. |

Keep detection counts separate from actual total counts. Do not combine clothing from different people into one person's match. An unreadable plate is not a negative match. Record reruns and improvements separately from the original run.

## Protect people and personal data

- Limit processing to necessary material. Mask unnecessary people, plates and text before sharing.
- Check consent, recording notices and the basis for using the data. Review children's data and private-space recordings with particular care.
- Do not use automated results alone for discipline, access denial, exposure of personal information, reporting to authorities or other consequential decisions.
- Do not use the software for stalking, harassment, public exposure of personal information or rights-infringing surveillance.
- Do not infer sensitive traits from appearance or describe clothing/color matches as identity verification.

## Reference and live-use controls

Reference-face comparison, live identification, internet candidate collection and live use of collected references are separately off by default. Live use of collected references requires live identification plus a separate consent and typed confirmation. Disabling live identification disables that option too.

An administrator must review the server wording and version. Even after enabling a feature, users must inspect candidate photos and faces individually; namesakes or unrelated people can appear. A recommendation is not verified identity. Confirmation completes candidate review and triggers cleanup of remaining candidates; the 24-hour candidate lifetime and daily cap apply. Before disabling collection, check the displayed deletion scope because collected references can also be deleted.

The app's safe evidence-saving path requests a face-blurred copy and validates its applied marker, run/evidence identifiers and byte hash. If the copy is missing or verification fails, saving stops without falling back to the original. Undetected faces can remain. This path does not guarantee anonymization or automatic deletion of every stored file.

The [Terms of Use](TERMS.md#how-consent-is-recorded) explain app/server consent under **v0.4**, including all seven consent categories. Markdown edits do not register acceptance. The Korean text is the reference; English is the approved translation, and Japanese is a reading guide. A Terms version change requires renewed consent; settings and data remain while the affected feature is paused, and disabled face blurring applies again.

## External transfer and corrections

Request text and tool responses can contain personal data. Before image verification, review the crop, provider/model, estimated fees and external-transfer consent. A crop can include other people or plates. A local model in one step does not rule out external API use elsewhere.

When supplying a correction, judge from the image. If unsure, do not force “yes” or “no.” Keep each condition for one object distinct; do not guess other labels because one condition is wrong. Saved labels are calibration material, not automatic model training or a guarantee of quality.

Check model, dataset and web-image licenses separately from API terms. Do not include material with unclear permission in public test data.

[Terms of Use](TERMS.md) · [Security](SECURITY.md) · [Home](README.md)
