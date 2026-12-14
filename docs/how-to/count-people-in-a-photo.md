[English](count-people-in-a-photo.md) | [한국어](count-people-in-a-photo.ko.md) | [日本語](count-people-in-a-photo.ja.md)

# Count people in a photo

## You need

- The app connected to an analysis server (the toolbar says **Analysis server connected**).
- The detector prepared in **Preparation**.
- A photo (JPEG or PNG) on this PC or on the server.

## Steps

1. Open **New analysis**. Under **Choose input**, pick the photo. A file on this PC is uploaded to the connected server.
2. Under **Write request**, type what you want to know, for example `How many people are in this photo?`, and press **Interpret request**.
3. Under **Review request**, check the target (`person`) and that there are no extra conditions. Press **Review and create plan**.
4. Under **Review plan**, check that the plan is ready and which detector it uses. You can change the detection threshold here. Press **Start analysis with this plan**.
5. When the run finishes, read the result line, for example `Count of 'person': 6 (detection score at least 0.5, one photo). There is no accuracy evidence yet.`, and open the evidence image to see each box.

## Good to know

- The count is what the detector found at the shown threshold. People who are small, cut off or hidden can be missed; lowering the threshold finds more but also more wrong boxes.
- Faces in evidence images are blurred by default.
- If your request has a part the app cannot express (for example "people sitting on the sofa"), the app asks back and says which part it cannot judge, instead of quietly counting everyone.

[How to](README.md) | [Documentation](../README.md)
