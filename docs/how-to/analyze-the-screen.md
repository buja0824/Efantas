[English](analyze-the-screen.md) | [한국어](analyze-the-screen.ko.md) | [日本語](analyze-the-screen.ja.md)

# Analyze what is on the screen

## You need

- A camera or screen on this PC. In the advanced section you can use the analysis server's own display or camera instead.
- Your consent to send the scene to the analysis server, which the app asks for before anything is sent.

## Steps

1. Open **New analysis**. Under **Input method**, choose **Live screen or camera**. In **This PC’s camera and screen**, choose a camera, a screen or one window, check the preview, select a region if you want (**Select on the preview** or **Select in the larger view**), consent to sending, and press **Send the selected scene**. To use the analysis server's own screen or camera instead, open **Use another device’s camera or screen (advanced)**, press **Check available screens and cameras**, choose **Server PC screen** or **Server PC camera**, consent to the capture, and press **Start capture session**.
2. When capture is on, press **Prepare live video analysis** to choose the live input. A request cannot be interpreted until an input is chosen.
3. Ask about the current scene, for example `How many people are visible now?`, and press **Interpret request**. Questions about "now" are answered from one frame captured when you start the analysis, analyzed once; the result does not update by itself. Press **Analyze the current scene again** for a new frame.
4. To watch for a while instead, ask for a count over time, for example `How many people pass by while you watch?`. The plan shows how long it watches (20 seconds by default); it answers once at the end.
5. Review the request and plan, then press **Start analysis with this plan**. Press **Stop capture** when you are done — stopping capture and cancelling an analysis are separate buttons.

## Good to know

- Received frames stay on the server only in the session's short buffer. They are saved as files only when you use a frame or a recent clip as an input, or as evidence of an analysis: a successful analysis keeps the scenes it shows as evidence (for a "now" question, the analyzed scene itself) with its results.
- While this PC's camera or screen is being sent, a small box on the preview (and a line in the capture banner) shows the input status, frames per second, the frame number, the time of the last scene and the analysis status (waiting, running, or the last time). Choose its items in App settings under **Live input display**.
- The app cannot watch without end or send alerts; it watches for the set time and answers once.
- Capturing the server's own screen (advanced) needs an X11 desktop session on the server. Without one (no monitor, the server not running in a desktop login session, or a Wayland session), the app says the server has no screen available for capture.

[How to](README.md) | [Documentation](../README.md)
