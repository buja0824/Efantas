[English](read-text-and-plates.md) | [한국어](read-text-and-plates.ko.md) | [日本語](read-text-and-plates.ja.md)

# Read text and license plates

## You need

- The setup from [Count people in a photo](count-people-in-a-photo.md), with the text recognition model prepared in **Preparation** (the plan tells you when it is missing).
- A photo, or the current scene of a live input. Video files are not read.

## Steps

1. Open **New analysis** and choose the photo.
2. Write one of these and press **Interpret request**:
   - `Read the text on the sign.` — reads the text on that object.
   - `Read the license plate of the black car.` — finds the car, then reads its plate.
   - `Find the car whose plate contains 7.` — returns the cars whose plate text contains `7`.
3. Review the request (the plate or text is a child of the object it is written on) and the plan, then press **Start analysis with this plan**.
4. Read the text found for each object, with its box. Text that could not be read shows **Text could not be read** and the reason, for example "The text could not be read with sufficient confidence."

## Good to know

- Only one level of "written on" is used: the text and the object it is written on. "The sign on the crane" reads the sign; the crane part is reported as not captured.
- The app reads text; it does not explain or calculate with it (for example a price total).

[How to](README.md) | [Documentation](../README.md)
