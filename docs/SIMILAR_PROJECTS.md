# Similar projects

Looked at on 25 December 2026 at the user's request, by reading descriptions and some source files on
GitHub. None of them was installed or run. No code was copied.

| Project | Licence | What it is | Idea worth taking |
|---|---|---|---|
| [Mikuda](https://github.com/ferdousmikdad/Mikuda) | MIT | Windows voice assistant in Rust, with Claude, Codex or a local model. 8 days old | Codex through `codex app-server` without tools of its own. The name is needed again if another program just played sound. A double Esc stops everything |
| [OpenUltron](https://github.com/codeWithNitish01/OpenUltron) | Apache 2.0 | Windows and Android assistant, 4,086 stars | A voiceprint of the owner: WeSpeaker ResNet34 with onnxruntime, on the laptop |
| [offline-voice-agent](https://github.com/CheemalapatiGrace/offline-voice-agent) | MIT | Voice agent for a clinic | A spoken yes is state of the app, not something a model reports. Unclear answers never count, two of them cancel, a change of topic withdraws the question |
| [VOICE-Agent](https://github.com/indramani233/VOICE-Agent) | none | Local voice agent | Anything except a clear yes drops the action |
| [Ari](https://github.com/DO0OG/Ari-VoiceCommand) | MIT | Windows voice assistant | Speech recognition, speech and memory all on the laptop |
| [Windows-MCP](https://github.com/CursorTouch/Windows-MCP), [UFO](https://github.com/microsoft/UFO) | MIT | Windows control for models | For comparison when a program describes its window badly |
| [OpenClaw](https://github.com/openclaw/openclaw) | MIT | The best known personal agent | A warning: [a study](https://arxiv.org/html/2603.27517) lists 190 security reports. Several went around its list of allowed commands, which supports D19 |

What this means for our voice approvals:
- Mikuda never accepts a spoken yes. OpenUltron does, but its voice check cannot judge anything
  shorter than 0.8 seconds and lets a short "yes" from anybody through.
- So an approval by voice needs a phrase that is long enough to check the speaker.
- None of the projects read here lets one model hand hard tasks to another company's model by
  difficulty.

## Memory (looked up on 25 December 2026)

Read: project pages and documentation, not the code. Nothing was installed.

| Project | Licence | Idea worth taking |
|---|---|---|
| [Mnemosyne](https://github.com/mnemosyne-oss/mnemosyne) | MIT | One SQLite file, working and long-term memory, score from meaning, keywords and importance, "sleep" that condenses, expiry date, trust level |
| [Graphiti](https://github.com/getzep/graphiti) | Apache 2.0 | An outdated fact is marked as no longer valid, not deleted. Each fact points to its source |
| [Letta](https://docs.letta.com/guides/agents/memory-blocks) | Apache 2.0 | A few small blocks with a size limit are always sent. [Tidying](https://docs.letta.com/configuration/memory) happens in the background after a number of steps |
| [Claude Code](https://code.claude.com/docs/en/memory) | closed | A short index is always loaded, details only when needed |
| [ChatGPT](https://help.openai.com/en/articles/8590148-memory-faq) | closed | Review and correct memories, conversations that leave no memory |
| [Mem0](https://github.com/mem0ai/mem0) | Apache 2.0 | Known, but its published results conflict with those of others |

- Planted memories are a real attack: one page or file is enough, and warnings in the prompt fail
  against adapted attacks ([2605.15338](https://arxiv.org/abs/2605.15338)). Checks belong where a
  memory is written ([2606.04329](https://arxiv.org/abs/2606.04329)).
- Plain search over past conversations did as well as memory systems on changed facts in
  [one comparison](https://arxiv.org/pdf/2611.06049), and worse on questions about time. So start
  simple, and store dates.
