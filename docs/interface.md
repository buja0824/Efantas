[English](interface.md) | [한국어](interface.ko.md) | [日本語](interface.ja.md)

# Navigate the desktop app

The interface keeps the same task, plan, consent and run state while changing views. Choosing a role changes recommendations and detail, not the underlying analysis record.

| Area | Purpose |
|---|---|
| Left activity and explorer | Find input, model, execution, experiment and settings tools. |
| Central tabs | Create a task, inspect blocks, follow a run and read results. |
| Right helper and properties | Chat assistance and details of the selected item. |
| Bottom panels | Progress/execution log, problems, output, diagnostics and connections. |

Use **Ctrl K** for feature finding. The top menus provide related commands. Resize panes, select a layout preset or save a personal layout. Light/dark themes follow the app setting; motion can be disabled.

## Select the intended input

Open input selection in connection or new analysis, then use **▼** to choose the exact camera. App-PC and server-provided devices are separate lists. Preview and capture consent are separate actions; selecting a device does not start transmission.

Server camera input tries 1920×1080 MJPG, then falls back where needed. Inspect the actual resolution and frame age; app-fed capture may differ. Window/region coordinates belong to the PC doing the capture.

## LLM and language settings

API keys, local models and MCP inspection are configured in the app's LLM connection view. The server's interpreter and app chat helper have different roles; selecting chat credentials does not automatically prepare server inference. The guided helper suggests next actions without approving downloads, transmissions or runs for you.

App/installer languages currently support Korean and English. Saved app language takes precedence over installer language and survives reinstall/uninstall. Some detailed/server text remains untranslated. Japanese documentation does **not** mean the app has a Japanese interface.

Server languages come from `GET /api/v1/languages`; capabilities include language diagnostics. Requests use `Accept-Language`, with `Content-Language` and `Vary: Accept-Language` responses. Migrated areas and coverage figures do not imply every sentence is translated. Generated LLM answers may not follow the requested language perfectly.

## Stop and close

While work runs, the bar under the menu shows **Running** and a stop button for each kind of work (an analysis, a device search, screen forwarding); a running analysis can be stopped from any page. The capture banner has its own **Stop capture**. A stopped task cannot be resumed; start it again.

Closing the window with nothing running asks whether to minimize, close the app only, or also stop the analysis server. That last choice is always listed, but it can be selected only when the app is connected to an analysis server on this PC that it can stop; otherwise it is greyed out with the reason. **Do not ask again when I close the window** remembers minimize or close (change it in App settings under **Closing the window**). Stopping the server is offered only in this question, which appears only while **Closing the window** is set to **Ask each time**.

Distinguish stopping analysis, cancelling the next step, minimizing the app and closing it. A separate server may keep running. Follow the app's prompt and verify the actual server state rather than inferring completion from a closed window.


[Documentation](README.md) | [Project home](../README.md)
