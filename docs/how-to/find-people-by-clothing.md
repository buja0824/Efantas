[English](find-people-by-clothing.md) | [한국어](find-people-by-clothing.ko.md) | [日本語](find-people-by-clothing.ja.md)

# Find people by what they wear

## You need

- The setup from [Count people in a photo](count-people-in-a-photo.md), with the attribute matcher prepared in **Preparation**.

## Steps

1. Open **New analysis** and choose a photo.
2. Write the request with the clothing, for example `Find people wearing a red cap and a black leather jacket`, and press **Interpret request**.
3. Under **Review request**, check the conditions. Each part becomes its own condition, such as `headwear color: red`, `outerwear color: black` and `outerwear material: leather`, all of which must hold. Press **Review and create plan**, then **Start analysis with this plan**.
4. Read the result per person: **Matches**, **Does not match** or **Unknown**, with the reason for each Unknown (for example "The target is occluded.").

## Words outside the vocabulary

The built-in vocabulary covers top, bottom, hair, headwear, outerwear and its material, eyewear, bags and gender presentation for people, and color, body type, taxi and emergency vehicles for vehicles. Other words that describe the target (`striped`, `lying down`, `dented`) are kept as conditions, but the app does not judge them by itself: it narrows down **candidates that need confirmation**. Open **Review candidates** and confirm each claim yourself, or ask a local or external model to check it. Candidates are not counted until they are confirmed.

For people, such free phrases are off by default. Turning them on in the settings asks for your agreement first.

## Good to know

- A condition shows how sure the judgment was (score and threshold). These are model outputs, not measured accuracy for your photo.
- "Unknown" is not "Does not match". It is left out of counts.

[How to](README.md) | [Documentation](../README.md)
