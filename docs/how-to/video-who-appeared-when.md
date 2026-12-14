[English](video-who-appeared-when.md) | [한국어](video-who-appeared-when.ko.md) | [日本語](video-who-appeared-when.ja.md)

# See who appeared in a video, and when

## You need

- The setup from [Count people in a photo](count-people-in-a-photo.md) and a saved video file.

## Steps

1. Open **New analysis** and choose the video.
2. Ask one of these, then press **Interpret request**:
   - `How many different people appear in this video?` — counts distinct targets.
   - `How many times does a bus pass?` — counts appearances.
   - `When did the red car appear?` — follows the target over time.
3. Review the request and the plan. The plan shows the sampling rate and the tracking settings; you can change the detector and its threshold before you start. Press **Start analysis with this plan**.
4. Read the result. Then, under **Appearance timeline**, see each target's appearance spans (time inside the video) and a representative scene for each.

## Good to know

- "Distinct" means fragments linked by appearance. In an edited video with many scene cuts, tracking restarts at each cut, so the same person can be counted more than once. The result also gives the most people seen at once in one frame — the real number is at least that.
- Times are elapsed time in the video, not clock time.
- Reading text in a video is not supported yet. To read text in one scene, capture that frame as a photo first.

[How to](README.md) | [Documentation](../README.md)
