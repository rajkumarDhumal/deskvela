# Research for each problem

Begun on 28 December 2026 at the user's request: is there a solution on the internet, has somebody built it, can it
be used? Anything built in must not make her answers much slower. "Vendor" marks numbers measured by the maker.
Nothing here is proven for this user until it is measured on this laptop.

## 5a Mishearing
- [Svarah](https://github.com/AI4Bharat/Svarah): 9.6 hours of Indian English, 117 speakers, the right test for accents. The files
  need an account and an agreement. Its 2023 paper found Whisper best among the models of that time.
- ["Beyond WER"](https://arxiv.org/pdf/2609.20828) (2026), part India: errors Parakeet 13.0 %, Qwen3 11.0 %, Whisper 9.6 %, a Qwen model
  trained further on accents 6.0 %. So training on the accent helps far more than another general model. Open: which data,
  and whether the trained model can be downloaded.
- [sherpa-onnx hotwords](https://github.com/k2-fsa/sherpa/blob/master/docs/source/onnx/hotwords/index.rst): a word list while decoding, only for transducer models with
  `modified_beam_search`. That fits Parakeet (the quick model), not Cohere. To check: is it used already (D83)?

- "Beyond WER" comes from a company; no download of its model was found.
- Models trained on Indian English that can be downloaded (Hugging Face, looked up on 28 December 2026), none measured yet:
  [whisper-large-v3-svarah-indic](https://huggingface.co/Akash-Sakala/whisper-large-v3-svarah-indic) (Apache 2.0, large and slow on a processor), [qwen3-asr-0.6b-hinglish](https://huggingface.co/moorlee/qwen3-asr-0.6b-hinglish)
  (Apache 2.0, the most used, but for Hindi mixed with English). Made by single persons, few downloads. They come in a form
  that has to be converted for the app. Our test clips are partly from Svarah-like sets, so they could know the answers.
- **Training on one's own voice** helps most in the studies: with 765 sentences of one person with a speech disability,
  errors fell from 30 to 12 % ([2611.11327](https://arxiv.org/pdf/2611.11327)). An accent is a different case. 30 practice sentences are too few for that, but
  enough to compare models on the user's voice. This is the next step once the user has practised.
- Correcting with a language model: papers agree that several guesses of the recogniser and how a word sounds help, most of all
  for rare names ([2505.17410](https://arxiv.org/abs/2505.17410)). [RECOVER](https://arxiv.org/pdf/2603.16411) (2026) finds candidates from a personal list by exact, similar
  and same-sounding matches, then lets the model choose only among them. We already pass two guesses and a word list;
  matching by sound was the part that was missing. No code found for either.
  **Built, measured and taken out again** (28 December, commit 592d9c4): names found by their sound were given to Sonnet as a hint,
  such as “Lord” sounds like “Claude”. It took 9 ms. But Sonnet understood 9 of 9 such sentences without it too, and just as fast.
  So misheard names are not the weak spot; sentences where the words themselves are lost are. The nine sentences stay as tests
  (`tests/understanding/cases.py`, "sound: …").

- **Measured** (28 December, 40 recordings of Indian English, wrong words clean / through a headset): qwen3-asr-0.6b-hinglish 12.8 / 23.7 %,
  its original 9.4 / 23.9 %, Whisper turbo 8.9 / 20.5 %, the quick model 5.8 / 10.9 %, Cohere ("Best hearing") **1.9 / 6.5 %**. So the
  model trained on Indian speech is no help here, and what Luna uses is the best by far. The whisper-large one was not tried: it is
  bigger and slower than Whisper turbo, and only its author has measured it.
- Another one for Indian English that would fit the app, a [streaming Zipformer](https://huggingface.co/Akshatkasera007/STT-streaming-zipformer-indian-en), has 26.9 % by its own numbers, against 9.1 % for Whisper.
- Making the sound of a headset fuller ([BBWEXNet](https://eagomez2.github.io/mic-enhancer-demo) and others) starts at 16 kHz, which these earbuds deliver
  already. No source shows that it helps recognition.

- **Taken** (30 December): [Cohere Transcribe 2 Nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano) (Apache 2.0) as the second model (D138), and
  matching by sound again, for another reason than before: the text itself is put right (D139).
- Recordings of Indian English without an account: [Monsoon en-IN](https://huggingface.co/datasets/VoiceArena/MonsoonASR-Open-ASR-leaderboard-en-IN) (CC BY 4.0, 1,444 people talking freely, newer
  than the quick model) and [SD-QA](https://github.com/ffaisal93/SD-QA) (Apache 2.0, questions). Common Voice asks for no copies elsewhere, and the quick model was trained on it.
- Names chosen by their sound could also be what a model is told: with the three nearest names Qwen3-ASR 0.6B finds 57 instead of 36 % of them, says
  [2612.29323](https://arxiv.org/html/2612.29323). Not tried, because the new model takes no names.

## 5b End of a sentence
- [Smart Turn v3](https://www.daily.co/blog/announcing-smart-turn-v3-with-cpu-inference-in-just-12ms/): listens to the sound itself, 8 MB, BSD-2, 23 languages, 12 to 60 ms on a processor (vendor).
  Tried on 27 December and not taken: it found a quarter of the cut sentences, our rule 22 of 28 (D91). It looks at the last 8 seconds of sound. No official number for English.
- Versions of it trained on Indian English mixed with Hindi: [abhishek-040010](https://huggingface.co/abhishek-040010/smart-turn-hinglish), [codewithmoin](https://huggingface.co/codewithmoin/smart-turn-hinglish).
  One card gives 67.4 % balanced accuracy on 500 English clips, so measure before use.
- [LiveKit turn detector](https://docs.livekit.io/agents/build/turns/turn-detector/): newer and more accurate (vendor), but its own licence. Terms not read yet.

## 5c Time until she answers
- [Claude Code, headless](https://code.claude.com/docs/en/headless): `--input-format stream-json` takes several messages in one process, so a process can be
  started before it is needed. How much time that saves is not published.
  **Measured here** (Sonnet 5.6, no tools, three each, in turn): first word after 1.61 to 1.77 s if it starts with the
  question, 0.92 to 1.00 s if it was started 3 s before. About 0.7 s less for each answer. **Built** (D134).
- [PredGen](https://arxiv.org/html/2506.15556v2): guess the answer while the user is still speaking. Taken over in a small way: she begins to
  **understand** during the pause after a sentence. **Built** (D136), 0.37 s less. Sending a guess to Claude early would use up the plan for
  every guess that is wrong, so that is not built.

## 5d Buttons that are only icons
- [OmniParser](https://github.com/microsoft/OmniParser) (Microsoft) finds every control in a picture. The finder `icon_detect_v3` is MIT but large, the
  small one is AGPL ([ONNX, 3 MB](https://huggingface.co/onnx-community/OmniParser-icon_detect/tree/main/onnx)). What an icon means needs a second, slow model. Not measured here yet.

- [Windows-Use](https://pypi.org/project/windows-use/), [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) and [agent-desktop](https://www.marktechpost.com/2026/10/31/vercel-labs-agent-desktop-computer-use/) (Vercel, October 2026) read windows
  through the same Windows interface as Luna, not through pictures. [UFO²](https://arxiv.org/html/2504.14603v2) (Microsoft) mixes clicks with
  direct commands of programs. That is what D133 does, so nothing had to be taken over.

## 5e Claude Code
- [Hooks](https://code.claude.com/docs/en/hooks): Stop (finished) and Notification (waits for an answer) tell it directly. Several reports say that they do
  not fire reliably in the VS Code extension ([49851](https://claudeissues.com/issue/49851-stop-hook-does-not-fire-in-vs-code-vscodium-extension-mode), [77480](https://claudeissues.com/issue/77480-stop-hook-does-not-fire-reliably-in-vscode-extension-works-via-cli-confirmed-via)), so they can only be added to what is there.
- The extension has a link of its own, `vscode://anthropic.claude-code/open?session=…&prompt=…` ([deep links](https://code.claude.com/docs/en/deep-links)). Read in the code of
  2.1.358: the text is only taken if that chat is **not** open yet. So it can begin a new chat with a prompt, but cannot
  write into the open one, and enter is still needed. Not built: it would not repair the failures of D130.
- If letters still get lost after D130, pasting instead of typing is the next thing to try. It touches the user's clipboard and has to be
  tried in the real VS Code.

## 5f Websites
- The common advice is what Luna does: read the page as a list of controls with numbers, not as a picture, and read it again
  after each change ([Playwright MCP](https://dev.to/pointchecknote/browser-automation-with-claude-playwright-mcp-why-accessibility-snapshots-beat-screenshots-2pke), [Building Browser Agents](https://arxiv.org/html/2511.19477v1)). Drawn pages (canvas) and closed parts of a page stay
  invisible that way. Nothing found about lists that load while scrolling.

## 5g Understanding, checking, not giving up
- [2604.21375](https://arxiv.org/html/2604.21375) (agents that use programs): over 86 % of the failures were an agent that wrongly believed it had succeeded. Its
  cure is a check of what can be seen before every "done". [2606.09863](https://arxiv.org/abs/2606.09863) finds the same, and that a second
  model is a poor judge of it. So a check has to look at facts. That supports D132, where a step is only done if a
  tool worked since. Nothing found that measures how often to try again.

## 5h Repeating herself, and a human voice
- [2402.10962](https://arxiv.org/pdf/2402.10962v1): models follow the instructions at the start less and less in a long conversation. Practical advice: rules about
  variety at the end, close to the newest message. D130 does that: the worn-out words stand below the message.
- Time until she speaks: speak the first sentence at once, keep it short, warm the voice up ([AssemblyAI](https://www.assemblyai.com/blog/stream-llm-output-to-tts)). One report
  plays a stored "one moment" at once and measured 250 instead of 1100 ms ([source](https://dev.to/realmarcuschen/the-caller-heard-silence-for-two-seconds-before-the-agent-spoke-21m1)). Ours speaks at the first
  sentence. **Built**: the first piece is shorter and the voice a third faster (D135). A stored "one moment" is not built.
- **Smaller versions of Bella** ([ONNX files](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX)), measured here with a short, a middle and a long piece: now 0.66 / 1.23 / 1.72 s
  and 435 MB, fp16 0.72 / 1.38 / 1.91 s and 436 MB, 8 bit 0.68 / 1.32 / 1.95 s and 216 MB. None is faster, so nothing was changed. The
  8-bit one would save 220 MB, but somebody has to listen to it first.
- A stored "one moment": [one study](https://arxiv.org/html/2507.22352v1) finds that such words help when an answer takes more than 4 s, and [a maker of voices](https://dev.to/smallestai/voice-assistants-are-designed-in-the-silence-4f5m) warns
  against hiding a wait. Hers is about 3.6 s now (the measured parts added up, not one measurement), and the overlay shows that she is thinking. Not built.
- A newer small voice that could sound more human: [Pocket TTS](https://github.com/kyutai-labs/pocket-tts) (Kyutai, 100 million parameters, first sound after about 200 ms by its
  own numbers). Its page names no comparison with Kokoro, the weights need a login and agreement, and each voice has its own licence. Bella
  was the user's choice, so this is only an idea for later.
