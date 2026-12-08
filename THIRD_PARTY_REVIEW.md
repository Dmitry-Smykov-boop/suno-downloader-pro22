# Third-party review for V3.6

Reviewed on 2026-12-08. No source code from the listed repositories was copied into this project.

| Repository | License visibility | Relevant ideas reviewed | Decision |
|---|---|---|---|
| radialmonster/suno-downloader | MIT shown on GitHub | Audio formats, metadata companions, cover validation, unique filenames | Use only general ideas. Its browser-console integration accesses authenticated Suno feeds; not adopted. |
| zarigata/sudodownloader | MIT shown on GitHub | Public playlist URL parsing, orderly batch processing, error handling | No downloader/API implementation adopted; its README describes rights/key endpoints and audio decryption, outside this project's safe scope. |
| RoganovDA/suno_downloader | README states MIT | ID3 metadata, embedded covers, unique filenames, retry/error reporting | Use only general ideas; no source files copied. |
| masroore/suno-audio-downloader | No license file/license grant visible in repository listing reviewed | Metadata sidecars, progress/cancel UI, file organization | No code copied or derived due to unclear redistribution license. Its extension reads a browser session token/private feed, not adopted. |

The V3.6 implementation is an independent importer for user-supplied official exports. It does not collect Suno cookies, session tokens, use hidden endpoints, bypass access controls, or infer direct media URLs from a public link.
