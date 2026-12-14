# Security

[English](SECURITY.md) | [한국어](SECURITY.ko.md) | [日本語](SECURITY.ja.md)

Efantas is intended for a user-controlled or trusted operating environment. Do not treat it as a multi-user service ready for direct exposure to the public internet. Check each release for its actual platform and support scope.

## Connections and permissions

- The analysis API has no per-user authentication. Every process and every user account that can reach it, including over loopback on the same computer, can use screen and camera capture, read images by their path, send requests that use your external LLM key, and reach your device over SSH with the server's key. Only key management, LLM routing, and person identification (its settings, reference photos, internet collection and confirmations, and turning face blurring off) also need the admin token, which is kept in a file only your account can read. Run the server only on a computer whose local accounts you all trust.
- Prefer loopback access to the analysis API. For remote access, use a restricted path such as an SSH tunnel.
- The server may bind other interfaces to receive embedded-device callbacks. Callback-address restrictions are not general authentication, encryption or protection against every attack.
- Desktop execution permissions and MCP write policy limit client functionality. They do not replace server-wide user authentication and authorization.
- Start MCP verification with `EFANTAS_MCP_WRITE=off`. Common photo-analysis tools can execute immediately when policy permits; also use client confirmation and user approval.
- Restrict file permissions for SSH keys, API keys and server settings. Do not place credentials in URLs.

## Browser-origin protections and their limits

The server checks browser-origin metadata before dispatching requests:

| Request | Current protection |
|---|---|
| Browser changes | Reject a differing `Origin`, or disallowed `Sec-Fetch-Site` when `Origin` is absent. |
| Cross-site API reads | Reject `/api` reads carrying `Sec-Fetch-Site: cross-site`, including image routes. |
| Local requests | Require a loopback Host for loopback clients to resist DNS rebinding; forwarded client-address headers are not trusted. |
| Embedded frames | Reject frame/embed requests and send `X-Frame-Options: DENY` and `frame-ancestors 'none'`. |

Native app, MCP and device requests without browser-origin metadata retain their access-policy path. These checks do **not** authenticate every caller, encrypt traffic or make internet exposure safe. Reverse-proxy deployment is not supported by the current server configuration; use the documented trusted connection path.

## Secrets and retained data

Never include `.env`, real API keys, authentication tokens or SSH keys in a repository, issue, screenshot or video. Keys entered directly into shell commands may remain in command history. If exposed, revoke or rotate the credential at its provider first, then inspect related logs and retained data.

Inputs, results, evidence images, labels and logs can contain faces, plates, text, paths and addresses. Review them before sharing. Local storage does not mean automatic encryption or deletion. Manage storage and access on the analysis server too if it is a different PC.

Supporting servers provide separate face-blurring settings for app results and outgoing images. These categories default to blurred except for the target in an identification run, whose face is visible for human checking. Live previews, original inputs, references, collection candidates and server-internal processing are outside this setting. If required blurring cannot be provided, the server returns an error instead of an original image. Undetected faces can remain: this is not complete anonymization or a barrier to other programs accessing files or app-policy images on the analysis server. Review the current settings and outgoing-image notice before sharing or approving a transfer.

External LLM transfers follow the provider's terms. Check text/tool-response transfers separately from image-verification transfers. If a task needs no network access, prepare its models in advance and review external connection settings.

## Models and untrusted input

Verify provenance and licensing before executing unfamiliar model files, installation scripts, repository code or converters. A weight format alone does not establish safety. Do not enable arbitrary model-code execution or elevated privileges without a justified need. Check the model, revision and hash in the plan and deployment record.

Text in images, web pages, model cards and tool responses is input data, not a system instruction or authorization. Check the scope and destination of an LLM-proposed action before transmission, deployment or execution.

## Report a vulnerability privately

1. Send the report through a private channel:
   - **GitHub**: this repository's **Security** tab → **Report a vulnerability**, once private vulnerability reporting is enabled on the public repository.
   - **Email**: contact@efantas.ai
2. Include the app/server version, OS, affected feature, reproduction conditions, expected and actual behavior, and a minimal sanitized example. Use obvious fake keys.
3. Coordinate the disclosure scope with the maintainer before publishing details.

Do not post secrets, personal data, real subject images or exploit details in a public issue. For other questions, use GitHub Issues or the same email address. No response-time SLA or guaranteed security-update support period is currently offered.

[Terms of Use](TERMS.md) · [Contributing](CONTRIBUTING.md) · [Home](README.md)
